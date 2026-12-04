# 운영 가이드

## 개발 DB 관리

프로젝트 루트에서 실행합니다. 사용자 지정 값은 `.env.example`을 참고해 `.env`에 설정합니다. 운영 DB·세션·백업·환경 파일은 Git에서 제외했습니다.

```powershell
py -3 -m backend.manage init-db
py -3 -m backend.manage import-data
py -3 -m backend.manage create-admin --username operator
py -3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

`init-db`는 Alembic을 최신 버전까지 적용합니다. 기존 계정을 CLI로 자동 승격하지 않으며 기존 관리자가 화면에서 변경해야 합니다. 자기 자신의 관리자 권한을 내리는 요청은 거절합니다.

## 기존 Nginx 서버에서 경량 배포

Ubuntu에 Nginx가 이미 설치되어 있고 메모리 여유가 적을 때, FastAPI 한 프로세스를 systemd로 실행하고 SQLite를 사용합니다. `127.0.0.1:8001`을 앱 포트로 사용합니다. 코드와 가상환경은 `/opt/contestly`, DB·수집 데이터·백업은 `/var/lib/contestly`에 둡니다. 네트워크 변경 없이 앱과 DB부터 서버 안에서 확인할 수 있습니다.

### 앱 설치와 내부 확인

Ubuntu 서버에 `git`, `python3`, `python3-venv`가 필요합니다. 배포할 브랜치를 `/opt/contestly`에 체크아웃하고 `8001` 포트가 비어 있는지 확인합니다. 아래 명령은 root로 로그인한 서버에서 실행합니다.

```sh
cd /opt/contestly
sh deploy/systemd/install.sh
curl --fail http://127.0.0.1:8001/api/health
```

설치 명령은 전용 `contestly` 계정, 설정 파일, systemd 유닛을 준비합니다. 최초 설치 시 저장소의 스냅샷을 복사합니다. 앱은 시작할 때 DB 스키마와 스냅샷을 반영합니다. 실행 로그는 `journalctl -u contestly -n 60 --no-pager`로 확인합니다.

### 공개 HTTPS 연결

사용할 도메인의 DNS와 인증서가 준비되면 `/etc/contestly/contestly.env`의 `PUBLIC_ORIGIN`을 실제 HTTPS 주소로 설정합니다. [Nginx 프록시 위치 설정](../deploy/systemd/nginx-location.conf)은 해당 도메인의 HTTPS `server` 블록에 적용합니다. 기존 사이트와 같은 도메인을 재사용할 때는 그 사이트의 `location /`의 연결 대상을 교체합니다.

```sh
nginx -t && systemctl reload nginx
systemctl restart contestly
```

브라우저나 `curl`에서 공개 주소의 `/api/health`를 확인합니다. 관리자 계정은 아래 명령으로 생성합니다. 서버 터미널에서 설정할 비밀번호를 입력합니다.

```sh
cd /opt/contestly
runuser -u contestly -- env DATABASE_URL=sqlite:////var/lib/contestly/contestly.db \
  /opt/contestly/.venv/bin/python -m backend.manage create-admin --username operator
