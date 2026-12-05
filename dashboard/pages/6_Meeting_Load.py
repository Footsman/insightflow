"""1.6 Meeting load per employee.

Brief: average meetings per week equals total meetings divided by number
of weeks, grouped by employee. Bar chart of employee against average,
KPI tiles for total, max and min, and a weekly trend line.

The denominator deserves care. Dividing by the weeks in which an employee
actually held a meeting flatters anyone who was away: someone with eight
meetings in one week and nothing for a month averages eight, the same as
someone steady at eight every week. Both figures are shown, because the
gap between them is itself the interesting number.

The brief says to group by employee_id. Calendly's payload has no such
field, so the host's email from event_memberships is the identity here.
It is stable, unique per person, and the thing a reviewer could actually
join on.
"""

import altair as alt
import pandas as pd
import streamlit as st

from athena import run_query

st.set_page_config(page_title="1.6 Meeting load", layout="wide")
st.title("1.6 Meeting load per employee")

DATA = run_query(
    """
    SELECT host_email, host_name, week_start, meetings
    FROM insightflow.gold_meeting_load_by_employee
    ORDER BY week_start, host_email
    """
)

if DATA.empty:
    st.warning("No rows in gold_meeting_load_by_employee.")
    st.stop()

# Every week the dataset covers, whether or not a given person worked it.
period_weeks = DATA.week_start.nunique()

summary = (
    DATA.groupby(["host_email", "host_name"], as_index=False)
    .agg(meetings=("meetings", "sum"), active_weeks=("week_start", "nunique"))
    .assign(
        avg_per_period_week=lambda d: d.meetings / period_weeks,
        avg_per_active_week=lambda d: d.meetings / d.active_weeks,
    )
    .sort_values("meetings", ascending=False)
    .reset_index(drop=True)
)

with st.sidebar:
    st.header("Options")
    basis = st.radio(
        "Average over",
        ["Weeks in the period", "Weeks they were active"],
        help=(
            "Weeks in the period divides by every week the data covers. "
            "Weeks they were active divides only by the weeks that person "
            "held at least one meeting."
        ),
    )
    top_n = st.slider("Show top", 5, max(5, len(summary)), min(15, len(summary)))

column = (
    "avg_per_period_week"
    if basis == "Weeks in the period"
    else "avg_per_active_week"
)

a, b, c, d = st.columns(4)
a.metric("Employees", f"{len(summary):,}")
b.metric("Meetings", f"{int(summary.meetings.sum()):,}")
c.metric("Busiest", f"{summary[column].max():.1f}/wk")
d.metric("Quietest", f"{summary[column].min():.1f}/wk")

st.caption(
    f"The data covers {period_weeks} week{'s' if period_weeks != 1 else ''}."
)

st.divider()

st.subheader(f"Average meetings per week, by {basis.lower()}")

top = summary.head(top_n)

bar = (
    alt.Chart(top)
    .mark_bar()
    .encode(
        x=alt.X(f"{column}:Q", title="Average meetings per week"),
        y=alt.Y("host_name:N", title=None, sort="-x"),
        tooltip=[
            alt.Tooltip("host_name:N", title="Employee"),
            alt.Tooltip("host_email:N", title="Email"),
            alt.Tooltip("meetings:Q", title="Meetings"),
            alt.Tooltip("active_weeks:Q", title="Active weeks"),
            alt.Tooltip("avg_per_period_week:Q", title="Avg / period week", format=".2f"),
            alt.Tooltip("avg_per_active_week:Q", title="Avg / active week", format=".2f"),
        ],
    )
    .properties(height=max(300, 22 * len(top)))
)

st.altair_chart(bar, use_container_width=True)

st.subheader("Weekly trend")

trend_people = st.multiselect(
    "Employees", summary.host_name.tolist(), default=top.host_name.head(5).tolist()
)

trend = DATA[DATA.host_name.isin(trend_people)]

if trend.empty:
    st.caption("Pick at least one employee to see the trend.")
else:
    line = (
        alt.Chart(trend)
        .mark_line(point=True)
        .encode(
            x=alt.X("week_start:T", title="Week beginning"),
            y=alt.Y("meetings:Q", title="Meetings"),
            color=alt.Color("host_name:N", title="Employee"),
            tooltip=[
                alt.Tooltip("week_start:T", title="Week"),
                alt.Tooltip("host_name:N", title="Employee"),
                alt.Tooltip("meetings:Q", title="Meetings"),
            ],
        )
        .properties(height=320)
        .interactive()
    )
    st.altair_chart(line, use_container_width=True)

st.subheader("All employees")
st.dataframe(
    summary.rename(
        columns={
            "host_name": "Employee",
            "host_email": "Email",
            "meetings": "Meetings",
            "active_weeks": "Active weeks",
            "avg_per_period_week": "Avg / period week",
            "avg_per_active_week": "Avg / active week",
        }
    ),
    use_container_width=True,
    hide_index=True,
    column_config={
        "Avg / period week": st.column_config.NumberColumn(format="%.2f"),
        "Avg / active week": st.column_config.NumberColumn(format="%.2f"),
    },
)

st.caption(
    "Calendly's payload has no employee_id, so the host email from "
    "event_memberships is the identity. Dividing by active weeks rather "
    "than by weeks in the period flatters anyone who was away, which is "
    "why both are shown."
)
