"""HTTP API диспетчерской IT-отдела."""

import argparse
import json
import os
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

from psycopg import OperationalError

from .analysis import snapshot, timestamp
from .forecast import add_forecasts, load_forecast_model
from .pagination import queue_options, ticket_pages
from .store import (
    CATEGORIES, FIELDS, advance, connect, delete_ticket, initialize, insert, load_csv, update_ticket, validate,
)

TICKET_ROUTE = re.compile(r"/api/tickets/([0-9]{1,19})(/status)?")
OPENAPI = Path(__file__).with_name("openapi.json").read_bytes()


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
        path, _, query = self.path.partition("?")
        if not self.local_host():
            self.send_json(403, {"error": "Разрешён доступ только через локальный адрес."})
        elif path == "/api/openapi.json":
            self.send(200, "application/json; charset=utf-8", OPENAPI)
        elif path == "/api/template.csv":
            self.send(200, "text/csv; charset=utf-8", (",".join(FIELDS) + "\n").encode())
        elif path in ("/api/tickets", "/api/healthz"):
            try:
                options = queue_options(query) if path == "/api/tickets" else {}
                with connect(self.server.database) as db:
                    if path == "/api/healthz":
                        db.execute("SELECT 1 FROM tickets LIMIT 0")
                        self.send_json(200, {"status": "ok"})
                        return
                    rows = db.execute("SELECT * FROM tickets").fetchall()
            except ValueError as error:
                self.send_json(400, {"error": str(error)})
                return
            except OperationalError:
                self.send_json(503, {"error": "Хранилище временно недоступно. Повторите запрос."})
                return
            now = datetime.now(timezone.utc).replace(microsecond=0)
            data = add_forecasts(snapshot(rows, now), now)
            pages = ticket_pages(data.pop("tickets"), options)
            self.send_json(200, {**data, **pages, "category_options": CATEGORIES})
        else:
            self.send_json(404, {"error": "Страница не найдена."})

    def do_POST(self):
        self.write_request()

    def do_PATCH(self):
        self.write_request()

    def do_DELETE(self):
        self.write_request()

    def write_request(self):
        if not self.local_host():
            self.send_json(403, {"error": "Разрешён доступ только через локальный адрес."})
            return
        now = datetime.now(timezone.utc).replace(microsecond=0)
        try:
            with connect(self.server.database) as db:
                if self.command == "POST" and self.path == "/api/tickets":
                    row = self.json_object()
                    row.update(external_id=f"WEB-{uuid4().hex}", created_at=timestamp(now),
                               status="new", resolved_at="")
                    result = insert(db, [validate(row, now)])
                    self.send_json(201, {**result, "external_id": row["external_id"]})
                elif self.command == "POST" and self.path == "/api/import":
                    rows = load_csv(self.body("text/csv"), now)
                    self.send_json(200, insert(db, rows))
                else:
                    self.change_ticket(db, now)
        except (UnicodeError, json.JSONDecodeError):
            self.send_json(400, {"error": "Проверьте формат JSON."})
        except ValueError as error:
            self.send_json(400, {"error": str(error)})
        except LookupError as error:
            self.send_json(404, {"error": str(error)})
        except RuntimeError as error:
            self.send_json(409, {"error": str(error)})
        except OperationalError:
            self.send_json(503, {"error": "Хранилище временно недоступно. Повторите запрос."})

    def change_ticket(self, db, now):
        route = TICKET_ROUTE.fullmatch(self.path)
        if not route:
            raise LookupError("Операция не найдена.")
        ticket_id = int(route[1])
        if not 1 <= ticket_id < 2**63:
            raise LookupError("Заявка не найдена.")
        match self.command, route[2]:
            case "POST", "/status":
                change = self.json_object()
                target = change.get("status")
                advance(db, ticket_id, target, now, source=change.get("from_status"))
                self.send_json(200, {"status": target})
            case "PATCH", None:
                update_ticket(db, ticket_id, self.json_object())
                self.send_json(200, {"updated": ticket_id})
            case "DELETE", None:
                delete_ticket(db, ticket_id)
                self.send_json(200, {"deleted": ticket_id})
            case _:
                raise LookupError("Операция не найдена.")


def make_server(database, port, host="127.0.0.1"):
    with connect(database) as db:
        initialize(db)
    load_forecast_model()
    server = ThreadingHTTPServer((host, port), Handler)
    server.database = database
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=os.getenv("IT_QUEUE_PORT", "8000"))
    parser.add_argument("--host", default=os.getenv("IT_QUEUE_HOST", "127.0.0.1"))
    args = parser.parse_args()
    database = os.getenv("DATABASE_URL", "")
    with make_server(database, args.port, args.host) as server:
        print(f"API слушает {args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
