"""Run the Silver and Gold merges against Athena, in order.

This is the transformation half of the pipeline. Until now the ten MERGE
statements in sql/silver/ and sql/gold/ were run by hand in the Athena
console, which meant the pipeline ingested on a schedule but only
transformed when someone was watching. This job closes that gap.

It reads the .sql files from S3 rather than carrying copies of them, so
the repository stays the single source of truth: change a merge, sync it
up, and the next run picks it up. Silver runs before Gold because every
Gold table reads Silver tables; within a layer the merges are
independent, so they run in sorted filename order for predictability
rather than because the order matters.

A failed statement stops the run. A partially built Gold layer that
looks complete is worse than an obvious failure, and the merges are
idempotent, so re-running after a fix is safe.

Runs as a Glue Python Shell job. Arguments:
  --database      Glue/Athena database            (default insightflow)
  --sql_bucket    bucket holding the .sql files   (required)
  --sql_prefix    prefix above silver/ and gold/  (default sql)
  --workgroup     Athena workgroup                (default primary)
"""

from __future__ import annotations

import sys
import time

import boto3

POLL_SECONDS = 2
MAX_WAIT_SECONDS = 900

# Silver first: every Gold table reads Silver tables.
LAYERS = ("silver", "gold")


def arguments() -> dict:
    """Glue passes job arguments as --key value pairs on argv.

    Parsed by hand rather than through awsglue.utils so the script also
    runs locally for testing, where that module does not exist.
    """
    defaults = {
        "database": "insightflow",
        "sql_prefix": "sql",
        "workgroup": "primary",
        "sql_bucket": None,
    }
    argv = sys.argv[1:]
    for i, token in enumerate(argv):
        if token.startswith("--") and i + 1 < len(argv):
            defaults[token[2:]] = argv[i + 1]

    if not defaults["sql_bucket"]:
        raise SystemExit("--sql_bucket is required")
    return defaults


def statements(s3, bucket: str, prefix: str) -> list[tuple[str, str]]:
    """Every .sql file under the prefix, sorted by key.

    Returns (key, sql) pairs. Trailing semicolons are stripped because
    Athena accepts exactly one statement per execution and rejects the
    separator.
    """
    found = []
    paginator = s3.get_paginator("list_objects_v2")

    for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
        for item in page.get("Contents", []):
            key = item["Key"]
            if not key.endswith(".sql"):
                continue
            body = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
            sql = body.decode("utf-8").strip().rstrip(";").strip()
            if sql:
                found.append((key, sql))

    return sorted(found, key=lambda pair: pair[0])


def run(athena, sql: str, database: str, workgroup: str) -> str:
    """Execute one statement and block until Athena finishes with it."""
    execution_id = athena.start_query_execution(
        QueryString=sql,
        QueryExecutionContext={"Database": database},
        WorkGroup=workgroup,
    )["QueryExecutionId"]

    deadline = time.monotonic() + MAX_WAIT_SECONDS
    while time.monotonic() < deadline:
        status = athena.get_query_execution(QueryExecutionId=execution_id)
        state = status["QueryExecution"]["Status"]["State"]

        if state == "SUCCEEDED":
            return execution_id
        if state in ("FAILED", "CANCELLED"):
            reason = status["QueryExecution"]["Status"].get(
                "StateChangeReason", "no reason given"
            )
            raise RuntimeError(f"{state}: {reason}")

        time.sleep(POLL_SECONDS)

    raise TimeoutError(f"still running after {MAX_WAIT_SECONDS}s")


def main() -> None:
    args = arguments()
    s3 = boto3.client("s3")
    athena = boto3.client("athena")

    total = 0
    for layer in LAYERS:
        prefix = f"{args['sql_prefix'].rstrip('/')}/{layer}/"
        found = statements(s3, args["sql_bucket"], prefix)

        if not found:
            # Loud rather than silent: an empty layer means the sync did
            # not happen, and a run that merges nothing would otherwise
            # report success.
            raise SystemExit(
                f"no .sql files under s3://{args['sql_bucket']}/{prefix}"
            )

        print(f"--- {layer}: {len(found)} statement(s)")
        for key, sql in found:
            started = time.monotonic()
            execution_id = run(athena, sql, args["database"], args["workgroup"])
            elapsed = time.monotonic() - started
            print(f"    ok  {key}  {elapsed:5.1f}s  {execution_id}")
            total += 1

    print(f"--- {total} statement(s) succeeded")


if __name__ == "__main__":
    main()
