#!/usr/bin/env python3
"""Commitr: write a conventional-commit message from the staged diff.

Deterministic heuristics only. No network, no AI API. Standard library only.
"""

import argparse
import os
import re
import shutil
import unicodedata
import subprocess
import sys
import tempfile
from collections import Counter

__version__ = "1.0.0"

TYPES = ("feat", "fix", "docs", "test", "chore", "refactor", "style", "ci", "build")
SUBJECT_LIMIT = 72
MAX_BODY_FILES = 10
MAX_BODY_SYMBOLS = 5

DOC_EXTS = (".md", ".rst", ".txt", ".adoc")
DOC_DIRS = ("docs", "doc", "documentation")
DOC_NAMES = ("readme", "changelog", "license", "contributing", "authors", "notice")
TEST_DIRS = ("test", "tests", "__tests__", "spec", "specs", "e2e")
CI_PREFIXES = (".github/workflows/", ".circleci/", ".buildkite/")
CI_NAMES = (".gitlab-ci.yml", "jenkinsfile", ".travis.yml", "azure-pipelines.yml", "bitbucket-pipelines.yml")
BUILD_NAMES = (
    "package.json", "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "cargo.toml", "cargo.lock",
    "pyproject.toml", "poetry.lock", "setup.py", "setup.cfg", "requirements.txt", "pipfile",
    "pipfile.lock", "makefile", "dockerfile", "docker-compose.yml", "build.gradle", "pom.xml",
    "package.swift", "go.mod", "go.sum", "gemfile", "gemfile.lock", "cmakelists.txt", "tsconfig.json",
)
CONFIG_NAMES = (
    ".gitignore", ".gitattributes", ".editorconfig", ".prettierrc", ".eslintrc", ".dockerignore",
    ".env.example", ".nvmrc", ".python-version", "license",
)
CONFIG_EXTS = (".yml", ".yaml", ".toml", ".ini", ".cfg", ".json", ".lock")
CODE_EXTS = (
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".rs", ".go", ".java", ".kt", ".swift",
    ".c", ".h", ".cpp", ".hpp", ".cs", ".rb", ".php", ".sh", ".bash", ".zsh", ".css", ".scss",
    ".html", ".vue", ".svelte", ".sql", ".lua", ".dart",
)
GENERIC_DIRS = {"src", "lib", "app", "apps", "packages", "source", "sources", "internal", "pkg", "cmd"}

FIX_WORDS = re.compile(
    r"\b(fix(?:es|ed)?|bug|crash(?:es)?|typo|regression|workaround|hotfix|off[- ]by[- ]one|"
    r"null|none|undefined|nan|overflow|leak|race|deadlock|retry|fallback|guard|handle[sd]?)\b",
    re.IGNORECASE,
)
DEF_PATTERNS = [
    re.compile(r"^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\("),
    re.compile(r"^\s*class\s+([A-Za-z_]\w*)"),
    re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\*?\s+([A-Za-z_$][\w$]*)\s*\("),
    re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"),
    re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)"),
    re.compile(r"^\s*func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\("),
]


def _escape_char(ch):
    o = ord(ch)
    if o < 0x100:
        return "\\x%02x" % o
    return "\\u%04x" % o if o < 0x10000 else "\\U%08x" % o


def clean(value, keep=""):
    """Escape control, bidi, zero-width and line-separator characters.

    Untrusted text must not be able to rewrite the terminal or hide content.
    Characters listed in `keep` are left alone.
    """
    out = []
    for ch in str(value):
        o = ord(ch)
        bad = o < 0x20 or 0x7F <= o <= 0x9F or o in (0x2028, 0x2029) or unicodedata.category(ch) == "Cf"
        out.append(_escape_char(ch) if bad and ch not in keep else ch)
    return "".join(out)


class FileChange:
    """One file in the diff: path, status and its added/removed lines."""

    def __init__(self, path, old_path=None, status="modified"):
        self.path = path
        self.old_path = old_path
        self.status = status  # added, deleted, renamed, modified
        self.binary = False
        self.added = []
        self.removed = []

    @property
    def plus(self):
        return len(self.added)

    @property
    def minus(self):
        return len(self.removed)


