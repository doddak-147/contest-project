"""Replicate and recover backup pairs through an encrypted Google Drive remote."""

from configparser import ConfigParser, Error
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from .backup import checksum, manifest_path, restore_database, verified_snapshot


REMOTE_NAME = re.compile(r"[A-Za-z0-9_-]+:")
SNAPSHOT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\.(sqlite|dump)")


class DriveBackup:
    def __init__(self, remote, config):
        self.remote = remote
        self.config = config

    def validate_remote(self):
        if not REMOTE_NAME.fullmatch(self.remote):
            raise ValueError("Google Drive 목적지에 암호화 remote 이름과 콜론을 지정하세요.")
        settings = ConfigParser(interpolation=None)
        try:
            with self.config.open(encoding="utf-8") as file:
                settings.read_file(file)
            encrypted = settings[self.remote[:-1]]
            upstream, separator, folder = encrypted["remote"].partition(":")
            if (encrypted["type"] == "crypt" and not encrypted.getboolean("no_data_encryption", fallback=False)
                    and separator and folder.strip("/") and settings[upstream]["type"] == "drive"):
                return
        except (Error, OSError, ValueError, KeyError):
            pass
        raise ValueError("개인 Google Drive 폴더를 감싼 암호화 rclone remote 구성을 확인하세요.")

    def transfer(self, operation, *arguments):
        command = ["rclone", "--config", str(self.config), "--contimeout", "10s", "--timeout", "30s",
                   "--retries", "2", "--low-level-retries", "3", operation, *arguments]
        try:
            subprocess.run(command, check=True, timeout=95, stderr=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except FileNotFoundError:
            raise ValueError("Google Drive 백업에 필요한 rclone을 찾을 수 없습니다.") from None
        except (OSError, subprocess.SubprocessError):
            raise ValueError(f"Google Drive 백업 전송 실패 ({operation}). rclone 설정과 연결을 확인하세요.") from None

    def upload(self, source):
        source = Path(source)
        self.validate_snapshot_name(source.name)
        self.validate_remote()
        metadata = verified_snapshot(source)
        remote_snapshot = self.remote + source.name
        source_manifest = manifest_path(source)
        remote_manifest = self.remote + source_manifest.name
        self.transfer("copyto", "--immutable", str(source), remote_snapshot)
        with TemporaryDirectory(prefix="contestly-drive-") as temporary:
            recovered = Path(temporary) / source.name
            self.transfer("copyto", remote_snapshot, str(recovered))
            if checksum(recovered) != metadata["sha256"]:
                raise ValueError("Google Drive 백업의 체크섬이 원본과 다릅니다.")
            self.transfer("copyto", "--immutable", str(source_manifest), remote_manifest)
            self.transfer("copyto", remote_manifest, str(manifest_path(recovered)))
            if verified_snapshot(recovered) != metadata:
                raise ValueError("Google Drive 매니페스트가 원본과 다릅니다.")
        return {"destination": "google_drive", "file": source.name, "sha256": metadata["sha256"], "verified": True}

    def download_pair(self, name, directory):
        self.validate_snapshot_name(name)
        self.validate_remote()
        snapshot = directory / name
        manifest = manifest_path(snapshot)
        self.transfer("copyto", self.remote + manifest.name, str(manifest))
        self.transfer("copyto", self.remote + name, str(snapshot))
        return snapshot

    def matches(self, source, metadata):
        with TemporaryDirectory(prefix="contestly-drive-") as temporary:
            proposed = self.download_pair(source.name, Path(temporary))
            return verified_snapshot(proposed) == metadata

    def restore(self, name, target_url):
        with TemporaryDirectory(prefix="contestly-drive-") as temporary:
            snapshot = self.download_pair(name, Path(temporary))
            return restore_database(snapshot, target_url)

    @staticmethod
    def validate_snapshot_name(name):
        if not SNAPSHOT_NAME.fullmatch(name):
            raise ValueError("Google Drive에는 .sqlite 또는 .dump 백업 파일명을 지정하세요.")
