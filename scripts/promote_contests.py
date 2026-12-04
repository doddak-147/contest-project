"""Promote reviewed source snapshots and preserve last-known-good data for held sources."""

import argparse
from pathlib import Path

from scripts.scrape import COLLECTORS, active_records, merge_contests, read_json, write_json_safely


def promote(candidate: Path, published: Path, blocked_sources: list[str]) -> list[str]:
    if not isinstance(blocked_sources, list) or any(key not in COLLECTORS for key in blocked_sources):
        raise ValueError("Unknown source in the BatchWatch review")
    approved = [key for key in COLLECTORS if key not in blocked_sources]
    if not approved:
        return []

    metadata = read_json(candidate / "collection-status.json", {})
    old_metadata = read_json(published / "collection-status.json", {}).get("sources", {})
    previous = read_json(published / "contests.json", [])
    records, snapshots, statuses = [], {}, {}
    for key, collector in COLLECTORS.items():
        info = metadata["sources"][key]
        source_path = Path("sources") / (key + ".json")
        if key in approved:
            rows = read_json(candidate / source_path, None)
            if not isinstance(rows, list) or not rows or len(rows) != info["count"] or info["status"] != "success":
                raise ValueError(f"Unreviewed or incomplete source candidate: {key}")
            snapshots[key] = rows
            statuses[key] = info
        else:
            fallback = [record for record in previous if record.get("source") == collector.NAME]
            rows = active_records(read_json(published / source_path, fallback))
            statuses[key] = {
                "name": collector.NAME, "url": collector.URL, "scope": info["scope"], "max_pages": info["max_pages"],
                "status": "cached" if rows else "unavailable", "count": len(rows),
                "last_success_at": old_metadata.get(key, {}).get("last_success_at"),
                "error": "이번 수집 결과는 BatchWatch 공개 전 검증에서 보류했습니다.",
            }
        records.extend(rows)

    contests = merge_contests(records, previous)
    if not contests:
        raise ValueError("The reviewed catalogue is empty")
    for key, rows in snapshots.items():
        write_json_safely(published / "sources" / (key + ".json"), rows)
    write_json_safely(published / "contests.json", contests)
    write_json_safely(published / "collection-status.json", {
        **metadata, "sources": statuses, "count": len(contests),
        "raw_count": len(records), "duplicate_count": len(records) - len(contests),
    })
    return approved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--published", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    args = parser.parse_args()
    decision = read_json(args.review, None)
    promoted = promote(args.candidate, args.published, decision["blocked_sources"])
    print(f"Published sources: {promoted}", flush=True)


if __name__ == "__main__":
    main()
