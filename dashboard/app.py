"""Project InsightFlow dashboards.

Home page of a Streamlit multipage app. Everything in pages/ also shows
up in the sidebar automatically; the links below add the brief's own
numbering and name the Gold table behind each page, so a reviewer can
map a page to a requirement without reading any code.

Run from the repo root:  streamlit run dashboard/app.py
"""

from pathlib import Path

import streamlit as st

from athena import run_query

st.set_page_config(
    page_title="InsightFlow", page_icon=":material/insights:", layout="wide"
)

st.title("Project InsightFlow")
st.caption(
    "Close CRM, Calendly and Wistia unified in a serverless AWS lakehouse. "
    "Every page below reads a Gold table in Athena at query time."
)

FRESHNESS = """
SELECT
  min(activity_date) AS first_day,
  max(activity_date) AS last_day,
  sum(bookings)      AS bookings,
  sum(net_bookings)  AS net_bookings
FROM insightflow.gold_daily_bookings_by_source
"""

try:
    summary = run_query(FRESHNESS).iloc[0]
except Exception as exc:  # noqa: BLE001 - surfaced to the reader, not swallowed
    st.error(f"Could not reach Athena: {exc}")
    st.stop()

left, middle, right = st.columns(3)
left.metric("Bookings", f"{int(summary.bookings):,}")
middle.metric("Net of cancellations", f"{int(summary.net_bookings):,}")
right.metric("Through", summary.last_day.strftime("%d %b %Y"))

st.caption(
    f"Booking data spans {summary.first_day:%d %b %Y} to "
    f"{summary.last_day:%d %b %Y}."
)

st.divider()

# filename -> (brief number, label, the table it reads). Links are built
# from the files actually on disk, so a page that has not been written
# yet is listed as outstanding rather than rendering a link that 404s.
PAGES = {
    "1_Daily_Bookings.py": ("1.1", "Daily bookings by source", "gold_daily_bookings_by_source"),
    "2_Cost_Per_Booking.py": ("1.2", "Cost per booking by channel", "gold_cpb_by_channel"),
    "3_Bookings_Trend.py": ("1.3", "Bookings trend over time", "gold_daily_bookings_by_source"),
    "4_Channel_Attribution.py": ("1.4", "Channel attribution", "gold_channel_attribution"),
    "5_Booking_Heatmap.py": ("1.5", "Booking volume by time slot", "gold_booking_heatmap"),
    "6_Meeting_Load.py": ("1.6", "Meeting load per employee", "gold_meeting_load_by_employee"),
    "7_Consolidated.py": ("—", "Consolidated view", "CRM, Wistia and Calendly together"),
}

pages_dir = Path(__file__).parent / "pages"

st.subheader("Pages")

built = []
outstanding = []

for filename, (number, label, source) in PAGES.items():
    if (pages_dir / filename).exists():
        built.append((filename, number, label, source))
    else:
        outstanding.append(f"{number} {label}")

for filename, number, label, source in built:
    st.page_link(
        f"pages/{filename}",
        label=f"**{number}**  {label}",
        icon=":material/arrow_forward:",
        help=f"Reads {source}",
    )

if outstanding:
    st.caption("Still to build: " + ", ".join(outstanding))

st.divider()

st.info(
    "Bookings are Calendly invitee events filtered to the three paid-ad "
    "event types the brief names. Spend is the daily published ad-spend "
    "file. A cancellation is a booking whose latest event is a cancel, so "
    "recent days are right-censored: a call booked today can still be "
    "cancelled tomorrow.",
    icon=":material/info:",
)
