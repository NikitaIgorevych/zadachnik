# -*- coding: utf-8 -*-
"""Отчёт по задачам со сроком — для напоминаний через агента DeepSeek.

Читает config.json, чтобы найти текущую БД, и печатает список:
просроченные, на сегодня и ближайшие задачи.
"""

import datetime
import json
import os
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")
    except Exception:
        pass

import db as dbmod

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")


def load_db_path():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return None
    path = cfg.get("lastOpened") or ""
    return path if os.path.exists(path) else None


def fmt(d):
    t = d["task"]
    due_dt = datetime.datetime.fromisoformat(t["due"])
    prio = dbmod.PRIORITIES.get(t["priority"], t["priority"])
    title = dbmod.TAG_RE.sub("", t["title"]).strip()
    tags = ("  #" + " #".join(t["tags"])) if t["tags"] else ""
    return f"• {title}{tags} — {prio}, до {due_dt.strftime('%d.%m %H:%M')}"


def main():
    path = load_db_path()
    if not path:
        print("Задачник: база данных не выбрана. Открой приложение и выбери БД.")
        return 1

    try:
        database = dbmod.Database(path).open()
    except Exception as e:
        print(f"Задачник: не удалось открыть базу: {e}")
        return 1

    now = datetime.datetime.now()
    due = database.due_tasks(now)
    database.close()

    overdue = sorted([d for d in due if d["minutes"] < 0], key=lambda x: x["minutes"])
    today = sorted(
        [d for d in due if d["minutes"] >= 0 and datetime.datetime.fromisoformat(d["task"]["due"]).date() == now.date()],
        key=lambda x: x["task"]["due"],
    )
    upcoming = sorted(
        [d for d in due if d["minutes"] >= 0 and datetime.datetime.fromisoformat(d["task"]["due"]).date() != now.date()],
        key=lambda x: x["task"]["due"],
    )

    lines = [f"Задачник — обзор на {now.strftime('%d.%m.%Y %H:%M')}:\n"]
    if overdue:
        lines.append(f"🔴 Просрочено ({len(overdue)}):")
        lines += [fmt(d) for d in overdue]
        lines.append("")
    if today:
        lines.append(f"🟡 На сегодня ({len(today)}):")
        lines += [fmt(d) for d in today]
        lines.append("")
    if not overdue and not today:
        lines.append("✅ Просроченных и задач на сегодня нет.")
    if upcoming:
        lines.append(f"🔵 Ближайшие ({len(upcoming)}):")
        lines += [fmt(d) for d in upcoming[:10]]

    print("\n".join(lines).rstrip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
