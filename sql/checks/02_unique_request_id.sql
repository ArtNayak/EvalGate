-- Violations: a request_id that appears more than once.
SELECT request_id, 'duplicate request_id (' || count(*) || 'x)' AS reason FROM requests GROUP BY request_id HAVING count(*) > 1
