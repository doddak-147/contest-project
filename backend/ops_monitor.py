"""Read operation outcomes and deliver optional administrator alerts."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

from .domain import KST, utc_now
from .models import CollectionRun

ALERT_STATES = {"failed", "partial", "overdue"}
MONITOR_FILE = "monitor-state.json"
BACKUP_OUTCOME_FILE = "backup-outcome.json"
SCHEDULED_BACKUP_FILE = "scheduled-backup-outcome.json"


def read_json(path):
    try:
        value = path.read_text(encoding="utf-8")
        result = json.loads(value)
    except (OSError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(value, temporary, ensure_ascii=False)
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def timestamp(value):
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo else None
        except ValueError:
            pass
    return None


def record_backup_outcome(directory, status, detail="", *, at=None, scheduled=False):
    result = {"status": status, "at": at or utc_now(), "detail": detail}
    write_json(directory / BACKUP_OUTCOME_FILE, result)
    if scheduled:
        write_json(directory / SCHEDULED_BACKUP_FILE, result)


def backup_success(directory):
    successes = []
    for path in directory.glob("*.json"):
        snapshot = path.with_suffix("")
        if snapshot.suffix not in (".sqlite", ".dump") or not snapshot.is_file():
            continue
        created = timestamp(read_json(path).get("created_at"))
        if created:
            successes.append(created)
    return max(successes, default=None)


def latest_due(now, hour, grace):
    cutoff = now.astimezone(KST) - timedelta(minutes=grace)
    due = cutoff.replace(hour=hour, minute=0, second=0, microsecond=0)
    return due - timedelta(days=1) if due > cutoff else due


def stage_status(status, last_run, last_success, detail, scheduled_run, due, since):
    if status not in ("failed", "partial") and since and due >= since and (not scheduled_run or scheduled_run < due):
        status, last_run, detail = "overdue", due, "예정된 작업의 실행 기록이 없습니다."
    return {"status": status, "last_run_at": last_run.isoformat() if last_run else None,
            "last_success_at": last_success.isoformat() if last_success else None, "detail": detail}


def collection_status(db, now, since):
    run = db.scalar(select(CollectionRun).where(CollectionRun.trigger != "snapshot")
                    .order_by(CollectionRun.started_at.desc()).limit(1))
    completed = db.scalars(select(CollectionRun).where(CollectionRun.status == "completed", CollectionRun.trigger != "snapshot")
                           .order_by(CollectionRun.finished_at.desc()))
    last_success = next((timestamp(row.finished_at) for row in completed if not failed_sources(row)), None)
    scheduled = db.scalar(select(CollectionRun.started_at).where(CollectionRun.trigger == "scheduled")
                          .order_by(CollectionRun.started_at.desc()).limit(1))
    detail = (run.error or "") if run else ""
    last_run = timestamp(run.finished_at or run.started_at) if run else None
    status = run.status if run else "waiting"
    if status == "completed":
        cached = failed_sources(run)
        status = "partial" if cached else "success"
        if cached:
            detail = "수집하지 못한 출처 · " + ", ".join(cached)
    if status == "running" and last_run and now - last_run > timedelta(minutes=45):
        status, detail = "failed", "수집 작업이 실행 제한 시간을 넘겼습니다."
    return stage_status(status, last_run, last_success,
                        detail, timestamp(scheduled), latest_due(now, 9, 45), since)


def failed_sources(run):
    return [item.get("name", name) for name, item in run.summary.get("sources", {}).items()
            if item.get("status") in ("cached", "unavailable")]


def operation_status(db, directory, *, now=None, since=None):
    now = now or datetime.now(KST)
    if since is None:
        since = timestamp(read_json(directory / MONITOR_FILE).get("started_at"))
    last_success = backup_success(directory)
    outcome = read_json(directory / BACKUP_OUTCOME_FILE)
    attempted = timestamp(outcome.get("at"))
    failure = outcome.get("status") in ("failed", "partial") and attempted and (not last_success or attempted > last_success)
    last_run = attempted if failure else last_success
    scheduled = timestamp(read_json(directory / SCHEDULED_BACKUP_FILE).get("at"))
    backup = stage_status(outcome["status"] if failure else "success" if last_success else "waiting", last_run, last_success,
                          outcome.get("detail", "") if failure else "", scheduled, latest_due(now, 3, 30), since)
    return {"collection": collection_status(db, now, since), "backup": backup}


def post_webhook(webhook_url, payload, *, key=None):
    parsed = urlsplit(webhook_url)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("운영 알림은 인증 정보가 포함되지 않은 HTTPS 웹훅 주소가 필요합니다.")
    try:
        headers = {"Idempotency-Key": key} if key else {}
        response = httpx.post(webhook_url, json=payload, headers=headers, timeout=8)
        response.raise_for_status()
    except httpx.HTTPError:
        raise RuntimeError("운영 알림 웹훅 전송 실패") from None


def monitor_once(db, directory, webhook_url, *, now=None):
    now = now or datetime.now(KST)
    path = directory / MONITOR_FILE
    previous = read_json(path)
    since = timestamp(previous.get("started_at")) or now
    statuses = operation_status(db, directory, now=now, since=since)
    sent = previous.get("sent", {})
    current = {task: f"{status['status']}:{status['last_run_at']}" for task, status in statuses.items()
               if status["status"] in ALERT_STATES}
    alerts = [{"task": task, "status": statuses[task]["status"], "at": statuses[task]["last_run_at"]}
              for task, key in current.items() if sent.get(task) != key]
    # Persist time of activation even if notification delivery fails.
    next_sent = {task: key for task, key in sent.items() if current.get(task) == key}
    write_json(path, {"started_at": since.isoformat(), "sent": next_sent})
    if alerts and webhook_url:
        post_webhook(webhook_url, {"event": "contestly.operations", "alerts": alerts})
        write_json(path, {"started_at": since.isoformat(), "sent": current})
    return {"operations": statuses, "notified": len(alerts) if webhook_url else 0}
