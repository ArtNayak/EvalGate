-- Violations: tool_status outside the allowed set, or inconsistent with tool_calls (status set iff a call was made).
SELECT request_id, 'tool_status ' || coalesce(tool_status, 'NULL') || ' vs tool_calls ' || tool_calls AS reason FROM requests
WHERE tool_status NOT IN ('ok', 'error', 'timeout', 'denied', 'invalid_json')
   OR (tool_status IS NULL) <> (tool_calls = '[]')
