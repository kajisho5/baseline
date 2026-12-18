"""sync.py と distribute.py のテスト。標準ライブラリだけで動く。

    python3 -m unittest discover -s tests -v
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync  # noqa: E402

SYNC = [sys.executable, str(ROOT / "scripts" / "sync.py")]
DISTRIBUTE = [sys.executable, str(ROOT / "scripts" / "distribute.py")]


def cli(repo: Path, *extra: str):
    r = subprocess.run(SYNC + ["apply", str(repo), *extra], text=True, capture_output=True)
    return r.returncode, json.loads(r.stdout)


class SyncCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, rel: str, text: str):
        p = self.repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def read(self, rel: str) -> str:
        return (self.repo / rel).read_text(encoding="utf-8")

    def test_empty_repo_gets_both_files(self):
        code, out = cli(self.repo)
        self.assertEqual((code, out["status"]), (0, "changed"))
        self.assertIn(sync.block(), self.read("AGENTS.md"))
        self.assertEqual(self.read("CLAUDE.md"), "@AGENTS.md\n")
        self.assertFalse((self.repo / ".github").exists(), "ワークフローの無いリポに Dependabot は置かない")

    def test_second_run_changes_nothing(self):
        cli(self.repo)
        before = self.read("AGENTS.md")
        code, out = cli(self.repo)
        self.assertEqual((code, out["status"]), (0, "unchanged"))
        self.assertEqual(self.read("AGENTS.md"), before)

    def test_agents_only_keeps_its_text(self):
        self.write("AGENTS.md", "# 固有の決まり\n\n- テストは pytest\n")
        cli(self.repo)
        text = self.read("AGENTS.md")
        self.assertTrue(text.startswith("# 固有の決まり\n\n- テストは pytest\n\n" + sync.START))
        self.assertEqual(self.read("CLAUDE.md"), "@AGENTS.md\n")

    def test_claude_only_is_renamed(self):
        original = "# このリポの決まり\n\n- 設計書は docs/design.md\n"
        self.write("CLAUDE.md", original)
        code, out = cli(self.repo)
        self.assertEqual(code, 0)
        self.assertTrue(self.read("AGENTS.md").startswith(original), "元の本文は一字も変えない")
        self.assertEqual(self.read("CLAUDE.md"), "@AGENTS.md\n")
        self.assertEqual(cli(self.repo)[1]["status"], "unchanged")

    def test_stale_block_is_replaced_and_outside_is_kept(self):
        self.write(
            "AGENTS.md",
            f"前の文\n\n{sync.START}\n古い決まり\n{sync.END}\n\n後ろの文\n",
        )
        self.write("CLAUDE.md", "@AGENTS.md\n\n# 補足\n")
        code, out = cli(self.repo)
        self.assertEqual((code, out["status"]), (0, "changed"))
        text = self.read("AGENTS.md")
        self.assertEqual(text, "前の文\n\n" + sync.block() + "\n後ろの文\n")
        self.assertNotIn("古い決まり", text)
        self.assertEqual(self.read("CLAUDE.md"), "@AGENTS.md\n\n# 補足\n", "補足つきの CLAUDE.md は触らない")

    def test_both_with_text_needs_a_human(self):
        self.write("AGENTS.md", "A\n")
        self.write("CLAUDE.md", "# 本文のある CLAUDE.md\n")
        code, out = cli(self.repo)
        self.assertEqual((code, out["status"]), (2, "manual"))
        self.assertEqual(self.read("AGENTS.md"), "A\n")
        self.assertEqual(self.read("CLAUDE.md"), "# 本文のある CLAUDE.md\n")

    def test_broken_markers_need_a_human(self):
        self.write("AGENTS.md", f"{sync.START}\n片方だけ\n")
        code, out = cli(self.repo)
        self.assertEqual((code, out["status"]), (2, "manual"))
        self.assertIn("目印", out["reason"])

    def test_symlinked_claude_is_left_alone(self):
        self.write("AGENTS.md", "A\n")
        (self.repo / "CLAUDE.md").symlink_to("AGENTS.md")
        code, out = cli(self.repo)
        self.assertEqual(code, 0)
        self.assertTrue((self.repo / "CLAUDE.md").is_symlink())

    def test_check_reports_without_writing(self):
        self.write("CLAUDE.md", "本文\n")
        code, out = cli(self.repo, "--check")
        self.assertEqual((code, out["status"]), (1, "changed"))
        self.assertFalse((self.repo / "AGENTS.md").exists())
        self.assertEqual(self.read("CLAUDE.md"), "本文\n")

    def test_dependabot_only_where_workflows_exist(self):
        self.write(".github/workflows/ci.yml", "name: ci\n")
        cli(self.repo)
        self.assertEqual(
            self.read(".github/dependabot.yml"),
            (ROOT / "templates" / "dependabot.yml").read_text(encoding="utf-8"),
        )

    def test_existing_dependabot_is_not_overwritten(self):
        self.write(".github/workflows/ci.yml", "name: ci\n")
        self.write(".github/dependabot.yml", "version: 2\nupdates: []\n")
        cli(self.repo)
        self.assertEqual(self.read(".github/dependabot.yml"), "version: 2\nupdates: []\n")


class RulesCase(unittest.TestCase):
    def test_rules_do_not_contain_the_banned_character(self):
        # 配布先には、この漢字が文書に1字でもあると落ちるテストを持つリポがある（mijikaku）。
        # 決まりの文面にも書かない。
        banned = chr(0x7248)
        for path in [ROOT / "rules" / "common.md", *sorted((ROOT / "templates").iterdir())]:
            self.assertNotIn(banned, path.read_text(encoding="utf-8"), path.name)

    def test_this_repo_is_in_sync_with_its_own_rules(self):
        r = subprocess.run(SYNC + ["apply", str(ROOT), "--check"], text=True, capture_output=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    def test_targets_are_owner_slash_repo(self):
        for name in sync.targets():
            self.assertRegex(name, r"^[\w.-]+/[\w.-]+$")


GH_STUB = """#!/usr/bin/env python3
import json, os, sys
log = os.environ["GH_STUB_LOG"]
state = os.environ["GH_STUB_STATE"]
args = sys.argv[1:]
open(log, "a").write(" ".join(args[:2]) + "\\n")
if args[:2] == ["pr", "list"]:
    print(json.dumps([{"url": "https://example.invalid/pr/1"}] if os.path.exists(state) else []))
