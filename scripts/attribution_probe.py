#!/usr/bin/env python3
"""Count what is actually in Bronze, to decide how channel attribution works.

Reads the Calendly and Close payloads straight out of S3 and reports the
distinct values of every field that could plausibly act as a channel
dimension. Read-only: nothing is written anywhere.

    python scripts/attribution_probe.py
"""

import argparse
import json
import re
from collections import Counter, defaultdict

import boto3

BUCKET = "insightflow-lake-069318857278-us-west-1-dev"
REGION = "us-west-1"

IPV6 = re.compile(r"^[0-9a-f]{1,4}:[0-9a-f:]+$", re.I)
IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
FBP = re.compile(r"^fb\.\d+\.\d+\.\d+$")


def classify(value):
    """Describe the shape of a value, so we can see what a field really holds."""
    if value is None or value == "":
        return "(empty)"
    text = str(value)
    if IPV6.match(text):
        return "an IPv6 address"
    if IPV4.match(text):
        return "an IPv4 address"
    if FBP.match(text):
        return "a Facebook _fbp cookie"
    if text.startswith("http"):
        return "a URL"
    if text.isdigit():
        return "a number"
    return "a word or phrase"


def read_objects(s3, prefix):
    """Yield every parsed JSON object under a prefix, skipping canaries."""
    paginator = s3.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET, Prefix=prefix):
        for item in page.get("Contents", []):
            if not item["Key"].endswith(".json"):
                continue
            body = s3.get_object(Bucket=BUCKET, Key=item["Key"])["Body"].read()
            try:
                doc = json.loads(body)
            except json.JSONDecodeError:
                print(f"  unparseable: {item['Key']}")
                continue
            if doc.get("_canary"):
                continue
            yield doc


def show(title, counter, limit=15):
    print(f"\n  {title}")
    if not counter:
        print("    (nothing)")
        return
    for value, count in counter.most_common(limit):
        print(f"    {count:>5}  {value}")
    if len(counter) > limit:
        print(f"    ... and {len(counter) - limit} more distinct values")


def calendly_report(s3):
    print("\n" + "=" * 70)
    print("CALENDLY")
    print("=" * 70)

    kinds = Counter()
    event_types = Counter()
    utm_source = Counter()
    traffic = Counter()
    shapes = defaultdict(Counter)
    total = 0

    for doc in read_objects(s3, "bronze/calendly/events/"):
        total += 1
        kinds[doc.get("event") or "?"] += 1

        payload = doc.get("payload") or {}
        scheduled = payload.get("scheduled_event") or {}
        uri = (scheduled.get("event_type") or "").rsplit("/", 1)[-1]
        name = scheduled.get("name") or "(no name)"
        event_types[f"{uri[:8]}  {name}"] += 1

        tracking = payload.get("tracking") or {}
        utm_source[tracking.get("utm_source") or "(null)"] += 1

        content = tracking.get("utm_content") or ""
        match = re.search(r"htrafficsource=([^&]*)", content)
        if match:
            traffic[match.group(1) or "(blank)"] += 1
        else:
            traffic["(no htrafficsource in utm_content)"] += 1

        for field in ("utm_campaign", "utm_medium", "utm_term", "utm_content"):
            shapes[field][classify(tracking.get(field))] += 1

    print(f"\n  {total} Calendly events")
    show("event kind", kinds)
    show("Q1  scheduled_event.event_type", event_types)
    show("Q2a tracking.utm_source", utm_source)
    show("Q2b htrafficsource inside utm_content", traffic)
    for field in ("utm_campaign", "utm_medium", "utm_term", "utm_content"):
        show(f"Q2c what {field} actually holds", shapes[field])


def close_report(s3):
    print("\n" + "=" * 70)
    print("CLOSE")
    print("=" * 70)

    actions = Counter()
    statuses = Counter()
    sources = Counter()
    custom = defaultdict(Counter)
    total = 0

    for doc in read_objects(s3, "bronze/crm/events/"):
        event = doc.get("event") or {}
        data = event.get("data") or {}
        if not data:
            continue
        total += 1
        actions[event.get("action") or "?"] += 1
        statuses[data.get("status_label") or "(none)"] += 1
        sources[data.get("source") or "(none)"] += 1
        for field, value in data.items():
            if field.startswith("custom.cf_") and isinstance(value, str) and value.strip():
                custom[field][value.strip()] += 1

    print(f"\n  {total} Close lead events")
    show("event action", actions)
    show("status_label", statuses)
    show("source", sources)

    print("\n  Q3  custom fields, fewest distinct values first")
    print("      (low cardinality = a dimension, high = free text)")
    ranked = sorted(custom.items(), key=lambda pair: len(pair[1]))
    for field, values in ranked:
        print(f"\n    {field}")
        print(f"      {len(values)} distinct across {sum(values.values())} leads")
        for value, count in values.most_common(6):
            trimmed = value if len(value) <= 60 else value[:57] + "..."
            print(f"      {count:>5}  {trimmed}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", choices=["calendly", "close", "both"],
                        default="both")
    args = parser.parse_args()

    s3 = boto3.client("s3", region_name=REGION)
    if args.source in ("calendly", "both"):
        calendly_report(s3)
    if args.source in ("close", "both"):
        close_report(s3)
    print()


if __name__ == "__main__":
    main()