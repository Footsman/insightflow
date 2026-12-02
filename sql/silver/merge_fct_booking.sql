MERGE INTO insightflow.silver_fct_booking AS t
USING (
  SELECT * FROM (
    SELECT
      p.*,
      split_part(p.event_name, '.', 2)                                           AS event_action,
      p.event_type_name LIKE '%Breakthrough%'                                    AS is_sales_call,
      CASE WHEN p.event_type_name LIKE '% / %' THEN 'closer' ELSE 'campaign' END AS booking_page_kind,
      CASE WHEN p.event_type_name LIKE '% / %'
           THEN trim(regexp_extract(p.event_type_name, '/\s*(.+)$', 1)) END      AS closer_name,
      row_number() OVER (PARTITION BY p.invitee_uuid ORDER BY p.event_at DESC)   AS rn
    FROM (
      SELECT
        regexp_extract(json_extract_scalar(line, '$.payload.uri'), '([^/]+)$', 1) AS invitee_uuid,
        json_extract_scalar(line, '$.event')                                      AS event_name,
        cast(from_iso8601_timestamp(json_extract_scalar(line, '$.created_at')) AT TIME ZONE 'UTC' AS timestamp)                                   AS event_at,
        cast(from_iso8601_timestamp(json_extract_scalar(line, '$.payload.created_at')) AT TIME ZONE 'UTC' AS timestamp)                           AS booked_at,
        cast(from_iso8601_timestamp(json_extract_scalar(line, '$.payload.scheduled_event.start_time')) AT TIME ZONE 'UTC' AS timestamp)           AS scheduled_start,
        cast(from_iso8601_timestamp(json_extract_scalar(line, '$.payload.scheduled_event.end_time')) AT TIME ZONE 'UTC' AS timestamp)             AS scheduled_end,
        regexp_extract(json_extract_scalar(line, '$.payload.scheduled_event.event_type'), '([^/]+)$', 1) AS event_type_uuid,
        json_extract_scalar(line, '$.payload.scheduled_event.name')               AS event_type_name,
        json_extract_scalar(line, '$.payload.status')                             AS invitee_status,
        json_extract_scalar(line, '$.payload.email')                              AS invitee_email,
        json_extract_scalar(line, '$.payload.name')                               AS invitee_name,
        json_extract_scalar(line, '$.payload.timezone')                           AS invitee_timezone,
        json_extract_scalar(line, '$.payload.scheduled_event.location.join_url')  AS join_url,
        json_extract_scalar(line, '$.payload.tracking.utm_source')                AS utm_source,
        json_extract_scalar(line, '$.payload.cancellation.canceled_by')           AS canceled_by,
        json_extract_scalar(line, '$.payload.cancellation.canceler_type')         AS canceler_type,
        json_extract_scalar(line, '$.payload.scheduled_event.event_memberships[0].user')       AS host_user_uri,
        json_extract_scalar(line, '$.payload.scheduled_event.event_memberships[0].user_name')  AS host_name,
        json_extract_scalar(line, '$.payload.scheduled_event.event_memberships[0].user_email') AS host_email
      FROM insightflow.bronze_calendly
      WHERE json_extract_scalar(line, '$._canary') IS NULL
    ) p
    WHERE p.invitee_uuid IS NOT NULL
  ) r
  WHERE r.rn = 1
) AS s
ON t.invitee_uuid = s.invitee_uuid
WHEN MATCHED AND s.event_at > t.event_at THEN UPDATE SET
  event_action      = s.event_action,
  event_at          = s.event_at,
  booked_at         = s.booked_at,
  scheduled_start   = s.scheduled_start,
  scheduled_end     = s.scheduled_end,
  event_type_uuid   = s.event_type_uuid,
  event_type_name   = s.event_type_name,
  is_sales_call     = s.is_sales_call,
  booking_page_kind = s.booking_page_kind,
  closer_name       = s.closer_name,
  invitee_status    = s.invitee_status,
  invitee_email     = s.invitee_email,
  invitee_name      = s.invitee_name,
  invitee_timezone  = s.invitee_timezone,
  join_url          = s.join_url,
  utm_source        = s.utm_source,
  canceled_by       = s.canceled_by,
  canceler_type     = s.canceler_type,
  host_user_uri     = s.host_user_uri,
  host_name         = s.host_name,
  host_email        = s.host_email
WHEN NOT MATCHED THEN INSERT (
  invitee_uuid, event_action, event_at, booked_at, scheduled_start, scheduled_end,
  event_type_uuid, event_type_name, is_sales_call, booking_page_kind, closer_name,
  invitee_status, invitee_email, invitee_name, invitee_timezone, join_url,
  utm_source, canceled_by, canceler_type, host_user_uri, host_name, host_email
) VALUES (
  s.invitee_uuid, s.event_action, s.event_at, s.booked_at, s.scheduled_start, s.scheduled_end,
  s.event_type_uuid, s.event_type_name, s.is_sales_call, s.booking_page_kind, s.closer_name,
  s.invitee_status, s.invitee_email, s.invitee_name, s.invitee_timezone, s.join_url,
  s.utm_source, s.canceled_by, s.canceler_type, s.host_user_uri, s.host_name, s.host_email
)