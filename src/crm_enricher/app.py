"""Merge a Close lead with its owner record, then alert the team.

Triggered by an S3 event notification on the Bronze CRM prefix, delivered
through an SQS queue whose DelaySeconds is 600. That delay is the brief's
requirement: the CRM is given ten minutes to assign a lead owner before
the lookup is attempted.

Measured on 2026-12-03, the upstream publishes a lead's owner file later
than that. Lead lead_ntNmeg... was created at 17:07:30Z, the first lookup
ran at 17:17:33Z and got nothing, and the file was present by 17:26Z. So
ten minutes is not long enough, and an alert sent at the first miss
carries three empty fields.

Rather than lengthen the delay the brief specifies, a miss re-queues the
message with a short delay and looks again, up to MAX_ATTEMPTS. The first
lookup still happens only after the full ten minutes, so the requirement
is met as written. When the attempts are exhausted the alert goes out
anyway with the owner fields blank and a line saying so, because a late
lead is more useful to the team than no lead.

The lookup bucket answers a missing key with 403 rather than 404: it
allows GetObject but not ListBucket. Both codes mean "not published yet".
Only a server error or an unreachable host is retryable in the SQS sense.
Those go back through the redrive policy and on to the dead-letter queue,
which therefore means the enricher is broken rather than the owner being
slow.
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
RETRY_QUEUE_URL = os.environ["RETRY_QUEUE_URL"]
MAX_ATTEMPTS = int(os.environ.get("MAX_ATTEMPTS", "6"))
RETRY_DELAY_SECONDS = int(os.environ.get("RETRY_DELAY_SECONDS", "120"))
TIMEOUT = 10

_s3 = boto3.client("s3")
_sns = boto3.client("sns")
_sqs = boto3.client("sqs")


class Retryable(Exception):
    """The lookup failed in a way that may succeed on a later attempt."""


def read_bronze(bucket: str, key: str) -> dict:
    """Load the raw webhook payload the receiver landed."""
    body = _s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    return json.loads(body)


def fetch_owner(lead_id: str) -> dict | None:
    """Fetch the lead-owner record. None means it is not published yet.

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


def requeue(bucket: str, key: str, attempt: int) -> None:
    """Ask for another look at this object after a short delay.

    DelaySeconds on the message overrides the queue's own 600, so a retry
    waits RETRY_DELAY_SECONDS rather than another full ten minutes. The
    body is our own shape rather than an S3 notification, which is how
    the handler knows to carry the attempt count forward.
    """
    _sqs.send_message(
        QueueUrl=RETRY_QUEUE_URL,
        MessageBody=json.dumps(
            {
                "insightflow_retry": {
                    "bucket": bucket,
                    "key": key,
                    "attempt": attempt,
                }
            }
        ),
        DelaySeconds=RETRY_DELAY_SECONDS,
    )


def merge(payload: dict, owner: dict | None, attempt: int = 1) -> dict:
    """Lead and owner joined on lead_id, with provenance kept separate.

    The two sides are not flattened into one another: a reader can always
    tell which system said what, whether the owner lookup resolved, and
    how many looks it took.
    """
    event = payload.get("event") or {}
    return {
        "lead_id": event.get("lead_id"),
        "enriched_at": _now(),
        "owner_found": owner is not None,
        "lookup_attempts": attempt,
        "crm_event": event,
        "lead_owner_record": owner,
    }


def alert_body(payload: dict, owner: dict | None, attempt: int = 1) -> str:
    """The seven fields the brief names, in the order it names them."""
    event = payload.get("event") or {}
    data = event.get("data") or {}
    found = owner is not None
    owner = owner or {}
    lines = [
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
    if not found:
        lines += [
            "",
            f"Email, Lead Owner and Funnel come from the lead-owner lookup,"
            f" which had not published this lead after {attempt} attempts.",
        ]
    return "\n".join(lines)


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


def handle_object(bucket: str, key: str, attempt: int = 1) -> None:
    """One Bronze object: read, look up, and either retry or finish.

    Nothing is stored and no alert is sent while retries remain, so a
    lead produces exactly one enriched object and one email however many
    looks the owner takes.
    """
    payload = read_bronze(bucket, key)
    lead_id = (payload.get("event") or {}).get("lead_id")
    if not lead_id:
        LOG.warning("%s has no event.lead_id; nothing to enrich", key)
        return

    owner = fetch_owner(lead_id)

    if owner is None and attempt < MAX_ATTEMPTS:
        LOG.info(
            "owner for %s not published yet (attempt %s of %s); looking again in %ss",
            lead_id,
            attempt,
            MAX_ATTEMPTS,
            RETRY_DELAY_SECONDS,
        )
        requeue(bucket, key, attempt + 1)
        return

    record = merge(payload, owner, attempt)
    stored_key = store(record)

    _sns.publish(
        TopicArn=ALERT_TOPIC_ARN,
        Subject="New Lead Alert",
        Message=alert_body(payload, owner, attempt),
    )
    LOG.info(
        "enriched %s owner_found=%s attempts=%s stored=%s",
        lead_id,
        owner is not None,
        attempt,
        stored_key,
    )


def handler(event, _context):
    """SQS batch. Failures are reported per message, not per batch.

    Two message shapes arrive here: an S3 event notification for a lead's
    first look, and our own retry envelope for every look after that.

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
            retry = body.get("insightflow_retry")
            if retry:
                handle_object(retry["bucket"], retry["key"], int(retry["attempt"]))
            else:
                for s3_record in body.get("Records", []):
                    bucket = s3_record["s3"]["bucket"]["name"]
                    key = urllib.parse.unquote_plus(s3_record["s3"]["object"]["key"])
                    handle_object(bucket, key)
        except Exception:
            LOG.exception("message %s failed", message_id)
            failures.append({"itemIdentifier": message_id})

    return {"batchItemFailures": failures}