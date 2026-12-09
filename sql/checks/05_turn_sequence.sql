-- Violations: turn is not 1, 2, 3, ... within its session when ordered by ts.
WITH o AS (SELECT request_id, session_id, TRY_CAST(turn AS INTEGER) AS turn,
                  row_number() OVER (PARTITION BY session_id ORDER BY TRY_CAST(ts AS TIMESTAMPTZ), request_id) AS expected FROM requests)
SELECT request_id, 'turn ' || coalesce(CAST(turn AS VARCHAR), 'NULL') || ' but expected ' || expected AS reason FROM o
WHERE turn IS DISTINCT FROM expected
