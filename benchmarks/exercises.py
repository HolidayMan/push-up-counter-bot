"""Score the bot's recognition path against private exercise and count labels."""

import argparse
import hashlib
import json
import shutil
import tempfile
import time
from pathlib import Path

from bot.analysis import best_effort_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--backend", choices=("offline", "api"), default="offline")
    parser.add_argument("--case", action="append", help="Case ID; repeatable")
    args = parser.parse_args()
    cases = json.loads(args.manifest.read_text())
    selected = [c for c in cases if not args.case or c["id"] in args.case]
    if not selected or (args.case and set(args.case) - {c["id"] for c in selected}):
        parser.error("Unknown or empty case selection")
    if args.backend != "offline" and any(c.get("local_only") for c in selected):
        parser.error("Consented regression fixtures require offline analysis")
    correct = 0
    for case in selected:
        path = args.manifest.parent / case["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Media hash mismatch for {case['id']}")
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as work:
            clip = Path(work) / "video.mp4"
            shutil.copyfile(path, clip)
            result = best_effort_count(
                clip,
                args.backend,
                Path(work) / "cache"
                if case.get("local_only")
                else args.manifest.parent / "cache",
            )
        status = result["status"]
        count = result.get({"counted": "count", "estimated": "estimate"}.get(status))
        exercise = result.get("exercise")
        match = exercise == case["exercise"] and count == case["count"]
        correct += match
        print(
            json.dumps(
                dict(
                    id=case["id"],
                    exercise=exercise,
                    count=count,
                    status=status,
                    expected_exercise=case["exercise"],
                    expected_count=case["count"],
                    exact=match,
                    reason=result.get("reason"),
                    classification_source=result.get("classification_source"),
                    seconds=round(time.monotonic() - started, 2),
                )
            ),
            flush=True,
        )
    print(f"{correct}/{len(selected)} exact exercise and count")
    return int(correct != len(selected))


if __name__ == "__main__":
    raise SystemExit(main())
