# -*- coding: utf-8 -*-
"""Слой данных задачника: SQLite, парсинг тегов, приоритеты, дефолтные колонки."""

import datetime
import os
import re
import sqlite3
import threading

TAG_RE = re.compile(r"#([\wа-яА-ЯёЁ0-9_-]+)", re.UNICODE)

PRIORITIES = {
    "critical": "Очень важно",
    "high": "Важно",
    "normal": "Нормально",
    "low": "Не срочно",
}
PRIORITY_ORDER = ["critical", "high", "normal", "low"]

DEFAULT_COLUMNS = [
    ("Бэклог", "#8a8f98"),
    ("Сегодня", "#4f9cf9"),
    ("В работе", "#f5a623"),
    ("На проверке", "#a06ee1"),
    ("Готово", "#3fbf6f"),
]

ALLOWED_EXT = {
    "jpg", "jpeg", "png", "gif", "webp", "bmp", "svg",
    "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx",
    "odt", "ods", "odp", "csv", "txt", "rtf", "md", "zip",
}

MIME_MAP = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "gif": "image/gif", "webp": "image/webp", "bmp": "image/bmp",
    "svg": "image/svg+xml", "pdf": "application/pdf",
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
    "csv": "text/csv", "txt": "text/plain", "rtf": "application/rtf",
    "md": "text/markdown", "zip": "application/zip",
}

MAX_ATTACHMENT_SIZE = 25 * 1024 * 1024  # 25 МБ


def ext_of(filename):
    return os.path.splitext(filename or "")[1].lstrip(".").lower()


def parse_tags(*texts):
    """Собирает уникальные #теги из произвольного числа строк."""
    tags, seen = [], set()
    for t in texts:
        if not t:
            continue
        for m in TAG_RE.finditer(t):
            tag = m.group(1)
            if tag not in seen:
                seen.add(tag)
                tags.append(tag)
    return tags


def normalize_due(value):
    """Приводит дедлайн к виду YYYY-MM-DDTHH:MM:SS или None."""
    if not value:
        return None
    s = str(value).strip().replace(" ", "T")
    if s.endswith("Z"):
        s = s[:-1]
    try:
        dt = datetime.datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%S")


def now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def matches(task, cols_by_id, filters):
    """Фильтрация задачи по набору параметров (для экспорта)."""
    q = (filters.get("q") or "").strip().lower()
    tag = (filters.get("tag") or "").strip().lower()
    priority = (filters.get("priority") or "").strip()
    column = filters.get("column")
    status = (filters.get("status") or "").strip()

    if q and q not in (task["title"] + " " + task["description"]).lower():
        return False
    if tag and tag not in [t.lower() for t in task["tags"]]:
        return False
    if priority and task["priority"] != priority:
        return False
    if column and str(task["column_id"]) != str(column):
        return False
    if status == "done" and not task["done"]:
        return False
    if status == "active" and task["done"]:
        return False
    return True