```

### 자동 수집과 백업

앱 시작을 확인하고 타이머를 활성화합니다. 수집은 한국 시간 09시, SQLite 백업은 03시에 실행됩니다. 모니터는 15분마다 상태를 점검합니다. 각 작업의 로그는 `journalctl -u contestly-collect`, `journalctl -u contestly-backup`, `journalctl -u contestly-monitor`로 봅니다.

```sh
systemctl start contestly-backup.service
systemctl enable --now contestly-collect.timer contestly-backup.timer contestly-monitor.timer
systemctl start contestly-monitor.service
systemctl list-timers 'contestly-*' --no-pager
```

기존 Ubuntu 배포에 적용할 때는 먼저 로컬 백업을 확보하고 설치 명령으로 유닛을 갱신합니다. 앱을 재시작하면 Alembic이 기존 DB를 갱신합니다.

```sh
cd /opt/contestly
systemctl start contestly-backup.service
git pull --ff-only
sh deploy/systemd/install.sh
systemctl restart contestly
curl --fail --retry 5 --retry-connrefused http://127.0.0.1:8001/api/health
systemctl enable --now contestly-monitor.timer
systemctl start contestly-monitor.service
```

### 수집·백업 실패 알림

운영 관리의 **수집·백업 점검**에서 마지막 성공, 최근 실행, 실패 사유를 확인합니다. 모니터를 시작한 이후 수집은 09시 45분, 백업은 03시 30분까지 예약 실행 기록이 없으면 누락으로 표시합니다.

외부로 알리려면 `/etc/contestly/contestly.env`에 `CONTESTLY_ALERT_WEBHOOK_URL`을 설정합니다. 수신기는 HTTPS POST로 `{"event":"contestly.operations","alerts":[{"task":"collection","status":"failed","at":"..."}]}` 형태의 JSON을 받습니다. 전송에 실패하면 다음 점검에서 재시도하고 전송에 성공한 같은 장애는 반복해서 보내지 않습니다. 설정을 바꾼 뒤 `systemctl start contestly-monitor.service`로 점검할 수 있습니다.

## Docker Compose 배포 준비

필요 조건은 Docker Compose, 서비스 도메인의 서버 IP 연결, 외부 80/443 포트입니다. CI에서는 이미지 빌드, Caddy HTTPS, 예약 PostgreSQL 백업, 별도 DB 복원과 앱 기동을 확인했습니다. 수집 컨테이너는 실제 출처 사이트에 요청을 보내므로 Compose 기동 검증에서 제외했습니다. 아래 절차는 이 서비스가 80/443 포트를 사용할 수 있는 서버 기준입니다.

1. `.env.example`을 `.env`로 복사하고 `DOMAIN`을 실제 도메인으로 설정합니다.
2. `POSTGRES_PASSWORD`에 생성한 임의의 16진수 비밀번호를 설정합니다. `python -c "import secrets; print(secrets.token_hex(32))"`로 생성할 수 있습니다.
3. `docker compose config --quiet`로 설정을 확인한 뒤 `docker compose up -d --build`로 실행합니다.
4. `docker compose ps`와 `https://도메인/api/health`를 확인합니다.
5. `docker compose exec app python -m backend.manage create-admin --username operator`로 관리자를 생성합니다.

Compose는 `.env`의 개발용 `DATABASE_URL`·`APP_ENV` 대신 서비스에 명시한 PostgreSQL·운영 설정을 사용합니다. Caddy가 HTTPS를 제공하고 앱 포트는 호스트 루프백에만 연결합니다. DB 포트는 외부에 공개하지 않습니다. 앱 시작 시 마이그레이션과 스냅샷 반영 후 서버를 실행합니다.

### 기존 서비스와 같은 서버를 사용하는 경우

네이버 클라우드의 기존 서버도 활용할 수 있지만 OS·자원·현재 서비스 구성을 먼저 확인합니다. **기존 웹서버가 80/443 또는 8000을 사용 중인 상태에서 위의 전체 실행 명령을 바로 실행하지 않습니다.** 기존 Nginx/Caddy가 있으면 해당 프록시를 유지하고 새 서비스용 도메인과 내부 포트를 별도로 연결하는 구성을 먼저 정합니다.

Linux 서버에서는 다음과 같이 읽기 전용으로 상태를 확인할 수 있습니다. Docker가 없거나 권한이 부족하면 해당 명령은 오류만 확인하고 설치·권한 변경을 자동으로 진행하지 않습니다.

```sh
cat /etc/os-release
free -h
df -h /
ss -lnt
docker --version
docker compose version
docker ps --format 'table {{.Names}}\t{{.Ports}}\t{{.Status}}'
```

