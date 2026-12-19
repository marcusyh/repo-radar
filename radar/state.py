"""跨天的状态：跟踪中的仓库、每天的 star 快照、报过哪些。

存在 data/state.json，由 Actions 每天提交回仓库。仓库以 GitHub 的 node_id 为键，
改名或转移后仍是同一条。文件每个仓库占一行，方便看 diff，也让 git 的增量压缩起作用。
"""
from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path

from .storage import atomic_write_text

VERSION = 1
META_KEYS = ("full_name", "description", "language", "topics", "forks",
             "created_at", "pushed_at", "archived", "fork", "size")
DESCRIPTION_MAX = 200


@dataclass
class State:
    repos: dict[str, dict] = field(default_factory=dict)
    reported: dict[str, dict] = field(default_factory=dict)
    last_collect: str | None = None
    last_report_week: str | None = None
    first_collect: str | None = None

    # ---- 读写 ----
    @classmethod
    def load(cls, path: Path) -> "State":
        path = Path(path)
        if not path.exists():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != VERSION:
            raise ValueError(f"{path}: 状态文件版本 {data.get('version')} 不认识")
        return cls(repos=data.get("repos") or {}, reported=data.get("reported") or {},
                   last_collect=data.get("last_collect"), last_report_week=data.get("last_report_week"),
                   first_collect=data.get("first_collect"))

    def dumps(self) -> str:
        head = {"version": VERSION, "first_collect": self.first_collect,
                "last_collect": self.last_collect, "last_report_week": self.last_report_week}
        lines = ["{"]
        for k, v in head.items():
            lines.append(f"  {json.dumps(k)}: {json.dumps(v)},")
        for name, table in (("reported", self.reported), ("repos", self.repos)):
            lines.append(f'  "{name}": {{')
            items = sorted(table.items(), key=lambda kv: (kv[1].get("full_name") or "").lower())
            for i, (k, v) in enumerate(items):
                comma = "," if i < len(items) - 1 else ""
                lines.append(f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False, sort_keys=True)}{comma}")
            lines.append("  }," if name == "reported" else "  }")
        lines.append("}")
        return "\n".join(lines) + "\n"

    def save(self, path: Path) -> None:
        atomic_write_text(Path(path), self.dumps())

    # ---- 记录 ----
    def observe(self, node_id: str, rec: dict, day: dt.date, *, hit: bool) -> None:
        """记一次观测。hit=True 表示今天出现在搜索结果里（决定多久后忘掉它）。"""
        cur = self.repos.get(node_id)
        if cur is None:
            cur = self.repos[node_id] = {"first_seen": day.isoformat(), "history": {}}
        for k in META_KEYS:
            if k not in rec:
                continue
            if k == "topics" and not rec[k] and cur.get("topics"):
                continue   # 刷新结果不带 topics，保留原来的
            value = rec[k]
            if k == "description" and value and len(value) > DESCRIPTION_MAX:
                value = value[: DESCRIPTION_MAX - 1] + "…"
            cur[k] = value
        cur["history"][day.isoformat()] = int(rec["stars"])
        cur["stars"] = int(rec["stars"])
        cur["last_seen"] = day.isoformat()
        if hit:
            cur["last_hit"] = day.isoformat()

    def prune(self, *, day: dt.date, history_days: int, forget_after_days: int,
              max_tracked: int, keep_weeks: int = 26) -> int:
        """裁剪快照、忘掉很久没出现在搜索结果里的仓库、控制总数。返回忘掉的个数。"""
        history_cut = (day - dt.timedelta(days=history_days)).isoformat()
        forget_cut = (day - dt.timedelta(days=forget_after_days)).isoformat()
        removed = 0
        for nid in list(self.repos):
            r = self.repos[nid]
            r["history"] = {d: s for d, s in r["history"].items() if d >= history_cut}
            if (r.get("last_hit") or r.get("first_seen") or "") < forget_cut:
                del self.repos[nid]
                removed += 1
        if len(self.repos) > max_tracked:
            order = sorted(self.repos, key=lambda n: (self.repos[n].get("last_hit") or "",
                                                     self.repos[n].get("stars") or 0))
            for nid in order[: len(self.repos) - max_tracked]:
                del self.repos[nid]
                removed += 1
        week_cut = day - dt.timedelta(weeks=keep_weeks)
        self.reported = {k: v for k, v in self.reported.items()
                         if dt.date.fromisoformat(v["day"]) >= week_cut}
        return removed

    def data_days(self, day: dt.date) -> int:
        """从第一次收集到今天过了几天（第一次收集当天为 0）。"""
        if not self.first_collect:
            return 0
        return (day - dt.date.fromisoformat(self.first_collect)).days
