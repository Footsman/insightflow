CREATE TABLE insightflow.gold_cpb_by_channel (
  channel              string,
  window_start         date,
  window_end           date,
  spend                double,
  bookings             bigint,
  cancellations        bigint,
  net_bookings         bigint,
  cost_per_booking     double,
  cost_per_net_booking double
)
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/cpb_by_channel'
TBLPROPERTIES ('table_type'='iceberg','format'='parquet','write_compression'='zstd');