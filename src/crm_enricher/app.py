"""Merge a Close lead with its owner record, then alert the team.

Triggered by an S3 event notification on the Bronze CRM prefix, delivered
through an SQS queue whose DelaySeconds is 600. That delay is the brief's
requirement: the CRM is given ten minutes to assign a lead owner before
the lookup is attempted.

A missing owner record is not a failure. The lookup bucket holds current
leads, so a lead with no file will never acquire one by being retried, and
retrying would fill the DLQ with messages that can never succeed. Only a
server error or an unreachable host is treated as retryable.
"""

from __future__ import annotations

import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

import boto3

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)

BRONZE_BUCKET = os.environ["BRONZE_BUCKET"]
ENRICHED_PREFIX = os.environ.get("ENRICHED_PREFIX", "enriched/crm/leads")
LOOKUP_BASE = os.environ.get(
    "LOOKUP_BASE", "https://dea-lead-owner.s3.us-east-1.amazonaws.com"
)
ALERT_TOPIC_ARN = os.environ["ALERT_TOPIC_ARN"]
TIMEOUT = 10

_s3 = boto3.client("s3")
_sns = boto3.client("sns")


class Retryable(Exception):
    """The lookup failed in a way that may succeed on a later attempt."""


def read_bronze(bucket: str, key: str) -> dict:
    """Load the raw webhook payload the receiver landed."""
    body = _s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    return json.loads(body)


def fetch_owner(lead_id: str) -> dict | None:
    """Fetch the lead-owner record. None means it is genuinely absent.

    A public bucket without ListBucket answers a missing key with 403
    rather than 404, so both codes mean the same thing here.
    """
    url = f"{LOOKUP_BASE}/{urllib.parse.quote(lead_id)}.json"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 404):
            LOG.warning("no owner record for %s (HTTP %s)", lead_id, exc.code)
            return None
        raise Retryable(f"lookup returned HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise Retryable(f"lookup unreachable: {exc}") from exc


def merge(payload: dict, owner: dict | None) -> dict:
    """Lead and owner joined on lead_id, with provenance kept separate.

    The two sides are not flattened into one another: a reader can always
    tell which system said what, and whether the owner lookup resolved.
    """
    event = payload.get("event") or {}
    return {
        "lead_id": event.get("lead_id"),
        "enriched_at": _now(),
        "owner_found": owner is not None,
        "crm_event": event,
        "lead_owner_record": owner,
    }


def alert_body(payload: dict, owner: dict | None) -> str:
    """The seven fields the brief names, in the order it names them."""
    event = payload.get("event") or {}
    data = event.get("data") or {}
    owner = owner or {}
    return "\n".join(
        [
            "New Lead Alert",
            "",
            f"Name: {data.get('display_name') or '-'}",
            f"Lead ID: {event.get('lead_id') or '-'}",
            f"Created Date: {event.get('date_created') or '-'}",
            f"Label: {data.get('status_label') or '-'}",
            f"Email: {owner.get('lead_email') or '-'}",
            f"Lead Owner: {owner.get('lead_owner') or '-'}",
            f"Funnel: {owner.get('funnel') or '-'}",
        ]
    )


def _now() -> str:
    import datetime as dt

    return dt.datetime.now(dt.timezone.utc).isoformat()


def store(record: dict) -> str:
    """Write the merged record to the target prefix, keyed by lead_id.

    Deterministic by lead id, so replaying a message overwrites rather
    than duplicating.
    """
    lead_id = record["lead_id"] or "unknown"
    day = record["enriched_at"][:10]
    key = f"{ENRICHED_PREFIX}/dt={day}/{lead_id}.json"
    _s3.put_object(
        Bucket=BRONZE_BUCKET,
        Key=key,
        Body=json.dumps(record, separators=(",", ":")).encode("utf-8"),
        ContentType="application/json",
    )
    return key


def handle_object(bucket: str, key: str) -> None:
    """One Bronze object: read, look up, merge, store, alert."""
    payload = read_bronze(bucket, key)
    lead_id = (payload.get("event") or {}).get("lead_id")
    if not lead_id:
        LOG.warning("%s has no event.lead_id; nothing to enrich", key)
        return

    owner = fetch_owner(lead_id)
    record = merge(payload, owner)
    stored_key = store(record)

    _sns.publish(
        TopicArn=ALERT_TOPIC_ARN,
        Subject="New Lead Alert",
        Message=alert_body(payload, owner),
    )
    LOG.info(
        "enriched %s owner_found=%s stored=%s", lead_id, owner is not None, stored_key
    )


def handler(event, _context):
    """SQS batch. Failures are reported per message, not per batch.

    ReportBatchItemFailures means one bad message does not send nine good
    ones back round for a second delivery.
    """
    failures = []

    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            body = json.loads(record["body"])
        except (json.JSONDecodeError, KeyError):
            LOG.warning("message %s is not JSON; dropping", message_id)
            continue

        if body.get("Event") == "s3:TestEvent":
            LOG.info("S3 test event; ignoring")
            continue

        try:
            for s3_record in body.get("Records", []):
                bucket = s3_record["s3"]["bucket"]["name"]
                key = urllib.parse.unquote_plus(s3_record["s3"]["object"]["key"])
                handle_object(bucket, key)
        except Exception:
            LOG.exception("message %s failed", message_id)
            failures.append({"itemIdentifier": message_id})

    return {"batchItemFailures": failures}
