CREATE TABLE insightflow.silver_fct_media_stats_daily (
  media_id      string,
  stat_date     date,
  load_count    bigint,
  play_count    bigint,
  hours_watched double,
  play_rate     double,
  snapshot_dt   string
)
PARTITIONED BY (month(`stat_date`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/silver/fct_media_stats_daily'
TBLPROPERTIES (
  'table_type'='iceberg',
  'format'='parquet',
  'write_compression'='zstd'
);