import argparse
from datetime import datetime
import getpass
import json
import os
from pathlib import Path
import time

from sqlalchemy import select

from .backup import apply_retention, backup_database, prune_local_backups, replicate_backup, restore_database
from .batchwatch_server import collection_mode
from .config import Settings
from .database import make_engine, session_factory
from .domain import KST, utc_now
from .drive_backup import DriveBackup
from .ingestion import import_directory
from .migrations import upgrade_schema
from .models import CollectionRun, User
from .operations import execute_collection, reserve_collection
from .ops_monitor import monitor_once, record_backup_outcome
from .security import PASSWORDS


def run_backup(database_url, output, replica_dir=None, *, drive=None, scheduled=False):
    try:
        result = backup_database(database_url, output)
    except Exception as error:
        record_backup_outcome(output.parent, "failed", str(error)[-400:], scheduled=scheduled)
        raise
    if drive or replica_dir:
        try:
            result["replica"] = drive.upload(output) if drive else replicate_backup(output, replica_dir)
        except (OSError, ValueError):
            record_backup_outcome(output.parent, "partial", "로컬 백업을 저장했지만 외부 복사 검증에 실패했습니다.",
                                  scheduled=scheduled)
            raise
    record_backup_outcome(output.parent, "success", at=result["created_at"], scheduled=scheduled)
    return result


