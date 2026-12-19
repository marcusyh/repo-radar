"""算一周 star 增长、打分、排除、分栏。

分数 = log(1 + 周增长) × 相对增长加成 × 活跃度 × 新鲜度。
- 取对数：大项目每周几千 star 也不会把小而快的项目全挤掉；
- 相对增长加成：增长占原有 star 的比例越高越加分，最多 ×1.5；
- 活跃度：7 天内有提交 ×1，30 天内 ×0.85，更久 ×0.6；
- 新鲜度：90 天内新建 ×1.15。
排除：fork、已归档、空仓库、排除名单，以及“刷星嫌疑”：
- star ≥150 但 fork 不到 star 的 0.5%（正常热门项目一般在 3% 以上，刷出来的常常是 0）；
- star ≥100 但仓库不到 20 KB（只有一个 README 的推广页）；
- 周增长 ≥200 但 60 天没有提交。
冷却：报过的项目在 cooldown_weeks 周内不再报，除非周增长达到上次的 resurge_factor 倍。
"""
from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from . import clock
from .config import Config
from .state import State

WINDOW = 7
SUSPICIOUS_GROWTH = 200
SUSPICIOUS_IDLE_DAYS = 60
BOT_MIN_STARS = 150
BOT_FORK_RATIO = 0.005
TINY_MIN_STARS = 100
TINY_SIZE_KB = 20


@dataclass
class Pick:
    node_id: str
    repo: dict
    growth: int
    estimated: bool
    score: float
    focus: list[str]
    resurged: bool = False


@dataclass
class Selection:
    sections: dict[str, list[Pick]]       # focus key -> picks
    other: list[Pick]
    counts: dict[str, int] = field(default_factory=dict)

    def all(self) -> list[Pick]:
        return [p for picks in self.sections.values() for p in picks] + self.other


def _local_date(ts: str | None, tz: str) -> dt.date | None:
    value = clock.parse_ts(ts)
    if value is None:
        return None
    from zoneinfo import ZoneInfo
    return value.astimezone(ZoneInfo(tz)).date()


def growth(repo: dict, day: dt.date, tz: str = "Asia/Tokyo") -> tuple[int, bool] | None:
    """一周的 star 增长，返回 (增长, 是否估算)；数据不够时返回 None。

    1. 有 7 天前（或更早）的快照：用最近的那一个；间隔超过 7 天按比例折算成 7 天，记为估算。
    2. 7 天内新建：整个寿命都在窗口里，增长就是现在的 star 数。
    3. 都没有但已有 3 天以上的快照：用最早的快照按比例外推到 7 天，记为估算。
    """
    hist = sorted((dt.date.fromisoformat(d), s) for d, s in (repo.get("history") or {}).items())
    if not hist:
        return None
    now_stars = repo.get("stars", hist[-1][1])
    base_day = day - dt.timedelta(days=WINDOW)
    older = [(d, s) for d, s in hist if d <= base_day]
    if older:
        d, s = older[-1]
        span = (day - d).days
        g = now_stars - s
        if span == WINDOW:
            return g, False
        return round(g * WINDOW / span), True
    created = _local_date(repo.get("created_at"), tz)
    if created and created >= base_day:
        return now_stars, False
    d, s = hist[0]
    span = (day - d).days
    if span >= 3:
        return round((now_stars - s) * WINDOW / span), True
    return None


def score(repo: dict, g: int, day: dt.date, tz: str = "Asia/Tokyo") -> float:
    base = max(repo.get("stars", 0) - g, 50)
    relative = 1 + 0.5 * min(g / base, 1.0)
    pushed = _local_date(repo.get("pushed_at"), tz)
    idle = (day - pushed).days if pushed else 999
    activity = 1.0 if idle <= 7 else 0.85 if idle <= 30 else 0.6
    created = _local_date(repo.get("created_at"), tz)
    fresh = 1.15 if created and (day - created).days <= 90 else 1.0
    return math.log1p(max(g, 0)) * relative * activity * fresh


def excluded(repo: dict, cfg: Config) -> str | None:
    name = (repo.get("full_name") or "").lower()
    if repo.get("fork"):
        return "fork"
    if repo.get("archived"):
        return "archived"
    if repo.get("size", 1) == 0:
        return "empty"
    if name in cfg.exclude_repos or name.split("/")[0] in cfg.exclude_owners:
        return "excluded"
    return None


def suspicious(repo: dict, g: int, day: dt.date, tz: str = "Asia/Tokyo") -> str | None:
    stars = repo.get("stars", 0)
    if stars >= BOT_MIN_STARS and repo.get("forks", 0) < stars * BOT_FORK_RATIO:
        return "few_forks"
    if stars >= TINY_MIN_STARS and repo.get("size", TINY_SIZE_KB) < TINY_SIZE_KB:
        return "tiny"
    pushed = _local_date(repo.get("pushed_at"), tz)
    if g >= SUSPICIOUS_GROWTH and (pushed is None or (day - pushed).days > SUSPICIOUS_IDLE_DAYS):
        return "idle"
    return None


def select(cfg: Config, state: State, day: dt.date) -> Selection:
    counts = {"tracked": len(state.repos), "no_data": 0, "below_min": 0, "excluded": 0,
              "suspicious": 0, "cooldown": 0, "candidates": 0}
    tz = cfg.timezone
    candidates: list[Pick] = []
    for nid, repo in state.repos.items():
        if excluded(repo, cfg):
            counts["excluded"] += 1
            continue
        result = growth(repo, day, tz)
        if result is None:
            counts["no_data"] += 1
            continue
        g, est = result
        if g < max(cfg.min_growth, 1):
            counts["below_min"] += 1
            continue
        if suspicious(repo, g, day, tz):
            counts["suspicious"] += 1
            continue
        resurged = False
        prev = state.reported.get(nid)
        if prev and cfg.cooldown_weeks:
            weeks = (day - dt.date.fromisoformat(prev["day"])).days / 7
            if weeks < cfg.cooldown_weeks:
                if g < cfg.resurge_factor * max(prev.get("growth", 0), 1):
                    counts["cooldown"] += 1
                    continue
                resurged = True
        text = f"{repo.get('full_name', '')} {repo.get('description', '')}"
        focus = [f.key for f in cfg.focus if f.matches(repo.get("topics") or [], text)]
        candidates.append(Pick(nid, repo, g, est, score(repo, g, day, tz), focus, resurged))
    counts["candidates"] = len(candidates)
    candidates.sort(key=lambda p: (-p.score, -p.growth, p.repo.get("full_name", "")))

    # 各重点领域轮流挑：一个项目只出现在一栏，跨领域的项目不会被排在前面的领域独占。
    ranked = {f.key: [p for p in candidates if f.key in p.focus] for f in cfg.focus}
    sections: dict[str, list[Pick]] = {f.key: [] for f in cfg.focus}
    taken: set[str] = set()
    progress = True
    while progress:
        progress = False
        for f in cfg.focus:
            if len(sections[f.key]) >= cfg.top_per_focus:
                continue
            queue = ranked[f.key]
            while queue and queue[0].node_id in taken:
                queue.pop(0)
            if queue:
                p = queue.pop(0)
                sections[f.key].append(p)
                taken.add(p.node_id)
                progress = True
    other = [p for p in candidates if p.node_id not in taken][: cfg.top_other]
    return Selection(sections, other, counts)


def mark_reported(state: State, selection: Selection, day: dt.date, week: str) -> None:
    for p in selection.all():
        state.reported[p.node_id] = {"full_name": p.repo.get("full_name"), "week": week,
                                     "day": day.isoformat(), "growth": p.growth}
    state.last_report_week = week
