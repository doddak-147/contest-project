from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from backend.backup import apply_retention, backup_database, manifest_path
from backend.database import make_engine
from backend.drive_backup import DriveBackup
from backend.manage import run_backup
from backend.migrations import upgrade_schema
from backend.ops_monitor import BACKUP_OUTCOME_FILE, read_json


class DriveBackupTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.config = self.root / "rclone.conf"
        self.config.write_text("[drive]\ntype = drive\n[encrypted]\ntype = crypt\nremote = drive:Contestly\n",
                               encoding="utf-8")
        self.drive = DriveBackup("encrypted:", self.config)
        self.remote = self.root / "remote"
        self.remote.mkdir()
        self.database_url = "sqlite:///" + (self.root / "source.db").as_posix()
        engine = make_engine(self.database_url)
        upgrade_schema(engine)
        engine.dispose()

    def transfer(self, operation, *arguments):
        self.assertEqual(operation, "copyto")
        source, target = [self.remote / item.removeprefix("encrypted:") if item.startswith("encrypted:") else Path(item)
                          for item in arguments[-2:]]
        if target.is_relative_to(self.remote):
            self.assertEqual(arguments[0], "--immutable")
            if target.exists() and target.read_bytes() != source.read_bytes():
                raise ValueError("이미 존재하는 파일의 내용이 다릅니다.")
        shutil.copyfile(source, target)

    def test_verified_replica_can_restore_and_bad_replica_blocks_retention(self):
        backups = self.root / "backups"
        older = backups / "contestly-20261201T030000Z.sqlite"
        newer = backups / "contestly-20261202T030000Z.sqlite"
        first = backup_database(self.database_url, older)
        backup_database(self.database_url, newer)
        with patch.object(self.drive, "transfer", side_effect=self.transfer):
            self.assertEqual(self.drive.upload(older), {"destination": "google_drive", "file": older.name,
                                                        "sha256": first["sha256"], "verified": True})
            recovered_url = "sqlite:///" + (self.root / "restored.db").as_posix()
            self.assertTrue(self.drive.restore(older.name, recovered_url)["verified"])
            self.assertEqual(apply_retention(backups, 1, self.drive.matches)["removable"], [older.name])
            with (self.remote / older.name).open("ab") as file:
                file.write(b"damage")
            self.assertEqual(apply_retention(backups, 1, self.drive.matches, apply=True)["retained_unverified"], [older.name])
        self.assertTrue(older.exists())

    def test_failed_drive_verification_keeps_local_pair_and_records_partial_backup(self):
        output = self.root / "contestly-20261201T030000Z.sqlite"
        with patch.object(self.drive, "transfer", side_effect=ValueError("전송 실패")):
            with self.assertRaisesRegex(ValueError, "전송 실패"):
                run_backup(self.database_url, output, drive=self.drive, scheduled=True)
        self.assertTrue(output.is_file())
        self.assertTrue(manifest_path(output).is_file())
        self.assertEqual(read_json(self.root / BACKUP_OUTCOME_FILE)["status"], "partial")

    def test_rejects_unencrypted_destination_and_unsafe_restore_name(self):
        with self.assertRaisesRegex(ValueError, "암호화"):
            DriveBackup("drive:", self.config).validate_remote()
        with self.assertRaisesRegex(ValueError, "파일명"):
            self.drive.restore("../contestly.sqlite", self.database_url)
