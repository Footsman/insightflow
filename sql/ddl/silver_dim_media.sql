CREATE TABLE insightflow.silver_dim_media (
  media_id      string,
  numeric_id    bigint,
  media_name    string,
  media_type    string,
  media_status  string,
  description   string,
  duration_sec  double,
  archived      boolean,
  share_link    string,
  created_at    timestamp,
  updated_at    timestamp,
  snapshot_dt   string
)
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/silver/dim_media'
TBLPROPERTIES (
  'table_type'='iceberg',
  'format'='parquet',
  'write_compression'='zstd'
);