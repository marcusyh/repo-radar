import datetime as dt
import json
import shutil

import pytest

from conftest import ROOT, repo
from radar import __main__ as cli
from radar.github import GitHubError


class FakeClient:
    """按天给出 star 数：ai/rocket 每天 +100，其他不变。"""
    day = 0
    issues: list = []

    def __init__(self, token, search_delay=0):
        self.stats = {"requests": 0}

    def search(self, q, pages=1):
        if "topic:solana" in q:
            raise GitHubError("boom")
        if not q.startswith("created:>="):
            return []
        return [repo("ai/rocket", 100 + 100 * FakeClient.day, topics=["llm"], pushed="2026-12-27T00:00:00Z"),
                repo("misc/flat", 500)]

    def refresh(self, ids):
        return {}

    def find_issue(self, repo_name, title, label):
        return next((i for i in FakeClient.issues if i["title"] == title), None)

    def create_issue(self, repo_name, title, body, labels):
        issue = {"title": title, "body": body, "html_url": "https://github.com/o/r/issues/1"}
        FakeClient.issues.append(issue)
        return issue


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    shutil.copy(ROOT / "radar.yaml", tmp_path / "radar.yaml")
    (tmp_path / "README.md").write_text("# r\n<!-- latest-report:start -->\n<!-- latest-report:end -->\n",
                                        encoding="utf-8")
    monkeypatch.setattr(cli, "Client", FakeClient)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.delenv("FORCE_REPORT", raising=False)
    FakeClient.issues = []
    return tmp_path


def run_day(workdir, monkeypatch, day: dt.date, *args):
    FakeClient.day = (day - dt.date(2026, 12, 20)).days
    monkeypatch.setenv("RADAR_FIXED_NOW", f"{day.isoformat()}T01:00:00+09:00")
    return cli.main(["--root", str(workdir), *args])


def test_daily_flow_reports_on_monday_after_six_days(workdir, monkeypatch):
    start = dt.date(2026, 12, 20)                            # 周日
    assert run_day(workdir, monkeypatch, start, "daily") == 0
    assert run_day(workdir, monkeypatch, start + dt.timedelta(days=1), "daily") == 0   # 周一但数据不够
    assert not (workdir / "reports").exists()
    for i in range(2, 9):
        assert run_day(workdir, monkeypatch, start + dt.timedelta(days=i), "daily") == 0
    report = workdir / "reports" / "2026-W53.md"
    assert report.exists()                                   # 12-28 周一出第一期
    text = report.read_text(encoding="utf-8")
    assert "ai/rocket" in text and "+700" in text and "misc/flat" not in text
    assert "reports/2026-W53.md" in (workdir / "README.md").read_text(encoding="utf-8")
    state = json.loads((workdir / "data" / "state.json").read_text(encoding="utf-8"))
    assert state["last_report_week"] == "2026-W53"

    assert run_day(workdir, monkeypatch, start + dt.timedelta(days=8), "publish") == 0
    assert len(FakeClient.issues) == 1 and "存档：https://github.com/o/r/blob/" in FakeClient.issues[0]["body"]
    assert not (workdir / "out" / "pending-issue.json").exists()
    # 同一周再跑：不重复出报告，也不重复开 Issue
    assert run_day(workdir, monkeypatch, start + dt.timedelta(days=9), "daily") == 0
    assert run_day(workdir, monkeypatch, start + dt.timedelta(days=9), "publish") == 0
    assert len(FakeClient.issues) == 1


def test_force_report_and_dry_run(workdir, monkeypatch, capsys):
    day = dt.date(2026, 12, 20)
    assert run_day(workdir, monkeypatch, day, "daily") == 0
    assert run_day(workdir, monkeypatch, day, "report", "--dry-run") == 0
    assert "repo-radar 周报" in capsys.readouterr().out
    assert not (workdir / "reports").exists()
    monkeypatch.setenv("FORCE_REPORT", "true")
    assert run_day(workdir, monkeypatch, day, "daily") == 0
    assert (workdir / "reports" / "2026-W51.md").exists()


def test_bad_config_exits_2(workdir, monkeypatch):
    (workdir / "radar.yaml").write_text("version: 1\n", encoding="utf-8")
    assert run_day(workdir, monkeypatch, dt.date(2026, 12, 20), "collect") == 2
