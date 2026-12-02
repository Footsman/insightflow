CREATE EXTERNAL TABLE `insightflow.bronze_wistia_media_stats`(
  `line` string)
PARTITIONED BY (`dt` string)
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\u0001'
STORED AS INPUTFORMAT 'org.apache.hadoop.mapred.TextInputFormat'
OUTPUTFORMAT 'org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat'
LOCATION 's3://insightflow-lake-069318857278-us-west-1-dev/bronze/wistia/media_stats_daily'
TBLPROPERTIES (
  'projection.dt.format'='yyyy-MM-dd',
  'projection.dt.interval'='1',
  'projection.dt.interval.unit'='DAYS',
  'projection.dt.range'='2026-12-01,NOW',
  'projection.dt.type'='date',
  'projection.enabled'='true',
  'storage.location.template'='s3://insightflow-lake-069318857278-us-west-1-dev/bronze/wistia/media_stats_daily/dt=${dt}'
);