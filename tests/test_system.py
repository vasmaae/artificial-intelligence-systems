import csv
import io
import json
import os
import sqlite3
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from psycopg import sql
from psycopg.conninfo import make_conninfo

from it_queue.analysis import evaluate, infer, membership, parse_time, snapshot, timestamp
from it_queue.app import make_server
from it_queue.experiment import Job, run_experiment, simulate
from it_queue.forecast import ForecastModel, TicketState, add_forecasts, comparison_results, queue_features
from it_queue.migrate_sqlite import read_legacy
from it_queue.seed_demo import seed_demo
from it_queue.store import FIELDS, connect, demo_rows, insert

NOW = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)


def csv_body(*rows):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(FIELDS)
    writer.writerows([timestamp(value) if isinstance(value, datetime) else value for value in row] for row in rows)
    return stream.getvalue().encode("utf-8-sig")


class AnalysisTest(unittest.TestCase):
    def test_forecast_probability_applies_saved_scaling_and_weights(self):
        model = ForecastModel(mean=(10, 1), scale=(2, 0.5), coefficients=(1, 2), intercept=0.5)
        self.assertAlmostEqual(model.probability((12, 1.5)), 0.9706877692486436)
        self.assertEqual(model.probability((-100000, 1)), 0)
        self.assertEqual(model.probability((100000, 1)), 1)

    def test_membership(self):
        self.assertEqual(membership(0), (1, 0, 0))
        self.assertEqual(membership(0.5), (0, 1, 0))
        self.assertEqual(membership(1.25), (0, 0, 1))

    def test_experimental_weights_change_scores_and_thresholds_change_labels(self):
        baseline = infer(10, 0, 0)
        weighted = infer(10, 0, 0, weights=(23, 12, 5))
        critical = infer(10, 10, 0)
        stricter = infer(10, 10, 0, thresholds=(45, 65, 90))
        self.assertEqual((baseline["score"], baseline["priority"]), (45, "Средний"))
        self.assertEqual(weighted["score"], 56)
        self.assertEqual((critical["score"], critical["priority"]), (85, "Критический"))
        self.assertEqual((stricter["score"], stricter["priority"]), (85, "Высокий"))
        self.assertEqual(membership(0.25), (0.5, 0.5, 0))

    def test_fuzzy_result_and_explanation(self):
        result = infer(9, 8, .875)
        self.assertEqual((result["score"], result["priority"]), (83.4, "Критический"))
        self.assertAlmostEqual(result["rules"][0]["weight"], .36)
        self.assertAlmostEqual(sum(rule["weight"] for rule in result["rules"]), 1)
        self.assertAlmostEqual(result["memberships"][0][2], .8)
        self.assertEqual(infer(0, 0, 0)["score"], 10)
        self.assertEqual(infer(10, 10, 1)["score"], 100)

    def test_priority_is_monotone_in_each_input(self):
        for impact in range(11):
            for urgency in range(11):
                scores = [infer(impact, urgency, age / 20)["score"] for age in range(21)]
                self.assertEqual(scores, sorted(scores))
                if impact < 10:
                    self.assertLessEqual(infer(impact, urgency, .6)["score"], infer(impact + 1, urgency, .6)["score"])
                if urgency < 10:
                    self.assertLessEqual(infer(impact, urgency, .6)["score"], infer(impact, urgency + 1, .6)["score"])

    def test_sla_boundary_and_closed_priority(self):
        row = dict(zip(FIELDS, next(demo_rows(NOW))))
        deadline = NOW - timedelta(hours=1)
        self.assertEqual(evaluate(row, deadline)["sla"], "risk")
        self.assertEqual(evaluate(row, deadline + timedelta(seconds=1))["sla"], "overdue")
        row.update(status="resolved", resolved_at=deadline)
        first = evaluate(row, NOW)
        self.assertEqual(first["sla"], "met")
        self.assertEqual(first, evaluate(row, NOW + timedelta(days=7)))

    def test_demo_snapshot(self):
        rows = [dict(zip(("id", *FIELDS), (i, *row))) for i, row in enumerate(demo_rows(NOW), 1)]
        result = snapshot(rows, NOW)
        self.assertEqual(len(result["days"]), 14)
        self.assertEqual(sum(day["arrived"] for day in result["days"]), 40)
        self.assertEqual(sum(day["resolved"] for day in result["days"]), 30)
        self.assertEqual(sum(day["met"] for day in result["days"]), 24)
        self.assertTrue(all(0 <= day["met"] <= day["resolved"] for day in result["days"]))
        self.assertEqual(result["metrics"], dict(active=10, critical=2, risk=3, overdue=1, resolved=30, met=24))
        self.assertEqual(result["tickets"][0]["external_id"], "DEMO-001")

    def test_forecast_uses_queue_and_only_open_tickets_before_deadline(self):
        queued = TicketState(1, 5, 7, 30, 0.5, 68, False)
        busy = TicketState(2, 10, 10, 30, 0.5, 90, True)
        expired = TicketState(3, 9, 9, -1, 1.1, 85, False)
        inputs = queue_features([queued, busy, expired])
        self.assertEqual(set(inputs), {1, 2})
        self.assertEqual(inputs[1].waiting_others, 1)
        self.assertEqual(inputs[1].higher_priority_waiting, 1)
        self.assertEqual(inputs[2].waiting_others, 2)
        self.assertEqual(inputs[2].higher_priority_waiting, 0)

        rows = [dict(zip(("id", *FIELDS), (i, *row))) for i, row in enumerate(demo_rows(NOW), 1)]
        data = add_forecasts(snapshot(rows, NOW), NOW)
        self.assertEqual(sum("sla_forecast" in ticket for ticket in data["tickets"]), 9)
        ranked = {ticket["external_id"]: ticket for ticket in data["tickets"]}
        original = ranked["DEMO-002"]["sla_forecast"]
        reduced = [row for row in rows if row["status"] != "new"]
        reduced_data = add_forecasts(snapshot(reduced, NOW), NOW)
        reduced_forecast = next(ticket["sla_forecast"] for ticket in reduced_data["tickets"]
                                if ticket["external_id"] == "DEMO-002")
        self.assertGreater(original["waiting_others"], reduced_forecast["waiting_others"])
        self.assertGreater(original["probability"], reduced_forecast["probability"])


