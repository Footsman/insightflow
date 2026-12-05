"""The one place that talks to Athena, so the pages never have to.

Streamlit re-runs the whole script top to bottom on every interaction,
so an uncached query would re-scan S3 each time a widget moves. The
cache is keyed on the SQL string: same text, same DataFrame, no call.

Athena is asynchronous. You start a query, you get an id back, and you
poll until it leaves RUNNING. There is no blocking call to wait on, so
the poll loop below is not boilerplate that a library would remove --
it is how the service works.
"""

from __future__ import annotations

import os
import time

import boto3
import pandas as pd
import streamlit as st

DATABASE = os.environ.get("ATHENA_DATABASE", "insightflow")
WORKGROUP = os.environ.get("ATHENA_WORKGROUP", "primary")
REGION = os.environ.get("AWS_REGION", "us-west-1")

# Only needed if the workgroup has no result location of its own. Running
# queries in the console already sets one, so this is normally unset.
OUTPUT_LOCATION = os.environ.get("ATHENA_OUTPUT")

POLL_SECONDS = 0.5
MAX_WAIT_SECONDS = 120

# Athena reports a type per column. Anything in these sets is converted;
# everything else stays a string.
_NUMERIC = {"tinyint", "smallint", "integer", "int", "bigint"}
_DECIMAL = {"float", "double", "decimal", "real"}
_TEMPORAL = {"date", "timestamp"}


def _client():
    return boto3.client("athena", region_name=REGION)


def _start(sql: str) -> str:
    kwargs = {
        "QueryString": sql,
        "QueryExecutionContext": {"Database": DATABASE},
        "WorkGroup": WORKGROUP,
    }
    if OUTPUT_LOCATION:
        kwargs["ResultConfiguration"] = {"OutputLocation": OUTPUT_LOCATION}
    return _client().start_query_execution(**kwargs)["QueryExecutionId"]


def _wait(execution_id: str) -> None:
    """Block until the query finishes, or explain why it did not."""
    athena = _client()
    deadline = time.monotonic() + MAX_WAIT_SECONDS

    while time.monotonic() < deadline:
        status = athena.get_query_execution(QueryExecutionId=execution_id)
        state = status["QueryExecution"]["Status"]["State"]

        if state == "SUCCEEDED":
            return
        if state in ("FAILED", "CANCELLED"):
            reason = status["QueryExecution"]["Status"].get(
                "StateChangeReason", "no reason given"
            )
            raise RuntimeError(f"Athena query {state}: {reason}")

        time.sleep(POLL_SECONDS)

    raise TimeoutError(
        f"Athena query {execution_id} still running after {MAX_WAIT_SECONDS}s"
    )


def _collect(execution_id: str) -> pd.DataFrame:
    """Page through the result set and cast columns to their stated types."""
    athena = _client()
    pages = athena.get_paginator("get_query_results").paginate(
        QueryExecutionId=execution_id
    )

    columns: list[str] = []
    types: list[str] = []
    rows: list[list] = []

    for page_number, page in enumerate(pages):
        result_set = page["ResultSet"]

        if not columns:
            meta = result_set["ResultSetMetadata"]["ColumnInfo"]
            columns = [c["Name"] for c in meta]
            types = [c["Type"] for c in meta]

        page_rows = result_set["Rows"]
        # The first page repeats the column names as its first row.
        if page_number == 0:
            page_rows = page_rows[1:]

        for row in page_rows:
            rows.append([field.get("VarCharValue") for field in row["Data"]])

    frame = pd.DataFrame(rows, columns=columns)

    for name, kind in zip(columns, types):
        if kind in _NUMERIC or kind in _DECIMAL:
            # to_numeric lands on int64 when every value parses as a whole
            # number and float64 the moment one does not. Nullable Int64
            # would be tidier and Altair handles it badly.
            frame[name] = pd.to_numeric(frame[name], errors="coerce")
        elif kind in _TEMPORAL:
            frame[name] = pd.to_datetime(frame[name], errors="coerce")
        elif kind == "boolean":
            frame[name] = frame[name] == "true"

    return frame


@st.cache_data(ttl=600, show_spinner="Querying Athena...")
def run_query(sql: str) -> pd.DataFrame:
    """Run SQL and return the rows. Cached for ten minutes per query text.

    The Gold tables are rebuilt by a scheduled merge, not continuously,
    so a ten minute TTL is far fresher than the data ever is.
    """
    execution_id = _start(sql)
    _wait(execution_id)
    return _collect(execution_id)
