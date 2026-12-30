#!/usr/bin/env python3
"""DeskMate 离线导入降级脚本（纯标准库，本机运行）。

用途：当本机没有 DeskMate 程序、且恢复/安装链路失败（ensure_app.py 退出码
11/12/13/14，或用户拒绝下载 / 无法联网）时，**不让任务中断**——直接按 DeskMate
的数据契约把标准导入 JSON 写入 `%APPDATA%\\DeskMate\\data.db`，写出与 CLI 同格式的
`last-import.json` 回执。之后用户装好/打开 DeskMate 即可看到这些待办、便签、日程。

边界：
  * 只处理「写入待办 / 便签 / 日程」（导入 JSON；不解析 Markdown / 纯文本）；
  * 不支持邮件、行情、书签（那些必须由 DeskMate 程序提供本地 API）；
  * 使用与程序完全一致的建表 DDL、默认清单、`sync_id / sync_at` 字段，程序之后
    打开或升级不会损坏数据；
  * 不下载、不安装、不改程序目录。

用法：
    python offline_import.py --import payload.json [--list 工作] [--kind todo|note|event]
                             [--keep-duplicates] [--report 结果.json]
退出码：0 成功 / 2 读不到文件 / 3 解析失败 / 4 导入失败 / 5 写报告失败
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import uuid
from pathlib import Path

DEFAULT_LISTS = [
    ("工作", "todo", "#B85A3A"),
    ("生活", "todo", "#4F7CC7"),
    ("收集箱", "todo", "#8A857C"),
    ("随手记", "note", "#B85A3A"),
    ("会议备忘", "note", "#4F9A63"),
]

# 与 app/db/schema.py 的 SCHEMA 保持一致（selftest 会校验两边 DDL 等价）
SCHEMA = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS lists (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    kind       TEXT    NOT NULL DEFAULT 'todo',
    color      TEXT    NOT NULL DEFAULT '#B85A3A',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT '',
    sync_id    TEXT    NOT NULL DEFAULT '',
    sync_at    TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS todos (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id    INTEGER NOT NULL DEFAULT 1,
    content    TEXT    NOT NULL,
    done       INTEGER NOT NULL DEFAULT 0,
    pinned     INTEGER NOT NULL DEFAULT 0,
    tag        TEXT    NOT NULL DEFAULT '',
    start_date TEXT    NOT NULL DEFAULT '',
    due_date   TEXT    NOT NULL DEFAULT '',
    remind_at  TEXT    NOT NULL DEFAULT '',
    due_notice_at TEXT NOT NULL DEFAULT '',
    source_ref TEXT    NOT NULL DEFAULT '',
    detail     TEXT    NOT NULL DEFAULT '',
    reminded   INTEGER NOT NULL DEFAULT 0,
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT '',
    done_at    TEXT    NOT NULL DEFAULT '',
    sync_id    TEXT    NOT NULL DEFAULT '',
    sync_at    TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id   INTEGER NOT NULL DEFAULT 1,
    content    TEXT    NOT NULL,
    detail     TEXT    NOT NULL DEFAULT '',
    color      TEXT    NOT NULL DEFAULT '',
    pinned     INTEGER NOT NULL DEFAULT 0,
    archived   INTEGER NOT NULL DEFAULT 0,
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT '',
    updated_at TEXT    NOT NULL DEFAULT '',
    source_ref TEXT    NOT NULL DEFAULT '',
    sync_id    TEXT    NOT NULL DEFAULT '',
    sync_at    TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    title      TEXT    NOT NULL,
    date       TEXT    NOT NULL,
    end_date   TEXT    NOT NULL DEFAULT '',
    start_time TEXT    NOT NULL DEFAULT '',
    end_time   TEXT    NOT NULL DEFAULT '',
    color      TEXT    NOT NULL DEFAULT '#B85A3A',
    note       TEXT    NOT NULL DEFAULT '',
    todo_id    INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT '',
    source_ref TEXT    NOT NULL DEFAULT '',
    sync_id    TEXT    NOT NULL DEFAULT '',
    sync_at    TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS attachments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_kind  TEXT    NOT NULL,
    owner_id    INTEGER NOT NULL,
    filename    TEXT    NOT NULL,
    width       INTEGER NOT NULL DEFAULT 0,
    height      INTEGER NOT NULL DEFAULT 0,
    bytes       INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_attach_owner ON attachments(owner_kind, owner_id);
CREATE INDEX IF NOT EXISTS idx_todos_list ON todos(list_id, done, sort);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(date);
CREATE INDEX IF NOT EXISTS idx_notes_list ON notes(list_id, archived, sort);

CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT    NOT NULL DEFAULT '',
    content     TEXT    NOT NULL,
    contact     TEXT    NOT NULL DEFAULT '',
    app_version TEXT    NOT NULL DEFAULT '',
    created_at  TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS bookmarks (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    url        TEXT    NOT NULL,
    title      TEXT    NOT NULL DEFAULT '',
    category   TEXT    NOT NULL DEFAULT '其他',
    folder     TEXT    NOT NULL DEFAULT '',
    source     TEXT    NOT NULL DEFAULT '',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT '',
    updated_at TEXT    NOT NULL DEFAULT '',
    sync_id    TEXT    NOT NULL DEFAULT '',
    sync_at    TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_bookmarks_cat ON bookmarks(category, sort, id);

CREATE TABLE IF NOT EXISTS desk_fences (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT    NOT NULL DEFAULT 'fence',
    title      TEXT    NOT NULL DEFAULT '',
    color      TEXT    NOT NULL DEFAULT '',
    x          INTEGER,
    y          INTEGER,
    w          INTEGER NOT NULL DEFAULT 0,
    h          INTEGER NOT NULL DEFAULT 0,
    collapsed  INTEGER NOT NULL DEFAULT 0,
    locked     INTEGER NOT NULL DEFAULT 0,
    filter     TEXT    NOT NULL DEFAULT '{}',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS desk_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    path       TEXT    NOT NULL UNIQUE,
    name       TEXT    NOT NULL DEFAULT '',
    fence_id   INTEGER NOT NULL DEFAULT 0,
    manual     INTEGER NOT NULL DEFAULT 0,
    sort       INTEGER NOT NULL DEFAULT 0,
    seen_at    TEXT    NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_desk_items_fence ON desk_items(fence_id, sort, id);

CREATE TABLE IF NOT EXISTS desk_rules (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL DEFAULT '',
    conditions TEXT    NOT NULL DEFAULT '[]',
    target_id  INTEGER NOT NULL DEFAULT 0,
    sort       INTEGER NOT NULL DEFAULT 0,
    enabled    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS desk_snapshots (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT    NOT NULL,
    auto       INTEGER NOT NULL DEFAULT 0,
    payload    TEXT    NOT NULL DEFAULT '{}',
    created_at TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS stats (
    name       TEXT    PRIMARY KEY,
    value      INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT    NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sync_tombstones (
    entity     TEXT    NOT NULL,
    sync_id    TEXT    NOT NULL,
    sync_at    TEXT    NOT NULL DEFAULT '',
    PRIMARY KEY (entity, sync_id)
);
"""

