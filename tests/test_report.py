import datetime as dt

from conftest import days, tracked
from radar import report, score
from radar.state import State


def test_safe_text_neutralises_github_actions():
    t = report.safe_text("by @alice, fixes owner/repo#12, see https://x.io | <b>")
    assert "@alice" not in t and "#12" not in t and "https://" not in t
    assert "\\|" in t and "<b>" not in t


def test_render_and_readme(tmp_path, cfg):
    s = State()
    nid, r = tracked("ai/one", days("2026-12-21", [100] * 7 + [600]), topics=["llm"], description="hi @bob")
    s.repos[nid] = r
    sel = score.select(cfg, s, dt.date(2026, 12, 28))
    text = report.render(cfg, sel, dt.date(2026, 12, 28), "2026-W53")
    assert "[ai/one](https://github.com/ai/one)" in text and "+500" in text
    assert "@bob" not in text
    assert "本周没有达到门槛的项目" in text      # 区块链和科学栏为空
    readme = tmp_path / "README.md"
    readme.write_text(f"x\n{report.LATEST_START}\nold\n{report.LATEST_END}\n", encoding="utf-8")
    assert report.update_readme(readme, "2026-W53")
    assert "reports/2026-W53.md" in readme.read_text(encoding="utf-8")
