"""读 radar.yaml，校验字段，展开搜索语句里的日期占位符。

占位符 ``{days_ago:N}`` 换成“今天往前 N 天”的日期（YYYY-MM-DD），例如
``created:>={days_ago:30}``；``{topic}`` 只在重点领域的模板里用，换成各个 topic。
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

VERSION = 1
DAYS_AGO_RE = re.compile(r"\{days_ago:(\d+)\}")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Query:
    name: str
    q: str
    pages: int = 1
    focus: str | None = None   # 由重点领域模板生成时记下所属领域


@dataclass(frozen=True)
class Focus:
    key: str
    label: str
    topics: tuple[str, ...]
    keywords: tuple[str, ...]
    _patterns: tuple[re.Pattern, ...] = field(default=(), compare=False, repr=False)

    def matches(self, topics: list[str], text: str) -> bool:
        if any(t.lower() in self.topics for t in topics):
            return True
        return any(p.search(text) for p in self._patterns)


@dataclass(frozen=True)
class Config:
    timezone: str
    report_weekday: int
    top_per_focus: int
    top_other: int
    min_growth: int
    cooldown_weeks: int
    resurge_factor: float
    track_min_stars: int
    max_tracked: int
    history_days: int
    forget_after_days: int
    queries: tuple[Query, ...]
    focus: tuple[Focus, ...]
    exclude_repos: frozenset[str]
    exclude_owners: frozenset[str]
    search_delay: float

    def search_queries(self, today: dt.date) -> list[Query]:
        """把占位符换成具体日期后的全部搜索语句（通用的在前，重点领域的在后）。"""
        return [Query(q.name, expand(q.q, today), q.pages, q.focus) for q in self.queries]


def expand(q: str, today: dt.date) -> str:
    return DAYS_AGO_RE.sub(lambda m: (today - dt.timedelta(days=int(m.group(1)))).isoformat(), q)


def _get(cfg: dict, path: str, kind, default: Any = None, *, minimum=None):
    cur: Any = cfg
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            if default is None:
                raise ConfigError(f"radar.yaml 缺少 {path}")
            return default
        cur = cur[part]
    if kind is float and isinstance(cur, int) and not isinstance(cur, bool):
        cur = float(cur)
    if not isinstance(cur, kind) or isinstance(cur, bool) and kind is not bool:
        raise ConfigError(f"radar.yaml 的 {path} 类型不对，应为 {kind.__name__}")
    if minimum is not None and cur < minimum:
        raise ConfigError(f"radar.yaml 的 {path} 不能小于 {minimum}")
    return cur


def _str_list(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"radar.yaml 的 {where} 应为非空字符串列表")
    return tuple(v.strip() for v in value)


def load(path: Path) -> Config:
    try:
        cfg = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: YAML 语法错误（{e}）") from None
    if not isinstance(cfg, dict):
        raise ConfigError(f"{path}: 顶层应为字典")
    if cfg.get("version") != VERSION:
        raise ConfigError(f"{path}: version 应为 {VERSION}")

    queries: list[Query] = []
    for i, item in enumerate(_get(cfg, "search.queries", list)):
        if not isinstance(item, dict) or not isinstance(item.get("q"), str):
            raise ConfigError(f"radar.yaml 的 search.queries[{i}] 应有 q")
        pages = item.get("pages", 1)
        if not isinstance(pages, int) or not 1 <= pages <= 10:
            raise ConfigError(f"radar.yaml 的 search.queries[{i}].pages 应在 1 到 10 之间（搜索接口最多给 1000 条）")
        queries.append(Query(str(item.get("name") or item["q"]), item["q"], pages))

    templates = _str_list(_get(cfg, "search.focus_templates", list), "search.focus_templates")
    focus: list[Focus] = []
    for key, item in _get(cfg, "focus", dict).items():
        if not isinstance(item, dict):
            raise ConfigError(f"radar.yaml 的 focus.{key} 应为字典")
        topics = tuple(t.lower() for t in _str_list(item.get("topics"), f"focus.{key}.topics"))
        keywords = _str_list(item.get("keywords"), f"focus.{key}.keywords")
        patterns = tuple(re.compile(rf"(?<![a-z0-9]){re.escape(k)}(?![a-z0-9])", re.IGNORECASE)
                         for k in keywords)
        label = str(item.get("label") or key)
        focus.append(Focus(key, label, topics, keywords, patterns))
        for topic in topics:
            for t in templates:
                queries.append(Query(f"{label}: {topic}", t.replace("{topic}", topic), 1, key))
    if not focus:
        raise ConfigError("radar.yaml 至少要有一个 focus 领域")

    exclude = cfg.get("exclude") or {}
    weekday = _get(cfg, "report.weekday", int, minimum=1)
    if weekday > 7:
        raise ConfigError("radar.yaml 的 report.weekday 应在 1（周一）到 7（周日）之间")
    return Config(
        timezone=_get(cfg, "timezone", str, "Asia/Tokyo"),
        report_weekday=weekday,
        top_per_focus=_get(cfg, "report.top_per_focus", int, minimum=1),
        top_other=_get(cfg, "report.top_other", int, minimum=0),
        min_growth=_get(cfg, "report.min_growth", int, minimum=0),
        cooldown_weeks=_get(cfg, "report.cooldown_weeks", int, minimum=0),
        resurge_factor=_get(cfg, "report.resurge_factor", float, minimum=1),
        track_min_stars=_get(cfg, "tracking.min_stars", int, minimum=0),
        max_tracked=_get(cfg, "tracking.max_tracked", int, minimum=100),
        history_days=_get(cfg, "tracking.history_days", int, minimum=8),
        forget_after_days=_get(cfg, "tracking.forget_after_days", int, minimum=8),
        queries=tuple(queries),
        focus=tuple(focus),
        exclude_repos=frozenset(r.lower() for r in _str_list(exclude.get("repos"), "exclude.repos")),
        exclude_owners=frozenset(o.lower() for o in _str_list(exclude.get("owners"), "exclude.owners")),
        search_delay=_get(cfg, "search.delay_seconds", float, 2.2, minimum=0),
    )
