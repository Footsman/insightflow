MERGE INTO insightflow.gold_meeting_load_by_employee AS t
USING (
  SELECT b.host_email                                           AS host_email,
         max(b.host_name)                                       AS host_name,
         CAST(date_trunc('week', b.scheduled_start) AS date)    AS week_start,
         count(*)                                               AS meetings
  FROM insightflow.silver_fct_booking b
  WHERE b.scheduled_start IS NOT NULL
    AND b.host_email IS NOT NULL
    AND b.event_action <> 'canceled'
  GROUP BY 1, 3
) AS src
ON t.host_email = src.host_email AND t.week_start = src.week_start
WHEN MATCHED THEN UPDATE SET
  host_name = src.host_name,
  meetings  = src.meetings
WHEN NOT MATCHED THEN INSERT (host_email, host_name, week_start, meetings)
VALUES (src.host_email, src.host_name, src.week_start, src.meetings)