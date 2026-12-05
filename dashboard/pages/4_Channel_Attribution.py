"""1.4 Channel attribution.

Brief: group by source, show total bookings, total spend and CPB, and
rank them. Leaderboard table, a heatmap of CPB, and a bar chart of the
top sources.

Deviation worth declaring: the brief asks for the heatmap to be CPB by
channel and campaign, and for attribution to use UTM parameters. Neither
is available. The Calendly payload has no campaign field -- event_type_name
turns out to be the per-meeting title, not the event type's name, so the
same event type UUID appears under many different titles. And the UTM
fields are unusable: roughly 88% are null, and the ones that are set
carry IPv6 addresses in utm_campaign and _fbp cookie values in utm_medium.
Channel is therefore derived from the three event type UUIDs the brief
names, and the heatmap is CPB by channel and day instead.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.4 Channel attribution", layout="wide")
st.title("1.4 Channel attribution")

DATA = run_query(
    """
    SELECT activity_date, channel, spend, bookings, net_bookings,
           cost_per_booking
    FROM insightflow.gold_channel_attribution
    ORDER BY activity_date, channel
    """
)

if DATA.empty:
    st.warning("No rows in gold_channel_attribution.")
    st.stop()

leaderboard = (
    DATA.groupby("channel", as_index=False)
    .agg(
        spend=("spend", "sum"),
        bookings=("bookings", "sum"),
        net_bookings=("net_bookings", "sum"),
    )
    .assign(
        # Recomputed from the summed columns rather than averaged from the
        # daily CPB values. A mean of daily ratios weights a quiet Sunday
        # the same as a busy Wednesday.
        cost_per_booking=lambda d: d.spend / d.bookings.where(d.bookings > 0),
        cost_per_net_booking=lambda d: d.spend / d.net_bookings.where(
            d.net_bookings > 0
        ),
    )
    .sort_values("cost_per_booking")
    .reset_index(drop=True)
)
leaderboard.insert(0, "rank", leaderboard.index + 1)

a, b, c = st.columns(3)
a.metric("Channels", f"{len(leaderboard)}")
b.metric("Total spend", f"${leaderboard.spend.sum():,.0f}")
c.metric("Total bookings", f"{int(leaderboard.bookings.sum()):,}")

st.subheader("Leaderboard")
st.caption("Ranked by cost per booking, cheapest first.")

st.dataframe(
    leaderboard.rename(
        columns={
            "rank": "#",
            "channel": "Source",
            "spend": "Spend",
            "bookings": "Bookings",
            "net_bookings": "Net",
            "cost_per_booking": "CPB",
            "cost_per_net_booking": "CPB net",
        }
    ),
    use_container_width=True,
    hide_index=True,
    column_config={
        "Spend": st.column_config.NumberColumn(format="$%.2f"),
        "CPB": st.column_config.NumberColumn(format="$%.2f"),
        "CPB net": st.column_config.NumberColumn(format="$%.2f"),
    },
)

st.divider()

left, right = st.columns(2)

with left:
    st.subheader("Bookings by source")
    bar = (
        alt.Chart(leaderboard)
        .mark_bar()
        .encode(
            x=alt.X("bookings:Q", title="Bookings"),
            y=alt.Y("channel:N", title=None, sort="-x"),
            color=alt.Color("channel:N", legend=None),
            tooltip=[
                alt.Tooltip("channel:N", title="Source"),
                alt.Tooltip("bookings:Q", title="Bookings"),
                alt.Tooltip("spend:Q", title="Spend", format="$,.2f"),
                alt.Tooltip("cost_per_booking:Q", title="CPB", format="$,.2f"),
            ],
        )
        .properties(height=300)
    )
    st.altair_chart(bar, use_container_width=True)

with right:
    st.subheader("CPB by channel and day")
    heat = (
        alt.Chart(DATA)
        .mark_rect()
        .encode(
            # yearmonthdate() gives mark_rect a discrete band per day.
            # A bare :O on a timestamp yields one band per distinct instant
            # and renders nothing useful; :T gives a continuous scale that
            # rect cannot band at all.
            x=alt.X("yearmonthdate(activity_date):O", title="Date"),
            y=alt.Y("channel:N", title=None),
            color=alt.Color(
                "cost_per_booking:Q",
                title="CPB",
                scale=alt.Scale(scheme="viridis", reverse=True),
            ),
            tooltip=[
                alt.Tooltip("yearmonthdate(activity_date):O", title="Date"),
                alt.Tooltip("channel:N", title="Source"),
                alt.Tooltip("bookings:Q", title="Bookings"),
                alt.Tooltip("cost_per_booking:Q", title="CPB", format="$,.2f"),
            ],
        )
        .properties(height=300)
    )
    st.altair_chart(heat, use_container_width=True)

st.caption(
    "The brief asks for this heatmap by channel and campaign, and for "
    "attribution via UTM parameters. The Calendly payload carries no "
    "campaign, and the UTM fields are about 88% null with IPv6 addresses "
    "and cookie values in the ones that are populated. Channel comes from "
    "the three event type UUIDs the brief names, and the second axis here "
    "is day instead of campaign."
)
