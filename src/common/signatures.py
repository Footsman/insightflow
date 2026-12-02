"""HMAC verification for Close and Calendly webhook deliveries.

The two providers use the same algorithm (HMAC-SHA256) over different
messages, and their keys are encoded differently. They are deliberately
kept as separate functions: a shared implementation invites a bug where
one provider's construction is quietly applied to the other.

    Close     message = timestamp + raw_body          key = hex-decoded
    Calendly  message = timestamp + "." + raw_body    key = utf-8 bytes

Both verify against the exact bytes received. Re-serialising parsed JSON
changes key order and whitespace, which breaks the signature.
"""

from __future__ import annotations

import hashlib
import hmac
import time

DEFAULT_MAX_AGE_SECONDS = 300


class SignatureError(Exception):
    """Raised when a delivery cannot be authenticated."""


def _header(headers: dict, name: str) -> str | None:
    """Case-insensitive header lookup.

    API Gateway lowercases header names, but direct invocations and tests
    may not, so do not rely on it.
    """
    if not headers:
        return None
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return None


def _check_age(timestamp: str, max_age_seconds: int) -> None:
    """Reject deliveries old enough to be a replay."""
    try:
        sent_at = int(timestamp)
    except (TypeError, ValueError) as exc:
        raise SignatureError("signature timestamp is not an integer") from exc

    age = time.time() - sent_at
    if age > max_age_seconds:
        raise SignatureError(f"delivery is {int(age)}s old, limit is {max_age_seconds}s")
    # A small negative age is ordinary clock skew between us and the sender.
    if age < -max_age_seconds:
        raise SignatureError("delivery timestamp is implausibly far in the future")


def verify_close(
    raw_body: bytes,
    headers: dict,
    signing_key: str,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> None:
    """Verify a Close delivery, or raise SignatureError.

    Close sends close-sig-timestamp and close-sig-hash, and signs the
    timestamp concatenated directly with the payload. The signing key is
    hex, so it is decoded to bytes before use.
    """
    timestamp = _header(headers, "close-sig-timestamp")
    provided = _header(headers, "close-sig-hash")
    if not timestamp or not provided:
        raise SignatureError("missing Close signature headers")

    _check_age(timestamp, max_age_seconds)

    try:
        key = bytes.fromhex(signing_key)
    except ValueError as exc:
        raise SignatureError("Close signing key is not valid hex") from exc

    message = timestamp.encode("utf-8") + raw_body
    expected = hmac.new(key, message, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected, provided):
        raise SignatureError("Close signature mismatch")


def verify_calendly(
    raw_body: bytes,
    headers: dict,
    signing_key: str,
    max_age_seconds: int = DEFAULT_MAX_AGE_SECONDS,
) -> None:
    """Verify a Calendly delivery, or raise SignatureError.

    Calendly sends one header shaped 't=<timestamp>,v1=<hex signature>'
    and signs timestamp + '.' + raw body. The signing key is used as-is,
    not hex-decoded. It is returned once, when the subscription is
    created, and cannot be retrieved afterwards.
    """
    header = _header(headers, "calendly-webhook-signature")
    if not header:
        raise SignatureError("missing Calendly-Webhook-Signature header")

    parts = {}
    for chunk in header.split(","):
        key, _, value = chunk.partition("=")
        if value:
            parts[key.strip()] = value.strip()

    timestamp = parts.get("t")
    provided = parts.get("v1")
    if not timestamp or not provided:
        raise SignatureError("Calendly signature header is malformed")

    _check_age(timestamp, max_age_seconds)

    message = timestamp.encode("utf-8") + b"." + raw_body
    expected = hmac.new(signing_key.encode("utf-8"), message, hashlib.sha256).hexdigest()

    if not hmac.compare_digest(expected, provided):
        raise SignatureError("Calendly signature mismatch")
