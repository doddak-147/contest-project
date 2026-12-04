"""Contestly systemd client for BatchWatch timer, collection evidence, and alert delivery."""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from time import sleep

import httpx

from .ops_monitor import post_webhook

SITE = "https://batchwatch-doyoon.dle7908.chatgpt.site"
EVENTS = "/api/staging/contestly-server/events"
NOTIFICATIONS = "/api/operations/notifications"
MODES = {"off", "observe", "enforce"}


def collection_mode():
    mode = os.getenv("CONTESTLY_BATCHWATCH_MODE", "off").strip()
    if mode not in MODES:
        raise ValueError("CONTESTLY_BATCHWATCH_MODE must be off, observe, or enforce")
    return mode


def read_token(path):
    token = Path(path).read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[a-f0-9]{64}", token):
        raise ValueError("Invalid BatchWatch service credential")
    return token


@contextmanager
def batchwatch_client(token_path):
    with httpx.Client(base_url=SITE, headers={"Authorization": "Bearer " + read_token(token_path)},
                      follow_redirects=False, timeout=8) as client:
        yield client


def request(client, method, path, body=None):
    for attempt in range(2):
        try:
            response = client.request(method, path, json=body)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as error:
            if error.response.status_code < 500:
                break
        except httpx.RequestError:
            pass
        except ValueError:
            break
        if attempt == 0:
            sleep(0.5)
    raise RuntimeError("BatchWatch service request failed")


def send_collection(run_id, event):
    token_path = os.getenv("BATCHWATCH_COLLECTION_TOKEN_FILE", "")
    if not token_path:
        raise RuntimeError("BatchWatch collection credential is not configured")
    with batchwatch_client(token_path) as client:
        return request(client, "POST", EVENTS, {**event, "run_id": run_id, "scheduled": True})


def tick(client, *, collection_enabled, webhook_url=""):
    status = request(client, "POST", "/api/monitor/systemd", {"collection_enabled": collection_enabled})
    delivered = 0
    if webhook_url:
        for alert in request(client, "GET", NOTIFICATIONS):
            post_webhook(webhook_url, {"event": "batchwatch.operations", "alerts": [alert]}, key=alert["id"])
            request(client, "POST", NOTIFICATIONS + "/ack", {"id": alert["id"]})
            delivered += 1
    return {"checked_at": status["checks"]["systemd"]["checked_at"], "delivered": delivered}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", type=Path)
    args = parser.parse_args()
    token_file = args.token_file
    if token_file is None:
        credentials = os.getenv("CREDENTIALS_DIRECTORY")
        if not credentials:
            parser.error("a systemd credential directory or --token-file is required")
        token_file = Path(credentials) / "batchwatch-monitor"
    path = os.getenv("BATCHWATCH_COLLECTION_TOKEN_FILE", "")
    enabled = collection_mode() != "off" and bool(path) and Path(path).is_file()
    with batchwatch_client(token_file) as client:
        result = tick(client, collection_enabled=enabled, webhook_url=os.getenv("CONTESTLY_ALERT_WEBHOOK_URL", "").strip())
    print(json.dumps(result))


if __name__ == "__main__":
    main()
