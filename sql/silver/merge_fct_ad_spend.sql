MERGE INTO insightflow.silver_fct_ad_spend AS t
USING (
  SELECT * FROM (
    SELECT
      p.*,
      row_number() OVER (
        PARTITION BY p.spend_date, p.channel ORDER BY p.snapshot_dt DESC
      ) AS rn
    FROM (
      SELECT
        b.dt                                                      AS snapshot_dt,
        CAST(json_extract_scalar(b.line, '$.date') AS date)       AS spend_date,
        json_extract_scalar(b.line, '$.channel')                  AS channel,
        CAST(json_extract_scalar(b.line, '$.spend') AS double)    AS spend
      FROM insightflow.bronze_spend b
    ) p
    WHERE p.spend_date IS NOT NULL AND p.channel IS NOT NULL
  ) r
  WHERE r.rn = 1
) AS s
ON t.spend_date = s.spend_date AND t.channel = s.channel
WHEN MATCHED AND s.snapshot_dt > t.snapshot_dt THEN UPDATE SET
  spend = s.spend,
  snapshot_dt = s.snapshot_dt
WHEN NOT MATCHED THEN INSERT (spend_date, channel, spend, snapshot_dt)
VALUES (s.spend_date, s.channel, s.spend, s.snapshot_dt)