def parse_diff(text):
    """Parse unified git diff text into a list of FileChange."""
    files = []
    current = None
    in_hunk = False
    old_left = new_left = 0
    for line in text.splitlines():
        if line.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", line)
            if m:
                old, new = m.group(1), m.group(2)
            else:
                parts = line.split()
                old, new = parts[-2][2:], parts[-1][2:]
            current = FileChange(new, old_path=old)
            files.append(current)
            in_hunk = False
        elif current is None:
            continue
        elif not in_hunk and line.startswith("new file mode"):
            current.status = "added"
        elif not in_hunk and line.startswith("deleted file mode"):
            current.status = "deleted"
        elif not in_hunk and line.startswith("rename from "):
            current.status = "renamed"
            current.old_path = line[len("rename from "):]
        elif not in_hunk and line.startswith("rename to "):
            current.path = line[len("rename to "):]
        elif not in_hunk and line.startswith("Binary files"):
            current.binary = True
        elif not in_hunk and line.startswith("+++ "):
            if line.strip() == "+++ /dev/null":
                current.status = "deleted"
        elif line.startswith("@@"):
            m = re.match(r"@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@", line)
            if m:
                old_left = int(m.group(1)) if m.group(1) is not None else 1
                new_left = int(m.group(2)) if m.group(2) is not None else 1
                in_hunk = old_left > 0 or new_left > 0
        elif in_hunk:
            if line.startswith("+"):
                current.added.append(line[1:])
                new_left -= 1
            elif line.startswith("-"):
                current.removed.append(line[1:])
                old_left -= 1
            elif line.startswith("\\"):
                continue
            else:
                old_left -= 1
                new_left -= 1
            if old_left <= 0 and new_left <= 0:
                in_hunk = False
    return files


def _norm(path):
    return path.replace("\\", "/")


def classify_file(fc):
    """Return the commit type that best fits one file based on its path alone."""
    path = _norm(fc.path)
    low = path.lower()
    parts = low.split("/")
    name = parts[-1]
    stem, ext = os.path.splitext(name)

    if low.startswith(CI_PREFIXES) or name in CI_NAMES:
        return "ci"
    if any(p in TEST_DIRS for p in parts[:-1]) or re.match(r"^(test_.*|.*_test\.\w+|.*\.(test|spec)\.\w+)$", name):
        return "test"
    if parts[0] in DOC_DIRS or ext in DOC_EXTS or stem in DOC_NAMES:
        return "docs"
    if name in BUILD_NAMES:
        return "build"
    if ext in CODE_EXTS:
        return "code"
    if name in CONFIG_NAMES or ext in CONFIG_EXTS or name.startswith("."):
        return "chore"
    return "code"


def is_whitespace_only(fc):
    """True when added and removed lines match once whitespace is ignored."""
    if not fc.added and not fc.removed:
        return False
    squash = lambda lines: Counter("".join(l.split()) for l in lines if l.strip())
    return squash(fc.added) == squash(fc.removed)


def find_symbols(fc):
    """Names of functions/classes defined in the added lines."""
    names = []
    for line in fc.added:
        for pat in DEF_PATTERNS:
            m = pat.match(line)
            if m:
                names.append(m.group(1))
                break
    return names


def classify_code_change(fc):
    """Pick feat, fix, refactor or style for one source file."""
    if fc.status == "added":
        return "feat"
    if fc.status == "deleted":
        return "refactor"
    if fc.status == "renamed" and not fc.added and not fc.removed:
        return "refactor"
    if is_whitespace_only(fc):
        return "style"
    added_text = "\n".join(fc.added)
    removed_syms = set()
    for line in fc.removed:
        for pat in DEF_PATTERNS:
            m = pat.match(line)
            if m:
                removed_syms.add(m.group(1))
    new_syms = [s for s in find_symbols(fc) if s not in removed_syms]
    if new_syms:
        return "feat"
    if FIX_WORDS.search(added_text):
        return "fix"
    if fc.plus and fc.minus and 0.5 <= fc.plus / fc.minus <= 2:
        return "refactor"
    return "feat" if fc.plus > fc.minus else "fix"


