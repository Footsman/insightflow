# InsightFlow SQL

## Layout

- `ddl/` — one file per table. Run once to create. Not re-run on a schedule.
- `silver/` — daily MERGE statements, Bronze into Silver.
- `gold/` — daily MERGE statements, Silver into Gold.

Every file holds exactly one statement.

## Run order

Create (once, in this order):

1. `ddl/bronze_*.sql` — four external tables over raw JSON in S3
2. `ddl/silver_*.sql` — three Iceberg tables
3. `ddl/gold_channel_daily.sql`

Refresh (daily, in this order):

1. `silver/merge_fct_booking.sql`
2. `silver/merge_dim_lead.sql`
3. `silver/merge_fct_ad_spend.sql`
4. `gold/merge_channel_daily.sql`

Gold reads Silver, so the Silver merges must finish first. The three
Silver merges are independent of each other and can run in any order.

## Idempotency

Every merge is keyed on a business identifier and gated by a watermark,
so re-running one is safe and changes nothing if no new data arrived:

| Table | Key | Watermark |
|---|---|---|
| `silver_fct_booking` | `invitee_uuid` | `event_at` |
| `silver_dim_lead` | `lead_id` | `date_updated` |
| `silver_fct_ad_spend` | `spend_date`, `channel` | `snapshot_dt` |

## Two things that will confuse you later

**Bronze tables have a single `line` column.** Each row is one raw JSON
document, read with `json_extract_scalar` at query time. This is
deliberate: Close writes custom fields as dotted keys that vary per
lead, so a typed schema would break every time the CRM changes. The
cost is that Bronze objects must be JSON Lines — one document per line,
no pretty-printing.

**`merge_channel_daily.sql` filters on a date derived from the data.**
The `clean_from` CTE computes `min(event_at) + 1 day` from
`silver_fct_booking`. That is the first full day after the Calendly
webhook went live. Bookings before it exist in the table only because
they were later cancelled — a booking made in October that was never
cancelled emitted no webhook event and is absent. Including that period
would make every cancellation rate and cost-per-booking figure wrong.
The date is derived rather than hardcoded so it stays correct if the
subscription is recreated.