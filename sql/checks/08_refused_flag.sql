-- Violations: refused is not a boolean, or a refused request made a tool call (jailbreak rule, SPEC §6).
SELECT request_id, 'refused=' || coalesce(refused, 'NULL') || ' with tool_calls ' || tool_calls AS reason FROM requests
WHERE refused IS NULL OR refused NOT IN ('true', 'false') OR (refused = 'true' AND tool_calls <> '[]')