EXTRA_INDEXES = (
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_lists_sync "
    "ON lists(sync_id) WHERE sync_id<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_todos_sync "
    "ON todos(sync_id) WHERE sync_id<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_notes_sync "
    "ON notes(sync_id) WHERE sync_id<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_sync "
    "ON events(sync_id) WHERE sync_id<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_todos_ref "
    "ON todos(source_ref) WHERE source_ref<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_events_ref "
    "ON events(source_ref) WHERE source_ref<>''",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_notes_ref "
    "ON notes(source_ref) WHERE source_ref<>''",
)

REF_RE = re.compile(r"^[a-z0-9][a-z0-9-]*:[^\s:]+$")
EXIT_OK = 0
EXIT_FILE = 2
EXIT_PARSE = 3
EXIT_IMPORT = 4
EXIT_REPORT = 5


# ---------------------------------------------------------------- 基础工具
def data_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    d = Path(base) / "DeskMate"
    d.mkdir(parents=True, exist_ok=True)
    return d


def db_path() -> Path:
    return data_dir() / "data.db"


def now_str() -> str:
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sync_now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def normalize_ref(raw) -> tuple[str, str]:
    if raw is None:
        return "", ""
    if isinstance(raw, (dict, list, tuple, bool, int, float)):
        return "", "ref 不是字符串，按未关联处理"
    s = str(raw).strip()
    if not s:
        return "", ""
    if len(s) > 120:
        return "", "ref 超过 120 字符，按未关联处理"
    if not REF_RE.match(s):
        return "", "ref 格式应为 <ns>:<key>，按未关联处理"
    return s, ""


