"""Send bounded workflow telemetry to BatchWatch using a fresh GitHub OIDC token."""

import json
import os
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit
from urllib.request import Request, urlopen

SITE = "https://batchwatch-doyoon.dle7908.chatgpt.site"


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


def report(token: str, event: dict, path: str = "/api/staging/events") -> dict:
    request = Request(
        SITE + path,
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json", "User-Agent": "Contestly BatchWatch reporter"},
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
