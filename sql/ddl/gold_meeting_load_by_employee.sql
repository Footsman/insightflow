CREATE TABLE insightflow.gold_meeting_load_by_employee (
  host_email   string,
  host_name    string,
  week_start   date,
  meetings     bigint
)
PARTITIONED BY (month(`week_start`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/gold/meeting_load_by_employee'
TBLPROPERTIES ('table_type'='iceberg','format'='parquet','write_compression'='zstd');