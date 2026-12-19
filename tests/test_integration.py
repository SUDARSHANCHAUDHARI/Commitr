"""End-to-end tests: run commitr.py as a subprocess against throwaway git repositories.

Every repository lives in a temp folder and git runs with an isolated config
(no global or system config, fixed author), so nothing touches the real machine.
"""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

COMMITR = os.path.join(os.path.dirname(__file__), "..", "commitr.py")


def isolated_env(**extra):
    env = dict(os.environ)
    env.update(
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.com",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.com",
    )
    env.update(extra)
    return env


class RepoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.realpath(self._tmp.name)
        self.env = isolated_env()

    def git(self, *args):
        proc = subprocess.run(
            ["git", "-C", self.repo] + list(args), capture_output=True, text=True, env=self.env
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def init(self):
        self.git("init", "-q", "-b", "main")

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def commitr(self, *args, stdin="", env=None):
        return subprocess.run(
            [sys.executable, COMMITR, "--repo", self.repo] + list(args),
            input=stdin,
            capture_output=True,
            text=True,
            env=env or self.env,
        )

    def commit_count(self):
        proc = subprocess.run(
            ["git", "-C", self.repo, "rev-list", "--count", "--all"],
            capture_output=True, text=True, env=self.env,
        )
        return int(proc.stdout.strip() or 0)

    def stage_login(self):
        self.write("src/auth/login.py", "def login():\n    return True\n")
        self.git("add", "src/auth/login.py")


class CommitFlowTests(RepoCase):
    def test_commit_yes_creates_commit_with_the_printed_message(self):
        self.init()
        self.stage_login()
        proc = self.commitr("--commit", stdin="y\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        subject = self.git("log", "-1", "--format=%s").strip()
        self.assertEqual(subject, "feat(auth): add login")
        body = self.git("log", "-1", "--format=%b")
        self.assertIn("- add src/auth/login.py (+2)", body)
        self.assertIn("adds login", body)
        self.assertEqual(self.git("status", "--porcelain").strip(), "")

    def test_commit_no_creates_nothing(self):
        self.init()
        self.stage_login()
        proc = self.commitr("--commit", stdin="n\n")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("nothing committed", proc.stderr)
        self.assertEqual(self.commit_count(), 0)
        self.assertIn("A  src/auth/login.py", self.git("status", "--porcelain"))

    def test_commit_with_closed_stdin_creates_nothing(self):
        self.init()
        self.stage_login()
        proc = self.commitr("--commit", stdin="")
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(self.commit_count(), 0)

    def test_print_mode_never_commits(self):
        self.init()
        self.stage_login()
        proc = self.commitr()
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(proc.stdout.startswith("feat(auth): add login"))
        self.assertEqual(self.commit_count(), 0)

    def test_type_and_scope_overrides_reach_the_commit(self):
        self.init()
        self.stage_login()
        proc = self.commitr("--commit", "--type", "fix", "--scope", "api", stdin="yes\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(self.git("log", "-1", "--format=%s").startswith("fix(api):"))

    def test_second_commit_on_existing_history(self):
        self.init()
        self.stage_login()
        self.commitr("--commit", stdin="y\n")
        self.write("README.md", "# Demo\n")
        self.git("add", "README.md")
        proc = self.commitr("--commit", stdin="y\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.commit_count(), 2)
        self.assertTrue(self.git("log", "-1", "--format=%s").startswith("docs"))

    def test_detached_head(self):
        self.init()
        self.stage_login()
        self.commitr("--commit", stdin="y\n")
        self.git("checkout", "-q", "--detach")
        self.write("src/auth/logout.py", "def logout():\n    return True\n")
        self.git("add", "src/auth/logout.py")
        proc = self.commitr("--commit", stdin="y\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(self.git("log", "-1", "--format=%s").strip(), "feat(auth): add logout")
        self.assertEqual(self.git("branch", "--show-current").strip(), "")

    def test_failing_pre_commit_hook_propagates_exit_code(self):
        self.init()
        self.stage_login()
        hook = os.path.join(self.repo, ".git", "hooks", "pre-commit")
        with open(hook, "w") as fh:
            fh.write("#!/bin/sh\nexit 1\n")
        os.chmod(hook, 0o755)
        proc = self.commitr("--commit", stdin="y\n")
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(self.commit_count(), 0)


class ErrorPathTests(RepoCase):
    def test_not_a_repository(self):
        proc = self.commitr()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("not a git repository", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertNotIn("unknown option", proc.stderr)

    def test_missing_directory(self):
        proc = subprocess.run(
            [sys.executable, COMMITR, "--repo", os.path.join(self.repo, "nope")],
            capture_output=True, text=True, env=self.env,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("commitr:", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_nothing_staged(self):
        self.init()
        proc = self.commitr("--commit", stdin="y\n")
        self.assertEqual(proc.returncode, 1)
        self.assertIn("nothing staged", proc.stderr)

    def test_unstaged_changes_only(self):
        self.init()
        self.stage_login()
        self.commitr("--commit", stdin="y\n")
        self.write("src/auth/login.py", "def login():\n    return False\n")
        proc = self.commitr()
        self.assertEqual(proc.returncode, 1)
        self.assertIn("nothing staged", proc.stderr)

    def test_git_missing_from_path(self):
        self.init()
        self.stage_login()
        empty = tempfile.TemporaryDirectory()
        self.addCleanup(empty.cleanup)
        proc = self.commitr(env=isolated_env(PATH=empty.name))
        self.assertEqual(proc.returncode, 1)
        self.assertIn("git was not found", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)

    def test_version_flag(self):
        proc = subprocess.run([sys.executable, COMMITR, "--version"], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0)
        self.assertTrue(proc.stdout.startswith("commitr "))

    def test_ctrl_c_at_prompt_exits_130_without_committing(self):
        self.init()
        self.stage_login()
        child = subprocess.Popen(
            [sys.executable, COMMITR, "--repo", self.repo, "--commit"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env=self.env,
        )
        # Wait until the prompt is printed (stdout is a pipe, so read one line at a time).
        seen = ""
        deadline = time.time() + 10
        while "[y/N]" not in seen and time.time() < deadline:
            chunk = child.stdout.read(1)
            if not chunk:
                break
            seen += chunk
        child.send_signal(signal.SIGINT)
        _, err = child.communicate(timeout=10)
        self.assertEqual(child.returncode, 130)
        self.assertNotIn("Traceback", err)
        self.assertEqual(self.commit_count(), 0)


if __name__ == "__main__":
    unittest.main()
