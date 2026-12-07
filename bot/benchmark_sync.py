"""Synchronize a private local regression corpus from the scoped HTTPS reader."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

MAX_BYTES = 20 * 1024 * 1024
DIGEST = re.compile("[0-9a-f]{64}")
ROOT = Path(__file__).resolve().parents[1] / ".local" / "consented-benchmark"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def manifest(fetch):
    with fetch("manifest") as response:
        raw = response.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024:
        raise ValueError("Manifest too large")
    entries = json.loads(raw)
    if not isinstance(entries, list):
        raise ValueError("Invalid manifest")
    cases = {}
    for entry in entries:
        digest, exercise, count = entry["sha256"], entry["exercise"], entry["count"]
        if not (
            isinstance(digest, str)
            and DIGEST.fullmatch(digest)
            and exercise in ("pushup", "squat")
            and type(count) is int
            and 0 <= count <= 999999
            and digest not in cases
        ):
            raise ValueError("Invalid case")
        cases[digest] = dict(
            id=digest,
            sha256=digest,
            path=digest + ".mp4",
            exercise=exercise,
            count=count,
            local_only=True,
        )
    return cases


def publish(root, cases):
    tmp = root / ".manifest.tmp"
    tmp.write_text(json.dumps(list(cases.values()), indent=2) + "\n")
    tmp.replace(root / "manifest.json")


def prune(root, cases):
    for video in root.glob("*.mp4"):
        if DIGEST.fullmatch(video.stem) and video.stem not in cases:
            video.unlink()


def sync(root, fetch):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        raise ValueError("Private directory required")
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        for partial in root.glob(".partial-*"):
            partial.unlink()
        # Withdraw the old index before removing revoked fixtures. A failed
        # download leaves no runnable stale set and can be retried.
        publish(root, {})
        cases = manifest(fetch)
        prune(root, cases)
        for digest, case in cases.items():
            dest = root / case["path"]
            if dest.exists():
                with dest.open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() == digest:
                        continue
                dest.unlink()
            with tempfile.NamedTemporaryFile(
                dir=root, prefix=".partial-", delete=False
            ) as out:
                partial = Path(out.name)
                try:
                    with fetch("media/" + digest) as response:
                        checksum = hashlib.sha256()
                        while chunk := response.read(65536):
                            if out.tell() + len(chunk) > MAX_BYTES:
                                raise ValueError("Video too large")
                            checksum.update(chunk)
                            out.write(chunk)
                    if checksum.hexdigest() != digest:
                        raise ValueError("Video checksum mismatch")
                    out.flush()
                    partial.replace(dest)
                finally:
                    partial.unlink(missing_ok=True)
        latest = manifest(fetch)
        prune(root, latest)
        if cases != latest:
            raise RuntimeError("Export changed during synchronization. Retry.")
        publish(root, latest)
        return len(latest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="HTTPS origin serving the REPS API")
    parser.add_argument("--token-file", required=True, type=Path)
    args = parser.parse_args()
    origin = urlsplit(args.origin)
    if (
        origin.scheme != "https"
        or not origin.hostname
        or origin.username
        or origin.password
        or origin.path not in ("", "/")
        or origin.query
        or origin.fragment
    ):
        parser.error("Expected an HTTPS origin")
    if args.token_file.stat().st_mode & 0o077:
        parser.error("Reader token file must be private")
    token = args.token_file.read_text().strip()
    if not DIGEST.fullmatch(token):
        parser.error("Invalid reader token")
    opener = build_opener(NoRedirect())

    def fetch(path):
        url = args.origin.rstrip("/") + "/api/benchmark/" + path
        return opener.open(
            Request(url, headers={"Authorization": "Bearer " + token}), timeout=60
        )

    os.umask(0o077)
    print(f"{sync(ROOT, fetch)} consented cases synchronized.")


if __name__ == "__main__":
    main()
