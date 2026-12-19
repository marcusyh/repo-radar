import datetime as dt
import json

from conftest import repo
from radar.state import State


def test_observe_save_load_roundtrip(tmp_path):
    s = State()
    d = dt.date(2026, 12, 20)
    s.observe("N1", repo("a/b", 50, topics=["llm"]), d, hit=True)
    refreshed = repo("a/b2", 60)
    del refreshed["topics"]                       # 刷新结果不带 topics
    s.observe("N1", refreshed, d + dt.timedelta(days=1), hit=False)
    r = s.repos["N1"]
    assert r["full_name"] == "a/b2" and r["topics"] == ["llm"] and r["stars"] == 60
    assert r["last_hit"] == "2026-12-20" and r["last_seen"] == "2026-12-21"
    path = tmp_path / "state.json"
    s.save(path)
    json.loads(path.read_text(encoding="utf-8"))  # 合法 JSON
    assert State.load(path).repos == s.repos


def test_prune_history_forget_and_cap():
    s = State()
    d = dt.date(2026, 12, 20)
    for i in range(5):
        s.observe(f"N{i}", repo(f"a/r{i}", 100 + i), d - dt.timedelta(days=60), hit=True)
        s.observe(f"N{i}", repo(f"a/r{i}", 100 + i), d, hit=(i != 0))
    s.reported["N1"] = {"full_name": "a/r1", "week": "2025-W01", "day": "2025-01-01", "growth": 5}
    removed = s.prune(day=d, history_days=21, forget_after_days=45, max_tracked=100)
    assert removed == 1 and "N0" not in s.repos
    assert all(len(r["history"]) == 1 for r in s.repos.values())
    assert s.reported == {}
    s.prune(day=d, history_days=21, forget_after_days=45, max_tracked=2)
    assert set(s.repos) == {"N3", "N4"}
