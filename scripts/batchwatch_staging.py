"""Run the existing Wevity parser against isolated fixtures and report to BatchWatch."""

import argparse
import json
import os
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

from bs4 import BeautifulSoup

from scripts.sources.wevity import parse_listing

SITE = "https://batchwatch-doyoon.dle7908.chatgpt.site"
SCENARIOS = ("healthy", "layout", "duplicate", "error")


def parse_fixture(scenario: str) -> dict:
    if scenario == "error":
        raise RuntimeError("Simulated transport failure in the test collector")
    entries = [
        ("1001", "공공데이터 활용 아이디어 공모전"),
        ("1002", "대학생 소프트웨어 경진대회"),
        ("1003", "지역 문제 해결 해커톤"),
        ("1004", "생활 안전 서비스 기획 공모전"),
        ("1005", "기후 데이터 시각화 챌린지"),
        ("1006", "대학 연합 오픈소스 프로젝트"),
    ]
    if scenario == "duplicate":
        entries.append(entries[0])
    class_name = "headline" if scenario == "layout" else "tit"
    rows = "".join(
        f'<li><div class="{class_name}"><a href="?ix={entry_id}">{title}</a></div></li>'
        for entry_id, title in entries
    )
    parsed = parse_listing(BeautifulSoup('<ul class="list">' + rows + "</ul>", "html.parser"))
    return {"phase": "complete", "raw_count": len(parsed), "unique_count": len({entry_id for entry_id, _ in parsed})}


def workflow_token() -> str:
    target = urlsplit(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"])
    query = dict(parse_qsl(target.query))
    query["audience"] = SITE
    request = Request(
        target._replace(query=urlencode(query)).geturl(),
        headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]},
    )
    with urlopen(request, timeout=10) as response:
        return json.load(response)["value"]


def report(token: str, event: dict) -> dict:
    request = Request(
        SITE + "/api/staging/events",
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "User-Agent": "Contestly BatchWatch staging"},
        data=json.dumps(event).encode("utf-8"),
        method="POST",
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=12) as response:
                return json.load(response)
        except HTTPError as error:
            if error.code < 500 or attempt == 2:
                raise RuntimeError(f"BatchWatch returned HTTP {error.code} for {event['phase']}") from None
        except (URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError(f"BatchWatch could not receive {event['phase']}") from None
        sleep(attempt + 1)
    raise AssertionError("unreachable")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=SCENARIOS, default=os.environ.get("BATCHWATCH_SCENARIO", "healthy"))
    parser.add_argument("--parse-only", action="store_true", help="Run the parser without network or credentials.")
    options = parser.parse_args()
    if options.parse_only:
        print(json.dumps(parse_fixture(options.scenario)))
        return

    token = workflow_token()
    started = report(token, {"phase": "start", "scenario": options.scenario})
    print(f"BatchWatch recorded start: {started['id']}", flush=True)
    try:
        result = parse_fixture(options.scenario)
    except Exception:
        report(token, {"phase": "error"})
        raise
    completed = report(token, result)
    print(json.dumps({
        "run": completed["source_url"],
        "batchwatch_status": completed["status"],
        "raw_count": completed["raw_count"],
        "unique_count": completed["unique_count"],
        "duplicates": completed["duplicate_count"],
    }), flush=True)


if __name__ == "__main__":
    main()
