"""End-to-end smoke tests for the two receivers, with AWS stubbed out."""

import base64
import hashlib
import hmac
import json
import os
import sys
import time
from pathlib import Path

import pytest

os.environ.setdefault("AWS_DEFAULT_REGION", "us-west-1")
os.environ["BRONZE_BUCKET"] = "test-bucket"

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from common import ingest  # noqa: E402

CLOSE_KEY_HEX = "4f2a9c1e5b7d4e8a9c217d4e5f6a8b90"
CALENDLY_KEY = "cal_test_signing_key_9f3b"


class FakeS3:
    def __init__(self):
        self.puts = []

    def put_object(self, **kwargs):
        self.puts.append(kwargs)


@pytest.fixture
def s3(monkeypatch):
    fake = FakeS3()
    monkeypatch.setattr(ingest, "_s3", fake)
    monkeypatch.setattr(ingest, "BRONZE_BUCKET", "test-bucket")
    ingest._secret_cache.clear()
    return fake


def use_key(monkeypatch, value):
    monkeypatch.setattr(ingest, "signing_key", lambda _id: value)


def api_event(body: bytes, headers: dict, b64=False):
    return {
        "body": base64.b64encode(body).decode() if b64 else body.decode(),
        "isBase64Encoded": b64,
        "headers": headers,
    }


def test_crm_valid_delivery_lands_in_bronze(s3, monkeypatch):
    from crm_receiver import app

    use_key(monkeypatch, CLOSE_KEY_HEX)
    body = json.dumps({"event": {"id": "ev_abc123", "lead_id": "lead_abc123"}}).encode()
    ts = str(int(time.time()))
    sig = hmac.new(bytes.fromhex(CLOSE_KEY_HEX), ts.encode() + body, hashlib.sha256).hexdigest()

    result = app.handler(
        api_event(body, {"close-sig-timestamp": ts, "close-sig-hash": sig}), None
    )

    assert result["statusCode"] == 200
    assert len(s3.puts) == 1
    put = s3.puts[0]
    assert put["Key"].endswith("crm_event_ev_abc123.json")
    assert put["Body"] == body, "stored bytes must be the bytes received"
    assert put["Metadata"]["signature"] == "verified"


def test_crm_bad_signature_is_rejected_and_nothing_stored(s3, monkeypatch):
    from crm_receiver import app

    use_key(monkeypatch, CLOSE_KEY_HEX)
    body = b'{"event":{"lead_id":"lead_abc123"}}'
    result = app.handler(
        api_event(body, {"close-sig-timestamp": str(int(time.time())), "close-sig-hash": "00"}),
        None,
    )

    assert result["statusCode"] == 401
    assert s3.puts == [], "a rejected delivery must not be stored"


def test_crm_unparseable_payload_is_still_stored(s3, monkeypatch):
    """Losing a push delivery is unrecoverable, so an awkward one is kept."""
    from crm_receiver import app

    use_key(monkeypatch, CLOSE_KEY_HEX)
    body = b"this is not json at all"
    ts = str(int(time.time()))
    sig = hmac.new(bytes.fromhex(CLOSE_KEY_HEX), ts.encode() + body, hashlib.sha256).hexdigest()

    result = app.handler(
        api_event(body, {"close-sig-timestamp": ts, "close-sig-hash": sig}), None
    )

    assert result["statusCode"] == 200
    assert len(s3.puts) == 1
    assert "crm_event_unknown-" in s3.puts[0]["Key"]


def test_crm_without_key_accepts_only_when_allowed(s3, monkeypatch):
    from crm_receiver import app

    use_key(monkeypatch, "")
    body = b'{"event":{"lead_id":"lead_xyz"}}'

    monkeypatch.setattr(ingest, "ALLOW_UNVERIFIED", False)
    assert app.handler(api_event(body, {}), None)["statusCode"] == 401
    assert s3.puts == []

    monkeypatch.setattr(ingest, "ALLOW_UNVERIFIED", True)
    assert app.handler(api_event(body, {}), None)["statusCode"] == 200
    assert s3.puts[0]["Metadata"]["signature"] == "unverified"


