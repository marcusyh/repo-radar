"""命令行入口。

    python -m radar collect          # 收集今天的数据
    python -m radar report [--force] # 出周报（到期才出；--force 立即出）
    python -m radar daily            # Actions 每天跑的：先收集，到期再出周报
    python -m radar publish          # 把待发的周报开成 Issue（在提交推送之后跑）

需要环境变量 GITHUB_TOKEN；本地跑时也可以写在 config.local.yaml 的 env 里（不进仓库）。
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

import yaml

from . import clock, config as config_mod, report as report_mod, score
from .github import Client, GitHubError
from .state import State
from .storage import atomic_write_text

ROOT = Path.cwd()
log = logging.getLogger("radar")
PENDING = Path("out") / "pending-issue.json"
LABEL = "weekly-report"
ISSUE_BODY_MAX = 60000
CATCH_UP_DAYS = 2


def load_local_config(path: Path) -> None:
    """config.local.yaml 的 env: {...} 注入环境变量，已有的优先（沿用 shopkit 的做法）。"""
    if not path.exists():
        return
    cfg = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    env = cfg.get("env") or {}
    if not isinstance(env, dict):
        raise ValueError(f"{path}: env 应为键值字典")
    for k, v in env.items():
        if isinstance(k, str) and v is not None and not isinstance(v, (dict, list)):
            os.environ.setdefault(k, str(v))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="radar", description="收集 GitHub 上值得关注的项目，每周出一期报告")
    ap.add_argument("--root", type=Path, default=ROOT, help="仓库根目录（默认当前目录）")
    ap.add_argument("--config", type=Path, default=None, help="配置文件，默认 <root>/radar.yaml")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("collect", help="收集今天的数据")
    rp = sub.add_parser("report", help="出周报")
    rp.add_argument("--force", action="store_true", help="不管是否到期、数据够不够都出")
    rp.add_argument("--dry-run", action="store_true", help="只把周报打印出来，不写文件、不记为已报")
    dp = sub.add_parser("daily", help="收集，然后到期就出周报")
    dp.add_argument("--force-report", action="store_true", help="这次也出周报（也可设 FORCE_REPORT=true）")
    sub.add_parser("publish", help="把待发的周报开成 Issue")
    return ap


def collect(cfg, client: Client, state: State, day) -> dict:
    seen: dict[str, dict] = {}
    failed: list[str] = []
    queries = cfg.search_queries(day)
    for q in queries:
        try:
            items = client.search(q.q, q.pages)
        except GitHubError as e:
            log.warning("搜索失败：%s（%s）", q.name, e)
            failed.append(q.name)
            continue
        log.info("%-40s %4d 条", q.name, len(items))
        for it in items:
            if it["stars"] >= cfg.track_min_stars and it.get("node_id"):
                seen[it["node_id"]] = it
    if len(failed) == len(queries):
        raise GitHubError("所有搜索都失败了，今天的数据没有记录")
    for nid, rec in seen.items():
        state.observe(nid, rec, day, hit=True)
    stale = [nid for nid in state.repos if nid not in seen]
    refreshed: dict[str, dict] = {}
    refresh_error = None
    try:
        refreshed = client.refresh(stale)
    except GitHubError as e:
        refresh_error = str(e)
        log.warning("刷新已跟踪的项目失败：%s", e)
    for nid, rec in refreshed.items():
        state.observe(nid, rec, day, hit=False)
    if state.first_collect is None:
        state.first_collect = day.isoformat()
    state.last_collect = day.isoformat()
    forgotten = state.prune(day=day, history_days=cfg.history_days, forget_after_days=cfg.forget_after_days,
                            max_tracked=cfg.max_tracked)
    return {"queries": len(queries), "failed_queries": failed, "hits": len(seen),
            "refreshed": len(refreshed), "refresh_missing": len(stale) - len(refreshed) if refresh_error is None else None,
            "refresh_error": refresh_error, "forgotten": forgotten, "tracked": len(state.repos),
            "requests": client.stats["requests"]}


def report_due(cfg, state: State, day) -> tuple[bool, str]:
    week = clock.iso_week(day)
    if state.last_report_week == week:
        return False, f"{week} 已经出过"
    # 到期当天出；那天没跑成（GitHub 定时任务偶尔会漏）的话，之后两天内补出，再晚就等下周。
    if (day.isoweekday() - cfg.report_weekday) % 7 > CATCH_UP_DAYS:
        return False, "不是出报告的日子"
    if state.data_days(day) < 6:
        return False, f"数据只有 {state.data_days(day)} 天，满 6 天才出第一期（可用 --force 先出）"
    return True, ""


def make_report(cfg, state: State, day, root: Path, *, dry_run: bool = False) -> dict:
    week = clock.iso_week(day)
    sel = score.select(cfg, state, day)
    text = report_mod.render(cfg, sel, day, week)
    if dry_run:
        print(text)
        return {"week": week, "picked": len(sel.all()), "dry_run": True}
    path = report_mod.write(root, text, week)
    report_mod.update_readme(root / "README.md", week)
    score.mark_reported(state, sel, day, week)
    pending = {"week": week, "title": f"repo-radar 周报 {week}", "file": str(path.relative_to(root)),
               "body": text, "labels": [LABEL]}
    atomic_write_text(root / PENDING, json.dumps(pending, ensure_ascii=False, indent=2))
    return {"week": week, "picked": len(sel.all()), "file": str(path.relative_to(root)), **sel.counts}


def publish(client: Client, root: Path) -> dict:
    path = root / PENDING
    if not path.exists():
        return {"published": False, "reason": "没有待发的周报"}
    pending = json.loads(path.read_text(encoding="utf-8"))
    repo = os.environ.get("GITHUB_REPOSITORY")
    if not repo:
        raise SystemExit("publish 需要 GITHUB_REPOSITORY（owner/name）")
    branch = os.environ.get("GITHUB_REF_NAME") or "master"
    body = pending["body"]
    if len(body) > ISSUE_BODY_MAX:
        body = body[:ISSUE_BODY_MAX] + "\n\n（太长，截断了，完整内容见下面的文件）\n"
    body += f"\n---\n存档：https://github.com/{repo}/blob/{branch}/{pending['file']}\n"
    existing = client.find_issue(repo, pending["title"], LABEL)
    if existing:
        path.unlink()
        return {"published": False, "reason": "这一期的 Issue 已经存在", "url": existing.get("html_url")}
    issue = client.create_issue(repo, pending["title"], body, pending["labels"])
    path.unlink()
    return {"published": True, "url": issue.get("html_url")}


def _summary(title: str, data: dict) -> None:
    print(json.dumps({title: data}, ensure_ascii=False))
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as f:
            f.write(f"### {title}\n\n```json\n{json.dumps(data, ensure_ascii=False, indent=2)}\n```\n\n")


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING,
                        format="%(levelname)s %(message)s", stream=sys.stderr)
    root = a.root.resolve()
    load_local_config(root / "config.local.yaml")
    try:
        cfg = config_mod.load(a.config or root / "radar.yaml")
    except (config_mod.ConfigError, OSError) as e:
        print(f"配置错误：{e}", file=sys.stderr)
        return 2
    state_path = root / "data" / "state.json"
    state = State.load(state_path)
    day = clock.today(cfg.timezone)
    client = Client(os.environ.get("GITHUB_TOKEN"), search_delay=cfg.search_delay)
    try:
        if a.cmd in ("collect", "daily"):
            stats = collect(cfg, client, state, day)
            state.save(state_path)
            _summary("收集", stats)
        if a.cmd == "report" or a.cmd == "daily":
            force = getattr(a, "force", False) or getattr(a, "force_report", False) \
                or os.environ.get("FORCE_REPORT", "").lower() == "true"
            due, why = report_due(cfg, state, day)
            dry = getattr(a, "dry_run", False)
            if due or force or dry:
                result = make_report(cfg, state, day, root, dry_run=dry)
                if not result.get("dry_run"):
                    state.save(state_path)
                _summary("周报", result)
            else:
                _summary("周报", {"skipped": why})
        if a.cmd == "publish":
            _summary("发布", publish(client, root))
    except GitHubError as e:
        print(f"GitHub 接口出错：{e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
