# -*- coding: utf-8 -*-
"""Нативный диалог выбора файла/папки (Проводник Windows).

Сервер вызывает этот скрипт через subprocess, чтобы открыть штатное окно выбора.
Печатает выбранный путь в UTF-8 в stdout (пустая строка — пользователь отменил).
"""

import sys
import tkinter as tk
from tkinter import filedialog


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "file"
    root = tk.Tk()
    root.withdraw()
    try:
        root.attributes("-topmost", True)
    except Exception:
        pass

    path = ""
    if mode == "dir":
        path = filedialog.askdirectory(title="Выберите папку синхронизации")
    else:
        path = filedialog.askopenfilename(
            title="Выберите базу данных",
            filetypes=[("База данных SQLite", "*.db"), ("Все файлы", "*.*")],
        )

    root.destroy()
    sys.stdout.buffer.write((path or "").encode("utf-8"))


if __name__ == "__main__":
    main()
