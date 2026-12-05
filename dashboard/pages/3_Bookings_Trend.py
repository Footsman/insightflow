"""1.3 Bookings trend over time.

Brief: daily or weekly volume by source, as a line chart of date against
bookings coloured by source, plus an area chart of cumulative bookings.

Reads the same table as 1.1. The difference is the question: 1.1 asks
what happened on a given day, this page asks which way the numbers are
heading.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.3 Bookings trend", layout="wide")
st.title("1.3 Bookings trend over time")

DATA = run_query(
    """
    SELECT activity_date, channel, bookings, cancellations, net_bookings
    FROM insightflow.gold_daily_bookings_by_source
    ORDER BY activity_date, channel
    """
)

if DATA.empty:
    st.warning("No rows in gold_daily_bookings_by_source.")
    st.stop()

with st.sidebar:
    st.header("Options")
    grain = st.radio("Grain", ["Daily", "Weekly"], horizontal=True)
    measure = st.selectbox(
        "Measure", ["bookings", "net_bookings", "cancellations"], index=0
    )
    channels = sorted(DATA.channel.unique())
    chosen = st.multiselect("Channels", channels, default=channels)

view = DATA[DATA.channel.isin(chosen)].copy()

if view.empty:
    st.warning("Nothing matches those filters.")
    st.stop()

if grain == "Weekly":
    # Monday-anchored weeks, matching the week_start convention the
    # meeting-load table uses, so the two pages agree on what a week is.
    view["period"] = view.activity_date.dt.to_period("W-SUN").dt.start_time
    period_title = "Week beginning"
else:
    view["period"] = view.activity_date
    period_title = "Date"

grouped = (
    view.groupby(["period", "channel"], as_index=False)[measure].sum().sort_values("period")
)

label = measure.replace("_", " ").capitalize()

line = (
    alt.Chart(grouped)
    .mark_line(point=True)
    .encode(
        x=alt.X("period:T", title=period_title),
        y=alt.Y(f"{measure}:Q", title=label),
        color=alt.Color("channel:N", title="Source"),
        tooltip=[
            alt.Tooltip("period:T", title=period_title),
            alt.Tooltip("channel:N", title="Source"),
            alt.Tooltip(f"{measure}:Q", title=label),
        ],
    )
    .properties(height=360)
    .interactive()
)

st.subheader(f"{label} by source, {grain.lower()}")
st.altair_chart(line, use_container_width=True)

st.subheader("Cumulative")

cumulative = grouped.sort_values("period").copy()
cumulative["running"] = cumulative.groupby("channel")[measure].cumsum()

area = (
    alt.Chart(cumulative)
    .mark_area(opacity=0.75)
    .encode(
        x=alt.X("period:T", title=period_title),
        y=alt.Y("running:Q", title=f"Cumulative {label.lower()}", stack=True),
        color=alt.Color("channel:N", title="Source"),
        tooltip=[
            alt.Tooltip("period:T", title=period_title),
            alt.Tooltip("channel:N", title="Source"),
            alt.Tooltip("running:Q", title="Running total"),
        ],
    )
    .properties(height=320)
)

st.altair_chart(area, use_container_width=True)

st.caption(
    "The last period in view is almost always partial, and cancellations "
    "keep arriving after a booking is made, so the most recent points "
    "move after the fact. Read the shape, not the final value."
)
