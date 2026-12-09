-- Violations: ts is not a parseable ISO timestamp in UTC.
SELECT request_id, 'bad or non-UTC ts: ' || coalesce(ts, 'NULL') AS reason FROM requests
WHERE TRY_CAST(ts AS TIMESTAMPTZ) IS NULL OR NOT regexp_matches(ts, '(\+00:00|Z)$')