def main():
    parser = argparse.ArgumentParser(description="Contestly 운영 명령")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init-db")
    commands.add_parser("import-data")
    admin = commands.add_parser("create-admin")
    admin.add_argument("--username", required=True)
    admin.add_argument("--display-name", default="운영자")
    collect = commands.add_parser("collect")
    collect.add_argument("--scheduled", action="store_true", help="예약 수집 이력으로 기록")
    collect.add_argument("--sources", nargs="+", choices=["thinkcontest", "wevity", "contestkorea"], default=["thinkcontest", "wevity", "contestkorea"])
    collect.add_argument("--max-pages", type=int, choices=range(1, 21), default=5)
    commands.add_parser("schedule")
    commands.add_parser("monitor")
    scheduled_backup = commands.add_parser("backup-schedule")
    scheduled_backup.add_argument("--directory", type=Path, default=Path("backups"))
    backup = commands.add_parser("backup")
    backup.add_argument("--output", type=Path, required=True)
    backup.add_argument("--scheduled", action="store_true", help="예약 백업 이력으로 기록")
    replica = commands.add_parser("replicate-backup")
    replica.add_argument("--input", type=Path, required=True)
    destinations = replica.add_mutually_exclusive_group()
    destinations.add_argument("--destination", type=Path)
    destinations.add_argument("--drive-remote", help="Google Drive 암호화 rclone remote (예시 contestly-crypt:)")
    retention = commands.add_parser("backup-retention")
    retention.add_argument("--directory", type=Path)
    destinations = retention.add_mutually_exclusive_group()
    destinations.add_argument("--destination", type=Path)
    destinations.add_argument("--drive-remote")
    retention.add_argument("--keep", type=int, required=True)
    retention.add_argument("--apply", action="store_true", help="검증된 오래된 로컬 백업 삭제")
    restore = commands.add_parser("restore")
    restore_sources = restore.add_mutually_exclusive_group(required=True)
    restore_sources.add_argument("--input", type=Path)
    restore_sources.add_argument("--drive-snapshot", help="Google Drive에 저장된 백업 파일명")
    restore.add_argument("--drive-remote")
    restore.add_argument("--target", required=True, help="비어 있는 별도 DB의 URL")
    args = parser.parse_args()
    settings = Settings.from_env()
    remote = getattr(args, "drive_remote", None) or settings.backup_drive_remote
    drive = DriveBackup(remote, settings.rclone_config) if remote and not getattr(args, "destination", None) else None
    if args.command == "backup":
        result = run_backup(settings.database_url, args.output, settings.backup_replica_dir, drive=drive,
                            scheduled=args.scheduled)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.command in ("replicate-backup", "backup-retention"):
        destination = args.destination or settings.backup_replica_dir
        if not (drive or destination):
            parser.error("외부 백업 마운트(--destination) 또는 Google Drive(--drive-remote)를 지정하세요.")
        if args.command == "replicate-backup":
            result = drive.upload(args.input) if drive else replicate_backup(args.input, destination)
        else:
            directory = args.directory or settings.backup_dir
            if drive:
                drive.validate_remote()
                result = apply_retention(directory, args.keep, drive.matches, apply=args.apply)
            else:
                result = prune_local_backups(directory, destination, args.keep, apply=args.apply)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if args.command == "restore":
        if args.drive_snapshot and not drive:
            parser.error("복원에 사용할 Google Drive(--drive-remote)를 지정하세요.")
        result = drive.restore(args.drive_snapshot, args.target) if args.drive_snapshot else restore_database(args.input, args.target)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    engine = make_engine(settings.database_url)
    factory = session_factory(engine)
    if args.command == "init-db":
        upgrade_schema(engine)
        print("DB 스키마 마이그레이션 완료")
    elif args.command == "import-data":
        print(json.dumps(import_directory(factory, settings.data_dir), ensure_ascii=False, indent=2))
    elif args.command == "create-admin":
        from .schemas import Register
        password = os.getenv("CONTESTLY_ADMIN_PASSWORD") or getpass.getpass("관리자 비밀번호 (12자 이상): ")
        validated = Register(username=args.username, password=password, display_name=args.display_name)
        with factory() as db:
            if db.scalar(select(User).where(User.username == validated.username.lower())):
                raise SystemExit("이미 있는 계정입니다. 관리자 권한 변경은 기존 관리자에게 요청하세요.")
            db.add(User(username=validated.username.lower(), display_name=validated.display_name,
                        password_hash=PASSWORDS.hash(password), role="admin", created_at=utc_now()))
            db.commit()
        print("관리자 계정 생성 완료")
    elif args.command == "collect":
        mode = collection_mode() if args.scheduled else "off"
        run_id = reserve_collection(factory, args.sources, args.max_pages, "scheduled" if args.scheduled else "cli")
        if not run_id:
            raise SystemExit("다른 수집 작업이 실행 중입니다.")
        if not execute_collection(factory, settings.data_dir, run_id, args.sources, args.max_pages, batchwatch_mode=mode):
            raise SystemExit("수집 실패. 관리자 화면에서 실행 기록을 확인하세요.")
        print(f"수집 및 DB 반영 완료: {run_id}")
    elif args.command == "monitor":
        with factory() as db:
            result = monitor_once(db, settings.backup_dir, settings.alert_webhook_url)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    elif args.command == "schedule":
        mode = collection_mode()
        while True:
            now = datetime.now(KST)
            day = now.date().isoformat()
            with factory() as db:
                runs = db.scalars(select(CollectionRun).where(CollectionRun.trigger == "scheduled").order_by(CollectionRun.started_at.desc()).limit(10)).all()
                attempted_today = any(datetime.fromisoformat(run.started_at).astimezone(KST).date().isoformat() == day for run in runs)
            if now.hour >= 9 and not attempted_today:
                sources = ["thinkcontest", "wevity", "contestkorea"]
                run_id = reserve_collection(factory, sources, 5, "scheduled")
                if run_id:
                    execute_collection(factory, settings.data_dir, run_id, sources, 5, batchwatch_mode=mode)
            time.sleep(30)
    elif args.command == "backup-schedule":
        while True:
            day = datetime.now(KST).strftime("%Y%m%d")
            suffix = ".sqlite" if settings.database_url.startswith("sqlite") else ".dump"
            completed = args.directory.exists() and any(args.directory.glob(f"contestly-{day}*{suffix}.json"))
            destination = args.directory / f"contestly-{day}-{datetime.now(KST).strftime('%H%M%S')}{suffix}"
            if not completed:
                try:
                    run_backup(settings.database_url, destination, settings.backup_replica_dir, drive=drive, scheduled=True)
                    print(f"일일 백업 완료: {destination}", flush=True)
                except Exception as error:
                    print(f"일일 백업 실패: {type(error).__name__}", flush=True)
            time.sleep(30)
    engine.dispose()


if __name__ == "__main__":
    main()
