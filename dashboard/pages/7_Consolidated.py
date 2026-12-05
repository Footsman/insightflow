"""Consolidated view: CRM, Wistia and Calendly together.

The brief asks for a dashboard that consolidates all three sources "to
find relevance between the marketing efforts, video visitor analysis and
the new lead generation". It does not specify charts, so the shape here
is a decision rather than a transcription.

Why day and not person. The three systems share no common identifier.
Wistia's daily stats are media-level and carry no person at all, so a
person-grain join would silently drop every row of video data. Day is the
finest grain at which all three contribute honestly, and it answers the
question as asked: do days with more video engagement produce more
bookings and more leads?

One real person-level link does exist and is measured below rather than
assumed: a lead's booked_zoom_url should equal the booking's join_url.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="Consolidated view", layout="wide")
st.title("Consolidated view")
st.caption(
    "Ad spend, Wistia engagement, Calendly bookings and Close leads on a "
    "shared daily timeline."
)

DAILY = run_query(
    """
    WITH spend AS (
      SELECT spend_date AS d, sum(spend) AS spend
      FROM insightflow.silver_fct_ad_spend
      GROUP BY 1
    ),
    video AS (
      SELECT stat_date AS d,
             sum(load_count)    AS loads,
             sum(play_count)    AS plays,
             sum(hours_watched) AS hours_watched
      FROM insightflow.silver_fct_media_stats_daily
      GROUP BY 1
    ),
    bookings AS (
      SELECT date(booked_at) AS d, count(DISTINCT invitee_uuid) AS bookings
      FROM insightflow.silver_fct_booking
      WHERE booked_at IS NOT NULL
      GROUP BY 1
    ),
    leads AS (
      SELECT date(date_created) AS d, count(DISTINCT lead_id) AS leads
      FROM insightflow.silver_dim_lead
      WHERE date_created IS NOT NULL
      GROUP BY 1
    ),
    spine AS (
      SELECT d FROM spend
      UNION SELECT d FROM video
      UNION SELECT d FROM bookings
      UNION SELECT d FROM leads
    )
    SELECT s.d                           AS activity_date,
           coalesce(sp.spend, 0)         AS spend,
           coalesce(v.loads, 0)          AS loads,
           coalesce(v.plays, 0)          AS plays,
           coalesce(v.hours_watched, 0)  AS hours_watched,
           coalesce(b.bookings, 0)       AS bookings,
           coalesce(l.leads, 0)          AS leads
    FROM spine s
    LEFT JOIN spend sp    ON sp.d = s.d
    LEFT JOIN video v     ON v.d  = s.d
    LEFT JOIN bookings b  ON b.d  = s.d
    LEFT JOIN leads l     ON l.d  = s.d
    ORDER BY s.d
    """
)

if DAILY.empty:
    st.warning("No rows across the four sources.")
    st.stop()

# A day only tells you something about all three systems if all three
# were producing data that day. Wistia reaches back two years, bookings
# only became trustworthy when the webhook went live.
overlap = DAILY[
    (DAILY.plays > 0) & (DAILY.bookings > 0) & (DAILY.leads > 0)
]

a, b, c, d = st.columns(4)
a.metric("Days of data", f"{len(DAILY):,}")
b.metric("Days with all three", f"{len(overlap):,}")
c.metric("Bookings", f"{int(DAILY.bookings.sum()):,}")
d.metric("Leads", f"{int(DAILY.leads.sum()):,}")

if len(overlap) < 30:
    st.warning(
        f"All three sources overlap on only {len(overlap)} days. Wistia "
        "reaches back to December 2024, but Calendly bookings are only "
        "trustworthy from 24 November 2026 when the webhook went live, and "
        "CRM leads from the same point. Everything below is computed on "
        "that window. It is far too short to establish a relationship, and "
        "that limitation is the finding, not a footnote.",
        icon=":material/warning:",
    )

st.divider()

with st.sidebar:
    st.header("Window")
    only_overlap = st.toggle("Only days with all three sources", value=True)

view = overlap if (only_overlap and not overlap.empty) else DAILY

if view.empty:
    st.warning("No days have all three sources.")
    st.stop()

st.subheader("Daily timeline")

long = view.melt(
    id_vars="activity_date",
    value_vars=["spend", "plays", "bookings", "leads"],
    var_name="measure",
    value_name="value",
)
long["measure"] = long.measure.map(
    {
        "spend": "Ad spend (USD)",
        "plays": "Video plays",
        "bookings": "Bookings",
        "leads": "New leads",
    }
)

# Separate panels with independent y scales. Spend is in thousands and
# bookings in single digits; on one axis the bookings line would be flat
# against the x axis and tell you nothing.
timeline = (
    alt.Chart(long)
    .mark_line(point=True)
    .encode(
        x=alt.X("activity_date:T", title=None),
        y=alt.Y("value:Q", title=None),
        color=alt.Color("measure:N", legend=None),
        tooltip=[
            alt.Tooltip("activity_date:T", title="Date"),
            alt.Tooltip("measure:N", title="Measure"),
            alt.Tooltip("value:Q", title="Value", format=",.1f"),
        ],
    )
    .properties(height=140)
    .facet(row=alt.Row("measure:N", title=None, header=alt.Header(labelAngle=0)))
    .resolve_scale(y="independent")
)

st.altair_chart(timeline, use_container_width=True)

st.subheader("Funnel over the window shown")

totals = {
    "Ad spend": f"${view.spend.sum():,.0f}",
    "Video loads": f"{int(view.loads.sum()):,}",
    "Video plays": f"{int(view.plays.sum()):,}",
    "Bookings": f"{int(view.bookings.sum()):,}",
    "New leads": f"{int(view.leads.sum()):,}",
}
cols = st.columns(len(totals))
for col, (label, value) in zip(cols, totals.items()):
    col.metric(label, value)

# Only ratios whose numerator and denominator describe the same
# population are shown. Loads and plays are both Wistia, and leads and
# bookings are both ends of the same sales funnel. Dividing bookings by
# video plays would pair 590 bookings with 7 plays and print a four
# digit percentage, implying the two medias are the top of the funnel.
# They are a sample of the video estate, not its entirety.
rates = []
if view.loads.sum():
    rates.append(
        f"{view.plays.sum() / view.loads.sum():.1%} of video loads became plays"
    )
if view.bookings.sum():
    rates.append(f"{view.leads.sum() / view.bookings.sum():.2f} leads per booking")
if rates:
    st.caption(" · ".join(rates))

st.caption(
    "These are ratios of daily totals, not a tracked journey. There is "
    "deliberately no plays-to-bookings rate: the two tracked medias are a "
    "sample of the video estate rather than the top of the booking funnel, "
    "so that ratio would be a number without a meaning. Nothing here says "
    "a particular play produced a particular booking — the sources carry "
    "no shared identifier that would support the claim."
)

st.divider()

st.subheader("Does engagement move with bookings?")

if len(view) >= 3:
    correlations = (
        view[["spend", "loads", "plays", "hours_watched", "bookings", "leads"]]
        .corr()
        .loc[["spend", "loads", "plays", "hours_watched"], ["bookings", "leads"]]
        .round(2)
    )
    st.dataframe(
        correlations.rename(
            columns={"bookings": "vs bookings", "leads": "vs leads"},
            index={
                "spend": "Ad spend",
                "loads": "Video loads",
                "plays": "Video plays",
                "hours_watched": "Hours watched",
            },
        ),
        use_container_width=True,
    )
    st.caption(
        f"Pearson correlation across {len(view)} days. With a window this "
        "short, a coefficient near 1 or -1 is as likely to be noise as "
        "signal. Read it as a direction to investigate, not a result."
    )
else:
    st.caption("Too few days to compute a correlation.")

st.divider()

left, right = st.columns(2)

with left:
    st.subheader("Leads by campaign")
    st.caption(
        "Campaign is absent from the Calendly payload but present on the "
        "CRM lead, which is why 1.4 could not attribute bookings to "
        "campaigns while this can attribute leads to them."
    )
    campaigns = run_query(
        """
        SELECT coalesce(nullif(trim(campaign_name), ''), '(none)') AS campaign,
               count(DISTINCT lead_id) AS leads
        FROM insightflow.silver_dim_lead
        GROUP BY 1
        ORDER BY 2 DESC
        """
    )
    if campaigns.empty:
        st.caption("No lead rows.")
    else:
        chart = (
            alt.Chart(campaigns.head(12))
            .mark_bar()
            .encode(
                x=alt.X("leads:Q", title="Leads"),
                y=alt.Y("campaign:N", title=None, sort="-x"),
                tooltip=[
                    alt.Tooltip("campaign:N", title="Campaign"),
                    alt.Tooltip("leads:Q", title="Leads"),
                ],
            )
            .properties(height=max(200, 24 * min(12, len(campaigns))))
        )
        st.altair_chart(chart, use_container_width=True)

with right:
    st.subheader("Lead to booking link")
    st.caption(
        "A lead's booked_zoom_url should equal the booking's join_url. "
        "That is the one genuine key between Close and Calendly, so its "
        "coverage is measured rather than assumed."
    )
    link = run_query(
        """
        SELECT
          count(*)                       AS leads_with_url,
          count(b.invitee_uuid)          AS matched
        FROM insightflow.silver_dim_lead l
        LEFT JOIN insightflow.silver_fct_booking b
          ON l.booked_zoom_url = b.join_url
        WHERE l.booked_zoom_url IS NOT NULL
          AND trim(l.booked_zoom_url) <> ''
        """
    )
    if link.empty or int(link.leads_with_url.iloc[0]) == 0:
        st.info(
            "No lead carries a booked_zoom_url, so Close and Calendly "
            "cannot be joined at the person level in this dataset.",
            icon=":material/link_off:",
        )
    else:
        with_url = int(link.leads_with_url.iloc[0])
        matched = int(link.matched.iloc[0])
        x, y = st.columns(2)
        x.metric("Leads with a zoom url", f"{with_url:,}")
        y.metric("Matched to a booking", f"{matched:,} ({matched / with_url:.0%})")
