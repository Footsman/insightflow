MERGE INTO insightflow.gold_booking_heatmap AS t
USING (
  WITH chan AS (
    SELECT * FROM (VALUES
      ('79652b8a-1688-4d0b-ba8f-733c70856de4', 'facebook_paid_ads'),
      ('2b5580c2-13e9-4283-8b4d-56401cf31554', 'youtube_paid_ads'),
      ('70022cde-e64f-49a0-9362-a815186005dc', 'tiktok_paid_ads')
    ) AS m(event_type_uuid, channel)
  )
  SELECT day_of_week(b.scheduled_start)             AS slot_weekday,
         format_datetime(b.scheduled_start, 'EEEE') AS slot_weekday_name,
         hour(b.scheduled_start)                    AS slot_hour_utc,
         COALESCE(c.channel, 'other')               AS channel,
         count(*)                                   AS bookings
  FROM insightflow.silver_fct_booking b
  LEFT JOIN chan c ON c.event_type_uuid = b.event_type_uuid
  WHERE b.scheduled_start IS NOT NULL
    AND b.event_action <> 'canceled'
  GROUP BY 1, 2, 3, 4
) AS src
ON t.slot_weekday  = src.slot_weekday
   AND t.slot_hour_utc = src.slot_hour_utc
   AND t.channel      = src.channel
WHEN MATCHED THEN UPDATE SET
  slot_weekday_name = src.slot_weekday_name,
  bookings          = src.bookings
WHEN NOT MATCHED THEN INSERT
  (slot_weekday, slot_weekday_name, slot_hour_utc, channel, bookings)
VALUES
  (src.slot_weekday, src.slot_weekday_name, src.slot_hour_utc, src.channel, src.bookings)