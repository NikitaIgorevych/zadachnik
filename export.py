# -*- coding: utf-8 -*-
"""Экспорт задач в Excel (.xlsx) через openpyxl."""

import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

import db as dbmod

HEADERS = ["Текст", "Описание", "Теги", "Вложения", "Колонка", "Срочность", "Дедлайн", "Создано", "Завершено", "Статус"]

PRIORITY_COLORS = {
    "critical": "FF6B6B",
    "high": "FFA94D",
    "normal": "4DABF7",
    "low": "868E96",
}


def _fmt(value):
    if not value:
        return ""
    try:
        return datetime.datetime.fromisoformat(value).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return str(value)


def export_to_xlsx(database, filters, out_path):
    board = database.get_board()
    cols = {c["id"]: c for c in board["columns"]}
    tasks = [t for t in board["tasks"] if dbmod.matches(t, cols, filters)]
    tasks.sort(key=lambda t: (t["done"], t.get("due") or "9999", t["created_at"]))

    wb = Workbook()
    ws = wb.active
    ws.title = "Задачи"

    header_fill = PatternFill("solid", fgColor="2B2F36")
    header_font = Font(bold=True, color="FFFFFF")

    for col, h in enumerate(HEADERS, start=1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r, t in enumerate(tasks, start=2):
        col_title = cols.get(t["column_id"], {}).get("title", "")
        attach_names = [a["filename"] for a in database.list_attachments(t["id"])]
        values = [
            t["title"],
            t.get("description", ""),
            ", ".join(t["tags"]),
            ", ".join(attach_names),
            col_title,
            dbmod.PRIORITIES.get(t["priority"], t["priority"]),
            _fmt(t.get("due")),
            _fmt(t.get("created_at")),
            _fmt(t.get("completed_at")),
            "Выполнено" if t["done"] else "Активна",
        ]
        for col, v in enumerate(values, start=1):
            cell = ws.cell(row=r, column=col, value=v)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        prio = t["priority"]
        if prio in PRIORITY_COLORS:
            ws.cell(row=r, column=5).font = Font(color=PRIORITY_COLORS[prio], bold=True)

    widths = [40, 40, 20, 20, 14, 14, 16, 16, 16, 12]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "A2"

    wb.save(out_path)
    return len(tasks)