def infer_type(files):
    """Pick one commit type for the whole change set."""
    per_file = []
    for fc in files:
        kind = classify_file(fc)
        if kind == "code":
            kind = classify_code_change(fc)
        per_file.append(kind)
    counts = Counter(per_file)
    for kind in ("feat", "fix", "refactor", "style"):
        if counts[kind]:
            return kind
    for kind in ("ci", "build", "test", "docs", "chore"):
        if counts[kind]:
            return kind
    return "chore"


def infer_scope(files):
    """Pick a scope from the changed paths, or None."""
    firsts = set()
    for fc in files:
        parts = [p for p in _norm(fc.path).split("/")]
        if len(parts) == 1:
            firsts.add(("root", os.path.splitext(parts[0])[0]))
            continue
        i = 0
        while i < len(parts) - 1 and parts[i].lower() in GENERIC_DIRS:
            i += 1
        if i == len(parts) - 1:
            firsts.add(("root", os.path.splitext(parts[-1])[0]))
        else:
            firsts.add(("dir", parts[i]))
    if len(firsts) != 1:
        return None
    kind, value = next(iter(firsts))
    if kind == "root" and len(files) != 1:
        return None
    if value.lower() in ("readme", "license", "changelog"):
        return None
    return value


def short_name(path):
    stem = os.path.splitext(os.path.basename(_norm(path)))[0]
    return stem or os.path.basename(path)


def build_subject(ctype, scope, files):
    """Short imperative subject line (without the 'type(scope):' prefix)."""
    if len(files) == 1:
        fc = files[0]
        target = short_name(fc.path)
        syms = find_symbols(fc)
        if fc.status == "added":
            verb = "add"
        elif fc.status == "deleted":
            verb = "remove"
        elif fc.status == "renamed":
            verb = "rename"
            target = "%s to %s" % (short_name(fc.old_path), short_name(fc.path))
        else:
            verb = "update"
        if ctype == "fix":
            verb = "fix"
        elif ctype == "refactor" and verb == "update":
            verb = "refactor"
        elif ctype == "style" and verb == "update":
            verb = "format"
        elif ctype == "test" and verb == "add":
            verb = "add tests for"
            target = re.sub(r"^test_|_test$|\.test$|\.spec$", "", target) or target
        elif ctype == "docs" and verb == "update":
            verb = "update"
            target = target + " docs" if target.lower() not in ("readme", "changelog") else target
        elif ctype == "feat" and verb == "update" and syms:
            verb = "add %s to" % syms[0]
    else:
        statuses = {fc.status for fc in files}
        noun = scope if scope else "%d files" % len(files)
        syms = [n for fc in files if fc.status != "deleted" for n in find_symbols(fc)]
        if ctype == "feat" and syms:
            extra = " and %d more" % (len(syms) - 1) if len(syms) > 1 else ""
            return "add %s%s" % (syms[0], extra)
        if ctype == "fix":
            verb, target = "fix", noun
        elif ctype == "refactor":
            verb, target = "refactor", noun
        elif ctype == "style":
            verb, target = "format", noun
        elif ctype == "test":
            verb, target = "add tests for" if statuses == {"added"} else "update tests for", noun
        elif ctype == "docs":
            verb, target = "update", (noun + " docs") if scope else "docs"
        elif statuses == {"added"}:
            verb, target = "add", noun
        elif statuses == {"deleted"}:
            verb, target = "remove", noun
        else:
            verb, target = "update", noun
    subject = ("%s %s" % (verb, target)).strip()
    return subject


def build_body(files):
    """Bullet list describing each file, plus any new functions or classes."""
    lines = []
    for fc in files[:MAX_BODY_FILES]:
        if fc.status == "added":
            lines.append("- add %s (+%d)" % (fc.path, fc.plus))
        elif fc.status == "deleted":
            lines.append("- remove %s" % fc.path)
        elif fc.status == "renamed":
            extra = " (+%d/-%d)" % (fc.plus, fc.minus) if fc.plus or fc.minus else ""
            lines.append("- rename %s to %s%s" % (fc.old_path, fc.path, extra))
        elif fc.binary:
            lines.append("- update %s (binary)" % fc.path)
        else:
            lines.append("- update %s (+%d/-%d)" % (fc.path, fc.plus, fc.minus))
        syms = find_symbols(fc)[:MAX_BODY_SYMBOLS]
        if syms and fc.status != "deleted":
            lines.append("  - adds %s" % ", ".join(syms))
    rest = len(files) - MAX_BODY_FILES
    if rest > 0:
        lines.append("- and %d more file%s" % (rest, "" if rest == 1 else "s"))
    return "\n".join(lines)


