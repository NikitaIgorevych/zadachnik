# -*- coding: utf-8 -*-
"""Задачник — локальный веб-сервер: REST API + раздача статики."""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

import db as dbmod
import export as exportmod

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
BACKUP_DIR = os.path.join(BASE_DIR, "backups")
MAX_BACKUPS = 20

DEFAULT_CONFIG = {"syncDir": "", "recent": [], "lastOpened": ""}

_state = {"db": None}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                cfg.update(data)
        except Exception:
            pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


_config = load_config()


def remember_db(path):
    _config["lastOpened"] = path
    rec = [p for p in _config.get("recent", []) if p != path]
    rec.insert(0, path)
    _config["recent"] = rec[:8]
    save_config(_config)


def backup_db(path):
    if not os.path.exists(path):
        return
    try:
        os.makedirs(BACKUP_DIR, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        base = os.path.splitext(os.path.basename(path))[0]
        dest = os.path.join(BACKUP_DIR, f"{base}-{stamp}.db")
        shutil.copy2(path, dest)
        files = sorted(os.listdir(BACKUP_DIR))
        while len(files) > MAX_BACKUPS:
            old = files.pop(0)
            try:
                os.remove(os.path.join(BACKUP_DIR, old))
            except Exception:
                pass
    except Exception:
        pass


class Handler(BaseHTTPRequestHandler):
    server_version = "Zadachnik/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.address_string(), fmt % args))

    # ---- helpers ----
    def _json(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _error(self, message, status=400):
        self._json({"error": message}, status)

    def _read_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            return {}

    def _read_raw(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _upload_attachment(self, task_id, filename, data):
        if not filename:
            return self._error("Имя файла не указано", 400)
        ext = dbmod.ext_of(filename)
        if ext not in dbmod.ALLOWED_EXT:
            return self._error(f"Тип файла .{ext or '?'} не поддерживается", 400)
        if not data:
            return self._error("Файл пуст", 400)
        if len(data) > dbmod.MAX_ATTACHMENT_SIZE:
            return self._error("Файл больше 25 МБ", 413)
        mime = dbmod.MIME_MAP.get(ext, "application/octet-stream")
        try:
            att = _state["db"].add_attachment(task_id, filename, mime, data)
        except KeyError:
            return self._error("Задача не найдена", 404)
        return self._json(att, 201)

    def _serve_attachment(self, att, download):
        data = att["data"]
        disposition = "attachment" if download else "inline"
        self.send_response(200)
        self.send_header("Content-Type", att["mime"] or "application/octet-stream")
        self.send_header("Content-Disposition", f'{disposition}; filename*=UTF-8\'\'{quote(att["filename"])}')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _pick_path(self, mode):
        script = os.path.join(BASE_DIR, "picker.py")
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        try:
            proc = subprocess.run(
                [sys.executable, script, mode],
                capture_output=True,
                timeout=300,
                **kwargs,
            )
            return proc.stdout.decode("utf-8", "replace").strip()
        except Exception:
            return ""

    def _require_db(self):
        if _state["db"] is None:
            self._error("База данных не открыта", 409)
            return False
        return True

    # ---- статика ----
    def _serve_static(self, rel):
        if rel in ("", "/"):
            rel = "index.html"
        elif rel.startswith("/static/"):
            rel = rel[len("/static/"):]
        path = os.path.normpath(os.path.join(STATIC_DIR, rel.lstrip("/")))
        if not path.startswith(STATIC_DIR) or not os.path.isfile(path):
            self._error("Не найдено", 404)
            return
        if path.endswith(".css"):
            ctype = "text/css; charset=utf-8"
        elif path.endswith(".js"):
            ctype = "application/javascript; charset=utf-8"
        elif path.endswith(".svg"):
            ctype = "image/svg+xml"
        else:
            ctype = "text/html; charset=utf-8"
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- GET ----
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/" or path.startswith("/static/"):
            self._serve_static(path)
            return

        if path == "/api/config":
            self._json({
                "syncDir": _config.get("syncDir", ""),
                "recent": _config.get("recent", []),
                "lastOpened": _config.get("lastOpened", ""),
                "currentDb": _state["db"].path if _state["db"] else "",
            })
            return

        if path == "/api/dbs":
            self._json(self._list_dbs())
            return

        if path == "/api/board":
            if not self._require_db():
                return
            self._json(_state["db"].get_board())
            return

        if path == "/api/reminders":
            if not self._require_db():
                return
            due = _state["db"].due_tasks()
            overdue = [d for d in due if d["minutes"] < 0]
            soon = [d for d in due if 0 <= d["minutes"] <= 30]
            self._json({"overdue": overdue, "soon": soon, "now": dbmod.now_iso()})
            return

        if path == "/api/export":
            if not self._require_db():
                return
            filters = {k: (qs.get(k, [""])[0]) for k in ("q", "tag", "priority", "column", "status")}
            self._export_xlsx(filters)
            return

        if path.startswith("/api/tasks/"):
            seg = path[len("/api/tasks/"):].rstrip("/")
            if seg.endswith("/attachments"):
                try:
                    tid = int(seg[:-len("/attachments")])
                except ValueError:
                    return self._error("Неверный id", 400)
                if not self._require_db():
                    return
                return self._json(_state["db"].list_attachments(tid))

        if path.startswith("/api/attachments/"):
            seg = path[len("/api/attachments/"):].rstrip("/")
            if seg.endswith("/data"):
                try:
                    aid = int(seg[:-len("/data")])
                except ValueError:
                    return self._error("Неверный id", 400)
                if not self._require_db():
                    return
                att = _state["db"].get_attachment(aid)
                if not att:
                    return self._error("Вложение не найдено", 404)
                return self._serve_attachment(att, download="download" in qs)

        self._error("Неизвестный путь", 404)

    def _list_dbs(self):
        files = []
        sync_dir = _config.get("syncDir", "")
        if sync_dir and os.path.isdir(sync_dir):
            try:
                for name in sorted(os.listdir(sync_dir)):
                    if name.lower().endswith(".db"):
                        p = os.path.join(sync_dir, name)
                        st = os.stat(p)
                        files.append({
                            "name": name,
                            "path": p,
                            "size": st.st_size,
                            "mtime": st.st_mtime,
                        })
            except Exception:
                pass
        return {"syncDir": sync_dir, "files": files, "recent": _config.get("recent", [])}

    def _export_xlsx(self, filters):
        fd, tmp = tempfile.mkstemp(suffix=".xlsx")
        os.close(fd)
        try:
            exportmod.export_to_xlsx(_state["db"], filters, tmp)
        except Exception as e:
            if os.path.exists(tmp):
                os.remove(tmp)
            self._error(f"Ошибка экспорта: {e}", 500)
            return
        with open(tmp, "rb") as f:
            data = f.read()
        if os.path.exists(tmp):
            os.remove(tmp)
        self.send_response(200)
        self.send_header("Content-Type", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_header("Content-Disposition", 'attachment; filename="zadachnik.xlsx"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ---- POST ----
    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        qs = parse_qs(parsed.query)

        if path.startswith("/api/tasks/") and path.endswith("/attachments"):
            if not self._require_db():
                return
            seg = path[len("/api/tasks/"):]
            try:
                tid = int(seg[:-len("/attachments")])
            except ValueError:
                return self._error("Неверный id", 400)
            filename = (qs.get("filename", [""])[0] or "").strip()
            return self._upload_attachment(tid, filename, self._read_raw())

        if path == "/api/dirs/pick":
            return self._json({"path": self._pick_path("dir")})

        if path == "/api/dbs/pick":
            return self._json({"path": self._pick_path("file")})

        body = self._read_body()

        if path == "/api/config":
            if "syncDir" in body:
                _config["syncDir"] = str(body["syncDir"] or "").strip()
                save_config(_config)
            self._json({"syncDir": _config["syncDir"]})
            return

        if path == "/api/dbs/create":
            name = (body.get("name") or "").strip()
            sync_dir = _config.get("syncDir", "")
            if not name:
                self._error("Укажите имя базы", 400)
                return
            if not sync_dir:
                self._error("Сначала укажите папку синхронизации", 400)
                return
            safe = "".join(c for c in name if c.isalnum() or c in "-_ ()[].")
            safe = safe.strip() or "zadachnik"
            if not safe.lower().endswith(".db"):
                safe += ".db"
            path = os.path.join(sync_dir, safe)
            if os.path.exists(path):
                self._error("Файл уже существует", 400)
                return
            self._open_db(path)
            return

        if path == "/api/dbs/open":
            p = (body.get("path") or "").strip()
            if not p or not os.path.exists(p):
                self._error("Файл не найден", 400)
                return
            self._open_db(p)
            return

        if path == "/api/tasks":
            if not self._require_db():
                return
            try:
                task = _state["db"].add_task(
                    title=body.get("title"),
                    description=body.get("description"),
                    column_id=body.get("column_id"),
                    priority=body.get("priority") or "normal",
                    due=body.get("due"),
                )
                self._json(task, 201)
            except ValueError as e:
                self._error(str(e), 400)
            return

        if path == "/api/columns":
            if not self._require_db():
                return
            try:
                col = _state["db"].add_column(body.get("title"), body.get("color"))
                self._json(col, 201)
            except ValueError as e:
                self._error(str(e), 400)
            return

        self._error("Неизвестный путь", 404)

    def _open_db(self, path):
        if _state["db"]:
            try:
                _state["db"].close()
            except Exception:
                pass
        try:
            backup_db(path)
            db = dbmod.Database(path).open()
        except Exception as e:
            self._error(f"Не удалось открыть базу: {e}", 500)
            return
        _state["db"] = db
        remember_db(path)
        self._json(db.get_board())

    # ---- PATCH ----
    def do_PATCH(self):
        path = urlparse(self.path).path.rstrip("/")
        body = self._read_body()

        if path.startswith("/api/tasks/"):
            if not self._require_db():
                return
            try:
                tid = int(path.rsplit("/", 1)[1])
            except ValueError:
                return self._error("Неверный id", 400)
            try:
                return self._json(_state["db"].update_task(tid, body))
            except KeyError:
                return self._error("Задача не найдена", 404)
            except ValueError as e:
                return self._error(str(e), 400)

        if path.startswith("/api/columns/"):
            if not self._require_db():
                return
            seg = path[len("/api/columns/"):]
            if seg.endswith("/move"):
                try:
                    cid = int(seg[:-len("/move")])
                except ValueError:
                    return self._error("Неверный id", 400)
                direction = body.get("direction") or "right"
                try:
                    return self._json(_state["db"].move_column(cid, direction))
                except KeyError:
                    return self._error("Колонка не найдена", 404)
            try:
                cid = int(seg)
            except ValueError:
                return self._error("Неверный id", 400)
            try:
                return self._json(_state["db"].update_column(cid, body.get("title"), body.get("color")))
            except KeyError:
                return self._error("Колонка не найдена", 404)
            except ValueError as e:
                return self._error(str(e), 400)

        return self._error("Неизвестный путь", 404)

    # ---- DELETE ----
    def do_DELETE(self):
        path = urlparse(self.path).path.rstrip("/")

        if path.startswith("/api/tasks/"):
            if not self._require_db():
                return
            try:
                tid = int(path.rsplit("/", 1)[1])
            except ValueError:
                return self._error("Неверный id", 400)
            _state["db"].delete_task(tid)
            return self._json({"ok": True})

        if path.startswith("/api/columns/"):
            if not self._require_db():
                return
            try:
                cid = int(path.rsplit("/", 1)[1])
            except ValueError:
                return self._error("Неверный id", 400)
            try:
                return self._json(_state["db"].delete_column(cid))
            except ValueError as e:
                return self._error(str(e), 400)

        if path.startswith("/api/attachments/"):
            if not self._require_db():
                return
            seg = path[len("/api/attachments/"):]
            try:
                aid = int(seg)
            except ValueError:
                return self._error("Неверный id", 400)
            _state["db"].delete_attachment(aid)
            return self._json({"ok": True})

        return self._error("Неизвестный путь", 404)


def main():
    ap = argparse.ArgumentParser(description="Задачник — локальный сервер")
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--open", action="store_true", help="открыть браузер после старта")
    args = ap.parse_args()

    url = f"http://{args.host}:{args.port}/"
    try:
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        print(f"Не удалось запустить сервер на {args.host}:{args.port}: {e}")
        print("Возможно, задачник уже запущен — открываю интерфейс.")
        if args.open:
            webbrowser.open(url)
        return 0

    print(f"Задачник запущен: {url}")
    print("Закройте это окно, чтобы остановить приложение.")
    if args.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        if _state["db"]:
            _state["db"].close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
