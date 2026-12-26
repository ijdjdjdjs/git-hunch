"""Run with python -m unittest -v. No network or existing repository needed."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import hunch


class ModelTests(unittest.TestCase):
    def test_holdout_cannot_teach_itself(self):
        # The third pair crosses the support threshold. Only the fourth may hit.
        pairs = {0, 1, 8, 9}
        commits = [(f"{i:040x}", dict.fromkeys("ab" if i in pairs else "c", b"M"))
                   for i in range(10)]
        result = hunch.backtest(commits)
        self.assertEqual((result["trials"], result["answered"], result["hits"]), (2, 1, 1))

    def test_ignores_bulk_changes_and_ubiquitous_targets(self):
        model = hunch.History()
        for i in range(10):
            files = ["common", "feature"] if i < 4 else ["common"]
            model.learn(str(i), dict.fromkeys(files, b"M"))
        model.learn("bulk", {str(i): b"M" for i in range(31)})
        self.assertEqual(model.count, 10)
        self.assertFalse(model.suggest({"feature"}, model.live))

    def test_rank_and_limit(self):
        model = hunch.History()
        for i in range(12):
            files = ["src", *"abcd"[min(4, i):]] if i < 4 else ["other"]
            model.learn(str(i), dict.fromkeys(files, b"M"))
        # Only c and d have enough observations.
        hints = model.suggest({"src"}, model.live)
        self.assertEqual([h.path for h in hints], ["d", "c"])
        self.assertEqual(hints[0].examples, ["3", "2", "1"])

    def test_escape_terminal_controls(self):
        self.assertEqual(hunch.safe("a\n\x1b[31m"), r"a\n\x1b[31m")


class RepoTests(unittest.TestCase):
    source = "src/a file.py"
    target = "tests/файл.py"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Example")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.hooksPath", str(self.root / "no-hooks"))

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, stderr=subprocess.PIPE)

    def edit(self, *names):
        for name in names:
            path = self.root / name
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("a", encoding="utf-8") as out:
                out.write("change\n")

    def commit(self, *names):
        self.edit(*names)
        self.git("add", "-A")
        self.git("commit", "-qm", "example", "--allow-empty")

    def seed(self):
        self.commit("readme")
        for _ in range(4):
            self.commit(self.source, self.target)
            self.commit("readme")
        self.commit()

    def run_cli(self, *args, cwd=None, code=0):
        command = [sys.executable, hunch.__file__, "--json", *args]
        proc = subprocess.run(command, cwd=cwd or self.root, capture_output=True)
        self.assertEqual(proc.returncode, code, proc.stderr)
        return proc.stderr if code else json.loads(proc.stdout)

    def test_staged_from_subdir_and_unstaged_match(self):
        self.seed()
        self.edit(self.source, self.target)
        self.git("add", self.source)
        before = self.git("status", "--porcelain")
        data = self.run_cli(cwd=self.root / "src")
        self.assertEqual(data["commits"], 8)
        self.assertEqual(data["changed"], [self.source])
        self.assertEqual(len(data["hints"]), 1)
        hint = data["hints"][0]
        self.assertEqual((hint["path"], hint["together"], hint["unstaged"]),
                         (self.target, 4, True))
        self.assertEqual(self.git("status", "--porcelain"), before)
        self.git("add", self.target)
        self.assertFalse(self.run_cli()["hints"])

    def test_file_and_deleted_target(self):
        self.seed()
        report = self.run_cli("--file", self.source, cwd=self.root / "tests")
        self.assertEqual(report["hints"][0]["path"], self.target)
        self.git("rm", "-q", self.target)
        self.commit()
        self.assertFalse(self.run_cli("--file", self.source)["hints"])
        self.assertIn(b"Unknown path", self.run_cli("--file", self.target, code=2))

    def test_branch_uses_merge_base_and_ignores_local_edits(self):
        self.seed()
        self.git("checkout", "-qb", "feature")
        self.commit(self.source)
        self.edit(self.target)
        self.git("add", self.target)
        report = self.run_cli("--base", "main")
        self.assertEqual(report["changed"], [self.source])
        self.assertEqual(report["hints"][0]["total"], 4)
        self.assertEqual(self.run_cli("--base", "HEAD")["changed"], [])

    def test_initial_commit(self):
        self.assertFalse(self.run_cli()["changed"])
        self.edit("first")
        self.git("add", "first")
        self.assertEqual(self.run_cli(), dict(changed=["first"], commits=0, hints=[]))


if __name__ == "__main__":
    unittest.main()
