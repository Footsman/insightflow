MERGE INTO insightflow.gold_channel_daily AS t
USING (
  WITH clean_from AS (
    SELECT date(min(event_at)) + INTERVAL '1' DAY AS d
    FROM insightflow.silver_fct_booking
  ),
  chan AS (
    SELECT * FROM (VALUES
      ('79652b8a-1688-4d0b-ba8f-733c70856de4', 'facebook_paid_ads'),
      ('2b5580c2-13e9-4283-8b4d-56401cf31554', 'youtube_paid_ads'),
      ('70022cde-e64f-49a0-9362-a815186005dc', 'tiktok_paid_ads')
    ) AS m(event_type_uuid, channel)
  ),
  bk AS (
    SELECT date(b.booked_at)                        AS activity_date,
           c.channel                                AS channel,
           count(*)                                 AS bookings,
           count_if(b.event_action = 'canceled')    AS cancellations
    FROM insightflow.silver_fct_booking b
    JOIN chan c ON c.event_type_uuid = b.event_type_uuid
    CROSS JOIN clean_from f
    WHERE b.booked_at >= CAST(f.d AS timestamp)
    GROUP BY 1, 2
  )
  SELECT s.spend_date                                   AS activity_date,
         s.channel                                      AS channel,
         s.spend                                        AS spend,
         COALESCE(bk.bookings, 0)                       AS bookings,
         COALESCE(bk.cancellations, 0)                  AS cancellations,
         COALESCE(bk.bookings, 0)
           - COALESCE(bk.cancellations, 0)              AS net_bookings,
         s.spend / NULLIF(COALESCE(bk.bookings, 0), 0)  AS cost_per_booking,
         s.spend / NULLIF(COALESCE(bk.bookings, 0)
           - COALESCE(bk.cancellations, 0), 0)          AS cost_per_net_booking
  FROM insightflow.silver_fct_ad_spend s
  CROSS JOIN clean_from f
  LEFT JOIN bk
    ON bk.activity_date = s.spend_date
   AND bk.channel       = s.channel
  WHERE s.spend_date >= f.d
) AS src
ON t.activity_date = src.activity_date AND t.channel = src.channel
WHEN MATCHED THEN UPDATE SET
  spend                = src.spend,
  bookings             = src.bookings,
  cancellations        = src.cancellations,
  net_bookings         = src.net_bookings,
  cost_per_booking     = src.cost_per_booking,
  cost_per_net_booking = src.cost_per_net_booking
WHEN NOT MATCHED THEN INSERT
  (activity_date, channel, spend, bookings, cancellations,
   net_bookings, cost_per_booking, cost_per_net_booking)
VALUES
  (src.activity_date, src.channel, src.spend, src.bookings, src.cancellations,
   src.net_bookings, src.cost_per_booking, src.cost_per_net_booking)