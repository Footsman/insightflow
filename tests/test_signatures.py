"""Tests for the two signature schemes.

These matter more than they look. The failure mode of a wrong HMAC
construction is not a crash: it is every delivery being rejected with a
401, which looks exactly like a misconfigured subscription on the other
side and is miserable to diagnose once real traffic is flowing.
"""

import hashlib
import hmac
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from common.signatures import (  # noqa: E402
    SignatureError,
    verify_calendly,
    verify_close,
)

CLOSE_KEY_HEX = "4f2a9c1e5b7d4e8a9c217d4e5f6a8b90"
CALENDLY_KEY = "cal_test_signing_key_9f3b"
BODY = b'{"event":{"lead_id":"lead_abc123","data":{"display_name":"Lowell Bast"}}}'


def close_headers(body=BODY, key_hex=CLOSE_KEY_HEX, timestamp=None):
    ts = str(timestamp if timestamp is not None else int(time.time()))
    sig = hmac.new(bytes.fromhex(key_hex), ts.encode() + body, hashlib.sha256).hexdigest()
    return {"Close-Sig-Timestamp": ts, "Close-Sig-Hash": sig}


def calendly_headers(body=BODY, key=CALENDLY_KEY, timestamp=None):
    ts = str(timestamp if timestamp is not None else int(time.time()))
    sig = hmac.new(key.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
    return {"Calendly-Webhook-Signature": f"t={ts},v1={sig}"}


class TestClose:
    def test_valid_signature_passes(self):
        verify_close(BODY, close_headers(), CLOSE_KEY_HEX)

    def test_header_lookup_is_case_insensitive(self):
        headers = {k.lower(): v for k, v in close_headers().items()}
        verify_close(BODY, headers, CLOSE_KEY_HEX)

    def test_tampered_body_fails(self):
        headers = close_headers()
        with pytest.raises(SignatureError, match="mismatch"):
            verify_close(BODY + b" ", headers, CLOSE_KEY_HEX)

    def test_wrong_key_fails(self):
        with pytest.raises(SignatureError, match="mismatch"):
            verify_close(BODY, close_headers(), "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa")

    def test_missing_headers_fail(self):
        with pytest.raises(SignatureError, match="missing"):
            verify_close(BODY, {}, CLOSE_KEY_HEX)

    def test_stale_delivery_fails(self):
        old = int(time.time()) - 3600
        with pytest.raises(SignatureError, match="old"):
            verify_close(BODY, close_headers(timestamp=old), CLOSE_KEY_HEX)

    def test_non_hex_key_is_reported_clearly(self):
        with pytest.raises(SignatureError, match="hex"):
            verify_close(BODY, close_headers(), "not-hex-at-all")


class TestCalendly:
    def test_valid_signature_passes(self):
        verify_calendly(BODY, calendly_headers(), CALENDLY_KEY)

    def test_tampered_body_fails(self):
        with pytest.raises(SignatureError, match="mismatch"):
            verify_calendly(BODY + b" ", calendly_headers(), CALENDLY_KEY)

    def test_malformed_header_fails(self):
        with pytest.raises(SignatureError, match="malformed"):
            verify_calendly(BODY, {"Calendly-Webhook-Signature": "garbage"}, CALENDLY_KEY)

    def test_stale_delivery_fails(self):
        old = int(time.time()) - 3600
        with pytest.raises(SignatureError, match="old"):
            verify_calendly(BODY, calendly_headers(timestamp=old), CALENDLY_KEY)


class TestSchemesAreNotInterchangeable:
    """The whole reason these are separate functions.

    Calendly's message has a period between timestamp and body; Close's
    does not. A shared implementation would verify one provider and
    silently reject the other.
    """

    def test_close_signature_rejected_by_calendly_verifier(self):
        ts = str(int(time.time()))
        close_sig = hmac.new(
            CALENDLY_KEY.encode(), ts.encode() + BODY, hashlib.sha256
        ).hexdigest()
        headers = {"Calendly-Webhook-Signature": f"t={ts},v1={close_sig}"}
        with pytest.raises(SignatureError, match="mismatch"):
            verify_calendly(BODY, headers, CALENDLY_KEY)

    def test_calendly_signature_rejected_by_close_verifier(self):
        ts = str(int(time.time()))
        cal_sig = hmac.new(
            bytes.fromhex(CLOSE_KEY_HEX), ts.encode() + b"." + BODY, hashlib.sha256
        ).hexdigest()
        headers = {"Close-Sig-Timestamp": ts, "Close-Sig-Hash": cal_sig}
        with pytest.raises(SignatureError, match="mismatch"):
            verify_close(BODY, headers, CLOSE_KEY_HEX)
