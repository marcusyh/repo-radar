import datetime as dt

import pytest

from radar import config


def test_loads_repo_config_and_expands_dates(cfg):
    qs = cfg.search_queries(dt.date(2026, 12, 21))
    assert qs[0].q == "created:>=2026-12-14 stars:>=20"
    focus_qs = [q for q in qs if q.focus == "ai"]
    assert any(q.q.startswith("topic:llm pushed:>=2026-12-07") for q in focus_qs)
    assert {f.key for f in cfg.focus} == {"ai", "blockchain", "science"}
    assert all("{" not in q.q for q in qs)


def test_focus_matching_uses_topics_and_word_keywords(cfg):
    ai = next(f for f in cfg.focus if f.key == "ai")
    assert ai.matches(["LLM"], "")
    assert ai.matches([], "A tiny RAG server")
    assert not ai.matches([], "drag and drop library")   # RAG 要按词匹配


def test_rejects_bad_config(tmp_path):
    p = tmp_path / "radar.yaml"
    p.write_text("version: 2\n", encoding="utf-8")
    with pytest.raises(config.ConfigError):
        config.load(p)
