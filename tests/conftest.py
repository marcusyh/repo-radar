import datetime as dt
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def cfg():
    from radar import config
    return config.load(ROOT / "radar.yaml")


def repo(name, stars, *, created="2025-01-01T00:00:00Z", pushed="2026-12-18T00:00:00Z",
         topics=(), description="", language="Python", node_id=None, fork=False, archived=False, size=100,
         forks=None):
    return {"full_name": name, "node_id": node_id or "N_" + name, "url": f"https://github.com/{name}",
            "description": description, "homepage": "", "language": language, "topics": list(topics),
            "stars": stars, "forks": stars // 10 if forks is None else forks, "created_at": created, "pushed_at": pushed,
            "archived": archived, "fork": fork, "size": size}


def tracked(name, history, **kw):
    """state.repos 里的一条：history 是 {日期: star}，stars 取最后一天。"""
    r = repo(name, list(history.values())[-1], **kw)
    nid = r.pop("node_id")
    r.update(history=dict(history), first_seen=min(history), last_seen=max(history), last_hit=max(history))
    return nid, r


def days(start: str, values):
    d0 = dt.date.fromisoformat(start)
    return {(d0 + dt.timedelta(days=i)).isoformat(): v for i, v in enumerate(values)}