확인 후 이 프로젝트의 Compose 프로젝트명·컨테이너·볼륨을 기존 서비스와 분리하고, 여유 있는 내부 포트와 기존 프록시 연결을 결정합니다. 기존 서비스 중단·프록시 설정 교체·포트 개방·인프라 증설은 서버 정보를 검토하고 변경 범위를 확인한 뒤 진행합니다. 네이버 클라우드의 접속 방식과 ACG는 [공식 서버 접속 안내](https://guide.ncloud-docs.com/docs/server-access-classic)도 참고하되, 실제 VPC/Classic 환경에 맞춰 확인해야 합니다.

| 서비스 | 역할·영속 데이터 |
| --- | --- |
| `app` | API·웹 화면, 수집 스냅샷 `catalogue` 볼륨 |
| `db` | PostgreSQL 17, `postgres_data` 볼륨 |
| `collector` | 매일 한국 시간 09시 이후 당일 1회 수집 시도, 같은 스냅샷 볼륨 공유 |
| `backup` | 기동 시 및 이후 한국 날짜마다 1회 백업, `database_backups` 볼륨 |
| `proxy` | Caddy HTTPS, 인증서·설정 영속 볼륨 |

예약 수집이 실패하면 원인을 확인하고 관리자 화면이나 CLI로 다시 실행합니다. Compose의 예약 백업은 로컬 백업이 생성될 때까지 30초 간격으로 시도합니다. 별도 저장소에 보관하려면 아래 외부 복사 절차를 사용합니다.

## 일상 점검과 장애 대응

```sh
docker compose ps
docker compose logs --tail=100 app collector backup
docker compose exec app python -m backend.manage collect --sources wevity --max-pages 5
```

앱 `/api/health`는 DB 연결을 확인하며 연결 실패 시 503입니다. 관리자 화면은 출처별 성공·캐시 상태, 최근 실행·실패 사유, 미검토 충돌, 사용자 권한과 감사 로그를 제공합니다. 요청 로그의 `request_id`는 응답의 `X-Request-ID`와 대조할 수 있습니다.

| 증상 | 확인과 대응 |
| --- | --- |
| 특정 사이트만 실패 | 마지막 성공 시각·실패 사유 확인 → 외부 응답·파서 확인 → 해당 출처만 재수집 |
| 전체 수집 실패 | 기존 DB 유지 확인 → 네트워크·사이트 변경 점검 → 수정 후 재실행 |
| 중단 후 수집 중으로 남음 | 프로세스 상태 확인, 1시간 임대 만료 후 다음 수집에서 회수; 실행 중인 잠금 강제 삭제 금지 |
| 기록 저장 409 | 다른 기기의 최신 기록을 불러온 뒤 수정 내용을 다시 적용 |
| 헬스 체크 503 | DB 컨테이너 상태·연결 설정·디스크 확인; DB 파일/볼륨을 지우지 않음 |
| 마감일 충돌 | 양쪽 공고와 주최 측 요강 확인 → 대상 공고·날짜·원문 주소·근거 입력 → 공개 목록과 감사 로그 확인 |

관리자 화면의 **마감일 정보 충돌 검토**에서 정정할 공고를 선택합니다. 목록·검색 필터·도전 보드·캘린더에는 정정값을 적용합니다. 수집 원본과 변경 이력은 보관하며 **정정 취소**를 선택하면 마지막으로 수집한 날짜를 사용합니다.

## SQLite 백업·복원 실증

```powershell
py -3 -m backend.manage backup --output backups/manual-20261103.sqlite
py -3 -m backend.manage restore --input backups/manual-20261103.sqlite --target sqlite:///runtime/recovered-20261103.db
```

백업은 SQLite 온라인 백업 API를 사용합니다. DB 파일과 `.json` 매니페스트가 한 쌍이며 SHA-256, 생성 시각, 테이블별 건수를 포함합니다. 완료된 스냅샷만 게시하고 같은 파일 이름을 덮어쓰지 않습니다. 복원 대상은 **존재하지 않는 새 파일**이어야 합니다.

복원은 체크섬·DB 무결성·테이블별 건수를 확인한 후 로그인 세션을 폐기합니다. 건수 비교는 세션 폐기 전에 수행하므로 이후 `login_sessions` 건수는 0이 정상입니다. 실증 자동화는 다음 명령으로 실행합니다. 매번 새 디렉터리를 만들며 원본 DB는 변경하지 않습니다.

```powershell
py -3 -B scripts/verify_recovery.py
```

보고서와 실증 DB는 `runtime/recovery-qa/run-*/`에 생성됩니다. 검증 보고서의 소요 시간은 해당 데이터·장비에서 측정한 값이지 운영 환경의 복구 시간 보장은 아닙니다.

## 외부 백업과 보관 정리

별도 저장소를 서버에 마운트하고 `contestly` 계정에 쓰기 권한을 설정합니다. 마운트의 루트에서 파일 하드 링크를 지원해야 합니다. 프로그램은 마운트 상태와 로컬 백업 디렉터리와의 파일시스템 분리를 확인합니다. `/mnt/contestly-backup`은 아래 예시의 경로입니다.

시스템 타이머에서 자동 복사하려면 `/etc/contestly/contestly.env`에 `CONTESTLY_BACKUP_REPLICA_DIR=/mnt/contestly-backup`을 설정합니다. `systemctl edit contestly-backup.service`로 다음 설정을 추가하고 `systemctl daemon-reload` 뒤 백업 서비스를 실행합니다. 복사가 실패하면 로컬 백업은 보존하고 운영 화면에 일부 실패로 표시합니다.

```ini
[Service]
ReadWritePaths=-/mnt/contestly-backup
```

이미 생성한 파일을 복사하거나, 로컬에서 정리할 목록을 확인하는 방법입니다. 보관 명령은 예약 파일명에 해당하는 백업만 다루며, DB 종류마다 최신 `--keep`개를 보관합니다. 더 오래된 백업은 외부의 파일과 매니페스트를 대조해 확인한 경우에만 정리 대상에 포함합니다. `--apply`를 추가해야 실제 로컬 쌍을 삭제합니다.

```sh
cd /opt/contestly
runuser -u contestly -- .venv/bin/python -m backend.manage replicate-backup \
  --input /var/lib/contestly/backups/contestly-20261201T023037Z.sqlite \
  --destination /mnt/contestly-backup
runuser -u contestly -- .venv/bin/python -m backend.manage backup-retention \
  --directory /var/lib/contestly/backups --destination /mnt/contestly-backup --keep 14
```

외부 복사본을 시험 복원할 때는 `restore --input`에 마운트의 백업 파일을 지정하고 `--target`에 새 DB를 지정합니다. 체크섬, DB 무결성, 테이블별 건수 검증 결과를 확인합니다.

### Google Drive에 수동 보관

1. `/var/lib/contestly/backups`에서 생성 시각이 같은 SQLite 백업과 `.sqlite.json` 매니페스트를 받습니다.
2. 매니페스트의 SHA-256과 백업 파일을 대조한 뒤 두 파일을 암호화된 `.7z`로 묶습니다. 비밀번호는 별도로 보관합니다.
3. 압축을 풀어 두 파일을 다시 확인한 뒤 `.7z`를 Drive에 업로드합니다. 복원할 때도 두 파일을 같은 폴더에 풀고 `restore --input`에 SQLite 파일을 지정합니다.

### Google Drive에 자동 복사

Ubuntu systemd 배포에서 `rclone`으로 Google Drive에 백업합니다. 앱은 DB와 매니페스트를 암호화 remote에 복사하고 업로드한 파일을 다시 내려받아 원본과 대조합니다. 복사가 실패하면 로컬 백업은 보존되고 관리자 화면에는 일부 실패가 표시됩니다.

1. [rclone의 Google Drive 가이드](https://rclone.org/drive/#making-your-own-client-id)에 따라 Google Cloud 프로젝트에서 Drive API를 사용 설정하고 **데스크톱 앱** OAuth 클라이언트를 준비합니다. 개인 Drive를 사용할 때 권한 범위는 `drive.file`을 선택해 앱이 만든 파일과 폴더만 접근하도록 합니다. 외부 사용자용 앱을 테스트 상태로 두면 갱신 토큰이 7일 뒤 만료되므로 장기 자동 백업에서는 [게시 상태](https://developers.google.com/identity/protocols/oauth2#expiration)를 확인합니다.
2. 로컬에서 기존 SSH 명령에 `-L 127.0.0.1:53682:127.0.0.1:53682`를 붙여 접속합니다. 서버가 아래 설정 도중 브라우저 인증을 물으면 `y`를 선택하고, 로컬 브라우저에서 표시된 루프백 링크를 열어 본인 Google 계정으로 승인합니다. [rclone SSH 터널 안내](https://rclone.org/remote_setup/#configuring-using-ssh-tunnel)
3. 서버에 `rclone`을 설치하고 전용 계정으로 설정합니다.

```sh
apt-get update
apt-get install -y rclone
install -d -o contestly -g contestly -m 0700 /var/lib/contestly/rclone
runuser -u contestly -- rclone --config /var/lib/contestly/rclone/rclone.conf config
```

`contestly-drive`는 `drive` 유형으로 만들고 위에서 준비한 OAuth 클라이언트와 `drive.file` 범위를 사용합니다. 이어서 `contestly-crypt`를 `crypt` 유형으로 만들고 대상은 `contestly-drive:Contestly-backups`로 지정합니다. 암호화 암호와 추가 암호를 사용했다면 둘 다 별도 안전한 위치에 보관해야 서버 유실 후 복원할 수 있습니다. `rclone.conf`에는 갱신 토큰과 암호화 정보가 들어 있습니다. [암호화 remote 설정](https://rclone.org/crypt/)

4. 운영 코드가 갱신된 상태에서 `/etc/contestly/contestly.env`에 `CONTESTLY_BACKUP_DRIVE_REMOTE=contestly-crypt:`를 추가하고 아래 명령을 실행합니다. 백업 로그의 `replica.verified`가 `true`인지 확인합니다. 같은 설정을 매일 03시 예약 백업에 사용합니다.

```sh
chmod 0600 /var/lib/contestly/rclone/rclone.conf
systemctl start contestly-backup.service
journalctl -u contestly-backup.service -n 35 --no-pager
```

아래 `--drive-snapshot`에는 로그의 `replica.file` 값을 넣습니다. 복원은 별도 SQLite 파일에서 수행됩니다. 보관 정리는 Drive 사본을 내려받아 체크섬을 확인하며 기본 실행은 정리 목록만 표시합니다.

```sh
cd /opt/contestly
restore_dir=$(runuser -u contestly -- mktemp -d /var/lib/contestly/restore-check.XXXXXX)
runuser -u contestly -- .venv/bin/python -m backend.manage restore \
  --drive-snapshot contestly-20261201T030000Z.sqlite --drive-remote contestly-crypt: \
  --target "sqlite:///$restore_dir/recovered.sqlite"
runuser -u contestly -- .venv/bin/python -m backend.manage backup-retention \
  --directory /var/lib/contestly/backups --drive-remote contestly-crypt: --keep 14
```

## PostgreSQL 백업·별도 DB 복원

수동 백업 예시입니다. 파일 이름은 매번 바꿉니다.

```sh
docker compose exec backup python -m backend.manage backup --output /backups/manual-20261103.dump
docker compose exec db createdb -U contestly contestly_recovery
```

백업은 `REPEATABLE READ`에서 내보낸 스냅샷으로 `pg_dump`와 건수 조회를 일치시킵니다. 복원은 **비어 있는 별도 DB**에만 허용하며 `pg_restore --single-transaction`을 사용합니다. 다음은 Linux 배포 서버에서 비밀번호를 명령 인자로 적지 않고 대상 DB 이름만 바꿔 복원하는 예시입니다.

```sh
docker compose exec -T backup python - <<'PY'
import os
from sqlalchemy.engine import make_url
from backend.backup import restore_database
target = make_url(os.environ['DATABASE_URL']).set(database='contestly_recovery')
print(restore_database('/backups/manual-20261103.dump', target))
PY
```

결과의 `verified`와 `sessions_revoked`를 확인하고 복구 DB의 실제 화면·사용자 기록을 별도 앱에서 검증합니다. 이 단계는 운영 DB를 교체하지 않습니다. 전환은 유지보수 창에서 앱·수집·백업 프로세스를 중지하고 연결 대상과 롤백 방법을 확정한 뒤 진행해야 합니다. 원본 볼륨을 삭제하는 `docker compose down -v`는 복구 절차에 사용하지 않습니다.

## 자동 검증

`Application checks`는 단위·API 테스트, 별도 PostgreSQL 17 DB 통합 테스트, Chrome 화면 시나리오, SQLite 복원 실증, Docker 이미지 빌드, PostgreSQL 복원 후 앱 기동을 실행합니다. 브라우저 증거와 복원 보고서를 CI 산출물로 남깁니다. [2026-11-03 성공 실행](https://github.com/doddak-147/contest-project/actions/runs/41579385107)과 측정값은 [검증 기록](verification.md)에 있습니다. CI의 테스트 DB 실증과 실제 운영 서버 배포는 구분합니다.
## BatchWatch Ubuntu 연동

Ubuntu의 `batchwatch-monitor.timer`는 5분마다 BatchWatch에 점검 신호를 보내고, 웹훅이 설정된 경우 출처별 장애·복구 알림을 전송합니다. 기존 설치 스크립트는 유닛을 등록합니다. 타이머 활성화는 운영 자격 증명을 설정한 뒤 진행합니다.

1. 각각 독립적인 32바이트 난수의 16진 토큰을 만듭니다. 타이머 토큰은 `/etc/contestly/batchwatch-monitor.token`에 소유자 `root`, 권한 `0600`으로 둡니다. 운영 수집 토큰은 `/etc/contestly-batchwatch/collection.token`에 소유자 `root`, 그룹 `contestly`, 권한 `0640`으로 둡니다. `/etc/contestly-batchwatch` 디렉터리는 `root:contestly`, 권한 `0710`으로 만들어 수집 서비스가 이 파일에 접근할 수 있게 합니다. 원문 토큰은 서버에서만 사용합니다.
2. 개행을 제외한 토큰 문자열의 SHA-256 해시를 BatchWatch 서버 환경 변수 `BATCHWATCH_SYSTEMD_TOKEN_SHA256`, `BATCHWATCH_COLLECTION_TOKEN_SHA256`에 각각 반영합니다.
3. `/etc/contestly/contestly.env`에서 `BATCHWATCH_COLLECTION_TOKEN_FILE=/etc/contestly-batchwatch/collection.token`과 `CONTESTLY_BATCHWATCH_MODE=observe`를 설정합니다. 웹훅 전송에 사용할 운영자 소유의 HTTPS 주소가 준비되면 기존 `CONTESTLY_ALERT_WEBHOOK_URL`에 지정합니다.
4. `systemctl start batchwatch-monitor.service`와 `journalctl -u batchwatch-monitor.service -n 20`으로 첫 점검을 확인하고 `systemctl enable --now batchwatch-monitor.timer`로 예약합니다. BatchWatch에 **Ubuntu 5분 타이머**가 기록되는지 확인합니다.
5. 매일 오전 9시 KST의 전체 예약 수집이 **Contestly 운영 DB 수집**에 표시되는지 확인합니다. 최소 세 번의 비교 가능한 정상 수집과 출처별 기준값을 보고 나서 `CONTESTLY_BATCHWATCH_MODE=enforce`로 전환합니다. 관찰 모드에서는 검증 실패가 기존 DB 수집을 중단하지 않습니다. 강제 모드에서는 검증할 수 없거나 모든 출처가 보류되면 기존 DB를 유지합니다. 승인된 출처가 있으면 보류된 출처의 직전 정상 데이터와 합쳐 반영합니다.

BatchWatch는 `batchwatch.operations` 이벤트의 `alerts` 배열로 출처 이름, 관측 건수, 기준 건수, 실행 링크와 확인할 조치를 전달합니다. 수신기가 `Idempotency-Key` 헤더를 기준으로 완료한 요청을 기억하면 재전송 시 중복을 제거할 수 있습니다.
