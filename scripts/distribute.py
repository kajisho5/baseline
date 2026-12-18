#!/usr/bin/env python3
"""repos.txt の全リポへ sync.py を当て、差分があるリポに PR を出す。

    GH_TOKEN=... python3 scripts/distribute.py --work WORK_DIR [--repos FILE] [--summary FILE]

リポごとに、既定ブランチを浅くクローンし、sync.py で反映し、差分があれば
`baseline/sync` ブランチへ push して PR を開く。マージはしない。
同じ内容の `baseline/sync` が既にあるときは push しない（CI を無駄に回さないため）。

1つのリポで失敗しても残りは続け、最後に終了コード 1 で終わる。
手作業が要るリポ（sync.py の終了コード 2）は失敗にせず、結果の表に理由を書く。

テスト用に、クローン元は環境変数 BASELINE_REMOTE_PREFIX で差し替えられる（既定は https://github.com/）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync  # noqa: E402

BRANCH = "baseline/sync"
AUTHOR = ("Shogo Kajiyama", "info@seventh-well.com")
TITLE = "baseline の共通の決まりを反映"


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)} が失敗（{r.returncode}）: {r.stderr.strip() or r.stdout.strip()}")
    return r


def one(repo: str, work: Path) -> tuple[str, str]:
    """1リポを処理し、(状態, 説明) を返す。"""
    prefix = os.environ.get("BASELINE_REMOTE_PREFIX", "https://github.com/")
    dest = work / repo.replace("/", "__")
    run(["git", "clone", "--quiet", "--depth", "1", prefix + repo, str(dest)])

    r = run([sys.executable, str(ROOT / "scripts" / "sync.py"), "apply", str(dest)], check=False)
    if r.returncode not in (0, 2):
        raise RuntimeError(f"sync.py が失敗（{r.returncode}）: {r.stderr.strip()}")
    result = json.loads(r.stdout.strip().splitlines()[-1])
    if result["status"] == "manual":
        return "手作業", result["reason"]
    if result["status"] == "unchanged":
        return "変更なし", ""

    run(["git", "add", "-A"], cwd=dest)
    fetched = run(["git", "fetch", "--quiet", "--depth", "1", "origin", BRANCH], cwd=dest, check=False)
    same = fetched.returncode == 0 and run(
        ["git", "diff", "--cached", "--quiet", "FETCH_HEAD"], cwd=dest, check=False
    ).returncode == 0
    if not same:
        run(["git", "checkout", "--quiet", "-B", BRANCH], cwd=dest)
        body = "\n".join(f"- {c}" for c in result["changes"])
        run(
            ["git", "-c", f"user.name={AUTHOR[0]}", "-c", f"user.email={AUTHOR[1]}",
             "commit", "--quiet", "-m", TITLE, "-m", body],
            cwd=dest,
        )
        run(["git", "push", "--quiet", "--force", "origin", BRANCH], cwd=dest)

    listed = run(
        ["gh", "pr", "list", "--repo", repo, "--head", BRANCH, "--state", "open", "--json", "url"], cwd=dest
    )
    prs = json.loads(listed.stdout or "[]")
    if prs:
        return ("PRあり" if same else "PR更新"), prs[0]["url"]
    body = (
        "kajisho5/baseline の配布です。\n\n"
        + "\n".join(f"- {c}" for c in result["changes"])
        + "\n\n`<!-- baseline:start -->` から `<!-- baseline:end -->` までの区画の外は変えていません。"
    )
    created = run(["gh", "pr", "create", "--repo", repo, "--head", BRANCH, "--title", TITLE, "--body", body], cwd=dest)
    return "PR作成", created.stdout.strip().splitlines()[-1]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--work", type=Path, required=True, help="クローン先の空のフォルダ")
    ap.add_argument("--repos", type=Path, help="配布先の一覧（既定は repos.txt）")
    ap.add_argument("--summary", type=Path, help="結果の表を追記するファイル（GITHUB_STEP_SUMMARY）")
    args = ap.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)

    rows, failed = [], 0
    for repo in sync.targets(args.repos):
        try:
            state, note = one(repo, args.work)
        except Exception as e:  # 1リポの失敗で残りを止めない。最後に終了コードで知らせる
            state, note, failed = "失敗", str(e), failed + 1
        rows.append((repo, state, note))
        print(f"{repo}\t{state}\t{note}", flush=True)

    table = "| リポ | 結果 | 説明 |\n|---|---|---|\n" + "".join(
        f"| {r} | {s} | {n.replace('|', '/')} |\n" for r, s, n in rows
    )
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as f:
            f.write("## baseline の配布結果\n\n" + table)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
