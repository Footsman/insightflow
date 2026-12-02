CREATE TABLE insightflow.silver_fct_booking (
  invitee_uuid string,
  event_action string,
  event_at timestamp,
  booked_at timestamp,
  scheduled_start timestamp,
  scheduled_end timestamp,
  event_type_uuid string,
  event_type_name string,
  is_sales_call boolean,
  booking_page_kind string,
  closer_name string,
  invitee_status string,
  invitee_email string,
  invitee_name string,
  invitee_timezone string,
  join_url string,
  utm_source string,
  canceled_by string,
  canceler_type string,
  host_user_uri string,
  host_name string,
  host_email string)
PARTITIONED BY (month(`booked_at`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/silver/fct_booking'
TBLPROPERTIES (
  'table_type'='iceberg',
  'write_compression'='zstd',
  'format'='parquet'
);