"""当前时间的唯一出口（沿用 shopkit/clock.py 的做法）。

设环境变量 ``RADAR_FIXED_NOW``（ISO 8601，必须带时区）时返回该时刻，只用于测试。
日期一律按配置里的时区（默认东京）计算：快照日期、周报的周次都以它为准。
"""
from __future__ import annotations

import datetime as dt
import os
from zoneinfo import ZoneInfo


def now(tz: str = "Asia/Tokyo") -> dt.datetime:
    fixed = os.environ.get("RADAR_FIXED_NOW")
    if fixed:
        value = dt.datetime.fromisoformat(fixed)
        if value.tzinfo is None:
            raise ValueError("RADAR_FIXED_NOW 必须带时区")
    else:
        value = dt.datetime.now(dt.timezone.utc)
    return value.astimezone(ZoneInfo(tz))


def today(tz: str = "Asia/Tokyo") -> dt.date:
    return now(tz).date()


def iso_week(day: dt.date) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def parse_ts(value: str | None) -> dt.datetime | None:
    """GitHub 的时间戳（如 2026-12-19T03:00:00Z）→ 带时区的 datetime。"""
    if not value:
        return None
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