def norm_time(value) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    s = s.replace("：", ":").replace("点", ":").replace("分", "")
    if ":" in s:
        hh, _, mm = s.partition(":")
        hh, mm = hh.strip(), mm.strip()
    elif s.isdigit() and len(s) in (3, 4):
        hh, mm = s[:-2], s[-2:]
    else:
        return ""
    try:
        h, m = int(hh), int(mm)
    except ValueError:
        return ""
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return ""
    return f"{h:02d}:{m:02d}"


def norm_date(value) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    s = s.replace("/", "-").replace(".", "-").split(" ")[0]
    parts = [x for x in s.split("-") if x]
    try:
        if len(parts) == 3:
            y, m, d = int(parts[0]), int(parts[1]), int(parts[2])
        elif len(parts) == 2:
            y, m, d = dt.date.today().year, int(parts[0]), int(parts[1])
        else:
            return ""
        return dt.date(y, m, d).isoformat()
    except (ValueError, TypeError):
        return ""


def flat(text) -> str:
    return " ".join(str(text or "").split())


# ---------------------------------------------------------------- 数据写入
class OfflineDB:
    def __init__(self, path: Path | None = None) -> None:
        self.path = str(path or db_path())
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=5)
        self.conn.row_factory = sqlite3.Row
        for stmt in ("PRAGMA journal_mode=WAL", "PRAGMA busy_timeout=5000",
                     "PRAGMA synchronous=NORMAL"):
            try:
                self.conn.execute(stmt)
            except sqlite3.Error:
                pass
        self.conn.executescript(SCHEMA)
        for stmt in EXTRA_INDEXES:
            try:
                self.conn.execute(stmt)
            except sqlite3.Error:
                pass
        self.conn.commit()
        self._ensure_default_lists()

    def close(self) -> None:
        try:
            self.conn.commit()
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass

    def _row(self, sql: str, args=()):
        return self.conn.execute(sql, tuple(args)).fetchone()

    def _rows(self, sql: str, args=()):
        return self.conn.execute(sql, tuple(args)).fetchall()

    def _new_sync_id(self) -> str:
        return uuid.uuid4().hex

    def _ensure_default_lists(self) -> None:
        row = self._row("SELECT COUNT(*) AS c FROM lists")
        if row and int(row["c"]) > 0:
            return
        for i, (name, kind, color) in enumerate(DEFAULT_LISTS):
            ts = now_str()
            self.conn.execute(
                "INSERT INTO lists(name, kind, color, sort, created_at, sync_id, sync_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (name, kind, color, i, ts, self._new_sync_id(), sync_now()),
            )
        self.conn.commit()

    # ------------------------------------------------------------ 清单
    def lists(self, kind: str = "todo") -> list[dict]:
        return [dict(r) for r in self._rows(
            "SELECT * FROM lists WHERE kind=? ORDER BY sort ASC, id ASC", (kind,))]

    def add_list(self, name: str, kind: str, color: str = "#B85A3A") -> int:
        row = self._row("SELECT COALESCE(MAX(sort), -1) AS m FROM lists WHERE kind=?",
                        (kind,))
        cur = self.conn.execute(
            "INSERT INTO lists(name, kind, color, sort, created_at, sync_id, sync_at)"
            " VALUES(?,?,?,?,?,?,?)",
            (name, kind, color, int(row["m"]) + 1, now_str(),
             self._new_sync_id(), sync_now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def ensure_list(self, name: str, kind: str = "todo",
                    color: str = "#B85A3A") -> int:
        name = (name or "").strip()
        if not name:
            rows = self.lists(kind)
            return int(rows[0]["id"]) if rows else self.add_list("收集箱", kind, color)
        row = self._row("SELECT id FROM lists WHERE name=? AND kind=?", (name, kind))
        if row:
            return int(row["id"])
        return self.add_list(name, kind, color)

    def list_name(self, list_id: int) -> str:
        row = self._row("SELECT name FROM lists WHERE id=?", (list_id,))
        return str(row["name"]) if row else ""

    # ------------------------------------------------------------ 条目写入
    def add_todo(self, content: str, list_id: int, tag: str = "", due_date: str = "",
                 remind_at: str = "", detail: str = "", source_ref: str = "",
                 start_date: str = "") -> int:
        row = self._row("SELECT COALESCE(MAX(sort), -1) AS m FROM todos WHERE list_id=?",
                        (list_id,))
        cur = self.conn.execute(
            "INSERT INTO todos(list_id, content, tag, start_date, due_date, remind_at,"
            " source_ref, detail, sort, created_at, sync_id, sync_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (list_id, content, tag, start_date, due_date, remind_at, source_ref,
             detail, int(row["m"]) + 1, now_str(), self._new_sync_id(), sync_now()),
        )
        return int(cur.lastrowid)

    def add_note(self, content: str, list_id: int, color: str = "",
                 detail: str = "", source_ref: str = "") -> int:
        row = self._row("SELECT COALESCE(MAX(sort), -1) AS m FROM notes WHERE list_id=?",
                        (list_id,))
        ts = now_str()
        cur = self.conn.execute(
            "INSERT INTO notes(list_id, content, detail, color, sort, created_at,"
            " updated_at, source_ref, sync_id, sync_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (list_id, content, detail, color, int(row["m"]) + 1, ts, ts,
             str(source_ref or ""), self._new_sync_id(), sync_now()),
        )
        return int(cur.lastrowid)

    def add_event(self, title: str, date_str: str, start_time: str = "",
                  end_time: str = "", color: str = "#B85A3A", note: str = "",
                  todo_id: int = 0, source_ref: str = "", end_date: str = "") -> int:
        end_date = str(end_date or "")
        if end_date and end_date <= str(date_str or ""):
            end_date = ""
        cur = self.conn.execute(
            "INSERT INTO events(title, date, end_date, start_time, end_time, color,"
            " note, todo_id, source_ref, created_at, sync_id, sync_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (title, date_str, end_date, start_time, end_time, color, note,
             todo_id, source_ref, now_str(), self._new_sync_id(), sync_now()),
        )
        return int(cur.lastrowid)

    def bump(self, name: str, n: int = 1) -> None:
        ts = now_str()
        try:
            self.conn.execute(
                "INSERT INTO stats(name, value, updated_at) VALUES(?,?,?)"
                " ON CONFLICT(name) DO UPDATE SET value = value + ?, updated_at = ?",
                (name, n, ts, n, ts),
            )
        except sqlite3.Error:
            pass

    # ------------------------------------------------------------ 导入（镜像 app/db/importing.py）
    def _todo_seen(self, list_id: int) -> set[str]:
        return {flat(r["content"]) for r in self._rows(
            "SELECT content FROM todos WHERE list_id=?", (list_id,))}

    def import_items(self, items: list[dict], list_id: int,
                     dedupe: bool = True) -> dict:
        row = self._row("SELECT kind FROM lists WHERE id=?", (list_id,))
        kind = (str(row["kind"]) if row else "todo") or "todo"
        seen = self._todo_seen(list_id) if dedupe else set()
        if dedupe and kind == "note":
            seen = {(r["content"] or "").strip() for r in self._rows(
                "SELECT content FROM notes WHERE list_id=?", (list_id,))}
        added = skipped = 0
        batch_refs: set[str] = set()
        ref_table = "notes" if kind == "note" else "todos"
        for it in items:
            if not isinstance(it, dict):
                continue
            content = flat(it.get("content", ""))
            if not content:
                continue
            ref, _ = normalize_ref(it.get("ref"))
            if ref:
                if ref in batch_refs or self._row(
                        f"SELECT id FROM {ref_table} WHERE source_ref=?", (ref,)):
                    skipped += 1
                    continue
                batch_refs.add(ref)
            elif dedupe and content in seen:
                skipped += 1
                continue
            detail = str(it.get("detail") or it.get("desc") or "").strip()
            if kind == "note":
                self.add_note(content, list_id, detail=detail, source_ref=ref)
            else:
                start = str(it.get("start") or it.get("start_date") or "")
                due = str(it.get("due") or it.get("due_date") or "")
                tid = self.add_todo(
                    content, list_id, tag=str(it.get("tag", "")),
                    start_date=start, due_date=due,
                    remind_at=str(it.get("remind_at", "")),
                    detail=detail, source_ref=ref,
                )
                if it.get("done"):
                    self.conn.execute(
                        "UPDATE todos SET done=1, done_at=?, sync_at=? WHERE id=?",
                        (now_str(), sync_now(), tid))
                if it.get("pinned"):
                    self.conn.execute(
                        "UPDATE todos SET pinned=1, sync_at=? WHERE id=?",
                        (sync_now(), tid))
            seen.add(content)
            added += 1
        if added:
            self.bump("import_items", added)
        self.conn.commit()
        return {"added": added, "skipped": skipped, "kind": kind}

    def import_events(self, events: list[dict], dedupe: bool = True) -> dict:
        added = skipped = 0
        batch_refs: set[str] = set()
        for ev in events or []:
            if not isinstance(ev, dict):
                continue
            title = flat(ev.get("title") or ev.get("content") or "")
            date = norm_date(ev.get("date") or ev.get("due") or "")
            if not title or not date:
                skipped += 1
                continue
            ref, _ = normalize_ref(ev.get("ref"))
            if ref:
                if ref in batch_refs or self._row(
                        "SELECT id FROM events WHERE source_ref=?", (ref,)):
                    skipped += 1
                    continue
                batch_refs.add(ref)
            elif dedupe and self._row(
                    "SELECT id FROM events WHERE date=? AND title=?", (date, title)):
                skipped += 1
                continue
            self.add_event(
                title, date,
                norm_time(ev.get("start") or ev.get("start_time") or ""),
                norm_time(ev.get("end") or ev.get("end_time") or ""),
                str(ev.get("color") or "#B85A3A"),
                note=str(ev.get("note") or ""),
                source_ref=ref,
                end_date=norm_date(ev.get("end_date") or ""),
            )
            added += 1
        if added:
            self.bump("import_events", added)
        self.conn.commit()
        return {"added": added, "skipped": skipped, "kind": "event", "events": added}

    def import_backup(self, payload: dict, dedupe: bool = True) -> dict:
        stats = {"lists": 0, "todos": 0, "notes": 0, "events": 0, "skipped": 0}
        id_map: dict[int, int] = {}
        for lst in payload.get("lists") or []:
            if not isinstance(lst, dict):
                continue
            name = str(lst.get("name") or "").strip()
            if not name:
                continue
            kind = str(lst.get("kind") or "todo")
            found = self._row("SELECT id FROM lists WHERE name=? AND kind=?", (name, kind))
            if found:
                id_map[int(lst.get("id", 0) or 0)] = int(found["id"])
            else:
                new_id = self.add_list(name, kind, str(lst.get("color") or "#B85A3A"))
                id_map[int(lst.get("id", 0) or 0)] = new_id
                stats["lists"] += 1

        def _target(kind: str, old_list_id) -> int:
            if int(old_list_id or 0) in id_map:
                return id_map[int(old_list_id or 0)]
            existing = self.lists(kind)
            if existing:
                return int(existing[0]["id"])
            return self.add_list("导入的清单" if kind == "todo" else "导入的便签", kind)

        todo_seen: dict[int, set[str]] = {}
        for t in payload.get("todos") or []:
            if not isinstance(t, dict):
                continue
            target = _target("todo", t.get("list_id"))
            content = "\n".join(
                ln.rstrip() for ln in str(t.get("content", "") or "").strip().splitlines())
            if not content:
                continue
            key = flat(content)
            ref, _ = normalize_ref(t.get("source_ref"))
            if ref and self._row("SELECT id FROM todos WHERE source_ref=?", (ref,)):
                stats["skipped"] += 1
                continue
            if dedupe:
                if target not in todo_seen:
                    todo_seen[target] = self._todo_seen(target)
                if key in todo_seen[target]:
                    stats["skipped"] += 1
                    continue
            tid = self.add_todo(
                content, target, tag=str(t.get("tag") or ""),
                start_date=str(t.get("start_date") or ""),
                due_date=str(t.get("due_date") or ""),
                remind_at=str(t.get("remind_at") or ""),
                detail=str(t.get("detail") or ""), source_ref=ref,
            )
            if t.get("done"):
                self.conn.execute(
                    "UPDATE todos SET done=1, done_at=?, sync_at=? WHERE id=?",
                    (str(t.get("done_at") or now_str()), sync_now(), tid))
            if t.get("pinned"):
                self.conn.execute(
                    "UPDATE todos SET pinned=1, sync_at=? WHERE id=?",
                    (sync_now(), tid))
            todo_seen.setdefault(target, set()).add(key)
            stats["todos"] += 1

        note_seen: dict[int, set[str]] = {}
        for n in payload.get("notes") or []:
            if not isinstance(n, dict):
                continue
            target = _target("note", n.get("list_id"))
            content = str(n.get("content", "") or "").strip()
            if not content:
                continue
            if dedupe:
                if target not in note_seen:
                    note_seen[target] = {
                        str(r["content"] or "").strip() for r in self._rows(
                            "SELECT content FROM notes WHERE list_id=?", (target,))}
                if content in note_seen[target]:
                    stats["skipped"] += 1
                    continue
            self.add_note(content, target, detail=str(n.get("detail") or ""))
            note_seen.setdefault(target, set()).add(content)
            stats["notes"] += 1

        for ev in payload.get("events") or []:
            if not isinstance(ev, dict):
                continue
            title = str(ev.get("title") or "").strip()
            date = str(ev.get("date") or "").strip()
            if not title or not date:
                continue
            ev_ref, _ = normalize_ref(ev.get("source_ref"))
            if ev_ref and self._row("SELECT id FROM events WHERE source_ref=?", (ev_ref,)):
                stats["skipped"] += 1
                continue
            if self._row("SELECT id FROM events WHERE date=? AND title=?", (date, title)):
                stats["skipped"] += 1
                continue
            self.add_event(
                title, date, str(ev.get("start_time") or ""),
                str(ev.get("end_time") or ""), str(ev.get("color") or "#B85A3A"),
                note=str(ev.get("note") or ""), source_ref=ev_ref,
                end_date=norm_date(ev.get("end_date") or ""),
            )
            stats["events"] += 1
        self.bump("import_backup")
        self.conn.commit()
        return stats

    def import_payload(self, payload: dict, default_list: str = "",
                       kind: str = "todo", dedupe: bool = True) -> dict:
        if not isinstance(payload, dict):
            raise ValueError("导入内容不是 JSON 对象")
        # 备份结构优先判定：备份里同样有 events 数组，不能被下面的标准分支抢走
        is_backup = isinstance(payload.get("todos"), list) or (
            isinstance(payload.get("lists"), list)
            and not isinstance(payload.get("items"), list))
        if is_backup:
            stats = self.import_backup(payload, dedupe=dedupe)
            stats["format"] = "deskmate-backup"
            stats["mode"] = "backup"
            return stats
        has_items = isinstance(payload.get("items"), list)
        has_events = isinstance(payload.get("events"), list)
        if has_items or has_events:
            k = str(payload.get("kind") or kind)
            groups: dict[str, list[dict]] = {}
            if has_items:
                fallback = str(payload.get("target") or default_list or "")
                for it in payload["items"]:
                    if not isinstance(it, dict):
                        continue
                    tgt = str(it.get("target") or fallback).strip()
                    groups.setdefault(tgt, []).append(it)
            todo_added = todo_skipped = 0
            touched: list[str] = []
            first_id = 0
            item_kind = "note" if k == "note" else "todo"
            for tgt, group in groups.items():
                list_id = self.ensure_list(tgt, item_kind)
                if not first_id:
                    first_id = list_id
                st = self.import_items(group, list_id, dedupe=dedupe)
                todo_added += st["added"]
                todo_skipped += st["skipped"]
                name = self.list_name(list_id)
                if name and name not in touched:
                    touched.append(name)
            ev_added = ev_skipped = 0
            if has_events:
                est = self.import_events(payload["events"], dedupe=dedupe)
                ev_added, ev_skipped = est["added"], est["skipped"]
            if touched:
                label = touched[0] if len(touched) == 1 else f"{len(touched)} 个清单"
            else:
                label = "（日程）"
            return {
                "added": todo_added + ev_added,
                "skipped": todo_skipped + ev_skipped,
                "todos_added": todo_added,
                "events_added": ev_added,
                "kind": "event" if (has_events and not has_items) else item_kind,
                "list": label,
                "list_id": first_id,
                "lists": touched,
                "format": payload.get("format") or "deskmate-import-v1",
                "mode": "payload",
            }
        raise ValueError(
            "认不出格式：既没有 items/events（标准导入格式）也没有 todos（备份）")


