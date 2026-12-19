# API Rate Limits & Backoff Guidelines

## Default Rate Limits by Tier
- **Free Developer**: 20 requests/minute, 40,000 tokens/minute.
- **Starter**: 120 requests/minute, 300,000 tokens/minute.
- **Growth**: 600 requests/minute, 2,000,000 tokens/minute.
- **Enterprise**: 3,000 requests/minute, 15,000,000 tokens/minute.

## Response Headers
Every API response includes:
- `X-RateLimit-Limit-Requests`
- `X-RateLimit-Remaining-Requests`
- `X-RateLimit-Reset-Requests` (seconds until window reset)

## Recommended Client Retry Strategy
Clients receiving HTTP 429 should honor the `Retry-After` header. If absent, apply truncated exponential backoff starting at 500 ms with full jitter up to a maximum of 3 retries and a 15-second total budget.

## Appendix: Burst Allowance & Dedicated Capacity
Growth and Enterprise tiers include a 20% short-burst allowance for up to 10 seconds per minute to absorb traffic spikes during batch webhook ingestion. Customers running predictable high-throughput workloads can reserve Provisioned Throughput Units (PTUs) in blocks of 100,000 tokens/minute with guaranteed sub-300ms p95 latency.