class Database:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.conn = None
        self._lock = threading.RLock()

    def open(self):
        with self._lock:
            parent = os.path.dirname(self.path) or "."
            os.makedirs(parent, exist_ok=True)
            self.conn = sqlite3.connect(self.path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self._init_schema()
            self._ensure_columns()
            return self

    def close(self):
        with self._lock:
            if self.conn:
                self.conn.close()
                self.conn = None

    def _init_schema(self):
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS columns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                position INTEGER NOT NULL DEFAULT 0,
                color TEXT NOT NULL DEFAULT '#8a8f98'
            );
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                column_id INTEGER NOT NULL REFERENCES columns(id) ON DELETE CASCADE,
                priority TEXT NOT NULL DEFAULT 'normal',
                due TEXT,
                done INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS attachments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                mime TEXT NOT NULL DEFAULT 'application/octet-stream',
                size INTEGER NOT NULL DEFAULT 0,
                data BLOB NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def _ensure_columns(self):
        if self.conn.execute("SELECT COUNT(*) FROM columns").fetchone()[0] == 0:
            for pos, (title, color) in enumerate(DEFAULT_COLUMNS):
                self.conn.execute(
                    "INSERT INTO columns (title, position, color) VALUES (?, ?, ?)",
                    (title, pos, color),
                )
            self.conn.commit()

    # ---- задачи ----
    def _task_dict(self, row):
        d = dict(row)
        d["done"] = bool(d["done"])
        d["tags"] = parse_tags(d["title"], d["description"])
        d["attachments_count"] = self.conn.execute(
            "SELECT COUNT(*) FROM attachments WHERE task_id = ?", (row["id"],)
        ).fetchone()[0]
        return d

    def get_task(self, task_id):
        with self._lock:
            row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return self._task_dict(row) if row else None

    def get_board(self):
        with self._lock:
            cols = self.conn.execute("SELECT * FROM columns ORDER BY position, id").fetchall()
            tasks = self.conn.execute("SELECT * FROM tasks ORDER BY created_at DESC, id DESC").fetchall()
            return {
                "columns": [dict(c) for c in cols],
                "tasks": [self._task_dict(t) for t in tasks],
            }

    def add_task(self, title, description="", column_id=None, priority="normal", due=None):
        with self._lock:
            title = (title or "").strip()
            if not title:
                raise ValueError("Текст задачи не может быть пустым")
            if column_id is None:
                row = self.conn.execute("SELECT id FROM columns ORDER BY position, id LIMIT 1").fetchone()
                if not row:
                    raise ValueError("Нет ни одной колонки")
                column_id = row[0]
            ts = now_iso()
            due = normalize_due(due)
            cur = self.conn.execute(
                "INSERT INTO tasks (title, description, column_id, priority, due, done, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                (title, description or "", column_id, priority, due, ts, ts),
            )
            self.conn.commit()
            return self.get_task(cur.lastrowid)

    def update_task(self, task_id, fields):
        with self._lock:
            row = self.conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                raise KeyError("Задача не найдена")

            sets = ["updated_at = ?"]
            vals = [now_iso()]

            for key, value in fields.items():
                if key == "due":
                    sets.append("due = ?")
                    vals.append(normalize_due(value))
                elif key == "done":
                    if value is None:
                        continue
                    done = 1 if value else 0
                    if done and not row["done"]:
                        sets.append("completed_at = ?")
                        vals.append(now_iso())
                    elif not done:
                        sets.append("completed_at = ?")
                        vals.append(None)
                    sets.append("done = ?")
                    vals.append(done)
                elif key in ("title", "description", "column_id", "priority"):
                    if value is None:
                        continue
                    sets.append(f"{key} = ?")
                    vals.append(value)
                else:
                    raise ValueError(f"Неизвестное поле: {key}")

            vals.append(task_id)
            self.conn.execute(f"UPDATE tasks SET {', '.join(sets)} WHERE id = ?", vals)
            self.conn.commit()
            return self.get_task(task_id)

    def delete_task(self, task_id):
        with self._lock:
            self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            self.conn.commit()

    # ---- вложения ----
    def _attachment_dict(self, row, include_data=False):
        d = {
            "id": row["id"],
            "task_id": row["task_id"],
            "filename": row["filename"],
            "mime": row["mime"],
            "size": row["size"],
            "created_at": row["created_at"],
        }
        if include_data:
            d["data"] = bytes(row["data"])
        return d

    def add_attachment(self, task_id, filename, mime, data):
        with self._lock:
            row = self.conn.execute("SELECT id FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not row:
                raise KeyError("Задача не найдена")
            ts = now_iso()
            cur = self.conn.execute(
                "INSERT INTO attachments (task_id, filename, mime, size, data, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (task_id, filename, mime, len(data), data, ts),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM attachments WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._attachment_dict(row)

    def list_attachments(self, task_id):
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM attachments WHERE task_id = ? ORDER BY id", (task_id,)
            ).fetchall()
            return [self._attachment_dict(r) for r in rows]

    def get_attachment(self, att_id):
        with self._lock:
            row = self.conn.execute("SELECT * FROM attachments WHERE id = ?", (att_id,)).fetchone()
            return self._attachment_dict(row, include_data=True) if row else None

    def delete_attachment(self, att_id):
        with self._lock:
            self.conn.execute("DELETE FROM attachments WHERE id = ?", (att_id,))
            self.conn.commit()

    def due_tasks(self, now=None):
        with self._lock:
            now = now or datetime.datetime.now()
            result = []
            for row in self.conn.execute("SELECT * FROM tasks WHERE done = 0 AND due IS NOT NULL").fetchall():
                try:
                    due = datetime.datetime.fromisoformat(row["due"])
                except ValueError:
                    continue
                minutes = round((due - now).total_seconds() / 60)
                result.append({"task": self._task_dict(row), "minutes": minutes})
            return result

    # ---- колонки ----
    def add_column(self, title, color="#8a8f98"):
        with self._lock:
            title = (title or "").strip()
            if not title:
                raise ValueError("Название колонки не может быть пустым")
            pos = self.conn.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM columns").fetchone()[0]
            cur = self.conn.execute(
                "INSERT INTO columns (title, position, color) VALUES (?, ?, ?)",
                (title, pos, color or "#8a8f98"),
            )
            self.conn.commit()
            return dict(self.conn.execute("SELECT * FROM columns WHERE id = ?", (cur.lastrowid,)).fetchone())

    def update_column(self, col_id, title=None, color=None):
        with self._lock:
            row = self.conn.execute("SELECT * FROM columns WHERE id = ?", (col_id,)).fetchone()
            if not row:
                raise KeyError("Колонка не найдена")
            new_title = (title if title is not None else row["title"]).strip()
            if not new_title:
                raise ValueError("Название колонки не может быть пустым")
            new_color = color if color is not None else row["color"]
            self.conn.execute("UPDATE columns SET title = ?, color = ? WHERE id = ?", (new_title, new_color, col_id))
            self.conn.commit()
            return dict(self.conn.execute("SELECT * FROM columns WHERE id = ?", (col_id,)).fetchone())

    def move_column(self, col_id, direction):
        with self._lock:
            cols = [dict(c) for c in self.conn.execute("SELECT * FROM columns ORDER BY position, id").fetchall()]
            idx = next((i for i, c in enumerate(cols) if c["id"] == col_id), None)
            if idx is None:
                raise KeyError("Колонка не найдена")
            target = idx + (1 if direction == "right" else -1)
            if target < 0 or target >= len(cols):
                return self.get_board()
            a, b = cols[idx], cols[target]
            self.conn.execute("UPDATE columns SET position = ? WHERE id = ?", (b["position"], a["id"]))
            self.conn.execute("UPDATE columns SET position = ? WHERE id = ?", (a["position"], b["id"]))
            self.conn.commit()
            return self.get_board()

    def delete_column(self, col_id):
        with self._lock:
            count = self.conn.execute("SELECT COUNT(*) FROM columns").fetchone()[0]
            if count <= 1:
                raise ValueError("Нельзя удалить последнюю колонку")
            fallback = self.conn.execute(
                "SELECT id FROM columns WHERE id != ? ORDER BY position, id LIMIT 1", (col_id,)
            ).fetchone()
            self.conn.execute("UPDATE tasks SET column_id = ? WHERE column_id = ?", (fallback[0], col_id))
            self.conn.execute("DELETE FROM columns WHERE id = ?", (col_id,))
            self.conn.commit()
            return self.get_board()
