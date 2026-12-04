from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from scripts.batchwatch_contestly import finish_event
from scripts.promote_contests import promote
from scripts.scrape import COLLECTORS, read_json, write_json_safely

from .batchwatch_server import send_collection
from .config import ROOT
from .domain import utc_now
from .ingestion import ingest_snapshot, read_snapshot
from .models import CollectionRun, OperationLock

LOGGER = logging.getLogger(__name__)
SNAPSHOT_FILES = ("contests.json", "collection-status.json", *(f"sources/{key}.json" for key in COLLECTORS))


def reserve_collection(factory, sources, max_pages, trigger="manual"):
    run_id, now = str(uuid4()), utc_now()
    with factory() as db:
        expired = db.get(OperationLock, "collection")
        if expired and expired.expires_at > now:
            return None
        if expired and expired.expires_at <= now:
            old = db.get(CollectionRun, expired.owner)
            if old and old.status == "running":
                old.status, old.error, old.finished_at = "failed", "수집 작업의 실행 제한 시간이 만료되었습니다.", now
        db.execute(delete(OperationLock).where(OperationLock.name == "collection", OperationLock.expires_at <= now))
        db.add(OperationLock(name="collection", owner=run_id,
                            expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds")))
        db.add(CollectionRun(id=run_id, trigger=trigger, status="running", requested_sources=sources,
                            started_at=now, summary={"max_pages": max_pages}))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            return None
    return run_id


def scrape_collection(data_dir, sources, max_pages, telemetry=None):
    command = [sys.executable, "-u", str(ROOT / "scripts" / "scrape.py"), "--data-dir", str(data_dir),
               "--max-pages", str(max_pages), "--sources", *sources]
    if telemetry is not None:
        command.extend(["--telemetry-output", str(telemetry)])
    completed = subprocess.run(
        command, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1200,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    if completed.returncode:
        raise RuntimeError((completed.stderr or completed.stdout)[-1800:])


def copy_snapshot(source, destination):
    for name in SNAPSHOT_FILES:
        path = source / name
        if path.is_file():
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)


def guarded_collection(factory, data_dir, run_id, sources, max_pages, mode):
    start = {"phase": "start", "mode": "publish", "collector_mode": mode}
    started = False
    scrape_outcome, review_outcome, import_outcome = "failure", "success", "failure"
    with TemporaryDirectory(prefix="contestly-reviewed-") as temporary:
        directory = Path(temporary)
        candidate, approved = directory / "candidate", directory / "approved"
        telemetry = directory / "telemetry.json"
        copy_snapshot(data_dir, candidate)
        try:
            try:
                send_collection(run_id, start)
                started = True
            except (OSError, RuntimeError, ValueError):
                if mode == "enforce":
                    raise RuntimeError("BatchWatch에 연결할 수 없어 운영 DB 반영을 보류했습니다.") from None
                LOGGER.warning("BatchWatch observation start could not be recorded.")

            scrape_collection(candidate, sources, max_pages, telemetry)
            scrape_outcome = "success"
            event = finish_event(telemetry, "verify", "success", "skipped")
            try:
                if not started:
                    send_collection(run_id, start)
                    started = True
                decision = send_collection(run_id, {**event, "phase": "review"})
            except (OSError, RuntimeError, ValueError):
                review_outcome = "failure"
                if mode == "enforce":
                    raise RuntimeError("공개 전 검증을 완료할 수 없어 운영 DB 반영을 보류했습니다.") from None
                LOGGER.warning("BatchWatch observation review could not be recorded.")
                decision = None

            snapshot = candidate
            if mode == "enforce":
                copy_snapshot(data_dir, approved)
                if not promote(candidate, approved, decision["blocked_sources"]):
                    import_outcome = "success"
                    raise RuntimeError("모든 출처가 보류되어 기존 운영 DB를 유지했습니다.")
                snapshot = approved

            contests, raw, metadata = read_snapshot(snapshot)
            with factory() as db:
                ingest_snapshot(db, contests, raw, metadata, run_id=run_id)
            import_outcome = "success"
            # The committed database serves visitors. Keep maintenance of the filesystem cache separate.
            for name in SNAPSHOT_FILES:
                path = snapshot / name
                if path.is_file():
                    try:
                        write_json_safely(data_dir / name, read_json(path, None))
                    except OSError:
                        LOGGER.warning("Could not refresh the catalogue cache file %s.", name)
        finally:
            try:
                if not started:
                    send_collection(run_id, start)
                send_collection(run_id, finish_event(telemetry, "publish", scrape_outcome, import_outcome, review_outcome))
            except (OSError, RuntimeError, ValueError):
                LOGGER.warning("BatchWatch collection completion could not be recorded.")


def execute_collection(factory, data_dir, run_id, sources, max_pages, *, batchwatch_mode="off"):
    try:
        if batchwatch_mode != "off" and set(sources) == set(COLLECTORS):
            guarded_collection(factory, data_dir, run_id, sources, max_pages, batchwatch_mode)
        else:
            scrape_collection(data_dir, sources, max_pages)
            contests, raw, metadata = read_snapshot(data_dir)
            with factory() as db:
                ingest_snapshot(db, contests, raw, metadata, run_id=run_id)
        return True
    except Exception as error:
        with factory() as db:
            run = db.get(CollectionRun, run_id)
            if run:
                run.status, run.error, run.finished_at = "failed", str(error)[-1800:], utc_now()
                db.commit()
        return False
    finally:
        with factory() as db:
            db.execute(delete(OperationLock).where(OperationLock.name == "collection", OperationLock.owner == run_id))
            db.commit()
