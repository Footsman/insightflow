CREATE TABLE insightflow.silver_fct_ad_spend (
  spend_date date,
  channel string,
  spend double,
  snapshot_dt string)
PARTITIONED BY (month(`spend_date`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/silver/fct_ad_spend'
TBLPROPERTIES (
  'table_type'='iceberg',
  'format'='parquet',
  'write_compression'='zstd'
);