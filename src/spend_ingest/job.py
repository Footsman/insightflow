#!/usr/bin/env python3
"""Pull the published ad-spend snapshots into Bronze.

Each published file holds a rolling 30-day window, so one file is a
snapshot of that whole window as of its own date. Bronze is partitioned by
the snapshot date rather than by the spend dates inside it, so when a
figure is revised later both versions survive and the change is auditable.

Every run fetches every file the index lists. The keys are deterministic,
so a re-fetch overwrites itself and a run that was missed heals on the
next one. No watermark, no state.

Runs as a Glue Python Shell job.
"""

import json
import logging
import sys
import time
import urllib.error
import urllib.request

import boto3

LOG = logging.getLogger("spend_ingest")
LOG.setLevel(logging.INFO)
if not LOG.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    LOG.addHandler(_handler)
LOG.propagate = False

DEFAULT_BASE = "https://dea-data-bucket.s3.us-east-1.amazonaws.com/calendly_spend_data"
TIMEOUT = 60

_s3 = boto3.client("s3")


def job_args(argv):
    """Parse Glue's --name value pairs out of argv."""
    args = {}
    for i, token in enumerate(argv):
        if token.startswith("--") and i + 1 < len(argv):
            args[token[2:]] = argv[i + 1]
    return args


def require(args, name):
    if not args.get(name):
        raise KeyError(f"missing job parameter --{name}; received: {sorted(args)}")
    return args[name]


def fetch_bytes(url):
    """GET a URL, retrying transient failures."""
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise
            if attempt == 4:
                raise
            LOG.warning("%s returned %s, retry %d", url, exc.code, attempt + 1)
            time.sleep(2 ** attempt)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 4:
                raise
            LOG.warning("%s failed (%s), retry %d", url, exc, attempt + 1)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"gave up on {url}")


def snapshot_date(filename):
    """spend_data_2026-11-30.json -> 2026-11-30."""
    stem = filename.rsplit("/", 1)[-1]
    if stem.startswith("spend_data_") and stem.endswith(".json"):
        return stem[len("spend_data_"):-len(".json")]
    return None


def main():
    args = job_args(sys.argv)
    bucket = require(args, "bronze_bucket")
    prefix = args.get("bronze_prefix", "bronze/spend/snapshots")
    base = args.get("base_url", DEFAULT_BASE).rstrip("/")

    index = json.loads(fetch_bytes(f"{base}/file_index.json").decode("utf-8"))
    files = index.get("files") or []
    LOG.info("index lists %d files", len(files))

    stored = skipped = 0
    for name in files:
        day = snapshot_date(name)
        if not day:
            LOG.warning("unrecognised filename %s; skipping", name)
            skipped += 1
            continue
        body = fetch_bytes(f"{base}/{name}")
        try:
            rows = json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            LOG.warning("%s did not parse as JSON; skipping", name)
            skipped += 1
            continue
        if not isinstance(rows, list):
            LOG.warning("%s is not a JSON array; skipping", name)
            skipped += 1
            continue
        payload = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows)
        _s3.put_object(
            Bucket=bucket,
            Key=f"{prefix}/dt={day}/{name}",
            Body=payload.encode("utf-8"),
            ContentType="application/x-ndjson",
        )
        stored += 1
        LOG.info("stored %s (%d rows)", name, len(rows) if isinstance(rows, list) else 0)

    LOG.info("fetched %d files, stored %d, skipped %d", len(files), stored, skipped)
    if files and not stored:
        raise RuntimeError("index listed files but none were stored")


if __name__ == "__main__":
    main()