#!/usr/bin/env python3

import argparse
import json
import os
import re
import sys

from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ROOT = Path("/recordings")
TIMEZONE = ZoneInfo("Australia/Sydney")


def main():
    parser = argparse.ArgumentParser(
        description="Remove expired BlackVue failed markers"
    )

    parser.add_argument(
        "--delete",
        action="store_true",
        help="Delete expired markers; otherwise perform a dry run"
    )

    parser.add_argument(
        "--days",
        type=int,
        default=7,
        help="Retention period in days (default: 7)"
    )

    args = parser.parse_args()

    if args.days < 1:
        parser.error("Retention must be at least one day")

    if not ROOT.is_dir() or not os.path.ismount(ROOT):
        print(
            "ERROR: /recordings is not mounted",
            file=sys.stderr
        )
        return 1

    started = datetime.now(timezone.utc)
    cutoff = datetime.now(TIMEZONE) - timedelta(days=args.days)

    checked = 0
    expired = 0
    removed = 0
    errors = 0
    skipped = 0

    marker_pattern = re.compile(
        r"^\d{8}_\d{6}_.+\.failed$"
    )

    for path in ROOT.rglob("*.failed"):

        if path.is_symlink() or not path.is_file():
            skipped += 1
            continue

        if not marker_pattern.fullmatch(path.name):
            skipped += 1
            continue

        checked += 1

        try:
            timestamp = datetime.fromisoformat(
                path.read_text().strip()
            )

            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(
                    tzinfo=TIMEZONE
                )

            if timestamp > cutoff:
                continue

            expired += 1

            if args.delete:
                path.unlink()
                removed += 1

        except (OSError, ValueError) as exc:
            errors += 1
            print(
                f"ERROR: {path}: {exc}",
                file=sys.stderr
            )

    result = {
        "timestamp": started.isoformat(),
        "mode": "delete" if args.delete else "dry-run",
        "retention_days": args.days,
        "checked": checked,
        "expired": expired,
        "deleted": removed,
        "errors": errors,
        "skipped": skipped,
        "successful": errors == 0
    }

    print("Mode:", result["mode"])
    print("Retention days:", args.days)
    print("Checked:", checked)
    print("Expired:", expired)
    print("Deleted:", removed)
    print("Errors:", errors)
    print("Skipped:", skipped)

    print(
        "BLACKVUE_CLEANUP_RESULT=" +
        json.dumps(result, separators=(",", ":"))
    )

    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
