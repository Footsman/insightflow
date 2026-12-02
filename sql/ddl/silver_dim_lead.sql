CREATE TABLE insightflow.silver_dim_lead (
  lead_id string,
  event_id string,
  event_action string,
  date_created timestamp,
  date_updated timestamp,
  display_name string,
  status_id string,
  status_label string,
  lead_source string,
  created_by_name string,
  updated_by_name string,
  lead_owner_user_id string,
  campaign_name string,
  campaign_id string,
  optin_page string,
  adset_id string,
  urgency string,
  technical_background string,
  salary_band string,
  us_citizen string,
  tier string,
  survey_answer string,
  booked_meeting_at string,
  booked_zoom_url string,
  contact_ids string)
PARTITIONED BY (month(`date_created`))
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/silver/dim_lead'
TBLPROPERTIES (
  'table_type'='iceberg',
  'write_compression'='zstd',
  'format'='parquet'
);