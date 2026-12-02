MERGE INTO insightflow.silver_dim_media AS t
USING (
  SELECT * FROM (
    SELECT
      p.*,
      row_number() OVER (
        PARTITION BY p.media_id ORDER BY p.snapshot_dt DESC, p.updated_at DESC
      ) AS rn
    FROM (
      SELECT
        b.dt                                                         AS snapshot_dt,
        json_extract_scalar(b.line, '$.hashed_id')                   AS media_id,
        CAST(json_extract_scalar(b.line, '$.id') AS bigint)          AS numeric_id,
        json_extract_scalar(b.line, '$.name')                        AS media_name,
        json_extract_scalar(b.line, '$.type')                        AS media_type,
        json_extract_scalar(b.line, '$.status')                      AS media_status,
        json_extract_scalar(b.line, '$.description')                 AS description,
        CAST(json_extract_scalar(b.line, '$.duration') AS double)    AS duration_sec,
        CAST(json_extract_scalar(b.line, '$.archived') AS boolean)   AS archived,
        json_extract_scalar(b.line, '$.share_link')                  AS share_link,
        CAST(from_iso8601_timestamp(json_extract_scalar(b.line, '$.created'))
             AT TIME ZONE 'UTC' AS timestamp)                        AS created_at,
        CAST(from_iso8601_timestamp(json_extract_scalar(b.line, '$.updated'))
             AT TIME ZONE 'UTC' AS timestamp)                        AS updated_at
      FROM insightflow.bronze_wistia_medias b
    ) p
    WHERE p.media_id IS NOT NULL
  ) r
  WHERE r.rn = 1
) AS s
ON t.media_id = s.media_id
WHEN MATCHED AND s.snapshot_dt > t.snapshot_dt THEN UPDATE SET
  numeric_id   = s.numeric_id,
  media_name   = s.media_name,
  media_type   = s.media_type,
  media_status = s.media_status,
  description  = s.description,
  duration_sec = s.duration_sec,
  archived     = s.archived,
  share_link   = s.share_link,
  created_at   = s.created_at,
  updated_at   = s.updated_at,
  snapshot_dt  = s.snapshot_dt
WHEN NOT MATCHED THEN INSERT
  (media_id, numeric_id, media_name, media_type, media_status, description,
   duration_sec, archived, share_link, created_at, updated_at, snapshot_dt)
VALUES
  (s.media_id, s.numeric_id, s.media_name, s.media_type, s.media_status, s.description,
   s.duration_sec, s.archived, s.share_link, s.created_at, s.updated_at, s.snapshot_dt);