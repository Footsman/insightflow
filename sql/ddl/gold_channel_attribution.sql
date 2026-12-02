CREATE TABLE insightflow.gold_channel_attribution (
  activity_date    date,
  channel          string,
  spend            double,
  bookings         bigint,
  net_bookings     bigint,
  cost_per_booking double
)
PARTITIONED BY (month(`activity_date`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/channel_attribution'
TBLPROPERTIES ('table_type'='iceberg','format'='parquet','write_compression'='zstd');