"""Generate private spatial-crop controls from a hash-checked exercise manifest."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

# (left, top, width, height), as fractions of the original frame. These preserve
# the timeline and reference count, but may remove evidence needed to count it.
CROPS = {
    "top75": (0, 0, 1, 0.75),
    "bottom75": (0, 0.25, 1, 0.75),
    "left75": (0, 0, 0.75, 1),
    "right75": (0.25, 0, 0.75, 1),
    "center75": (0.125, 0.125, 0.75, 0.75),
    "top60": (0, 0, 1, 0.6),
    "bottom60": (0, 0.4, 1, 0.6),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path, help="Private output directory")
    parser.add_argument("--case", action="append", help="Source case ID; repeatable")
    args = parser.parse_args()
    sources = json.loads(args.manifest.read_text())
    selected = [case for case in sources if not args.case or case["id"] in args.case]
    if not selected or (args.case and set(args.case) - {c["id"] for c in selected}):
        parser.error("Unknown or empty case selection")
    # Check every input before producing any derived media.
    for case in selected:
        source = args.manifest.parent / case["path"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != case["sha256"]:
            raise ValueError(f"Media hash mismatch for {case['id']}")
    args.output.mkdir(parents=True, exist_ok=True)
    cases = []
    for case in selected:
        source = (args.manifest.parent / case["path"]).resolve()
        for name, (left, top, width, height) in CROPS.items():
            target = args.output / f"{case['id']}-{name}.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-y",
                    "-i",
                    str(source),
                    "-map",
                    "0:v:0",
                    "-an",
                    "-vf",
                    f"crop=trunc(iw*{width}/2)*2:trunc(ih*{height}/2)*2:"
                    f"trunc(iw*{left}/2)*2:trunc(ih*{top}/2)*2",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "18",
                    "-threads",
                    "1",
                    str(target),
                ],
                check=True,
                timeout=300,
            )
            cases.append(
                {
                    "id": f"{case['id']}-{name}",
                    "path": target.name,
                    "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                    "exercise": case["exercise"],
                    "count": case["count"],
                    "source_sha256": case["sha256"],
                    "crop": dict(
                        zip(
                            ("left", "top", "width", "height"),
                            (left, top, width, height),
                            strict=True,
                        )
                    ),
                    "reference": "Source label inherited; spatial crop preserves time. "
                    "Visibility and countability require separate review.",
                }
            )
    (args.output / "manifest.json").write_text(json.dumps(cases, indent=2) + "\n")
    print(f"Generated {len(cases)} private crop controls")


if __name__ == "__main__":
    main()
