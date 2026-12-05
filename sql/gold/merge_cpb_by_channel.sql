MERGE INTO insightflow.gold_cpb_by_channel AS t
USING (
  WITH bounds AS (
    SELECT (SELECT date(min(event_at)) + INTERVAL '1' DAY
            FROM insightflow.silver_fct_booking)              AS lo,
           (SELECT max(spend_date)
            FROM insightflow.silver_fct_ad_spend)             AS hi
  ),
  chan AS (
    SELECT * FROM (VALUES
      ('79652b8a-1688-4d0b-ba8f-733c70856de4', 'facebook_paid_ads'),
      ('2b5580c2-13e9-4283-8b4d-56401cf31554', 'youtube_paid_ads'),
      ('70022cde-e64f-49a0-9362-a815186005dc', 'tiktok_paid_ads')
    ) AS m(event_type_uuid, channel)
  ),
  sp AS (
    SELECT s.channel, sum(s.spend) AS spend
    FROM insightflow.silver_fct_ad_spend s
    CROSS JOIN bounds w
    WHERE s.spend_date BETWEEN w.lo AND w.hi
    GROUP BY 1
  ),
  bk AS (
    SELECT c.channel,
           count(*)                              AS bookings,
           count_if(b.event_action = 'canceled') AS cancellations
    FROM insightflow.silver_fct_booking b
    JOIN chan c ON c.event_type_uuid = b.event_type_uuid
    CROSS JOIN bounds w
    WHERE date(b.booked_at) BETWEEN w.lo AND w.hi
    GROUP BY 1
  )
  SELECT sp.channel                                             AS channel,
         w.lo                                                   AS window_start,
         w.hi                                                   AS window_end,
         sp.spend                                               AS spend,
         COALESCE(bk.bookings, 0)                               AS bookings,
         COALESCE(bk.cancellations, 0)                          AS cancellations,
         COALESCE(bk.bookings, 0) - COALESCE(bk.cancellations, 0) AS net_bookings,
         sp.spend / NULLIF(COALESCE(bk.bookings, 0), 0)         AS cost_per_booking,
         sp.spend / NULLIF(COALESCE(bk.bookings, 0)
           - COALESCE(bk.cancellations, 0), 0)                  AS cost_per_net_booking
  FROM sp
  CROSS JOIN bounds w
  LEFT JOIN bk ON bk.channel = sp.channel
) AS src
ON t.channel = src.channel
WHEN MATCHED THEN UPDATE SET
  window_start         = src.window_start,
  window_end           = src.window_end,
  spend                = src.spend,
  bookings             = src.bookings,
  cancellations        = src.cancellations,
  net_bookings         = src.net_bookings,
  cost_per_booking     = src.cost_per_booking,
  cost_per_net_booking = src.cost_per_net_booking
WHEN NOT MATCHED THEN INSERT
  (channel, window_start, window_end, spend, bookings, cancellations,
   net_bookings, cost_per_booking, cost_per_net_booking)
VALUES
  (src.channel, src.window_start, src.window_end, src.spend, src.bookings,
   src.cancellations, src.net_bookings, src.cost_per_booking, src.cost_per_net_booking)