def compose(files, ctype=None, scope=None):
    """Build the full commit message from parsed file changes."""
    if not files:
        raise ValueError("no changes to describe")
    ctype = ctype or infer_type(files)
    if scope is None:
        scope = infer_scope(files)
    elif scope == "":
        scope = None
    prefix = ctype + ("(%s)" % scope if scope else "") + ": "
    subject = build_subject(ctype, scope, files)
    room = SUBJECT_LIMIT - len(prefix)
    if len(subject) > room:
        subject = subject[: max(room - 3, 1)].rstrip() + "..."
    message = prefix + subject
    body = build_body(files)
    if body:
        message += "\n\n" + body
    return clean(message, keep="\n") + "\n"


def run_git(args):
    """Run git, turning a missing executable into a clear error."""
    try:
        return subprocess.run(["git"] + args, capture_output=True, text=True, errors="replace")
    except FileNotFoundError:
        raise RuntimeError("git was not found on PATH")


def git_staged_diff(repo):
    check = run_git(["-C", repo, "rev-parse", "--is-inside-work-tree"])
    if check.returncode != 0 or check.stdout.strip() != "true":
        detail = check.stderr.strip().replace("fatal: ", "")
        if check.returncode == 0 or "not a git repository" in detail:
            raise RuntimeError("%s is not a git repository" % repo)
        raise RuntimeError(detail or "%s is not inside a work tree" % repo)
    proc = run_git(["-C", repo, "diff", "--cached", "-M", "--no-color", "--no-ext-diff"])
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "git diff --cached failed")
    return proc.stdout


def run_commit(repo, message):
    if shutil.which("git") is None:
        print("commitr: git was not found on PATH", file=sys.stderr)
        return 1
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tmp:
        tmp.write(message)
        path = tmp.name
    try:
        return subprocess.run(["git", "-C", repo, "commit", "-F", path]).returncode
    finally:
        os.unlink(path)


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="commitr",
        description="Write a conventional-commit message from the staged diff.",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--print", dest="do_print", action="store_true", help="print the message (default)")
    mode.add_argument("--commit", action="store_true", help="show the message, ask y/N, then run git commit -F")
    p.add_argument("--type", dest="ctype", choices=TYPES, help="override the inferred type")
    p.add_argument("--scope", help="override the inferred scope (use '' for no scope)")
    p.add_argument("--repo", default=".", help="repository to read (default: current directory)")
    p.add_argument("--version", action="version", version="commitr " + __version__)
    p.add_argument("--diff-file", help="read a unified diff from this file ('-' for stdin) instead of git")
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        if args.diff_file:
            if args.commit:
                print("commitr: --commit cannot be combined with --diff-file", file=sys.stderr)
                return 2
            if args.diff_file == "-":
                diff = sys.stdin.read()
            else:
                with open(args.diff_file, encoding="utf-8", errors="replace") as fh:
                    diff = fh.read()
        else:
            diff = git_staged_diff(args.repo)
    except (OSError, RuntimeError) as exc:
        print("commitr: %s" % exc, file=sys.stderr)
        return 1

    files = parse_diff(diff)
    if not files:
        print("commitr: nothing staged. Stage changes with git add first.", file=sys.stderr)
        return 1

    message = compose(files, ctype=args.ctype, scope=args.scope)
    print(message, end="")
    if not args.commit:
        return 0

    try:
        answer = input("\nCommit with this message? [y/N] ").strip().lower()
    except EOFError:
        answer = ""
    if answer not in ("y", "yes"):
        print("commitr: aborted, nothing committed.", file=sys.stderr)
        return 1
    return run_commit(args.repo, message)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\ncommitr: interrupted, nothing committed.", file=sys.stderr)
        sys.exit(130)
