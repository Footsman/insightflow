"""Shared helpers for the webhook receivers.

The receiver's contract is narrow on purpose: authenticate the sender,
put the exact bytes in S3, acknowledge. Anything that can fail and is
not one of those three things belongs downstream, because a push source
that gives up retrying has lost the event permanently.
"""

from __future__ import annotations

import base64
import datetime as dt
import json
import logging
import os
import uuid

import boto3
from botocore.exceptions import ClientError

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)

BRONZE_BUCKET = os.environ.get("BRONZE_BUCKET", "")
ALLOW_UNVERIFIED = os.environ.get("ALLOW_UNVERIFIED", "false").lower() == "true"

_s3 = boto3.client("s3")
_secrets = boto3.client("secretsmanager")
_secret_cache: dict[str, str] = {}


def raw_body(event: dict) -> bytes:
    """Return the request body as the bytes the sender signed.

    API Gateway hands text bodies through as a string and binary ones
    base64-encoded. Both are converted back without parsing, because any
    round trip through json.loads/json.dumps would reorder keys and
    change whitespace, and the signature is over the original bytes.
    """
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(body)
    return body.encode("utf-8")


def signing_key(secret_id: str) -> str:
    """Fetch a signing key, cached for the life of the execution environment.

    Returns an empty string when the secret does not exist yet, which is
    the expected state between deploying the endpoint and the SME
    creating the subscription.
    """
    if not secret_id:
        return ""
    if secret_id in _secret_cache:
        return _secret_cache[secret_id]

    try:
        response = _secrets.get_secret_value(SecretId=secret_id)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in ("ResourceNotFoundException", "AccessDeniedException"):
            LOG.warning("signing key %s unavailable (%s)", secret_id, code)
            return ""
        raise

    value = response.get("SecretString", "") or ""
    # Accept either a bare string or {"signing_key": "..."} so it does not
    # matter which shape the key is stored in.
    if value.startswith("{"):
        try:
            value = json.loads(value).get("signing_key", "")
        except json.JSONDecodeError:
            pass

    _secret_cache[secret_id] = value
    return value


def object_key(prefix: str, name: str, now: dt.datetime | None = None) -> str:
    """Build a deterministic Bronze key, partitioned by ingest date.

    Deterministic matters: a redelivered event overwrites its own object
    rather than creating a second one, so replay is idempotent for free.
    """
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%d")
    return f"{prefix}/dt={stamp}/{name}"


def put_raw(key: str, body: bytes, verified: bool) -> None:
    """Write the untouched payload to Bronze."""
    _s3.put_object(
        Bucket=BRONZE_BUCKET,
        Key=key,
        Body=body,
        ContentType="application/json",
        Metadata={"signature": "verified" if verified else "unverified"},
    )
    LOG.info("stored %s (%d bytes, signature=%s)", key, len(body),
             "verified" if verified else "unverified")


def safe_name(value: str | None, fallback_prefix: str) -> str:
    """Return a filesystem-safe identifier, inventing one if needed.

    An event whose identifier cannot be read is still stored. Losing a
    payload because it was awkward to name would be the worst possible
    trade.
    """
    if value:
        cleaned = "".join(c for c in value if c.isalnum() or c in "-_")
        if cleaned:
            return cleaned
    return f"{fallback_prefix}-{uuid.uuid4().hex}"


def ok(message: str = "accepted") -> dict:
    return {"statusCode": 200, "body": json.dumps({"status": message})}


def unauthorized(reason: str) -> dict:
    LOG.warning("rejected delivery: %s", reason)
    return {"statusCode": 401, "body": json.dumps({"status": "rejected"})}
