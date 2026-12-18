#!/usr/bin/env python3
"""共通の決まりと雛形を、1つのリポの作業ツリーへ反映する。

    python3 scripts/sync.py apply REPO_DIR          # 反映する
    python3 scripts/sync.py apply REPO_DIR --check  # 反映せず、差分があれば終了コード 1
    python3 scripts/sync.py targets                 # repos.txt の配布先を1行ずつ出す

反映する内容：
- AGENTS.md の `<!-- baseline:start -->` から `<!-- baseline:end -->` までを rules/common.md に置き換える。
  区画が無ければ末尾に足す。区画の外は変えない。
- AGENTS.md が無く CLAUDE.md だけがあるリポは、CLAUDE.md を AGENTS.md に改名してから区画を足す。
- CLAUDE.md が無ければ `@AGENTS.md` の1行で作る。
- ワークフローがあって Dependabot の設定が無いリポに templates/dependabot.yml を置く。

自動で決められない構成（AGENTS.md と CLAUDE.md の両方に本文がある、など）は何も変えず、
理由を出して終了コード 2 で終わる。

結果は JSON 1行で標準出力に出す。
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START = "<!-- baseline:start -->"
END = "<!-- baseline:end -->"
POINTER = "@AGENTS.md"


class NeedsHuman(Exception):
    """自動で決められない構成。メッセージが理由。"""


@dataclass
class Plan:
    writes: dict[str, str] = field(default_factory=dict)
    renames: list[tuple[str, str]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)


def block() -> str:
    rules = (ROOT / "rules" / "common.md").read_text(encoding="utf-8").strip("\n")
    return f"{START}\n{rules}\n{END}\n"


def with_block(text: str, name: str) -> str:
    """text の区画を最新の内容にして返す。区画が無ければ末尾に足す。"""
    starts, ends = text.count(START), text.count(END)
    if starts == 0 and ends == 0:
        body = text.rstrip("\n")
        return (body + "\n\n" if body else "") + block()
    if starts != 1 or ends != 1 or text.index(START) > text.index(END):
        raise NeedsHuman(f"{name} の baseline 区画の目印が壊れている（start {starts} 個、end {ends} 個）")
    head, rest = text.split(START, 1)
    tail = rest.split(END, 1)[1]
    return head + block() + tail.removeprefix("\n")


def points_to_agents(path: Path) -> bool:
    """CLAUDE.md が AGENTS.md を読み込むだけのファイルか。"""
    if path.is_symlink():
        return path.readlink().as_posix() in ("AGENTS.md", "./AGENTS.md")
    lines = [l.strip() for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    return bool(lines) and lines[0] == POINTER


def plan(repo: Path) -> Plan:
    p = Plan()
    agents, claude = repo / "AGENTS.md", repo / "CLAUDE.md"
    has_agents = agents.exists() or agents.is_symlink()
    has_claude = claude.exists() or claude.is_symlink()

    if agents.is_symlink():
        raise NeedsHuman("AGENTS.md がシンボリックリンク")
    if has_claude and claude.is_symlink() and not points_to_agents(claude):
        raise NeedsHuman("CLAUDE.md が AGENTS.md 以外へのシンボリックリンク")

    if has_agents:
        if has_claude and not points_to_agents(claude):
            raise NeedsHuman("AGENTS.md と CLAUDE.md の両方に本文がある。どちらを正にするか決めてから配る")
        old = agents.read_text(encoding="utf-8")
        new = with_block(old, "AGENTS.md")
        if new != old:
            p.writes["AGENTS.md"] = new
            p.changes.append("AGENTS.md の共通の区画を更新" if START in old else "AGENTS.md に共通の区画を追加")
        if not has_claude:
            p.writes["CLAUDE.md"] = POINTER + "\n"
            p.changes.append("CLAUDE.md を追加（@AGENTS.md の1行）")
    elif has_claude:
        old = claude.read_text(encoding="utf-8")
        p.renames.append(("CLAUDE.md", "AGENTS.md"))
        p.writes["AGENTS.md"] = with_block(old, "CLAUDE.md")
        p.writes["CLAUDE.md"] = POINTER + "\n"
        p.changes.append("CLAUDE.md を AGENTS.md に改名し、共通の区画を追加")
        p.changes.append("CLAUDE.md を @AGENTS.md の1行にした")
    else:
        template = (ROOT / "templates" / "AGENTS.md").read_text(encoding="utf-8")
        p.writes["AGENTS.md"] = with_block(template, "AGENTS.md")
        p.writes["CLAUDE.md"] = POINTER + "\n"
        p.changes.append("AGENTS.md を新規作成（共通の区画つき）")
        p.changes.append("CLAUDE.md を追加（@AGENTS.md の1行）")

    workflows = repo / ".github" / "workflows"
    has_workflow = workflows.is_dir() and any(
        f.suffix in (".yml", ".yaml") for f in workflows.iterdir() if f.is_file()
    )
    has_dependabot = any((repo / ".github" / n).exists() for n in ("dependabot.yml", "dependabot.yaml"))
    if has_workflow and not has_dependabot:
        p.writes[".github/dependabot.yml"] = (ROOT / "templates" / "dependabot.yml").read_text(encoding="utf-8")
        p.changes.append(".github/dependabot.yml を追加（アクションだけ、月1回）")
    return p


def apply(repo: Path, p: Plan) -> None:
    for src, dst in p.renames:
        (repo / src).rename(repo / dst)
    for rel, text in p.writes.items():
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")


def targets(path: Path | None = None) -> list[str]:
    path = path or ROOT / "repos.txt"
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        name = line.split("#", 1)[0].strip()
        if not name:
            continue
        if name.count("/") != 1 or any(c.isspace() for c in name):
            raise SystemExit(f"{path.name} の行が owner/repo の形ではない: {line!r}")
        out.append(name)
    if len(set(out)) != len(out):
        raise SystemExit(f"{path.name} に同じリポが2回ある")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("apply")
    a.add_argument("repo_dir", type=Path)
    a.add_argument("--check", action="store_true")
    sub.add_parser("targets")
    args = ap.parse_args(argv)

    if args.cmd == "targets":
        print("\n".join(targets()))
        return 0

    repo = args.repo_dir
    if not repo.is_dir():
        raise SystemExit(f"フォルダが無い: {repo}")
    try:
        p = plan(repo)
    except NeedsHuman as e:
        print(json.dumps({"status": "manual", "reason": str(e)}, ensure_ascii=False))
        return 2
    if not p.changes:
        print(json.dumps({"status": "unchanged", "changes": []}, ensure_ascii=False))
        return 0
    if not args.check:
        apply(repo, p)
    print(json.dumps({"status": "changed", "changes": p.changes}, ensure_ascii=False))
    return 1 if args.check else 0


if __name__ == "__main__":
    sys.exit(main())
