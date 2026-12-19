"""GitHub 接口的最小客户端：搜索（REST）、批量刷新（GraphQL）、开 Issue。

在 Actions 里用自带的 GITHUB_TOKEN。搜索接口每分钟最多 30 次，所以每次搜索之间
固定间隔（默认 2.2 秒）；遇到 403/429 限流时按响应头等待后重试，仍失败就抛出，
由上层把这一条查询记为失败、其他查询照常进行。
"""
from __future__ import annotations

import logging
import time
from typing import Any, Callable, Iterable, Optional

import requests

log = logging.getLogger(__name__)

API = "https://api.github.com"

REPO_FIELDS = """
  ... on Repository {
    id nameWithOwner url description homepageUrl createdAt pushedAt
    isArchived isFork diskUsage stargazerCount forkCount
    primaryLanguage { name }
  }
"""


class GitHubError(RuntimeError):
    pass


def from_rest(item: dict) -> dict:
    """搜索结果里的一条 → 统一的仓库记录。"""
    return {
        "full_name": item["full_name"],
        "node_id": item.get("node_id"),
        "url": item.get("html_url"),
        "description": (item.get("description") or "").strip(),
        "homepage": item.get("homepage") or "",
        "language": item.get("language") or "",
        "topics": list(item.get("topics") or []),
        "stars": int(item.get("stargazers_count") or 0),
        "forks": int(item.get("forks_count") or 0),
        "created_at": item.get("created_at"),
        "pushed_at": item.get("pushed_at"),
        "archived": bool(item.get("archived")),
        "fork": bool(item.get("fork")),
        "size": int(item.get("size") or 0),
    }


def from_graphql(node: dict) -> dict:
    """刷新结果不带 topics（带上会让 GraphQL 点数翻二十倍），topics 沿用首次发现时的。"""
    lang = node.get("primaryLanguage") or {}
    return {
        "full_name": node["nameWithOwner"],
        "node_id": node.get("id"),
        "url": node.get("url"),
        "description": (node.get("description") or "").strip(),
        "homepage": node.get("homepageUrl") or "",
        "language": lang.get("name") or "",
        "stars": int(node.get("stargazerCount") or 0),
        "forks": int(node.get("forkCount") or 0),
        "created_at": node.get("createdAt"),
        "pushed_at": node.get("pushedAt"),
        "archived": bool(node.get("isArchived")),
        "fork": bool(node.get("isFork")),
        "size": int(node.get("diskUsage") or 0),
    }


class Client:
    def __init__(self, token: Optional[str], search_delay: float = 2.2,
                 session: Optional[requests.Session] = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.session = session or requests.Session()
        self.session.headers.update({
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "repo-radar",
        })
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        self.search_delay = search_delay
        self.sleep = sleep
        self._last_search = 0.0
        self.stats = {"requests": 0, "retries": 0}

    # ---- 底层 ----
    def _request(self, method: str, url: str, **kw) -> requests.Response:
        for attempt in range(4):
            self.stats["requests"] += 1
            r = self.session.request(method, url, timeout=30, **kw)
            if r.status_code in (403, 429) and _is_rate_limited(r) and attempt < 3:
                wait = _retry_after(r)
                log.warning("限流，%s 秒后重试：%s", int(wait), url)
                self.stats["retries"] += 1
                self.sleep(wait)
                continue
            if r.status_code in (500, 502, 503, 504) and attempt < 3:
                self.stats["retries"] += 1
                self.sleep(5 * (attempt + 1))
                continue
            if r.status_code >= 400:
                raise GitHubError(f"{method} {url} -> HTTP {r.status_code}: {r.text[:300]}")
            return r
        raise GitHubError(f"{method} {url}: 多次重试仍失败")

    # ---- 搜索 ----
    def search(self, q: str, pages: int = 1, sort: str = "stars") -> list[dict]:
        """一条搜索语句的前 pages 页（每页 100 条），按 star 从多到少。"""
        out: list[dict] = []
        for page in range(1, pages + 1):
            wait = self.search_delay - (time.monotonic() - self._last_search)
            if wait > 0:
                self.sleep(wait)
            self._last_search = time.monotonic()
            r = self._request("GET", f"{API}/search/repositories",
                              params={"q": q, "sort": sort, "order": "desc",
                                      "per_page": 100, "page": page})
            data = r.json()
            items = data.get("items") or []
            out.extend(from_rest(i) for i in items)
            if len(items) < 100 or page * 100 >= min(int(data.get("total_count") or 0), 1000):
                break
        return out

    # ---- 刷新已跟踪的仓库 ----
    def refresh(self, node_ids: Iterable[str], batch: int = 100) -> dict[str, dict]:
        """按 node_id 批量取最新数据，一次 100 个，返回 {请求的 id: 记录}。

        GraphQL 按请求顺序返回节点，所以按位置对应，不依赖返回的 id 写法（老仓库的 REST
        node_id 和 GraphQL id 可能是新旧两种格式）。已删除或改为私有的仓库返回空，不在结果里。
        """
        ids = [i for i in node_ids if i]
        out: dict[str, dict] = {}
        query = "query($ids: [ID!]!) { nodes(ids: $ids) {" + REPO_FIELDS + "} }"
        for start in range(0, len(ids), batch):
            chunk = ids[start:start + batch]
            r = self._request("POST", f"{API}/graphql", json={"query": query, "variables": {"ids": chunk}})
            data = r.json()
            nodes = (data.get("data") or {}).get("nodes")
            if nodes is None:
                raise GitHubError(f"GraphQL 出错：{str(data.get('errors'))[:300]}")
            for requested, node in zip(chunk, nodes):
                if node and node.get("nameWithOwner"):
                    out[requested] = from_graphql(node)
        return out

    # ---- Issue ----
    def find_issue(self, repo: str, title: str, label: str) -> Optional[dict]:
        r = self._request("GET", f"{API}/repos/{repo}/issues",
                          params={"labels": label, "state": "all", "per_page": 30})
        return next((i for i in r.json() if i.get("title") == title), None)

    def create_issue(self, repo: str, title: str, body: str, labels: list[str]) -> dict:
        r = self._request("POST", f"{API}/repos/{repo}/issues",
                          json={"title": title, "body": body, "labels": labels})
        return r.json()


def _is_rate_limited(r: requests.Response) -> bool:
    if r.status_code == 429 or r.headers.get("Retry-After"):
        return True
    if r.headers.get("X-RateLimit-Remaining") == "0":
        return True
    return "rate limit" in r.text[:500].lower()


def _retry_after(r: requests.Response) -> float:
    if r.headers.get("Retry-After"):
        try:
            return min(float(r.headers["Retry-After"]) + 1, 300)
        except ValueError:
            pass
    reset = r.headers.get("X-RateLimit-Reset")
    if reset:
        try:
            return min(max(float(reset) - time.time() + 1, 1), 300)
        except ValueError:
            pass
    return 60.0