def test_calendly_valid_delivery_uses_invitee_uuid(s3, monkeypatch):
    from calendly_receiver import app

    use_key(monkeypatch, CALENDLY_KEY)
    body = json.dumps(
        {
            "event": "invitee.created",
            "payload": {
                "uri": "https://api.calendly.com/scheduled_events/1ac9e88e/invitees/22a0f2d6-1bde"
            },
        }
    ).encode()
    ts = str(int(time.time()))
    sig = hmac.new(CALENDLY_KEY.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()

    result = app.handler(
        api_event(body, {"calendly-webhook-signature": f"t={ts},v1={sig}"}), None
    )

    assert result["statusCode"] == 200
    assert s3.puts[0]["Key"].endswith("invitee_22a0f2d6-1bde_created.json")
    assert s3.puts[0]["Metadata"]["signature"] == "verified"


def test_base64_bodies_round_trip_byte_identically(s3, monkeypatch):
    """Signature verification is over bytes, so decoding must be exact."""
    from calendly_receiver import app

    use_key(monkeypatch, CALENDLY_KEY)
    body = '{"payload":{"uri":"https://x/invitees/abc"},"note":"café"}'.encode("utf-8")
    ts = str(int(time.time()))
    sig = hmac.new(CALENDLY_KEY.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()

    result = app.handler(
        api_event(body, {"calendly-webhook-signature": f"t={ts},v1={sig}"}, b64=True), None
    )

    assert result["statusCode"] == 200
    assert s3.puts[0]["Body"] == body


def test_object_key_is_deterministic_so_replay_overwrites():
    import datetime as dt

    fixed = dt.datetime(2026, 11, 18, tzinfo=dt.timezone.utc)
    first = ingest.object_key("bronze/crm/events", "crm_event_lead_1.json", fixed)
    second = ingest.object_key("bronze/crm/events", "crm_event_lead_1.json", fixed)
    assert first == second == "bronze/crm/events/dt=2026-11-18/crm_event_lead_1.json"

def test_two_events_for_one_lead_do_not_collide(s3, monkeypatch):
    """lead.updated must not overwrite lead.created for the same lead."""
    from crm_receiver import app

    use_key(monkeypatch, CLOSE_KEY_HEX)
    for event_id, action in (("ev_first", "created"), ("ev_second", "updated")):
        body = json.dumps(
            {"event": {"id": event_id, "lead_id": "lead_abc123", "action": action}}
        ).encode()
        ts = str(int(time.time()))
        sig = hmac.new(
            bytes.fromhex(CLOSE_KEY_HEX), ts.encode() + body, hashlib.sha256
        ).hexdigest()
        app.handler(
            api_event(body, {"close-sig-timestamp": ts, "close-sig-hash": sig}), None
        )

    keys = {put["Key"] for put in s3.puts}
    assert len(keys) == 2, f"both events must survive, got {keys}"


def test_two_events_for_one_invitee_do_not_collide(s3, monkeypatch):
    """A cancellation must not overwrite the booking it cancels."""
    from calendly_receiver import app

    use_key(monkeypatch, CALENDLY_KEY)
    uri = "https://api.calendly.com/scheduled_events/1ac9e88e/invitees/22a0f2d6-1bde"

    for event_type in ("invitee.created", "invitee.canceled"):
        body = json.dumps({"event": event_type, "payload": {"uri": uri}}).encode()
        ts = str(int(time.time()))
        sig = hmac.new(
            CALENDLY_KEY.encode(), ts.encode() + b"." + body, hashlib.sha256
        ).hexdigest()
        app.handler(
            api_event(body, {"calendly-webhook-signature": f"t={ts},v1={sig}"}), None
        )

    keys = {put["Key"] for put in s3.puts}
    assert len(keys) == 2, f"both events must survive, got {keys}"
