"""1.5 Booking volume by time slot and day of week.

Brief: extract hour and day of week from booking timestamps. Heatmap of
hour against weekday, histogram by hour, pie by weekday.

Hours are UTC and deliberately not converted. Invitees book from India,
the UK and the US, so there is no single local time that would make these
buckets mean the same thing for everyone. UTC is the one frame in which
the whole organisation's calendar is comparable.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.5 Booking volume by slot", layout="wide")
st.title("1.5 Booking volume by time slot and weekday")

DATA = run_query(
    """
    SELECT slot_weekday, slot_weekday_name, slot_hour_utc, channel, bookings
    FROM insightflow.gold_booking_heatmap
    ORDER BY slot_weekday, slot_hour_utc
    """
)

if DATA.empty:
    st.warning("No rows in gold_booking_heatmap.")
    st.stop()

with st.sidebar:
    st.header("Filters")
    channels = sorted(DATA.channel.unique())
    chosen = st.multiselect("Channels", channels, default=channels)

view = DATA[DATA.channel.isin(chosen)]

if view.empty:
    st.warning("Nothing matches those filters.")
    st.stop()

# slot_weekday is 1=Monday through 7=Sunday, which is what Trino's
# day_of_week returns. Sorting the names by that number keeps Monday
# first instead of alphabetical order putting Friday there.
weekday_order = (
    view[["slot_weekday", "slot_weekday_name"]]
    .drop_duplicates()
    .sort_values("slot_weekday")
    .slot_weekday_name.tolist()
)

a, b, c = st.columns(3)
a.metric("Bookings", f"{int(view.bookings.sum()):,}")

busiest_hour = view.groupby("slot_hour_utc").bookings.sum().idxmax()
b.metric("Busiest hour", f"{int(busiest_hour):02d}:00 UTC")

busiest_day = view.groupby("slot_weekday_name").bookings.sum().idxmax()
c.metric("Busiest day", busiest_day)

st.divider()

st.subheader("Hour against weekday")

grid = view.groupby(
    ["slot_weekday", "slot_weekday_name", "slot_hour_utc"], as_index=False
).bookings.sum()

heat = (
    alt.Chart(grid)
    .mark_rect()
    .encode(
        x=alt.X("slot_hour_utc:O", title="Hour of day (UTC)"),
        y=alt.Y("slot_weekday_name:N", title=None, sort=weekday_order),
        color=alt.Color(
            "bookings:Q", title="Bookings", scale=alt.Scale(scheme="viridis")
        ),
        tooltip=[
            alt.Tooltip("slot_weekday_name:N", title="Day"),
            alt.Tooltip("slot_hour_utc:O", title="Hour (UTC)"),
            alt.Tooltip("bookings:Q", title="Bookings"),
        ],
    )
    .properties(height=320)
)

st.altair_chart(heat, use_container_width=True)

left, right = st.columns(2)

with left:
    st.subheader("By hour")
    by_hour = view.groupby("slot_hour_utc", as_index=False).bookings.sum()
    hist = (
        alt.Chart(by_hour)
        .mark_bar()
        .encode(
            x=alt.X("slot_hour_utc:O", title="Hour of day (UTC)"),
            y=alt.Y("bookings:Q", title="Bookings"),
            tooltip=[
                alt.Tooltip("slot_hour_utc:O", title="Hour (UTC)"),
                alt.Tooltip("bookings:Q", title="Bookings"),
            ],
        )
        .properties(height=300)
    )
    st.altair_chart(hist, use_container_width=True)

with right:
    st.subheader("By weekday")
    by_day = view.groupby(
        ["slot_weekday", "slot_weekday_name"], as_index=False
    ).bookings.sum()
    pie = (
        alt.Chart(by_day)
        .mark_arc(innerRadius=60)
        .encode(
            theta=alt.Theta("bookings:Q"),
            color=alt.Color("slot_weekday_name:N", title="Day", sort=weekday_order),
            tooltip=[
                alt.Tooltip("slot_weekday_name:N", title="Day"),
                alt.Tooltip("bookings:Q", title="Bookings"),
            ],
        )
        .properties(height=300)
    )
    st.altair_chart(pie, use_container_width=True)

st.caption(
    "Hours are UTC, not converted to any local time. Invitees book from "
    "India, the UK and the US, so no single local clock would make these "
    "buckets comparable across the organisation."
)
