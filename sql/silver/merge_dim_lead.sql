MERGE INTO insightflow.silver_dim_lead AS t
USING (
  SELECT * FROM (
    SELECT
      p.*,
      row_number() OVER (PARTITION BY p.lead_id ORDER BY p.date_updated DESC) AS rn
    FROM (
      SELECT
        json_extract_scalar(line, '$.event.lead_id')                                  AS lead_id,
        json_extract_scalar(line, '$.event.id')                                       AS event_id,
        json_extract_scalar(line, '$.event.action')                                   AS event_action,
        date_parse(substr(json_extract_scalar(line, '$.event.data.date_created'), 1, 19), '%Y-%m-%dT%H:%i:%s') AS date_created,
        date_parse(substr(json_extract_scalar(line, '$.event.data.date_updated'), 1, 19), '%Y-%m-%dT%H:%i:%s') AS date_updated,
        json_extract_scalar(line, '$.event.data.display_name')                        AS display_name,
        json_extract_scalar(line, '$.event.data.status_id')                           AS status_id,
        json_extract_scalar(line, '$.event.data.status_label')                        AS status_label,
        json_extract_scalar(line, '$.event.data.source')                              AS lead_source,
        json_extract_scalar(line, '$.event.data.created_by_name')                     AS created_by_name,
        json_extract_scalar(line, '$.event.data.updated_by_name')                     AS updated_by_name,
        json_extract_scalar(line, '$.event.data["custom.cf_7ZGmboNWnq1ziSsV5ab6e8g1unK0jwEiNmDyYYN9tpO"]') AS lead_owner_user_id,
        json_extract_scalar(line, '$.event.data["custom.cf_am3UgCUhyM5iNDtAPL84enDjUrZx1JsyVZ9uD9TbYwG"]') AS campaign_name,
        json_extract_scalar(line, '$.event.data["custom.cf_DeLLGkRULjyldwA4CA5umg5YrhOT6y0Ex44eycTadS2"]') AS campaign_id,
        json_extract_scalar(line, '$.event.data["custom.cf_CbimGr7Rok3jLexgIykOOyRbMYGGHuAnIGIZ4rTXEIs"]') AS optin_page,
        json_extract_scalar(line, '$.event.data["custom.cf_jr2d8YqWeVF2GF8UqYTLjnOhCF9N61vUOnTTHrwPcPz"]') AS adset_id,
        json_extract_scalar(line, '$.event.data["custom.cf_JHukP9d2Q7x9GqAONrvYsyZPRPTB3YVrd8FNrytULm8"]') AS urgency,
        json_extract_scalar(line, '$.event.data["custom.cf_IrgdpYtm7icLYVgVe2luKRrGI5xXsdBCKL7z5sEtTXJ"]') AS technical_background,
        json_extract_scalar(line, '$.event.data["custom.cf_o9EOtES0A8In9L4qeP8a749RrrjvuDyf7m4TIYVAWsK"]') AS salary_band,
        json_extract_scalar(line, '$.event.data["custom.cf_HR0ji6nGFk5vMcsINNzeo3azcmlNtkfXxbbnQPvFfqN"]') AS us_citizen,
        json_extract_scalar(line, '$.event.data["custom.cf_Wdliv5pLvi89rA68CDtcsHLKeiIuwJp8fpHHaSIm5eJ"]') AS tier,
        json_extract_scalar(line, '$.event.data["custom.cf_68pWgOPL0EXCe3Nzzvjy5Eh0SraXLoJ89321F99DryZ"]') AS survey_answer,
        json_extract_scalar(line, '$.event.data["custom.cf_P83hgLlaNWEM7jtAhElMT2NypMQnPE2HuOOw1Bsv5kZ"]') AS booked_meeting_at,
        json_extract_scalar(line, '$.event.data["custom.cf_IfVBiV0dZiB872GGAZvhaoFrSLhol6B5jwpjTY52jV6"]') AS booked_zoom_url,
        json_format(json_extract(line, '$.event.data.contact_ids'))                   AS contact_ids
      FROM insightflow.bronze_crm
      WHERE json_extract_scalar(line, '$._canary') IS NULL
    ) p
    WHERE p.lead_id IS NOT NULL
  ) r
  WHERE r.rn = 1
) AS s
ON t.lead_id = s.lead_id
WHEN MATCHED AND s.date_updated > t.date_updated THEN UPDATE SET
  event_id = s.event_id, event_action = s.event_action, date_updated = s.date_updated,
  display_name = s.display_name, status_id = s.status_id, status_label = s.status_label,
  lead_source = s.lead_source, updated_by_name = s.updated_by_name,
  lead_owner_user_id = s.lead_owner_user_id, campaign_name = s.campaign_name,
  campaign_id = s.campaign_id, optin_page = s.optin_page, adset_id = s.adset_id,
  urgency = s.urgency, technical_background = s.technical_background,
  salary_band = s.salary_band, us_citizen = s.us_citizen, tier = s.tier,
  survey_answer = s.survey_answer, booked_meeting_at = s.booked_meeting_at,
  booked_zoom_url = s.booked_zoom_url, contact_ids = s.contact_ids
WHEN NOT MATCHED THEN INSERT (
  lead_id, event_id, event_action, date_created, date_updated, display_name,
  status_id, status_label, lead_source, created_by_name, updated_by_name,
  lead_owner_user_id, campaign_name, campaign_id, optin_page, adset_id,
  urgency, technical_background, salary_band, us_citizen, tier,
  survey_answer, booked_meeting_at, booked_zoom_url, contact_ids
) VALUES (
  s.lead_id, s.event_id, s.event_action, s.date_created, s.date_updated, s.display_name,
  s.status_id, s.status_label, s.lead_source, s.created_by_name, s.updated_by_name,
  s.lead_owner_user_id, s.campaign_name, s.campaign_id, s.optin_page, s.adset_id,
  s.urgency, s.technical_background, s.salary_band, s.us_citizen, s.tier,
  s.survey_answer, s.booked_meeting_at, s.booked_zoom_url, s.contact_ids
)