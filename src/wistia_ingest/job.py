"""Pull Wistia viewing sessions into Bronze.

Runs as a Glue Python Shell job. One JSON object per viewing session,
named for its event_key, partitioned by the date the session happened
rather than the date this job ran.
"""

import datetime as dt
import json
import logging
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import boto3

LOG = logging.getLogger("wistia_ingest")
LOG.setLevel(logging.INFO)
if not LOG.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    LOG.addHandler(_handler)
LOG.propagate = False

BASE_URL = "https://api.wistia.com/v1"
PER_PAGE = 100
MAX_PAGES = 200
TIMEOUT = 60

_s3 = boto3.client("s3")
_secrets = boto3.client("secretsmanager")


def job_args(argv):
    """Parse Glue's --name value pairs out of argv.

    Deliberately not awsglue.getResolvedOptions: that lives in the Spark
    extensions package and a Python Shell job should not assume it exists.
    """
    args = {}
    for i, token_ in enumerate(argv):
        if token_.startswith("--") and i + 1 < len(argv):
            args[token_[2:]] = argv[i + 1]
    return args


def api_token(secret_id):
    """Read the Wistia token, accepting either a bare string or {"token": ...}."""
    raw = _secrets.get_secret_value(SecretId=secret_id)["SecretString"]
    return json.loads(raw)["token"] if raw.startswith("{") else raw


def fetch(path, params, token):
    """One GET, retrying on 429 and transient network failures."""
    url = f"{BASE_URL}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {token}"}
    )

    for attempt in range(5):
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code != 429:
                raise
            wait = int(exc.headers.get("Retry-After") or 60)
            LOG.warning("rate limited, sleeping %ss", wait)
            time.sleep(wait)
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt == 4:
                raise
            LOG.warning("request failed (%s), retry %d", exc, attempt + 1)
            time.sleep(2 ** attempt)
    raise RuntimeError(f"gave up on {path}")


def paginate(path, params, token):
    """Yield every record across pages."""
    page = 1
    while page <= MAX_PAGES:
        batch = fetch(path, dict(params, page=page, per_page=PER_PAGE), token)
        if not batch:
            return
        for record in batch:
            yield record
        if len(batch) < PER_PAGE:
            return
        page += 1
    LOG.warning("hit MAX_PAGES on %s; results may be truncated", path)


def window(args, today=None):
    """Explicit dates win; otherwise a rolling lookback ending today."""
    if args.get("start_date") and args.get("end_date"):
        return args["start_date"], args["end_date"]
    days = int(args.get("lookback_days", 3))
    end = today or dt.datetime.now(dt.timezone.utc).date()
    return (end - dt.timedelta(days=days - 1)).isoformat(), end.isoformat()


def store(bucket, prefix, event):
    """Write one event to Bronze, keyed by its own event_key."""
    event_key = event.get("event_key")
    day = (event.get("received_at") or "")[:10]
    if not event_key or not day:
        LOG.warning("event missing event_key or received_at; skipping")
        return False
    _s3.put_object(
        Bucket=bucket,
        Key=f"{prefix}/dt={day}/{event_key}.json",
        Body=json.dumps(event).encode("utf-8"),
        ContentType="application/json",
    )
    return True


def main():
    args = job_args(sys.argv)
    bucket = args["bronze_bucket"]
    prefix = args.get("bronze_prefix", "bronze/wistia/events")
    media_ids = [m.strip() for m in args["media_ids"].split(",") if m.strip()]
    start_date, end_date = window(args)
    token = api_token(args["secret_id"])

    LOG.info("window %s to %s across %d media", start_date, end_date, len(media_ids))

    total = stored = 0
    for media_id in media_ids:
        count = 0
        for event in paginate(
            "stats/events.json",
            {"media_id": media_id, "start_date": start_date, "end_date": end_date},
            token,
        ):
            total += 1
            count += 1
            if store(bucket, prefix, event):
                stored += 1
        LOG.info("media %s: %d events", media_id, count)

    LOG.info("fetched %d events, stored %d", total, stored)
    if total and not stored:
        raise RuntimeError("fetched events but stored none")


if __name__ == "__main__":
    main()