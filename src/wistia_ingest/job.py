"""Pull Wistia media metadata, daily engagement stats and viewing sessions into Bronze.

Runs as a Glue Python Shell job. Three datasets, one Bronze prefix each,
covering the brief's three Wistia extraction requirements:

  medias             media metadata   (title, hashed_id, created_at, duration)
  media_stats_daily  engagement       (plays, play rate, watch time, per day)
  events             visitor-level    (IP, engagement events, per session)

Keying follows the ad-spend pattern for the two pulled datasets: the dt=
partition is the day this job ran, and the business date lives inside the
record. Both keys are fully determined by the job's own inputs, so a
re-run overwrites itself rather than accumulating duplicates.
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
    query = urllib.parse.urlencode(params) if params else ""
    url = f"{BASE_URL}/{path}?{query}" if query else f"{BASE_URL}/{path}"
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


def log_shape(label, payload):
    """Log a payload's top-level field names once, so Silver can be built from fact.

    The Wistia docs do not publish response schemas, so the field list is
    discovered from the data rather than assumed. Cheap, and it means the
    Silver DDL is written against what actually arrived.
    """
    if isinstance(payload, dict):
        LOG.info("%s fields: %s", label, ", ".join(sorted(payload)))
    elif isinstance(payload, list) and payload and isinstance(payload[0], dict):
        LOG.info(
            "%s is a list of %d; first item fields: %s",
            label, len(payload), ", ".join(sorted(payload[0])),
        )
    else:
        LOG.info("%s is %s", label, type(payload).__name__)


def store_object(bucket, key, payload):
    """Write one JSON object to Bronze."""
    _s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=json.dumps(payload, separators=(",", ":")).encode("utf-8"),
        ContentType="application/json",
    )


def store_lines(bucket, key, rows):
    """Write a list of objects as JSON Lines, one object per line.

    Bronze tables read one JSON document per line, so a pretty-printed or
    multi-line array would be parsed as fragments. Returns how many landed.
    """
    if not rows:
        return 0
    payload = "\n".join(json.dumps(r, separators=(",", ":")) for r in rows)
    _s3.put_object(
        Bucket=bucket,
        Key=key,
        Body=payload.encode("utf-8"),
        ContentType="application/x-ndjson",
    )
    return len(rows)


def store_event(bucket, prefix, event):
    """Write one viewing session to Bronze, keyed by its own event_key."""
    event_key = event.get("event_key")
    day = (event.get("received_at") or "")[:10]
    if not event_key or not day:
        LOG.warning("event missing event_key or received_at; skipping")
        return False
    store_object(bucket, f"{prefix}/dt={day}/{event_key}.json", event)
    return True


def pull_media_metadata(bucket, prefix, media_id, run_day, token, first):
    """Medias#show: title, hashed_id, created_at, duration and friends."""
    media = fetch(f"medias/{media_id}.json", {}, token)
    if first:
        log_shape("medias", media)
    if not isinstance(media, dict):
        LOG.warning("medias/%s did not return an object; skipping", media_id)
        return 0
    store_object(bucket, f"{prefix}/dt={run_day}/{media_id}.json", media)
    return 1


def pull_media_stats(bucket, prefix, media_id, run_day, start_date, end_date,
                     token, first):
    """Media stats by date: plays, play rate, watch time, one row per day."""
    rows = fetch(
        f"stats/medias/{media_id}/by_date.json",
        {"start_date": start_date, "end_date": end_date},
        token,
    )
    if first:
        log_shape("stats/medias/by_date", rows)
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        LOG.warning("by_date for %s returned %s; skipping", media_id, type(rows).__name__)
        return 0
    tagged = [dict(r, media_id=media_id) for r in rows if isinstance(r, dict)]
    return store_lines(bucket, f"{prefix}/dt={run_day}/{media_id}.json", tagged)


def main():
    args = job_args(sys.argv)
    bucket = args["bronze_bucket"]
    events_prefix = args.get("bronze_prefix", "bronze/wistia/events")
    media_prefix = args.get("media_prefix", "bronze/wistia/medias")
    stats_prefix = args.get("stats_prefix", "bronze/wistia/media_stats_daily")
    media_ids = [m.strip() for m in args["media_ids"].split(",") if m.strip()]
    start_date, end_date = window(args)
    token = api_token(args["secret_id"])
    run_day = dt.datetime.now(dt.timezone.utc).date().isoformat()

    LOG.info("window %s to %s across %d media", start_date, end_date, len(media_ids))

    medias = stat_rows = total = stored = 0
    for n, media_id in enumerate(media_ids):
        first = n == 0

        medias += pull_media_metadata(
            bucket, media_prefix, media_id, run_day, token, first
        )
        stat_rows += pull_media_stats(
            bucket, stats_prefix, media_id, run_day, start_date, end_date,
            token, first,
        )

        count = 0
        for event in paginate(
            "stats/events.json",
            {"media_id": media_id, "start_date": start_date, "end_date": end_date},
            token,
        ):
            total += 1
            count += 1
            if first and count == 1:
                log_shape("stats/events", event)
            if store_event(bucket, events_prefix, event):
                stored += 1
        LOG.info("media %s: %d events", media_id, count)

    LOG.info(
        "medias %d, daily stat rows %d, events fetched %d stored %d",
        medias, stat_rows, total, stored,
    )
    if total and not stored:
        raise RuntimeError("fetched events but stored none")
    if not medias:
        raise RuntimeError("no media metadata stored")


if __name__ == "__main__":
    main()