class ExperimentTest(unittest.TestCase):
    def test_policies_choose_from_waiting_jobs_without_preemption(self):
        jobs = [Job(0, 0, 5, 5, 80, 20), Job(1, 1, 2, 2, 100, 10),
                Job(2, 2, 9, 9, 60, 10), Job(3, 3, 3, 3, 25, 10), Job(4, 70, 5, 5, 90, 10)]
        expected = {"fifo": [0, 1, 2, 3, 4], "deadline": [0, 3, 2, 1, 4], "sugeno": [0, 2, 3, 1, 4]}
        for policy, order in expected.items():
            with self.subTest(policy=policy):
                records = list(simulate(jobs, policy))
                self.assertEqual([job.id for job, _, _ in records], order)
                self.assertEqual([(begun, finished) for _, begun, finished in records],
                                 [(0, 20), (20, 30), (30, 40), (40, 50), (70, 80)])

    def test_offline_experiment_keeps_reproducible_results(self):
        payload = comparison_results()
        self.assertEqual({key: value for key, value in payload.items() if key != "forecast"}, run_experiment())
        peak = payload["scenarios"]["peak"]["results"]
        self.assertEqual({name: row["high_count"] for name, row in peak.items()},
                         {"fifo": 243, "deadline": 243, "sugeno": 243})
        self.assertEqual({name: row["high_met"] for name, row in peak.items()},
                         {"fifo": 49, "deadline": 121, "sugeno": 230})
        peak_forecast = payload["forecast"]["results"]["peak"]
        self.assertEqual(peak_forecast["model"], {"tickets": 400, "late": 183, "detected": 183,
                                                  "false_alerts": 42, "mean_lead_minutes": 336.0})


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Укажите TEST_DATABASE_URL для тестов PostgreSQL.")
class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        conninfo = os.environ["TEST_DATABASE_URL"]
        schema_name = f"test_{uuid4().hex}"
        schema = sql.Identifier(schema_name)
        with connect(conninfo) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(schema))

        def remove_test_schema():
            with connect(conninfo) as db:
                db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(schema))

        cls.addClassCleanup(remove_test_schema)
        cls.database = make_conninfo(conninfo, options=f"-csearch_path={schema_name}")
        cls.server = make_server(cls.database, 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        with connect(self.database) as db:
            db.execute("DELETE FROM tickets")

    def send(self, path, body=None, content_type="application/json", method=None):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        req = Request(url, data=body, headers={"Content-Type": content_type}, method=method)
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_ticket_pages_preserve_full_queue_metrics_and_forecast(self):
        demo = demo_rows(datetime.now(timezone.utc))
        self.assertEqual(self.send("/api/import", csv_body(*demo), "text/csv")[0], 200)
        status, first = self.send("/api/tickets")
        self.assertEqual(status, 200)
        self.assertEqual(first["pagination"], {"page": 1, "page_size": 10, "pages": 4, "total": 40})
        self.assertEqual(len(first["tickets"]), 10)
        _, second = self.send("/api/tickets?page=2")
        self.assertTrue({t["id"] for t in first["tickets"]}.isdisjoint(t["id"] for t in second["tickets"]))
        for key in ("metrics", "days", "categories", "priority_counts", "forecast_counts"):
            self.assertEqual(second[key], first[key])
        self.assertEqual(sum(first["priority_counts"].values()), 10)
        self.assertEqual(sum(first["forecast_counts"]), 9)

        params = urlencode({"status": "in_progress", "query": "demo-002", "category": "Сервисы", "page_size": 1})
        _, filtered = self.send(f"/api/tickets?{params}")
        ticket, = filtered["tickets"]
        self.assertEqual(ticket["external_id"], "DEMO-002")
        self.assertEqual(filtered["pagination"]["total"], 1)
        self.assertEqual(ticket["sla_forecast"]["waiting_others"], 5)
        self.assertEqual(filtered["priority_counts"], first["priority_counts"])
        for query in ("page=0", "page_size=101", "page=1&page=2", "view=board&resolved_page=bad"):
            self.assertEqual(self.send(f"/api/tickets?{query}")[0], 400)

    def test_board_pages_focus_and_clamp_after_delete(self):
        demo = demo_rows(datetime.now(timezone.utc))
        self.assertEqual(self.send("/api/import", csv_body(*demo), "text/csv")[0], 200)
        _, board = self.send("/api/tickets?view=board&resolved_page=6")
        self.assertNotIn("tickets", board)
        columns = board["columns"]
        for status, column in columns.items():
            self.assertEqual(len(column["tickets"]), 5)
            self.assertTrue(all(ticket["status"] == status for ticket in column["tickets"]))
        self.assertEqual(columns["new"]["pagination"]["page"], 1)
        self.assertEqual(columns["resolved"]["pagination"], {"page": 6, "page_size": 5, "pages": 6, "total": 30})
        target = columns["resolved"]["tickets"][-1]
        _, focused = self.send(f"/api/tickets?view=board&focus={target['external_id']}")
        self.assertEqual(focused["columns"]["resolved"]["pagination"]["page"], 6)
        _, excluded = self.send(f"/api/tickets?status=active&focus={target['external_id']}")
        self.assertEqual(excluded["focused_ticket"]["id"], target["id"])
        self.assertTrue(all(ticket["status"] != "resolved" for ticket in excluded["tickets"]))
        for ticket in columns["resolved"]["tickets"]:
            self.assertEqual(self.send(f"/api/tickets/{ticket['id']}", method="DELETE")[0], 200)
        _, board = self.send("/api/tickets?view=board&resolved_page=6")
        self.assertEqual(board["columns"]["resolved"]["pagination"], {"page": 5, "page_size": 5, "pages": 5, "total": 25})
        _, empty = self.send("/api/tickets?query=no-such-ticket&page=3")
        self.assertEqual(empty["tickets"], [])
        self.assertEqual(empty["pagination"], {"page": 1, "page_size": 10, "pages": 1, "total": 0})

    def test_create_validate_and_finish(self):
        ticket = {"title": "Проверка VPN", "category": "Сеть", "impact": 8, "urgency": 9, "sla_hours": 4}
        self.assertEqual(self.send("/api/tickets", {**ticket, "impact": True})[0], 400)
        before = datetime.now(timezone.utc).replace(microsecond=0)
        status, created = self.send("/api/tickets", ticket)
        self.assertEqual(status, 201)
        status, data = self.send("/api/tickets")
        self.assertEqual(status, 200)
        saved, = data["tickets"]
        self.assertEqual(saved["external_id"], created["external_id"])
        self.assertEqual(saved["title"], ticket["title"])
        self.assertEqual(saved["status"], "new")
        created_at = parse_time(saved["created_at"])
        self.assertLessEqual(before, created_at)
        self.assertLessEqual(created_at, datetime.now(timezone.utc))
        self.assertEqual(parse_time(saved["deadline"]), created_at + timedelta(hours=4))
        self.assertEqual(saved["sla_forecast"]["waiting_others"], 0)
        url = f"/api/tickets/{saved['id']}/status"
        self.assertEqual(self.send(url, {"status": "resolved"})[0], 409)
        self.assertEqual(self.send(url, {"status": "in_progress"})[0], 200)
        self.assertEqual(self.send(url, {"status": "in_progress"})[0], 409)
        self.assertEqual(self.send(url, {"status": "resolved"})[0], 200)
        _, data = self.send("/api/tickets")
        self.assertEqual(data["metrics"]["active"], 0)
        self.assertEqual(data["metrics"]["met"], 1)
        self.assertIsNotNone(data["tickets"][0]["resolved_at"])
        self.assertNotIn("sla_forecast", data["tickets"][0])

    def test_closed_ticket_returns_to_work_and_to_new(self):
        row = {"title": "Повторная обработка", "category": "Сеть", "impact": 5, "urgency": 5, "sla_hours": 4}
        self.assertEqual(self.send("/api/tickets", row)[0], 201)
        original, = self.send("/api/tickets")[1]["tickets"]
        url = f"/api/tickets/{original['id']}/status"
        for source, target in (("new", "in_progress"), ("in_progress", "resolved")):
            self.assertEqual(self.send(url, {"from_status": source, "status": target})[0], 200)
        self.assertEqual(self.send(url, {"from_status": "new", "status": "in_progress"})[0], 409)
        self.assertEqual(self.send(url, {"status": "new"})[0], 409)
        self.assertEqual(self.send(url, {"from_status": "resolved", "status": "in_progress"})[0], 200)
        data = self.send("/api/tickets")[1]
        reopened, = data["tickets"]
        self.assertEqual(reopened["status"], "in_progress")
        self.assertIsNone(reopened["resolved_at"])
        self.assertEqual(reopened["deadline"], original["deadline"])
        self.assertEqual(data["metrics"]["resolved"], 0)
        self.assertEqual(sum(day["resolved"] for day in data["days"]), 0)
        self.assertEqual(self.send(url, {"from_status": "in_progress", "status": "new"})[0], 200)
        self.assertEqual(self.send("/api/tickets")[1]["tickets"][0]["status"], "new")

    def test_edit_preserves_dates_and_status_and_recalculates(self):
        _, row = list(demo_rows(datetime.now(timezone.utc)))[:2]
        self.assertEqual(self.send("/api/import", csv_body(row), "text/csv")[0], 200)
        original, = self.send("/api/tickets")[1]["tickets"]
        item = f"/api/tickets/{original['id']}"
        self.assertEqual(self.send(item, {"title": "Другое", "impact": 11}, method="PATCH")[0], 400)
        self.assertEqual(self.send(item, {"status": "resolved"}, method="PATCH")[0], 400)
        after_invalid, = self.send("/api/tickets")[1]["tickets"]
        self.assertEqual(after_invalid["title"], original["title"])

        changes = {"title": "Уточнённая тема", "category": "Сеть", "impact": 4, "sla_hours": 24}
        self.assertEqual(self.send(item, changes, method="PATCH"), (200, {"updated": original["id"]}))
        edited, = self.send("/api/tickets")[1]["tickets"]
        self.assertEqual({key: edited[key] for key in changes}, changes)
        for key in ("created_at", "resolved_at", "status", "external_id", "urgency"):
            self.assertEqual(edited[key], original[key])
        self.assertEqual(parse_time(edited["deadline"]), parse_time(original["created_at"]) + timedelta(hours=24))
        self.assertLess(edited["score"], original["score"])
        self.assertLess(edited["sla_forecast"]["probability"], original["sla_forecast"]["probability"])

    def test_delete_removes_closed_ticket_from_statistics(self):
        now = datetime.now(timezone.utc)
        row = ("CLOSED-001", now - timedelta(hours=2), "Закрытая заявка", "Сеть", 8, 6, 4,
               "resolved", now - timedelta(hours=1))
        self.assertEqual(self.send("/api/import", csv_body(row), "text/csv")[0], 200)
        data = self.send("/api/tickets")[1]
        ticket, = data["tickets"]
        self.assertEqual(data["metrics"]["met"], 1)
        self.assertEqual(sum(day["met"] for day in data["days"]), 1)

        item = f"/api/tickets/{ticket['id']}"
        self.assertEqual(self.send(item, method="DELETE"), (200, {"deleted": ticket["id"]}))
        self.assertEqual(self.send(item, method="DELETE")[0], 404)
        self.assertEqual(self.send(item, {"title": "Уточнение"}, method="PATCH")[0], 404)
        data = self.send("/api/tickets")[1]
        self.assertEqual(data["tickets"], [])
        self.assertEqual(data["metrics"]["resolved"], 0)
        self.assertEqual(sum(day["met"] for day in data["days"]), 0)

    def test_backend_only_serves_api(self):
        self.assertEqual(self.send("/")[0], 404)
        self.assertEqual(self.send("/api/experiment")[0], 404)
        self.assertEqual(self.send("/api/healthz"), (200, {"status": "ok"}))
        url = f"http://127.0.0.1:{self.server.server_port}/api/template.csv"
        with urlopen(url, timeout=5) as response:
            self.assertEqual(response.headers.get_content_type(), "text/csv")
            self.assertEqual(response.read().decode(), ",".join(FIELDS) + "\n")

    def test_openapi_documents_the_local_api(self):
        status, spec = self.send("/api/openapi.json")
        self.assertEqual(status, 200)
        self.assertEqual(spec["servers"], [{"url": "/api"}])
        self.assertEqual(set(spec["paths"]), {
            "/tickets", "/tickets/{id}", "/tickets/{id}/status", "/template.csv", "/import", "/healthz",
        })
        listing = spec["paths"]["/tickets"]["get"]
        self.assertEqual({field["name"] for field in listing["parameters"]}, {
            "view", "page", "new_page", "in_progress_page", "resolved_page",
            "page_size", "status", "category", "priority", "sla", "query", "focus",
        })
        template = spec["paths"]["/template.csv"]["get"]["responses"]["200"]["content"]["text/csv"]
        self.assertEqual(template["example"], ",".join(FIELDS) + "\n")

    def test_import_atomic_and_idempotent(self):
        row, second = list(demo_rows(datetime.now(timezone.utc)))[:2]
        wrong = (*second[:4], 11, *second[5:])
        status, payload = self.send("/api/import", csv_body(row, wrong), "text/csv")
        self.assertEqual(status, 400)
        self.assertIn("Строка 3", payload["error"])
        self.assertEqual(self.send("/api/tickets")[1]["tickets"], [])
        self.assertEqual(self.send("/api/import", csv_body(row, second), "text/csv"),
                         (200, {"inserted": 2, "skipped": 0}))
        self.assertEqual(self.send("/api/import", csv_body(row, second), "text/csv"),
                         (200, {"inserted": 0, "skipped": 2}))

    def test_demo_seed_preserves_existing_status(self):
        self.assertEqual(seed_demo(self.database, NOW), {"inserted": 40, "skipped": 0})
        with connect(self.database) as db:
            db.execute("UPDATE tickets SET status = 'in_progress' WHERE external_id = 'DEMO-001'")
        self.assertEqual(seed_demo(self.database, NOW + timedelta(days=1)), {"inserted": 0, "skipped": 40})
        with connect(self.database) as db:
            row = db.execute("SELECT status, created_at FROM tickets WHERE external_id = 'DEMO-001'").fetchone()
        self.assertEqual(row, {"status": "in_progress", "created_at": NOW - timedelta(hours=5)})

    def test_migrate_legacy_rows_with_dates_and_statuses(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "legacy.sqlite3"
            legacy = sqlite3.connect(path)
            try:
                row = next(row for row in demo_rows(NOW) if row[-2] == "resolved")
                cells = [timestamp(value) if isinstance(value, datetime) else value for value in row]
                with legacy:
                    legacy.execute(f"CREATE TABLE tickets (id INTEGER PRIMARY KEY, {', '.join(FIELDS)})")
                    legacy.execute(f"INSERT INTO tickets ({', '.join(FIELDS)}) VALUES ({', '.join('?' for _ in FIELDS)})",
                                   cells)
            finally:
                legacy.close()
            before = path.read_bytes()
            with connect(self.database) as db:
                self.assertEqual(insert(db, read_legacy(path, NOW)), {"inserted": 1, "skipped": 0})
                self.assertEqual(insert(db, read_legacy(path, NOW)), {"inserted": 0, "skipped": 1})
                saved = db.execute("SELECT * FROM tickets").fetchone()
                self.assertEqual(tuple(saved[key] for key in FIELDS), row)
            self.assertEqual(path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
