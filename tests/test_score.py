import datetime as dt

from conftest import days, tracked
from radar import score
from radar.state import State

DAY = dt.date(2026, 12, 28)


def test_growth_exact_week():
    _, r = tracked("a/b", days("2026-12-21", [100, 110, 120, 130, 140, 150, 160, 170]))
    assert score.growth(r, DAY) == (70, False)


def test_growth_scaled_when_gap_is_longer():
    _, r = tracked("a/b", {"2026-12-14": 100, "2026-12-28": 240})
    assert score.growth(r, DAY) == (70, True)


def test_growth_for_repo_created_inside_window():
    _, r = tracked("a/b", {"2026-12-27": 300, "2026-12-28": 400}, created="2026-12-25T00:00:00Z")
    assert score.growth(r, DAY) == (400, False)


def test_growth_extrapolated_from_short_history():
    _, r = tracked("a/b", {"2026-12-25": 100, "2026-12-28": 130})
    assert score.growth(r, DAY) == (70, True)


def test_growth_unknown_with_too_little_history():
    _, r = tracked("a/b", {"2026-12-27": 100, "2026-12-28": 130})
    assert score.growth(r, DAY) is None


def _state(*items):
    s = State()
    for nid, r in items:
        s.repos[nid] = r
    return s


def test_select_filters_and_splits_sections(cfg):
    week = lambda a, b: days("2026-12-21", [a] + [a] * 6 + [b])
    s = _state(
        tracked("ai/one", week(100, 600), topics=["llm"]),
        tracked("chain/one", week(100, 300), topics=["ethereum"]),
        tracked("sci/one", week(100, 200), description="single-cell genomics toolkit"),
        tracked("both/one", week(100, 900), topics=["llm", "bioinformatics"]),
        tracked("misc/one", week(100, 400), description="a terminal file manager"),
        tracked("misc/fork", week(100, 900), fork=True),
        tracked("misc/stale", week(100, 900), pushed="2026-01-01T00:00:00Z"),
        tracked("misc/small", week(100, 105)),
        tracked("spam/botted", week(0, 900), forks=1),
        tracked("spam/empty", week(0, 400), size=1),
    )
    sel = score.select(cfg, s, DAY)
    names = {k: [p.repo["full_name"] for p in v] for k, v in sel.sections.items()}
    assert names["ai"][0] in ("both/one", "ai/one")
    assert "chain/one" in names["blockchain"]
    assert "sci/one" in names["science"]
    picked = [p.repo["full_name"] for p in sel.all()]
    assert len(picked) == len(set(picked))                 # 一个项目只出现一次
    assert "both/one" in picked and "misc/one" in [p.repo["full_name"] for p in sel.other]
    assert "misc/fork" not in picked and "misc/stale" not in picked and "misc/small" not in picked
    assert "spam/botted" not in picked and "spam/empty" not in picked
    assert sel.counts["suspicious"] == 3 and sel.counts["excluded"] == 1 and sel.counts["below_min"] == 1


def test_cooldown_and_resurge(cfg):
    week = lambda a, b: days("2026-12-21", [a] * 7 + [b])
    s = _state(tracked("a/quiet", week(100, 200)), tracked("a/loud", week(100, 1000)))
    for nid in s.repos:
        s.reported[nid] = {"full_name": s.repos[nid]["full_name"], "week": "2026-W51", "day": "2026-12-14", "growth": 100}
    sel = score.select(cfg, s, DAY)
    picked = {p.repo["full_name"]: p for p in sel.all()}
    assert "a/quiet" not in picked
    assert picked["a/loud"].resurged
    score.mark_reported(s, sel, DAY, "2026-W53")
    assert s.reported["N_a/loud"]["week"] == "2026-W53" and s.last_report_week == "2026-W53"
