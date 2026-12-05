"""1.1 Daily calls booked by source.

Brief: count of bookings per source per day. Line chart of date against
bookings coloured by source, plus a daily comparison table.

Reads gold_daily_bookings_by_source, which holds one row per channel per
day with bookings, cancellations and net_bookings already aggregated.
"""

import altair as alt
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.1 Daily bookings", layout="wide")
st.title("1.1 Daily calls booked by source")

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

channels = sorted(DATA.channel.unique())
first_day = DATA.activity_date.min().date()
last_day = DATA.activity_date.max().date()

with st.sidebar:
    st.header("Filters")
    chosen = st.multiselect("Channels", channels, default=channels)
    start, end = st.select_slider(
        "Date range",
        options=sorted(DATA.activity_date.dt.date.unique()),
        value=(first_day, last_day),
    )

view = DATA[
    DATA.channel.isin(chosen)
    & DATA.activity_date.dt.date.between(start, end)
]

if view.empty:
    st.warning("Nothing matches those filters.")
    st.stop()

a, b, c, d = st.columns(4)
a.metric("Bookings", f"{int(view.bookings.sum()):,}")
b.metric("Cancellations", f"{int(view.cancellations.sum()):,}")
c.metric("Net", f"{int(view.net_bookings.sum()):,}")
d.metric("Days", f"{view.activity_date.nunique():,}")

st.divider()

# point=True because the series are short and sparse; a bare line hides
# single-day spikes that are the whole reason to look at this chart.
line = (
    alt.Chart(view)
    .mark_line(point=True)
    .encode(
        x=alt.X("activity_date:T", title="Date"),
        y=alt.Y("bookings:Q", title="Bookings"),
        color=alt.Color("channel:N", title="Source"),
        tooltip=[
            alt.Tooltip("activity_date:T", title="Date"),
            alt.Tooltip("channel:N", title="Source"),
            alt.Tooltip("bookings:Q", title="Bookings"),
            alt.Tooltip("cancellations:Q", title="Cancellations"),
            alt.Tooltip("net_bookings:Q", title="Net"),
        ],
    )
    .properties(height=380)
    .interactive()
)

st.altair_chart(line, use_container_width=True)

st.subheader("Daily comparison")

wide = (
    view.pivot_table(
        index="activity_date", columns="channel", values="bookings", fill_value=0
    )
    .astype(int)
    .sort_index(ascending=False)
)
wide.index = wide.index.date
wide["total"] = wide.sum(axis=1)

st.dataframe(wide, use_container_width=True)
