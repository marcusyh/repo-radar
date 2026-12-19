from radar.github import Client, GitHubError


class Resp:
    def __init__(self, status, data=None, headers=None, text=""):
        self.status_code, self._data, self.headers, self.text = status, data, headers or {}, text

    def json(self):
        return self._data


class Session:
    def __init__(self, responses):
        self.responses, self.calls, self.headers = list(responses), [], {}

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw))
        return self.responses.pop(0)


ITEM = {"full_name": "a/b", "node_id": "N1", "html_url": "https://github.com/a/b", "stargazers_count": 5,
        "topics": ["llm"], "created_at": "2026-12-01T00:00:00Z", "pushed_at": "2026-12-01T00:00:00Z"}


def test_search_retries_after_rate_limit():
    waits = []
    s = Session([Resp(403, text="API rate limit exceeded", headers={"Retry-After": "7"}),
                 Resp(200, {"total_count": 1, "items": [ITEM]})])
    c = Client("t", search_delay=0, session=s, sleep=waits.append)
    out = c.search("q", pages=3)
    assert [r["full_name"] for r in out] == ["a/b"] and waits == [8.0]
    assert len(s.calls) == 2                    # 不足 100 条就不再翻页


def test_refresh_maps_by_position():
    node = {"nameWithOwner": "a/renamed", "id": "R_new", "stargazerCount": 9}
    s = Session([Resp(200, {"data": {"nodes": [None, node]}})])
    out = Client("t", session=s, sleep=lambda _: None).refresh(["MDEw_gone", "MDEw_old"])
    assert list(out) == ["MDEw_old"] and out["MDEw_old"]["full_name"] == "a/renamed"
    assert "topics" not in out["MDEw_old"]


def test_http_error_raises():
    s = Session([Resp(422, text="bad query")])
    try:
        Client("t", search_delay=0, session=s, sleep=lambda _: None).search("q")
    except GitHubError as e:
        assert "422" in str(e)
    else:
        raise AssertionError("应抛出 GitHubError")
