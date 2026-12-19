import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import commitr  # noqa: E402


def diff_new(path, lines):
    body = "\n".join("+" + l for l in lines)
    return (
        "diff --git a/%s b/%s\nnew file mode 100644\nindex 0000000..1111111\n"
        "--- /dev/null\n+++ b/%s\n@@ -0,0 +1,%d @@\n%s\n" % (path, path, path, len(lines), body)
    )


def diff_mod(path, removed, added):
    body = "\n".join(["-" + l for l in removed] + ["+" + l for l in added])
    return (
        "diff --git a/%s b/%s\nindex 1111111..2222222 100644\n--- a/%s\n+++ b/%s\n"
        "@@ -1,%d +1,%d @@\n%s\n" % (path, path, path, path, max(len(removed), 1), max(len(added), 1), body)
    )


def msg(diff, **kw):
    return commitr.compose(commitr.parse_diff(diff), **kw)


class ParseTests(unittest.TestCase):
    def test_parse_status_and_counts(self):
        d = diff_new("a.py", ["x = 1", "y = 2"]) + diff_mod("b.py", ["old"], ["new1", "new2"])
        files = commitr.parse_diff(d)
        self.assertEqual([f.path for f in files], ["a.py", "b.py"])
        self.assertEqual(files[0].status, "added")
        self.assertEqual((files[1].plus, files[1].minus), (2, 1))

    def test_parse_rename_and_delete(self):
        d = (
            "diff --git a/old.py b/new.py\nsimilarity index 100%\nrename from old.py\nrename to new.py\n"
            "diff --git a/gone.py b/gone.py\ndeleted file mode 100644\nindex 1..0\n--- a/gone.py\n+++ /dev/null\n"
            "@@ -1 +0,0 @@\n-x\n"
        )
        files = commitr.parse_diff(d)
        self.assertEqual(files[0].status, "renamed")
        self.assertEqual(files[0].old_path, "old.py")
        self.assertEqual(files[1].status, "deleted")

    def test_plus_plus_plus_not_counted(self):
        files = commitr.parse_diff(diff_mod("a.py", ["a"], ["b"]))
        self.assertEqual((files[0].plus, files[0].minus), (1, 1))

    def test_content_starting_with_dashes_counts(self):
        d = diff_mod("a.md", ["-- old"], ["-- new"])
        files = commitr.parse_diff(d)
        self.assertEqual((files[0].plus, files[0].minus), (1, 1))


class TypeTests(unittest.TestCase):
    def kind(self, diff):
        return commitr.infer_type(commitr.parse_diff(diff))

    def test_docs(self):
        self.assertEqual(self.kind(diff_mod("README.md", ["a"], ["b"])), "docs")
        self.assertEqual(self.kind(diff_new("docs/guide.md", ["hi"])), "docs")

    def test_test(self):
        self.assertEqual(self.kind(diff_new("tests/test_api.py", ["def test_a(): pass"])), "test")
        self.assertEqual(self.kind(diff_new("src/button.test.tsx", ["x"])), "test")

    def test_ci(self):
        self.assertEqual(self.kind(diff_mod(".github/workflows/ci.yml", ["a"], ["b"])), "ci")

    def test_build(self):
        self.assertEqual(self.kind(diff_mod("package.json", ['"a": 1'], ['"a": 2'])), "build")
        self.assertEqual(self.kind(diff_mod("Dockerfile", ["FROM a"], ["FROM b"])), "build")

    def test_chore(self):
        self.assertEqual(self.kind(diff_mod(".gitignore", ["a"], ["a", "b"])), "chore")

    def test_new_source_is_feat(self):
        self.assertEqual(self.kind(diff_new("src/auth/login.py", ["def login(): pass"])), "feat")

    def test_new_function_in_existing_file_is_feat(self):
        d = diff_mod("src/util.py", [], ["", "def slugify(text):", "    return text"])
        self.assertEqual(self.kind(d), "feat")

    def test_fix_keyword(self):
        d = diff_mod("src/util.py", ["return x.strip()"], ["if x is None:", "    return ''", "return x.strip()"])
        self.assertEqual(self.kind(d), "fix")

    def test_refactor_balanced_churn(self):
        d = diff_mod("src/util.py", ["a = 1", "b = 2"], ["first = 1", "second = 2"])
        self.assertEqual(self.kind(d), "refactor")

    def test_style_whitespace_only(self):
        d = diff_mod("src/util.py", ["a=1", "b  = 2"], ["a = 1", "b = 2"])
        self.assertEqual(self.kind(d), "style")

    def test_code_outranks_tests_and_docs(self):
        d = diff_new("src/a.py", ["def a(): pass"]) + diff_new("tests/test_a.py", ["x"]) + diff_mod("README.md", ["a"], ["b"])
        self.assertEqual(self.kind(d), "feat")

    def test_pure_rename_is_refactor(self):
        d = "diff --git a/a.py b/b.py\nsimilarity index 100%\nrename from a.py\nrename to b.py\n"
        self.assertEqual(self.kind(d), "refactor")


