#!/usr/bin/env python3
"""Send a correctly signed test delivery to a deployed endpoint.

Used twice: once to prove the endpoint works before handing the URL
over, and later as the body of the canary job that checks the whole
push path end to end while the pipeline is running.

    python3 scripts/send_test_event.py --url https://.../crm --source close
    python3 scripts/send_test_event.py --url https://.../crm --source close --key <hex>
"""

import argparse
import hashlib
import hmac
import json
import time
import urllib.request

CLOSE_SAMPLE = {
    "subscription_id": "whsub_canary",
    "event": {
        "id": "ev_canary",
        "lead_id": "lead_canary_do_not_process",
        "action": "created",
        "object_type": "lead",
        "data": {"display_name": "Canary Test", "status_label": "Potential"},
    },
    "_canary": True,
}

CALENDLY_SAMPLE = {
    "event": "invitee.created",
    "created_at": "2026-11-18T00:00:00.000000Z",
    "payload": {
        "uri": "https://api.calendly.com/scheduled_events/canary/invitees/canary-do-not-process",
        "email": "canary@example.com",
    },
    "_canary": True,
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--source", choices=["close", "calendly"], required=True)
    parser.add_argument("--key", default="", help="Signing key; omit to send unsigned")
    args = parser.parse_args()

    sample = CLOSE_SAMPLE if args.source == "close" else CALENDLY_SAMPLE
    body = json.dumps(sample).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    timestamp = str(int(time.time()))

    if args.key and args.source == "close":
        sig = hmac.new(bytes.fromhex(args.key), timestamp.encode() + body, hashlib.sha256)
        headers["Close-Sig-Timestamp"] = timestamp
        headers["Close-Sig-Hash"] = sig.hexdigest()
    elif args.key:
        sig = hmac.new(args.key.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
        headers["Calendly-Webhook-Signature"] = f"t={timestamp},v1={sig.hexdigest()}"
    else:
        print("No key given: sending unsigned. This only succeeds while "
              "AllowUnverified is true.")

    request = urllib.request.Request(args.url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            print(f"{response.status} {response.read().decode()}")
            return 0
    except urllib.error.HTTPError as exc:
        print(f"{exc.code} {exc.read().decode()}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
