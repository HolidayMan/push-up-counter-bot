"""Score the bot's recognition path against private exercise and count labels."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from bot.analysis import best_effort_count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--backend", choices=("offline", "api"), default="offline")
    parser.add_argument("--case", help="Run a single case ID")
    args = parser.parse_args()
    cases = json.loads(args.manifest.read_text())
    selected = [c for c in cases if not args.case or c["id"] == args.case]
    if not selected:
        parser.error("No matching cases")
    correct = 0
    for case in selected:
        path = args.manifest.parent / case["path"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Media hash mismatch for {case['id']}")
        with tempfile.TemporaryDirectory() as work:
            clip = Path(work) / "video.mp4"
            shutil.copyfile(path, clip)
            result = best_effort_count(
                clip, args.backend, args.manifest.parent / "cache"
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
                )
            ),
            flush=True,
        )
    print(f"{correct}/{len(selected)} exact exercise and count")
    return int(correct != len(selected))


if __name__ == "__main__":
    raise SystemExit(main())
