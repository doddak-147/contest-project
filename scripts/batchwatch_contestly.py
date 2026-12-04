"""Report the real Daily Contest Update run without sending listing contents."""

import argparse
import json
import os
from pathlib import Path

from scripts.batchwatch_client import report, workflow_token

PATH = "/api/staging/contestly-production/events"
SOURCE_FIELDS = ("status", "fetched_count", "count", "pages", "max_pages")


def finish_event(telemetry: Path, mode: str, scrape_outcome: str, publish_outcome: str, review_outcome: str = "success") -> dict:
    if not telemetry.is_file():
        return {"phase": "error"}
    metrics = json.loads(telemetry.read_text(encoding="utf-8"))
    outcome = (
        "execution" if scrape_outcome != "success" else
        "review_unavailable" if review_outcome != "success" else
        "publication" if mode == "publish" and publish_outcome != "success" else
        "success"
    )
    return {
        "phase": "complete",
        "outcome": outcome,
        "raw_count": metrics.get("raw_count"),
        "unique_count": metrics.get("count"),
        "sources": {
            key: {field: source.get(field) for field in SOURCE_FIELDS}
            for key, source in metrics["sources"].items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("start", "review", "finish"))
    parser.add_argument("--telemetry", type=Path)
    parser.add_argument("--review", type=Path)
    args = parser.parse_args()
    if args.phase != "start" and args.telemetry is None:
        parser.error("--telemetry is required for review or finish")
    if args.phase == "review" and args.review is None:
        parser.error("--review is required for review")

    mode = os.environ["BATCHWATCH_MODE"]
    token = workflow_token()
    if args.phase == "start" or os.environ.get("BATCHWATCH_START_OUTCOME") != "success":
        started = report(token, {"phase": "start", "mode": mode}, PATH)
        print(f"BatchWatch recorded start: {started['id']}", flush=True)
    if args.phase == "review":
        event = finish_event(args.telemetry, "verify", "success", "skipped")
        if event["phase"] != "complete":
            raise RuntimeError("This run did not produce fresh collection metrics.")
        decision = report(token, {**event, "phase": "review"}, PATH)
        args.review.write_text(json.dumps(decision), encoding="utf-8")
        print(f"BatchWatch reviewed candidate: {decision['id']}. Held sources: {decision['blocked_sources']}", flush=True)
    elif args.phase == "finish":
        completed = report(token, finish_event(
            args.telemetry, mode, os.environ["SCRAPE_OUTCOME"], os.environ["PUBLISH_OUTCOME"], os.environ["REVIEW_OUTCOME"],
        ), PATH)
        print(json.dumps({
            "batchwatch_status": completed["status"], "failure": completed["failure_kind"],
            "run": completed["source_url"],
        }), flush=True)


if __name__ == "__main__":
    main()
