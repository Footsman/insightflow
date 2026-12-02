CREATE EXTERNAL TABLE `insightflow.bronze_calendly`(
  `line` string)
PARTITIONED BY ( 
  `dt` string)
ROW FORMAT DELIMITED 
  FIELDS TERMINATED BY '\u0001' 
STORED AS INPUTFORMAT 
  'org.apache.hadoop.mapred.TextInputFormat' 
OUTPUTFORMAT 
  'org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat'
LOCATION
  's3://insightflow-lake-069318857278-us-west-1-dev/bronze/calendly/events'
TBLPROPERTIES (
  'projection.dt.format'='yyyy-MM-dd', 
  'projection.dt.interval'='1', 
  'projection.dt.interval.unit'='DAYS', 
  'projection.dt.range'='2024-11-01,NOW', 
  'projection.dt.type'='date', 
  'projection.enabled'='true', 
  'storage.location.template'='s3://insightflow-lake-069318857278-us-west-1-dev/bronze/calendly/events/dt=${dt}', 
  'transient_lastDdlTime'='1796150272')