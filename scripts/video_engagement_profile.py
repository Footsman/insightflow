#!/usr/bin/env python3
"""Profile what the Wistia data can actually tell you, now that identity can't.

The match-rate probe established that email capture is zero, so video
viewers cannot be joined to leads. This builds the replacement: a
description of viewing behaviour at the grain the data does support.

What it reports, and why each one earns its place:

  percent_viewed buckets   the engagement story, and the honest answer
                           to "is anyone actually watching this"
  embed_url breakdown      which page drove the view; the closest thing
                           to channel attribution still available
  repeat viewers           audience depth without needing identity
  daily session counts     the series that correlates against bookings
                           per day in the Gold layer
  device and geography     secondary cuts for the dashboard

Writes video_engagement.json and video_daily.csv. The CSV is the one
that feeds the correlation, so it is deliberately a plain two-key table
rather than something that needs parsing.

Usage:
    python scripts/video_engagement_profile.py
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from match_rate_probe import (  # noqa: E402
    DEFAULT_MEDIA,
    ProbeError,
    TIMEOUT,
    fetch,
    paginate,
)

# Chosen to answer "did they bounce, sample it, or actually watch it",
# not to be evenly spaced. The 0% bucket is separate on purpose: a load
# that never played is a different event from one that played briefly.
BUCKETS = [
    ("did not play", 0.0, 0.0),
    ("under 10%", 0.0, 0.10),
    ("10 to 25%", 0.10, 0.25),
    ("25 to 50%", 0.25, 0.50),
    ("50 to 75%", 0.50, 0.75),
    ("75% or more", 0.75, 1.01),
]


def bucket_for(pct: float) -> str:
    if pct <= 0:
        return "did not play"
    for label, low, high in BUCKETS[1:]:
        if low < pct <= high or (low == 0.0 and pct <= high):
            return label
    return "75% or more"


def collect(token: str, media_ids: list, fetcher=fetch) -> dict:
    sessions = []
    for media_id in media_ids:
        print(f"  fetching {media_id}...", file=sys.stderr)
        for event in paginate("stats/events.json", {"media_id": media_id}, token, fetcher):
            sessions.append({
                "media_id": media_id,
                "received_at": event.get("received_at") or "",
                "percent_viewed": float(event.get("percent_viewed") or 0.0),
                "visitor_key": event.get("visitor_key") or "",
                "embed_url": event.get("embed_url") or "(unknown)",
                "country": event.get("country") or "(unknown)",
                "mobile": bool((event.get("user_agent_details") or {}).get("mobile")),
            })
    return {"sessions": sessions}


def summarise(sessions: list) -> dict:
    by_media = defaultdict(list)
    for s in sessions:
        by_media[s["media_id"]].append(s)

    def profile(rows):
        viewed = [r["percent_viewed"] for r in rows]
        visitor_counts = Counter(r["visitor_key"] for r in rows if r["visitor_key"])
        repeat = sum(1 for n in visitor_counts.values() if n > 1)
        return {
            "sessions": len(rows),
            "distinct_viewers": len(visitor_counts),
            "repeat_viewers": repeat,
            "median_percent_viewed": round(statistics.median(viewed), 4) if viewed else 0.0,
            "mean_percent_viewed": round(statistics.fmean(viewed), 4) if viewed else 0.0,
            "buckets": dict(Counter(bucket_for(v) for v in viewed)),
            "top_embeds": Counter(r["embed_url"] for r in rows).most_common(5),
            "top_countries": Counter(r["country"] for r in rows).most_common(5),
            "mobile_share": round(
                sum(1 for r in rows if r["mobile"]) / len(rows), 4) if rows else 0.0,
        }

    return {
        "overall": profile(sessions),
        "per_media": {m: profile(rows) for m, rows in by_media.items()},
    }


def daily_counts(sessions: list) -> list:
    counts = Counter()
    for s in sessions:
        day = s["received_at"][:10]
        if day:
            counts[(day, s["media_id"])] += 1
    return [{"date": d, "media_id": m, "sessions": n}
            for (d, m), n in sorted(counts.items())]


def show(summary: dict, daily: list) -> None:
    overall = summary["overall"]
    print()
    print("Video engagement profile")
    print("=" * 56)
    print(f"  Sessions           {overall['sessions']}")
    print(f"  Distinct viewers   {overall['distinct_viewers']}")
    print(f"  Repeat viewers     {overall['repeat_viewers']}")
    print(f"  Median watched     {overall['median_percent_viewed'] * 100:.1f}%")
    print(f"  Mean watched       {overall['mean_percent_viewed'] * 100:.1f}%")
    print(f"  Mobile             {overall['mobile_share'] * 100:.1f}%")
    print()
    print("  How far people got")
    total = overall["sessions"] or 1
    for label, _lo, _hi in BUCKETS:
        n = overall["buckets"].get(label, 0)
        bar = "#" * round(n / total * 34)
        print(f"    {label:<14} {n:>6}  {n / total * 100:>5.1f}%  {bar}")
    print()
    print("  Where it was watched")
    for url, n in overall["top_embeds"]:
        print(f"    {n:>6}  {url[:58]}")
    print()
    for media_id, p in summary["per_media"].items():
        print(f"  {media_id}: {p['sessions']} sessions, "
              f"median {p['median_percent_viewed'] * 100:.1f}%, "
              f"{p['distinct_viewers']} viewers")
    if daily:
        print(f"\n  Daily series spans {daily[0]['date']} to {daily[-1]['date']} "
              f"({len(daily)} media-days)")
    print()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", nargs="+", default=DEFAULT_MEDIA)
    parser.add_argument("--timeout", type=int, default=TIMEOUT)
    parser.add_argument("--json-out", default="video_engagement.json")
    parser.add_argument("--csv-out", default="video_daily.csv")
    args = parser.parse_args()

    token = os.environ.get("WISTIA_API_TOKEN", "").strip()
    if not token:
        print("WISTIA_API_TOKEN is not set.", file=sys.stderr)
        return 2

    def fetcher(path, params, tok, use_basic=False):
        return fetch(path, params, tok, use_basic, timeout=args.timeout)

    try:
        print("Collecting viewing sessions...", file=sys.stderr)
        data = collect(token, args.media, fetcher)
    except ProbeError as exc:
        print(f"Failed: {exc}", file=sys.stderr)
        return 1

    summary = summarise(data["sessions"])
    daily = daily_counts(data["sessions"])
    show(summary, daily)

    summary["measured_at"] = datetime.now(timezone.utc).isoformat()
    with open(args.json_out, "w", encoding="utf-8") as fh:
        json.dump(summary, fh, indent=2)
    with open(args.csv_out, "w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["date", "media_id", "sessions"])
        writer.writeheader()
        writer.writerows(daily)

    print(f"  Written to {args.json_out} and {args.csv_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
