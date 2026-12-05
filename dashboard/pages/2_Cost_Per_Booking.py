"""1.2 Cost per booking by channel.

Brief: total spend divided by total booked calls, grouped by channel.
Bar chart of channel against CPB, KPI tiles for total bookings, total
spend and average CPB, and a sortable table.

Reads gold_cpb_by_channel, one row per channel for a spend window. The
table carries both a gross CPB and a net one; the net figure divides by
bookings that survived cancellation, which is the number that actually
costs the business something.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.2 Cost per booking", layout="wide")
st.title("1.2 Cost per booking by channel")

# The table can hold more than one window if the merge has been re-run
# over a different range. Take the most recent one rather than summing
# across windows, which would double count.
DATA = run_query(
    """
    WITH latest AS (
      SELECT max(window_end) AS window_end
      FROM insightflow.gold_cpb_by_channel
    )
    SELECT c.channel, c.window_start, c.window_end, c.spend,
           c.bookings, c.cancellations, c.net_bookings,
           c.cost_per_booking, c.cost_per_net_booking
    FROM insightflow.gold_cpb_by_channel c
    JOIN latest l ON c.window_end = l.window_end
    ORDER BY c.cost_per_booking
    """
)

if DATA.empty:
    st.warning("No rows in gold_cpb_by_channel.")
    st.stop()

window_start = DATA.window_start.min()
window_end = DATA.window_end.max()
st.caption(
    f"Spend window {window_start:%d %b %Y} to {window_end:%d %b %Y}, "
    f"{len(DATA)} channels."
)

total_spend = float(DATA.spend.sum())
total_bookings = int(DATA.bookings.sum())
total_net = int(DATA.net_bookings.sum())

# Sum of spend over sum of bookings, NOT the mean of the per-channel
# ratios. Averaging ratios weights a channel with three bookings the
# same as one with thirty, and gives a number no one actually paid.
blended_cpb = total_spend / total_bookings if total_bookings else float("nan")
blended_net_cpb = total_spend / total_net if total_net else float("nan")

a, b, c, d = st.columns(4)
a.metric("Total spend", f"${total_spend:,.0f}")
b.metric("Total bookings", f"{total_bookings:,}")
c.metric("Blended CPB", f"${blended_cpb:,.2f}")
d.metric("Blended CPB, net", f"${blended_net_cpb:,.2f}")

st.divider()

long = DATA.melt(
    id_vars="channel",
    value_vars=["cost_per_booking", "cost_per_net_booking"],
    var_name="basis",
    value_name="cpb",
)
long["basis"] = long.basis.map(
    {"cost_per_booking": "Per booking", "cost_per_net_booking": "Per net booking"}
)

bars = (
    alt.Chart(long)
    .mark_bar()
    .encode(
        x=alt.X("channel:N", title="Channel", sort="-y"),
        y=alt.Y("cpb:Q", title="Cost per booking (USD)"),
        color=alt.Color("basis:N", title=None),
        xOffset="basis:N",
        tooltip=[
            alt.Tooltip("channel:N", title="Channel"),
            alt.Tooltip("basis:N", title="Basis"),
            alt.Tooltip("cpb:Q", title="CPB", format="$,.2f"),
        ],
    )
    .properties(height=380)
)

st.altair_chart(bars, use_container_width=True)

st.subheader("By channel")

table = DATA[
    [
        "channel",
        "spend",
        "bookings",
        "cancellations",
        "net_bookings",
        "cost_per_booking",
        "cost_per_net_booking",
    ]
].rename(
    columns={
        "channel": "Channel",
        "spend": "Spend",
        "bookings": "Bookings",
        "cancellations": "Cancellations",
        "net_bookings": "Net",
        "cost_per_booking": "CPB",
        "cost_per_net_booking": "CPB net",
    }
)

st.dataframe(
    table,
    use_container_width=True,
    hide_index=True,
    column_config={
        "Spend": st.column_config.NumberColumn(format="$%.2f"),
        "CPB": st.column_config.NumberColumn(format="$%.2f"),
        "CPB net": st.column_config.NumberColumn(format="$%.2f"),
    },
)

st.caption(
    "Blended CPB is total spend over total bookings, not the average of "
    "the per-channel figures. Averaging ratios would weight a channel "
    "with a handful of bookings the same as one with thirty."
)
