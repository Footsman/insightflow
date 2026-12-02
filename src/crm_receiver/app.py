"""Close CRM webhook receiver.

Verify the signature, land the raw payload in Bronze, return 200. The
owner lookup, the ten-minute delay and the Slack alert all happen later
off the back of the S3 object, never inside this request.
"""

from __future__ import annotations

import json
import logging
import os

from common import ingest, signatures

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)

SECRET_ID = os.environ.get("CLOSE_SECRET_ID", "")
PREFIX = os.environ.get("CRM_PREFIX", "bronze/crm/events")


def _lead_id(body: bytes) -> str | None:
    """Pull the lead id out of the payload for the object name.

    The brief specifies crm_event_{lead_id}.json, so the lead id is the
    name. One lead can emit several events, so a later event overwrites
    an earlier one for the same lead on the same UTC day. That is a known
    limitation of the specified convention, and it is inert while every
    event arriving is `created`.
    """
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        LOG.warning("payload did not parse as JSON; storing under a generated name")
        return None

    return (parsed.get("event") or {}).get("lead_id")


def handler(event, _context):
    body = ingest.raw_body(event)
    headers = event.get("headers") or {}

    key = ingest.signing_key(SECRET_ID)
    verified = False

    if key:
        try:
            signatures.verify_close(body, headers, key)
            verified = True
        except signatures.SignatureError as exc:
            return ingest.unauthorized(f"close: {exc}")
    elif ingest.ALLOW_UNVERIFIED:
        LOG.warning(
            "ACCEPTING UNVERIFIED DELIVERY: no Close signing key in %s. "
            "This is only acceptable during initial handover. Populate the "
            "secret and set ALLOW_UNVERIFIED=false.",
            SECRET_ID,
        )
    else:
        return ingest.unauthorized("close: no signing key configured")

    name = f"crm_event_{ingest.safe_name(_lead_id(body), 'unknown')}.json"
    ingest.put_raw(ingest.object_key(PREFIX, name), body, verified)

    return ingest.ok()