elif args[:2] == ["pr", "create"]:
    open(state, "w").write("open")
    print("https://example.invalid/pr/1")
else:
    sys.exit("unexpected gh call: " + " ".join(args))
"""


class DistributeCase(unittest.TestCase):
    """本物の git と、PR の有無だけを覚える gh の代役で、配布の流れを通す。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.remote = self.tmp / "remotes" / "kajisho5" / "mijikaku"
        self.git("init", "--quiet", "--bare", "--initial-branch=main", str(self.remote))
        seed = self.tmp / "seed"
        self.git("clone", "--quiet", str(self.remote), str(seed))
        (seed / "README.md").write_text("# sample\n", encoding="utf-8")
        self.git("add", "-A", cwd=seed)
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--quiet", "-m", "init", cwd=seed)
        self.git("push", "--quiet", "origin", "HEAD:main", cwd=seed)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(GH_STUB, encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        self.env = dict(
            os.environ,
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            BASELINE_REMOTE_PREFIX=str(self.tmp / "remotes") + "/",
            GH_STUB_LOG=str(self.tmp / "gh.log"),
            GH_STUB_STATE=str(self.tmp / "pr.open"),
        )
        self.repos = self.tmp / "repos.txt"
        self.repos.write_text("# テスト用\nkajisho5/mijikaku\n", encoding="utf-8")
        self.runs = 0

    def git(self, *args, cwd=None) -> str:
        return subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=True).stdout.strip()

    def distribute(self):
        self.runs += 1
        r = subprocess.run(
            DISTRIBUTE + ["--work", str(self.tmp / f"work{self.runs}"), "--repos", str(self.repos)],
            text=True, capture_output=True, env=self.env,
        )
        rows = {l.split("\t")[0]: l.split("\t")[1] for l in r.stdout.splitlines() if "\t" in l}
        return r.returncode, rows

    def branch_head(self) -> str:
        return self.git("rev-parse", "refs/heads/baseline/sync", cwd=self.remote)

    def test_first_run_opens_a_pr_and_a_repeat_does_not_push_again(self):
        code, rows = self.distribute()
        self.assertEqual(rows["kajisho5/mijikaku"], "PR作成")
        self.assertEqual(code, 0)
        first = self.branch_head()
        self.assertEqual(self.git("log", "-1", "--format=%ae", first, cwd=self.remote), "info@seventh-well.com")
        self.assertIn(sync.START, self.git("show", f"{first}:AGENTS.md", cwd=self.remote))
        self.assertEqual(self.git("show", f"{first}:CLAUDE.md", cwd=self.remote), "@AGENTS.md")

        code, rows = self.distribute()
        self.assertEqual(rows["kajisho5/mijikaku"], "PRあり")
        self.assertEqual(self.branch_head(), first, "同じ内容なら push しない")
        log = (self.tmp / "gh.log").read_text().splitlines()
        self.assertEqual(log.count("pr create"), 1)

    def test_a_repo_that_cannot_be_cloned_fails_the_run_but_not_the_others(self):
        self.repos.write_text("kajisho5/no-such-repo\nkajisho5/mijikaku\n", encoding="utf-8")
        code, rows = self.distribute()
        self.assertEqual(rows, {"kajisho5/no-such-repo": "失敗", "kajisho5/mijikaku": "PR作成"})
        self.assertEqual(code, 1)

    def test_after_merge_nothing_is_left_to_do(self):
        self.distribute()
        self.git("update-ref", "refs/heads/main", self.branch_head(), cwd=self.remote)
        code, rows = self.distribute()
        self.assertEqual(rows["kajisho5/mijikaku"], "変更なし")


if __name__ == "__main__":
    unittest.main()
