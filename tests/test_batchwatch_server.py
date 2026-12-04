import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from backend.batchwatch_server import tick
from backend.operations import COLLECTORS, guarded_collection


class BatchWatchDeliveryTests(unittest.TestCase):
    def test_only_acknowledges_after_delivery_and_reuses_the_outbox_id(self):
        outbox = [{"id": "source-run:opened", "source": "위비티"}]
        status = {"checks": {"systemd": {"checked_at": 100}}}
        with patch("backend.batchwatch_server.request", side_effect=[status, outbox]) as request, \
             patch("backend.batchwatch_server.post_webhook", side_effect=RuntimeError("network")):
            with self.assertRaises(RuntimeError):
                tick(object(), collection_enabled=True, webhook_url="https://hook.example/")
            self.assertEqual(request.call_count, 2)

        with patch("backend.batchwatch_server.request", side_effect=[status, outbox, {}]) as request, \
             patch("backend.batchwatch_server.post_webhook") as send:
            self.assertEqual(tick(object(), collection_enabled=True, webhook_url="https://hook.example/")["delivered"], 1)
            self.assertEqual(send.call_args.kwargs["key"], outbox[0]["id"])
            self.assertEqual(request.call_args.args[-1], {"id": outbox[0]["id"]})

    def test_timer_does_not_poll_or_ack_without_a_webhook_destination(self):
        with patch("backend.batchwatch_server.request", return_value={"checks": {"systemd": {"checked_at": 100}}}) as request:
            self.assertEqual(tick(object(), collection_enabled=False)["delivered"], 0)
            request.assert_called_once()


class BatchWatchCollectionTests(unittest.TestCase):
    def test_observation_keeps_collecting_when_telemetry_is_unreachable(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch("backend.operations.send_collection", side_effect=RuntimeError("offline")), \
             patch("backend.operations.scrape_collection") as scrape, \
             patch("backend.operations.finish_event", return_value={"phase": "complete"}), \
             patch("backend.operations.read_snapshot", return_value=([{"id": "one"}], [], {})), \
             patch("backend.operations.ingest_snapshot") as ingest:
            guarded_collection(MagicMock(), Path(directory), "run", list(COLLECTORS), 5, "observe")
            scrape.assert_called_once()
            ingest.assert_called_once()

    def test_enforcement_holds_the_database_when_review_fails(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch("backend.operations.send_collection", side_effect=[{}, RuntimeError("offline"), {}]), \
             patch("backend.operations.scrape_collection"), \
             patch("backend.operations.finish_event", return_value={"phase": "complete"}), \
             patch("backend.operations.ingest_snapshot") as ingest:
            with self.assertRaisesRegex(RuntimeError, "운영 DB 반영을 보류"):
                guarded_collection(MagicMock(), Path(directory), "run", list(COLLECTORS), 5, "enforce")
            ingest.assert_not_called()

    def test_enforcement_imports_the_approved_snapshot(self):
        with tempfile.TemporaryDirectory() as directory, \
             patch("backend.operations.send_collection", side_effect=[{}, {"blocked_sources": ["wevity"]}, {}]), \
             patch("backend.operations.scrape_collection"), \
             patch("backend.operations.finish_event", return_value={"phase": "complete"}), \
             patch("backend.operations.promote", return_value=["thinkcontest", "contestkorea"]) as promote, \
             patch("backend.operations.read_snapshot", return_value=([], [], {})) as read, \
             patch("backend.operations.ingest_snapshot") as ingest:
            guarded_collection(MagicMock(), Path(directory), "run", list(COLLECTORS), 5, "enforce")
            self.assertEqual(promote.call_args.args[-1], ["wevity"])
            self.assertEqual(read.call_args.args[0].name, "approved")
            ingest.assert_called_once()
