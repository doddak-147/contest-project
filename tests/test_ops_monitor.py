from datetime import datetime, timedelta
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import httpx

from backend.database import make_engine, session_factory
from backend.domain import KST
from backend.migrations import upgrade_schema
from backend.models import CollectionRun
from backend.ops_monitor import monitor_once, operation_status, record_backup_outcome


class OperationsMonitorTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.backups = Path(directory.name)
        engine = make_engine("sqlite:///:memory:")
        self.addCleanup(engine.dispose)
        upgrade_schema(engine)
        self.db = session_factory(engine)()
        self.addCleanup(self.db.close)
        self.start = datetime(2026, 12, 1, 12, tzinfo=KST)

    def test_grace_period_and_activation_baseline(self):
        monitor_once(self.db, self.backups, "", now=self.start)
        next_day = self.start.replace(hour=9, minute=30) + timedelta(days=1)
        record_backup_outcome(self.backups, "success", at=next_day.isoformat())
        status = operation_status(self.db, self.backups, now=next_day)
        self.assertEqual(status["collection"]["status"], "waiting")
        self.assertEqual(status["backup"]["status"], "overdue")
        self.assertEqual(operation_status(self.db, self.backups, now=next_day + timedelta(minutes=15))
                         ["collection"]["status"], "overdue")
        record_backup_outcome(self.backups, "partial", "외부 복사 실패", at=next_day.isoformat(), scheduled=True)
        self.assertEqual(operation_status(self.db, self.backups, now=next_day)["backup"]["status"], "partial")

    def test_failures_are_retried_and_delivered_once_without_private_details(self):
        now = self.start + timedelta(minutes=1)
        record_backup_outcome(self.backups, "failed", "private path", at=now.isoformat())
        self.db.add(CollectionRun(id="test", trigger="scheduled", status="failed", requested_sources=[],
                                  started_at=now.isoformat(), finished_at=now.isoformat(), summary={}, error="private log"))
        self.db.commit()
        url = "https://alerts.example/endpoint"
        with patch("backend.ops_monitor.httpx.post", side_effect=httpx.ConnectError("network")):
            with self.assertRaisesRegex(RuntimeError, "웹훅 전송 실패"):
                monitor_once(self.db, self.backups, url, now=now)
        with patch("backend.ops_monitor.httpx.post", return_value=httpx.Response(200, request=httpx.Request("POST", url))) as post:
            self.assertEqual(monitor_once(self.db, self.backups, url, now=now)["notified"], 2)
            self.assertEqual(monitor_once(self.db, self.backups, url, now=now)["notified"], 0)
            post.assert_called_once()
            self.assertNotIn("private", str(post.call_args.kwargs["json"]))
