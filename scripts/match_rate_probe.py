#!/usr/bin/env python3
"""Measure how often Wistia knows a viewer's email address.

Why this exists: the whole unified story in InsightFlow rests on joining
video viewers to Calendly bookings and Close leads by email. Close and
Calendly collect an email deliberately, so those two match well. Wistia
only knows an email when a Turnstile gate captured one, and a visitor
who never fills in a form has no email at any point.

That makes this one number the ceiling on person-level video
attribution. It is worth knowing before building anything on top of it,
not after.

Two coverage figures are reported, because they answer different
questions:

    visitor coverage  -> how much of silver_dim_visitor will carry a
                         person_key
    session coverage  -> how much of silver_fct_video_session will, and
                         this is the one gold_lead_journey depends on

Usage:
    set WISTIA_API_TOKEN=...          (PowerShell: $env:WISTIA_API_TOKEN="...")
    python scripts/match_rate_probe.py
    python scripts/match_rate_probe.py --media 8hunphufxp 9k4tbcdfg0
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

BASE_URL = "https://api.wistia.com/v1"
PER_PAGE = 100
MAX_PAGES = 50          # 5,000 records per endpoint is plenty to estimate a rate
REQUEST_PAUSE = 0.2     # be polite; the Stats API is rate limited
TIMEOUT = 60            # visitors.json is slow on busy accounts
VIABILITY_THRESHOLD = 0.20

DEFAULT_MEDIA = ["8hunphufxp", "9k4tbcdfg0"]


class ProbeError(RuntimeError):
    pass


def fetch(path: str, params: dict, token: str, use_basic: bool = False,
          timeout: int = TIMEOUT) -> list:
    """GET one page from the Stats API and return the decoded list.

    Wistia accepts either a bearer token or HTTP Basic with the literal
    username 'api' and the token as the password. Bearer is tried first
    and Basic is the documented fallback, so both are supported rather
    than guessing which the account is set up for.
    """
    url = f"{BASE_URL}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})

    if use_basic:
        raw = base64.b64encode(f"api:{token}".encode()).decode()
        request.add_header("Authorization", f"Basic {raw}")
    else:
        request.add_header("Authorization", f"Bearer {token}")

    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:
            if exc.code == 401 and not use_basic:
                # The account wants Basic rather than Bearer; retry that way.
                return fetch(path, params, token, use_basic=True, timeout=timeout)
            if exc.code == 429 or exc.code >= 500:
                wait = 2 ** attempt
                print(f"  {exc.code} from Wistia, retrying in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            raise ProbeError(f"{exc.code} from {path}: {exc.read().decode()[:200]}") from exc
        except TimeoutError:
            # Not a URLError, so this needs its own branch or it is fatal.
            wait = 2 ** attempt
            print(f"  timed out after {timeout}s, retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
            continue
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, TimeoutError):
                wait = 2 ** attempt
                print(f"  timed out after {timeout}s, retrying in {wait}s", file=sys.stderr)
                time.sleep(wait)
                continue
            raise ProbeError(f"could not reach Wistia: {reason}") from exc

    raise ProbeError(f"gave up on {path} after repeated errors")


def paginate(path: str, params: dict, token: str, fetcher=fetch):
    """Yield records until a short page says there are no more."""
    for page in range(1, MAX_PAGES + 1):
        batch = fetcher(path, {**params, "page": page, "per_page": PER_PAGE}, token)
        if not batch:
            return
        yield from batch
        if len(batch) < PER_PAGE:
            return
        time.sleep(REQUEST_PAUSE)
    print(f"  note: stopped at the {MAX_PAGES}-page cap for {path}", file=sys.stderr)


def has_email(record: dict) -> bool:
    """True when this record carries a usable email address.

    Visitors nest it under visitor_identity; events carry it at the top
    level. Blank strings count as absent, which they often are.
    """
    identity = record.get("visitor_identity") or {}
    email = identity.get("email") or record.get("email") or ""
    return bool(email.strip())


def measure_visitors(token: str, fetcher=fetch) -> dict:
    total = 0
    with_email = 0
    for visitor in paginate("stats/visitors.json", {}, token, fetcher):
        total += 1
        if has_email(visitor):
            with_email += 1
    return {"total": total, "with_email": with_email}


def measure_events(token: str, media_ids: list, fetcher=fetch) -> dict:
    """Count sessions, and the distinct viewers behind them.

    The viewer figure is derived from these events rather than from the
    account-wide visitors endpoint. That endpoint has no media filter,
    so on a shared account it counts people who watched unrelated
    videos. Scoping to the media in question is both faster and the only
    denominator that means anything here.
    """
    per_media = {}
    total = 0
    with_email = 0
    viewers: set[str] = set()
    viewers_with_email: set[str] = set()

    for media_id in media_ids:
        m_total = 0
        m_email = 0
        for event in paginate("stats/events.json", {"media_id": media_id}, token, fetcher):
            m_total += 1
            key = event.get("visitor_key")
            if key:
                viewers.add(key)
            if has_email(event):
                m_email += 1
                if key:
                    viewers_with_email.add(key)
        per_media[media_id] = {"total": m_total, "with_email": m_email}
        total += m_total
        with_email += m_email

    return {
        "total": total,
        "with_email": with_email,
        "per_media": per_media,
        "viewers": {"total": len(viewers), "with_email": len(viewers_with_email)},
    }


def rate(counts: dict) -> float:
    return counts["with_email"] / counts["total"] if counts["total"] else 0.0


def pct(value: float) -> str:
    return f"{value * 100:.1f}%"


def report(visitors: dict | None, events: dict) -> dict:
    """Print the coverage figures and a verdict.

    `visitors` may be None: the account-wide visitor count is the slow,
    expensive half and is not what the verdict turns on, so a run that
    only managed the session count is still useful.
    """
    session_rate = rate(events)
    visitor_rate = rate(visitors) if visitors else None

    print()
    print("Wistia email coverage")
    print("=" * 52)
    scoped = events.get("viewers")
    if scoped:
        print(f"  Viewers       {scoped['with_email']:>6} of {scoped['total']:<6} "
              f"{pct(rate(scoped)):>8}   (these media only)")
    if visitors:
        print(f"  All visitors  {visitors['with_email']:>6} of {visitors['total']:<6} "
              f"{pct(visitor_rate):>8}   (whole account)")
    print(f"  Sessions      {events['with_email']:>6} of {events['total']:<6} "
          f"{pct(session_rate):>8}")
    print()
    for media_id, counts in events["per_media"].items():
        print(f"    {media_id:<14} {counts['with_email']:>6} of {counts['total']:<6} "
              f"{pct(rate(counts)):>8}")
    print()

    if events["total"] == 0:
        verdict = "inconclusive"
        print("  No events returned. Either these media have no viewing")
        print("  history yet, or the token lacks the detailed-stats")
        print("  permission. Check before drawing any conclusion.")
    elif session_rate >= VIABILITY_THRESHOLD:
        verdict = "viable"
        print(f"  Above the {pct(VIABILITY_THRESHOLD)} threshold.")
        print("  Person-level video attribution is viable. Build")
        print("  gold_lead_journey, and publish this coverage figure")
        print("  beside every person-level number on the dashboard.")
    else:
        verdict = "not viable"
        print(f"  Below the {pct(VIABILITY_THRESHOLD)} threshold.")
        print("  Drop person-level stitching for video and report it at")
        print("  channel-day level instead. No required dashboard metric")
        print("  depends on the person-level join, so nothing is lost.")
    print()

    return {
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "viewer_coverage": round(rate(events["viewers"]), 4) if events.get("viewers") else None,
        "account_visitor_coverage": round(visitor_rate, 4) if visitor_rate is not None else None,
        "session_coverage": round(session_rate, 4),
        "threshold": VIABILITY_THRESHOLD,
        "verdict": verdict,
        "visitors": visitors,
        "events": events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", nargs="+", default=DEFAULT_MEDIA)
    parser.add_argument("--out", default="match_rate.json")
    parser.add_argument("--timeout", type=int, default=TIMEOUT,
                        help="seconds to wait per request (default 60)")
    parser.add_argument("--all-visitors", action="store_true",
                        help="also sweep every visitor in the account; slow, and on a\nshared account it counts people who watched unrelated videos")
    args = parser.parse_args()

    token = os.environ.get("WISTIA_API_TOKEN", "").strip()
    if not token:
        print("WISTIA_API_TOKEN is not set.", file=sys.stderr)
        print('PowerShell:  $env:WISTIA_API_TOKEN = "<token>"', file=sys.stderr)
        return 2

    def fetcher(path, params, tok, use_basic=False):
        return fetch(path, params, tok, use_basic, timeout=args.timeout)

    # Sessions first. This is the number the verdict turns on, it is bounded
    # by media_id so it stays small, and getting it matters more than the
    # account-wide visitor sweep that follows.
    try:
        print("Counting viewing sessions...", file=sys.stderr)
        events = measure_events(token, args.media, fetcher)
    except ProbeError as exc:
        print(f"Probe failed: {exc}", file=sys.stderr)
        return 1

    visitors = None
    if args.all_visitors:
        try:
            print("Sweeping all account visitors (slow)...", file=sys.stderr)
            visitors = measure_visitors(token, fetcher)
        except ProbeError as exc:
            print(f"  visitor count unavailable: {exc}", file=sys.stderr)
            print("  continuing with the session figure, which is the one", file=sys.stderr)
            print("  the decision rests on.", file=sys.stderr)

    result = report(visitors, events)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2)
    print(f"  Written to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
