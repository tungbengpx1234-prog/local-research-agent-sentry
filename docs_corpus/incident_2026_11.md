# Incident Postmortem: INC-2026-1104 (Vector Index Retry Storm)

## Summary
On November 4, 2026, between 14:12 UTC and 14:49 UTC (duration: 37 minutes), the `eu-central-1` Vector Search API experienced elevated p99 latency (peaking at 2,400 ms) and a 6.4% HTTP 503 error rate. Approximately 18,400 tenant requests failed.

## Root Cause
A schema mismatch in the Query Router client sent `shard_id` as a string instead of an integer during a canary deploy. The Vector Index rejected malformed payloads with HTTP 400, but the router's retry middleware mistakenly treated HTTP 400 as a transient error and retried 5 times with zero backoff, multiplying traffic by 6x and saturating worker connection pools.

## Remediation & Action Items
1. Fixed retry policy to retry only on HTTP 429, 502, 503, and 504 with exponential backoff + jitter.
2. Added strict JSON schema validation in CI before canary rollout.
3. Added distributed tracing alerts for tool/RPC error rate > 1% over 5 minutes.

## Appendix: Timeline Details
- 14:12 UTC: Canary deploy v2.14.0 rolled out to 10% of eu-central-1 Query Router pods.
- 14:15 UTC: Error rate crossed 1%; automated alert paged on-call SRE.
- 14:24 UTC: Root cause isolated via trace waterfall showing 5x identical 400 retries per request.
- 14:31 UTC: Canary rollback initiated.
- 14:49 UTC: Connection pools drained and p99 latency returned to 32 ms baseline.
