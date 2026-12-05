MERGE INTO insightflow.gold_daily_bookings_by_source AS t
USING (
  WITH chan AS (
    SELECT * FROM (VALUES
      ('79652b8a-1688-4d0b-ba8f-733c70856de4', 'facebook_paid_ads'),
      ('2b5580c2-13e9-4283-8b4d-56401cf31554', 'youtube_paid_ads'),
      ('70022cde-e64f-49a0-9362-a815186005dc', 'tiktok_paid_ads')
    ) AS m(event_type_uuid, channel)
  )
  SELECT date(b.booked_at)                                  AS activity_date,
         c.channel                                          AS channel,
         count(*)                                           AS bookings,
         count_if(b.event_action = 'canceled')              AS cancellations,
         count(*) - count_if(b.event_action = 'canceled')   AS net_bookings
  FROM insightflow.silver_fct_booking b
  JOIN chan c ON c.event_type_uuid = b.event_type_uuid
  GROUP BY 1, 2
) AS src
ON t.activity_date = src.activity_date AND t.channel = src.channel
WHEN MATCHED THEN UPDATE SET
  bookings      = src.bookings,
  cancellations = src.cancellations,
  net_bookings  = src.net_bookings
WHEN NOT MATCHED THEN INSERT
  (activity_date, channel, bookings, cancellations, net_bookings)
VALUES
  (src.activity_date, src.channel, src.bookings, src.cancellations, src.net_bookings)