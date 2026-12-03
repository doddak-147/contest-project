# Contestly

씽굿·위비티·콘테스트코리아의 공모전을 통합 검색하고, 찜한 공고의 지원 준비를 기록하는 서비스입니다. 정적 JSON 페이지에서 시작해 FastAPI와 관계형 데이터베이스를 사용하는 웹 애플리케이션으로 확장했습니다.

## 공개 서비스

**[Contestly 직접 사용하기](https://service-contest-2026-api.duckdns.org/)**

[![Contestly 공개 사이트 첫 화면과 공모전 현황](docs/assets/contestly-live.png)](https://service-contest-2026-api.duckdns.org/)

<details>
<summary>검색·필터·공모전 목록 화면 보기</summary>

![키워드 검색과 출처·접수 상태 필터, 마감일이 표시된 공모전 카드](docs/assets/contestly-catalogue.png)

</details>

2026년 12월 3일 촬영 당시 기본 목록에서 접수 중·예정 공고 471건을 조회했습니다. 운영 DB는 접수 종료 공고를 포함해 610건을 보관했고, 세 출처 모두 최근 수집에 성공했습니다. [수집 상태](https://service-contest-2026-api.duckdns.org/api/collection-status)

## 구현한 기능

- **통합 수집과 탐색** — 출처별 원본과 공고 ID를 보존하면서 중복 공고를 통합합니다. 서버 검색·필터·정렬과 24개 단위 페이지네이션을 지원합니다.
- **개인 도전 보드** — 찜한 공고의 준비 단계, 메모, 체크리스트를 계정에 저장하고 마감일을 캘린더로 내보냅니다. 비회원 기록도 원할 때 계정으로 가져올 수 있으며, 마감 후에도 기록을 다시 볼 수 있습니다.
- **운영 관리** — 관리자가 출처별 수집 결과와 마감일 충돌을 검토하고 권한 변경 내역을 감사 로그에서 확인합니다. 공개 서비스에서는 원문 근거를 남기는 마감일 정정, 찜한 공고의 3일 내 마감·변경 표시, 수집·백업 점검을 이용할 수 있습니다.

## 배포와 운영

공개 서비스는 네이버 클라우드의 Ubuntu 서버에서 **Nginx · systemd · FastAPI · SQLite**로 운영합니다. 한국 시간 매일 **03시 백업**, **09시 수집**, **15분마다 운영 점검**을 실행합니다. 사이트와 같은 버전을 실행하려면 배포 커밋의 소스를 사용합니다. [공개 서비스 배포 소스 `6ee2631`](https://github.com/doddak-147/contest-project/tree/6ee2631104b483bc828076cdb576e9d70d0279fb)

운영 SQLite 백업은 별도 DB로 복원해 체크섬과 테이블별 건수를 비교했습니다. 2026년 12월 3일 예약 백업은 외부 보관용 암호화 `.7z`로 묶고, 압축을 다시 풀어 두 파일의 체크섬을 대조했습니다. [배포·백업·복원 절차](https://github.com/doddak-147/contest-project/blob/codex/compose-deployment-checks/docs/operations.md)

## 로컬 실행

Python 3.11 이상이 필요합니다. CI 기준은 3.13이며, 이번 로컬 검증은 Windows / Python 3.14에서 수행했습니다.

```powershell
py -3 -m pip install -r requirements.txt
py -3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

[서비스](http://127.0.0.1:8000), [API 문서](http://127.0.0.1:8000/docs)에 접속합니다. 개발 기본값에서는 첫 실행 시 스키마와 `data/` 스냅샷을 자동 반영합니다. DB는 `runtime/contestly.db`에 저장됩니다. 가상환경을 사용한다면 설치·실행·관리 명령 모두 `py -3` 대신 같은 가상환경의 Python 경로로 실행합니다.

로컬 앱을 시작한 뒤 별도 터미널에서 관리자 계정을 생성합니다.

```powershell
py -3 -m backend.manage create-admin --username operator
```

비밀번호를 설정하고 관리자 계정으로 로그인하면 운영 관리 화면을 사용할 수 있습니다. [로컬 운영 관리](http://127.0.0.1:8000/admin)

## 수집과 DB 갱신

```powershell
# 수집 → 검증 → DB 반영 → 변경 이력 기록
py -3 -m backend.manage collect
py -3 -m backend.manage collect --sources wevity contestkorea --max-pages 10

# 이미 저장된 JSON을 DB에 반영 / 매일 한국 시간 09시 이후 자동 수집
py -3 -m backend.manage import-data
py -3 -m backend.manage schedule
```

| 출처 | 기본 수집 범위 |
| --- | --- |
| [씽굿](https://www.thinkcontest.com/thinkgood/user/contest/index.do) | 접수 중·마감 임박·접수 예정 목록 전체 |
| [위비티](https://www.wevity.com/?c=find&s=1&gub=1) | 접수 중·예정 목록별 최근 5페이지와 상세 정보 |
| [콘테스트코리아](https://www.contestkorea.com/sub/list.php?int_gbn=1) | 대회·공모전 최근 5페이지와 상세 정보 |

`data/sources/*.json`은 출처별 마지막 성공 데이터, `data/contests.json`은 통합 목록, `data/collection-status.json`은 수집 결과입니다. 일부 출처가 실패하면 유효한 이전 데이터를 사용하고, 모두 실패하면 기존 통합 목록과 DB를 유지합니다. 최근 페이지 수집은 사이트 전체를 포괄하지 않습니다.

`Daily Contest Update` GitHub Actions는 저장소의 JSON 스냅샷을 갱신합니다. 공개 서버의 DB 갱신은 systemd 수집 타이머가 맡으며, Docker Compose 구성에서는 별도의 수집 컨테이너가 같은 역할을 합니다.

## 검증

```powershell
py -3 -m pip install -r requirements-dev.txt
py -3 -X utf8 -B -m unittest discover -s tests -v
py -3 -B scripts/verify_browser.py
py -3 -B scripts/verify_recovery.py
```

브라우저 검증에는 Chrome/Chromium이 필요하며 `CHROME_BIN`으로 경로를 지정할 수 있습니다. 별도 임시 DB·프로필을 사용합니다. 복원 검증은 현재 SQLite DB를 읽어 **새 DB**로 복원하며 원본을 변경하지 않습니다. 결과는 `runtime/` 아래에 생성됩니다.

공개 배포 커밋의 GitHub Actions에서 단위·API 테스트, 브라우저 시나리오 10개, Docker Compose 기동, Ubuntu systemd 배포, SQLite·PostgreSQL 복원을 통과했습니다. [배포 커밋 CI 결과](https://github.com/doddak-147/contest-project/actions/runs/46569784818)

## 설계·운영·포트폴리오 문서

- [아키텍처·ERD·설계 결정](docs/architecture.md)
- [공개 배포 및 복원 검증 기록](https://github.com/doddak-147/contest-project/blob/codex/compose-deployment-checks/docs/verification.md#%EB%84%A4%EC%9D%B4%EB%B2%84-%ED%81%B4%EB%9D%BC%EC%9A%B0%EB%93%9C-%EA%B3%B5%EA%B0%9C-%EB%B0%B0%ED%8F%AC--2026-12-01)
- [포트폴리오 설명과 면접 시연 순서](https://github.com/doddak-147/contest-project/blob/codex/compose-deployment-checks/docs/portfolio.md)
- [마감일 충돌 원문 검토 기록](docs/data-quality-review.md)

비회원 기록은 해당 브라우저의 `localStorage`, 로그인 기록은 서버 DB에 저장합니다. 기존 비회원 기록은 사용자 선택 시에만 계정으로 가져옵니다. 정적 미리보기(`py -3 -m http.server 8000`)도 유지하지만 계정·관리자·서버 이력 기능은 API 서버에서만 제공됩니다.
