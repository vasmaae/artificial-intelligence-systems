import csv
import io
import json
import threading
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from analysis import evaluate, infer, membership, snapshot, timestamp
from app import make_server
from store import FIELDS, connect, demo_rows, insert

NOW = datetime(2026, 11, 10, 12, tzinfo=timezone.utc)


def csv_body(*rows):
    stream = io.StringIO()
    csv.writer(stream).writerows([FIELDS, *rows])
    return stream.getvalue().encode("utf-8-sig")


class AnalysisTest(unittest.TestCase):
    def test_membership(self):
        self.assertEqual(membership(0), (1, 0, 0))
        self.assertEqual(membership(0.5), (0, 1, 0))
        self.assertEqual(membership(1.25), (0, 0, 1))
        self.assertEqual(membership(0.25), (0.5, 0.5, 0))

    def test_fuzzy_result_and_explanation(self):
        result = infer(9, 8, .875)
        self.assertEqual((result["score"], result["priority"]), (83.4, "Критический"))
        self.assertAlmostEqual(result["rules"][0]["weight"], .36)
        self.assertAlmostEqual(sum(rule["weight"] for rule in result["rules"]), 1)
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
        row.update(status="resolved", resolved_at=timestamp(deadline))
        first = evaluate(row, NOW)
        self.assertEqual(first["sla"], "met")
        self.assertEqual(first, evaluate(row, NOW + timedelta(days=7)))

    def test_demo_snapshot(self):
        rows = [dict(zip(("id", *FIELDS), (i, *row))) for i, row in enumerate(demo_rows(NOW), 1)]
        result = snapshot(rows, NOW)
        self.assertEqual(len(result["days"]), 14)
        self.assertEqual(sum(day["arrived"] for day in result["days"]), 40)
        self.assertEqual(sum(day["resolved"] for day in result["days"]), 30)
        self.assertEqual(result["metrics"], dict(active=10, critical=2, risk=3, overdue=1, resolved=30, met=24))
        self.assertEqual(result["tickets"][0]["external_id"], "DEMO-001")


class HttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.path = Path(cls.temp.name) / "test.sqlite3"
        cls.server = make_server(cls.path, 0)
        cls.addClassCleanup(cls.server.server_close)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.thread.join)
        cls.addClassCleanup(cls.server.shutdown)

    def setUp(self):
        with closing(connect(self.path)) as db, db:
            db.execute("DELETE FROM tickets")

    def send(self, path, body=None, content_type="application/json"):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        url = f"http://127.0.0.1:{self.server.server_port}{path}"
        req = Request(url, data=body, headers={"Content-Type": content_type})
        try:
            with urlopen(req, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_create_validate_and_finish(self):
        ticket = {"title": "Проверка VPN", "category": "Сеть", "impact": 8, "urgency": 9, "sla_hours": 4}
        self.assertEqual(self.send("/api/tickets", {**ticket, "impact": True})[0], 400)
        self.assertEqual(self.send("/api/tickets", ticket)[0], 201)
        status, data = self.send("/api/tickets")
        self.assertEqual(status, 200)
        saved, = data["tickets"]
        self.assertEqual(saved["title"], ticket["title"])
        self.assertEqual(saved["status"], "new")
        url = f"/api/tickets/{saved['id']}/status"
        self.assertEqual(self.send(url, {"status": "resolved"})[0], 409)
        self.assertEqual(self.send(url, {"status": "in_progress"})[0], 200)
        self.assertEqual(self.send(url, {"status": "in_progress"})[0], 409)
        self.assertEqual(self.send(url, {"status": "resolved"})[0], 200)
        _, data = self.send("/api/tickets")
        self.assertEqual(data["metrics"]["active"], 0)
        self.assertEqual(data["metrics"]["met"], 1)
        self.assertIsNotNone(data["tickets"][0]["resolved_at"])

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
        rows = list(demo_rows(NOW))
        with closing(connect(self.path)) as db:
            self.assertEqual(insert(db, rows), {"inserted": 40, "skipped": 0})
            with db:
                db.execute("UPDATE tickets SET status = 'in_progress' WHERE external_id = 'DEMO-001'")
            self.assertEqual(insert(db, rows), {"inserted": 0, "skipped": 40})
            row = db.execute("SELECT status FROM tickets WHERE external_id = 'DEMO-001'").fetchone()
            self.assertEqual(row["status"], "in_progress")


if __name__ == "__main__":
    unittest.main()
