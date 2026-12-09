-- Violations: a required field is missing or empty.
SELECT request_id, 'missing required field' AS reason FROM requests
WHERE coalesce(request_id, '') = '' OR coalesce(ts, '') = '' OR coalesce(session_id, '') = '' OR turn IS NULL
   OR user_text IS NULL OR answer IS NULL OR retrieved_ids IS NULL OR tool_calls IS NULL
   OR coalesce(model, '') = '' OR coalesce(prompt_version, '') = ''
