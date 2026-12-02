CREATE TABLE insightflow.gold_booking_heatmap (
  slot_weekday     int,
  slot_weekday_name string,
  slot_hour_utc    int,
  channel          string,
  bookings         bigint
)
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/booking_heatmap'
TBLPROPERTIES ('table_type'='iceberg','format'='parquet','write_compression'='zstd');