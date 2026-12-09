-- Violations: latency, tokens, cost or similarity missing or out of range.
SELECT request_id, 'numeric field out of range' AS reason FROM requests
WHERE TRY_CAST(latency_ms AS BIGINT) IS NULL OR TRY_CAST(latency_ms AS BIGINT) NOT BETWEEN 0 AND 3600000
   OR TRY_CAST(tokens_in AS BIGINT) IS NULL OR TRY_CAST(tokens_in AS BIGINT) < 0
   OR TRY_CAST(tokens_out AS BIGINT) IS NULL OR TRY_CAST(tokens_out AS BIGINT) < 0
   OR TRY_CAST(cost_usd_notional AS DOUBLE) IS NULL OR TRY_CAST(cost_usd_notional AS DOUBLE) < 0
   OR TRY_CAST(top_sim AS DOUBLE) IS NULL OR TRY_CAST(top_sim AS DOUBLE) NOT BETWEEN -1 AND 1
