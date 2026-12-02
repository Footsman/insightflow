CREATE TABLE insightflow.gold_channel_daily (
  activity_date date,
  channel string,
  spend double,
  bookings bigint,
  cancellations bigint,
  net_bookings bigint,
  cost_per_booking double,
  cost_per_net_booking double)
PARTITIONED BY (month(`activity_date`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/channel_daily'
TBLPROPERTIES (
  'table_type'='iceberg',
  'format'='parquet',
  'write_compression'='zstd'
);