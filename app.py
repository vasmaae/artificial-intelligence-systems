"""Локальный веб-интерфейс для анализа заявок."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from analysis import snapshot, timestamp
from store import CATEGORIES, FIELDS, advance, connect, demo_rows, initialize, insert, load_csv, validate

WEB = Path(__file__).resolve().with_name("web")
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/ui.js": ("ui.js", "text/javascript; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    def send(self, status, mime, body):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, value):
        self.send(status, "application/json; charset=utf-8", json.dumps(value, ensure_ascii=False).encode())

    def local_host(self):
        port = self.server.server_port
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def body(self, content_type):
        if self.headers.get_content_type() != content_type:
            raise ValueError(f"Ожидается тип данных {content_type}.")
        size = int(self.headers.get("Content-Length", 0))
        if not 1 <= size <= 1_048_576:
            raise ValueError("Размер запроса должен быть от 1 байта до 1 МиБ.")
        return self.rfile.read(size)

    def json_object(self):
        value = json.loads(self.body("application/json"))
        if not isinstance(value, dict):
            raise ValueError("Ожидается объект JSON.")
        return value

    def do_GET(self):
        if not self.local_host():
            self.send_json(403, {"error": "Разрешён доступ только через локальный адрес."})
        elif self.path in STATIC:
            name, mime = STATIC[self.path]
            self.send(200, mime, (WEB / name).read_bytes())
        elif self.path == "/template.csv":
            self.send(200, "text/csv; charset=utf-8", (",".join(FIELDS) + "\n").encode())
        elif self.path == "/api/tickets":
            try:
                with closing(connect(self.server.database)) as db:
                    rows = db.execute("SELECT * FROM tickets").fetchall()
            except sqlite3.OperationalError:
                self.send_json(503, {"error": "Хранилище временно недоступно. Повторите запрос."})
                return
            data = snapshot(rows, datetime.now(timezone.utc))
            self.send_json(200, {**data, "category_options": CATEGORIES})
        else:
            self.send_json(404, {"error": "Страница не найдена."})

    def do_POST(self):
        if not self.local_host():
            self.send_json(403, {"error": "Разрешён доступ только через локальный адрес."})
            return
        now = datetime.now(timezone.utc)
        try:
            with closing(connect(self.server.database)) as db:
                if self.path == "/api/tickets":
                    row = self.json_object()
                    row.update(external_id=f"WEB-{uuid4().hex}", created_at=timestamp(now),
                               status="new", resolved_at="")
                    result = insert(db, [validate(row, now)])
                    self.send_json(201, result)
                elif self.path == "/api/import":
                    rows = load_csv(self.body("text/csv"), now)
                    self.send_json(200, insert(db, rows))
                elif match := re.fullmatch(r"/api/tickets/([0-9]{1,18})/status", self.path):
                    target = self.json_object().get("status")
                    advance(db, int(match[1]), target, now)
                    self.send_json(200, {"status": target})
                else:
                    raise LookupError("Операция не найдена.")
        except (UnicodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Проверьте формат JSON."})
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except LookupError as error:
            self.send_json(404, {"error": str(error)})
        except RuntimeError as error:
            self.send_json(409, {"error": str(error)})
        except sqlite3.OperationalError:
            self.send_json(503, {"error": "Хранилище временно недоступно. Повторите запрос."})


def make_server(database, port):
    with closing(connect(database)) as db:
        initialize(db)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.database = database
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", type=Path, help="Путь к базе SQLite")
    parser.add_argument("--demo", action="store_true", help="Добавить синтетические заявки")
    args = parser.parse_args()
    database = args.db or Path("demo.sqlite3" if args.demo else "tickets.sqlite3")
    with make_server(database, args.port) as server:
        if args.demo:
            with closing(connect(database)) as db:
                result = insert(db, list(demo_rows(datetime.now(timezone.utc))))
            print(f"Демо. Добавлено {result['inserted']}, уже есть {result['skipped']}.")
        print(f"Откройте http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
