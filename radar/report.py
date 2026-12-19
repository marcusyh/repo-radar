"""周报 Markdown：存档到 reports/，同一份内容作为 Issue 正文。

仓库简介是别人写的文字，放进 Issue 前要处理掉会触发 GitHub 动作的写法：
@某人（会通知对方）、#数字 和链接（会在别的仓库的 Issue 里留下引用记录），以及 HTML 和表格分隔符。
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from .config import Config
from .score import Pick, Selection
from .storage import atomic_write_text

ZW = "\u200b"
LATEST_START = "<!-- latest-report:start -->"
LATEST_END = "<!-- latest-report:end -->"


def safe_text(text: str, limit: int = 140) -> str:
    t = " ".join((text or "").split())
    if len(t) > limit:
        t = t[: limit - 1] + "…"
    t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    t = t.replace("|", "\\|").replace("[", "\\[").replace("]", "\\]").replace("`", "\\`")
    t = t.replace("@", "@" + ZW)
    t = re.sub(r"#(?=\d)", "#" + ZW, t)
    t = t.replace("://", ":" + ZW + "//").replace("www.", "www" + ZW + ".")
    return t


def _row(i: int, p: Pick, cfg: Config, own: str | None) -> str:
    r = p.repo
    name = r.get("full_name", "")
    url = r.get("url") or f"https://github.com/{name}"
    g = f"≈{p.growth:,}" if p.estimated else f"{p.growth:,}"
    tags = [f.label for f in cfg.focus if f.key in p.focus and f.key != own]
    note = []
    if p.resurged:
        note.append("再次上榜")
    if tags:
        note.append("也属于 " + "、".join(tags))
    desc = safe_text(r.get("description") or "")
    if note:
        desc = (desc + " " if desc else "") + "（" + "；".join(note) + "）"
    lang = safe_text(r.get("language") or "", 20)
    return f"| {i} | [{name}]({url}) | +{g} | {r.get('stars', 0):,} | {lang} | {desc} |"


def _table(picks: list[Pick], cfg: Config, own: str | None) -> list[str]:
    if not picks:
        return ["本周没有达到门槛的项目。", ""]
    out = ["| # | 项目 | 本周新增 star | 总 star | 语言 | 简介 |", "|---:|---|---:|---:|---|---|"]
    out += [_row(i, p, cfg, own) for i, p in enumerate(picks, 1)]
    return out + [""]


def render(cfg: Config, sel: Selection, day: dt.date, week: str) -> str:
    start = day - dt.timedelta(days=7)
    chosen = len(sel.all())
    any_est = any(p.estimated for p in sel.all())
    lines = [f"# repo-radar 周报 {week}", "",
             f"统计区间：{start.isoformat()} 至 {day.isoformat()}（东京时间）。"
             f"本期跟踪 {sel.counts.get('tracked', 0):,} 个项目，入选 {chosen} 个。", ""]
    if any_est:
        lines += ["带 ≈ 的增长是用不足或超过 7 天的数据折算成 7 天的估算值。", ""]
    for f in cfg.focus:
        lines += [f"## {f.label}", ""] + _table(sel.sections.get(f.key, []), cfg, f.key)
    if cfg.top_other:
        lines += ["## 其他值得一看", ""] + _table(sel.other, cfg, None)
    c = sel.counts
    lines += ["<details><summary>本期统计</summary>", "",
              f"- 跟踪中：{c.get('tracked', 0):,}",
              f"- 达到门槛的候选：{c.get('candidates', 0):,}",
              f"- 数据不够算增长：{c.get('no_data', 0):,}",
              f"- 周增长低于 {cfg.min_growth}：{c.get('below_min', 0):,}",
              f"- 排除（fork、归档、空仓库、排除名单）：{c.get('excluded', 0):,}",
              f"- 疑似刷星（star 多但几乎没人 fork、仓库几乎是空的，或增长大但 60 天无提交）：{c.get('suspicious', 0):,}",
              f"- 冷却期内（{cfg.cooldown_weeks} 周内报过）：{c.get('cooldown', 0):,}",
              "", "</details>", ""]
    return "\n".join(lines)


def write(root: Path, text: str, week: str) -> Path:
    path = Path(root) / "reports" / f"{week}.md"
    atomic_write_text(path, text)
    return path


def update_readme(readme: Path, week: str) -> bool:
    """把 README 里两个标记之间的内容换成最新一期的链接；没有标记就不动。"""
    if not readme.exists():
        return False
    text = readme.read_text(encoding="utf-8")
    if LATEST_START not in text or LATEST_END not in text:
        return False
    link = f"[{week}](reports/{week}.md)"
    block = f"{LATEST_START}\n最新一期：{link}\n{LATEST_END}"
    new = re.sub(re.escape(LATEST_START) + r".*?" + re.escape(LATEST_END), lambda _: block, text, flags=re.S)
    if new != text:
        atomic_write_text(readme, new)
        return True
    return False
