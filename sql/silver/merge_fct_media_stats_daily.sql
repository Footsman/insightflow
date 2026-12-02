MERGE INTO insightflow.silver_fct_media_stats_daily AS t
USING (
  SELECT * FROM (
    SELECT
      p.*,
      row_number() OVER (
        PARTITION BY p.media_id, p.stat_date ORDER BY p.snapshot_dt DESC
      ) AS rn
    FROM (
      SELECT
        b.dt                                                            AS snapshot_dt,
        json_extract_scalar(b.line, '$.media_id')                       AS media_id,
        CAST(json_extract_scalar(b.line, '$.date') AS date)             AS stat_date,
        CAST(json_extract_scalar(b.line, '$.load_count') AS bigint)     AS load_count,
        CAST(json_extract_scalar(b.line, '$.play_count') AS bigint)     AS play_count,
        CAST(json_extract_scalar(b.line, '$.hours_watched') AS double)  AS hours_watched
      FROM insightflow.bronze_wistia_media_stats b
    ) p
    WHERE p.media_id IS NOT NULL AND p.stat_date IS NOT NULL
  ) r
  WHERE r.rn = 1
) AS s
ON t.media_id = s.media_id AND t.stat_date = s.stat_date
WHEN MATCHED AND s.snapshot_dt > t.snapshot_dt THEN UPDATE SET
  load_count    = s.load_count,
  play_count    = s.play_count,
  hours_watched = s.hours_watched,
  play_rate     = s.play_count / CAST(NULLIF(s.load_count, 0) AS double),
  snapshot_dt   = s.snapshot_dt
WHEN NOT MATCHED THEN INSERT
  (media_id, stat_date, load_count, play_count, hours_watched, play_rate, snapshot_dt)
VALUES
  (s.media_id, s.stat_date, s.load_count, s.play_count, s.hours_watched,
   s.play_count / CAST(NULLIF(s.load_count, 0) AS double), s.snapshot_dt);