class ScopeTests(unittest.TestCase):
    def scope(self, *paths):
        files = [commitr.FileChange(p) for p in paths]
        return commitr.infer_scope(files)

    def test_shared_dir(self):
        self.assertEqual(self.scope("src/auth/a.py", "src/auth/b.py"), "auth")

    def test_generic_dirs_skipped(self):
        self.assertEqual(self.scope("packages/ui/x.ts"), "ui")

    def test_mixed_dirs_no_scope(self):
        self.assertIsNone(self.scope("auth/a.py", "billing/b.py"))

    def test_single_root_file_uses_stem(self):
        self.assertEqual(self.scope("server.js"), "server")

    def test_many_root_files_no_scope(self):
        self.assertIsNone(self.scope("a.py", "b.py"))

    def test_readme_no_scope(self):
        self.assertIsNone(self.scope("README.md"))


class ComposeTests(unittest.TestCase):
    def test_new_feature_message(self):
        m = msg(diff_new("src/auth/login.py", ["def login(user):", "    return user"]))
        first = m.splitlines()[0]
        self.assertEqual(first, "feat(auth): add login")
        self.assertIn("- add src/auth/login.py (+2)", m)
        self.assertIn("adds login", m)

    def test_overrides(self):
        m = msg(diff_mod("src/a.py", ["a"], ["b"]), ctype="chore", scope="deps")
        self.assertTrue(m.startswith("chore(deps): "))

    def test_empty_scope_override_removes_scope(self):
        m = msg(diff_new("src/auth/login.py", ["x"]), scope="")
        self.assertTrue(m.startswith("feat: "))

    def test_subject_length_limit(self):
        d = "".join(diff_new("lib/%s/file%d.py" % ("x" * 40, i), ["y"]) for i in range(2))
        first = msg(d, scope="s" * 60).splitlines()[0]
        self.assertLessEqual(len(first), commitr.SUBJECT_LIMIT)
        self.assertTrue(first.endswith("..."))

    def test_many_files_collapsed(self):
        d = "".join(diff_new("src/m/f%d.py" % i, ["x = 1"]) for i in range(13))
        m = msg(d)
        self.assertIn("- and 3 more files", m)
        self.assertIn("add m", m.splitlines()[0])

    def test_docs_message(self):
        m = msg(diff_mod("README.md", ["old"], ["new"]))
        self.assertEqual(m.splitlines()[0], "docs: update README")

    def test_test_message(self):
        m = msg(diff_new("tests/test_parser.py", ["def test_x(): pass"]))
        self.assertTrue(m.startswith("test"))
        self.assertIn("add tests for parser", m.splitlines()[0])

    def test_multi_file_feat_names_new_function(self):
        d = diff_mod("src/a.py", [], ["def alpha():", "    pass"]) + diff_mod("src/b.py", [], ["def beta():", "    pass"])
        self.assertEqual(msg(d).splitlines()[0], "feat: add alpha and 1 more")

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            commitr.compose([])

    def test_deleted_files(self):
        d = "diff --git a/old.py b/old.py\ndeleted file mode 100644\nindex 1..0\n--- a/old.py\n+++ /dev/null\n@@ -1 +0,0 @@\n-x\n"
        m = msg(d)
        self.assertIn("- remove old.py", m)
        self.assertIn("remove old", m.splitlines()[0])


class SanitizeTests(unittest.TestCase):
    def test_paths_with_control_and_bidi_chars_are_escaped(self):
        d = diff_new("src/a\x1b[2K\u202e\u200b.py", ["def f(): pass"])
        m = msg(d)
        for ch in ("\x1b", "\u202e", "\u200b"):
            self.assertNotIn(ch, m)
        self.assertIn("a\\x1b[2K\\u202e\\u200b.py", m)
        self.assertTrue(m.endswith("\n"))
        self.assertIn("\n\n- add", m)


class CliTests(unittest.TestCase):
    def test_diff_file_print(self):
        import io
        import tempfile
        from contextlib import redirect_stdout

        with tempfile.NamedTemporaryFile("w", suffix=".diff", delete=False) as fh:
            fh.write(diff_new("src/cli/main.py", ["def main(): pass"]))
            path = fh.name
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                code = commitr.main(["--diff-file", path])
            self.assertEqual(code, 0)
            self.assertTrue(buf.getvalue().startswith("feat(cli): add main"))
        finally:
            os.unlink(path)

    def test_empty_diff_file_fails(self):
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".diff", delete=False) as fh:
            path = fh.name
        try:
            self.assertEqual(commitr.main(["--diff-file", path]), 1)
        finally:
            os.unlink(path)

    def test_commit_with_diff_file_rejected(self):
        self.assertEqual(commitr.main(["--diff-file", "x", "--commit"]), 2)


if __name__ == "__main__":
    unittest.main()
