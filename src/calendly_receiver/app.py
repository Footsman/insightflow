"""Calendly webhook receiver.

Same contract as the CRM receiver. Campaign filtering is deliberately
not done here: every delivery is kept raw, and the three paid-ads event
types are selected downstream in Silver, so nothing is discarded at the
door on the strength of a rule that may change.
"""

from __future__ import annotations

import json
import logging
import os

from common import ingest, signatures

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)

SECRET_ID = os.environ.get("CALENDLY_SECRET_ID", "")
PREFIX = os.environ.get("CALENDLY_PREFIX", "bronze/calendly/events")


def _name_parts(body: bytes) -> tuple[str | None, str | None]:
    """Invitee identifier and action, which together identify one delivery.

    The invitee UUID alone is not enough: created and canceled carry the
    same payload.uri, so naming by UUID alone lets a cancellation
    overwrite the booking it cancels.
    """
    try:
        parsed = json.loads(body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        LOG.warning("payload did not parse as JSON; storing under a generated name")
        return None, None

    uri = (parsed.get("payload") or {}).get("uri") or ""
    invitee = uri.rstrip("/").rsplit("/", 1)[-1] or None
    action = (parsed.get("event") or "").rsplit(".", 1)[-1] or None
    return invitee, action


def handler(event, _context):
    body = ingest.raw_body(event)
    headers = event.get("headers") or {}

    key = ingest.signing_key(SECRET_ID)
    verified = False

    if key:
        try:
            signatures.verify_calendly(body, headers, key)
            verified = True
        except signatures.SignatureError as exc:
            return ingest.unauthorized(f"calendly: {exc}")
    elif ingest.ALLOW_UNVERIFIED:
        LOG.warning(
            "ACCEPTING UNVERIFIED DELIVERY: no Calendly signing key in %s. "
            "This is only acceptable during initial handover. Populate the "
            "secret and set ALLOW_UNVERIFIED=false.",
            SECRET_ID,
        )
    else:
        return ingest.unauthorized("calendly: no signing key configured")

    invitee, action = _name_parts(body)
    name = (
        f"invitee_{ingest.safe_name(invitee, 'unknown')}"
        f"_{ingest.safe_name(action, 'event')}.json"
    )
    ingest.put_raw(ingest.object_key(PREFIX, name), body, verified)

    return ingest.ok()