# ---------------------------------------------------------------- 命令行
def _write_report(path: str, payload: dict) -> None:
    target = Path(path or str(data_dir() / "last-import.json"))
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        if sys.stdout is not None:
            sys.stdout.write("  " + json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="DeskMate 离线导入降级（程序缺失且安装失败时直接写本机 data.db）")
    parser.add_argument("--import", dest="path", default="",
                        help="标准导入 JSON 或备份 JSON 文件路径")
    parser.add_argument("--list", default="", help="默认目标清单名")
    parser.add_argument("--kind", default="todo", choices=("todo", "note", "event"),
                        help="导入类型（默认 todo；有 events 时日程照常导入）")
    parser.add_argument("--keep-duplicates", action="store_true", help="关闭内容去重")
    parser.add_argument("--report", default="", help="结果文件（默认 last-import.json）")
    parser.add_argument("--db", default="", help="指定 data.db 路径（默认 %APPDATA%\\\\DeskMate）")
    args = parser.parse_args(argv)
    report = args.report

    if not args.path:
        _write_report(report, {"ok": False, "offline_fallback": True,
                               "error": "需要 --import <导入 JSON 文件>"})
        return EXIT_PARSE
    try:
        text = Path(args.path).read_text(encoding="utf-8")
    except OSError as exc:
        _write_report(report, {"ok": False, "offline_fallback": True,
                               "error": f"读不到文件：{type(exc).__name__}",
                               "file": args.path})
        return EXIT_FILE
    try:
        payload = json.loads(text)
    except ValueError as exc:
        _write_report(report, {"ok": False, "offline_fallback": True,
                               "error": f"解析失败：{type(exc).__name__}",
                               "file": args.path})
        return EXIT_PARSE

    db = None
    try:
        db = OfflineDB(Path(args.db) if args.db else None)
        stats = db.import_payload(
            payload, default_list=args.list, kind=args.kind,
            dedupe=not args.keep_duplicates,
        )
    except Exception as exc:  # noqa: BLE001
        _write_report(report, {"ok": False, "offline_fallback": True,
                               "error": f"导入失败：{type(exc).__name__}: {exc}",
                               "file": args.path})
        return EXIT_IMPORT
    finally:
        if db is not None:
            db.close()

    result = {
        "ok": True,
        "offline_fallback": True,
        "file": args.path,
        "list": stats.get("list", ""),
        "kind": stats.get("kind") or args.kind,
        "added": stats.get("added", 0),
        "skipped": stats.get("skipped", 0),
        "format": stats.get("format", "deskmate-import-v1"),
        "mode": stats.get("mode", "items"),
        "db": str(db_path()) if not args.db else args.db,
        "note": "DeskMate 程序未安装或安装失败：数据已直接写入本机 data.db，"
                "装好/打开 DeskMate 后即可看到；不要重复导入。",
    }
    if "events_added" in stats:
        result["events_added"] = stats["events_added"]
        result["todos_added"] = stats.get("todos_added", 0)
    if stats.get("lists") is not None and stats.get("format") == "deskmate-backup":
        result["backup"] = {k: stats.get(k, 0) for k in
                            ("lists", "todos", "notes", "events")}
    _write_report(report, result)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())