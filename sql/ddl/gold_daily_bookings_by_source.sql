CREATE TABLE insightflow.gold_daily_bookings_by_source (
  activity_date   date,
  channel         string,
  bookings        bigint,
  cancellations   bigint,
  net_bookings    bigint
)
PARTITIONED BY (month(`activity_date`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/daily_bookings_by_source'
TBLPROPERTIES ('table_type'='iceberg','format'='parquet','write_compression'='zstd');