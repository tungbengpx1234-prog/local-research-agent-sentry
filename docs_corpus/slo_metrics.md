# Service Level Objectives (SLOs) & Reliability Targets

## Availability Targets
- **Gateway API**: 99.95% monthly uptime (error budget: 21.6 minutes per 30-day month).
- **Fast Path Inference**: 99.90% monthly uptime (error budget: 43.2 minutes per 30-day month).
- **Vector Search API**: 99.95% monthly uptime.

## Latency SLOs
- Gateway auth & routing overhead: p95 <= 18 ms, p99 <= 40 ms.
- Fast Path inference: p95 <= 420 ms, p99 <= 750 ms.
- Vector Search (top-k=10): p95 <= 35 ms, p99 <= 80 ms.

## Burn Rate Alerts
- **Page immediately (Sev-1)**: 2% of monthly error budget burned in 1 hour (14.4x burn rate).
- **Ticket (Sev-2)**: 5% of monthly error budget burned in 6 hours (6x burn rate).

## Appendix: Quarterly SLO Review Process
At the end of each quarter, SRE leads review error budget consumption across all tier-0 services. If a service exhausts more than 100% of its monthly error budget in two consecutive months, feature launches are frozen for one sprint to prioritize reliability hardening, chaos testing, and automated rollback improvements. All postmortems must be blameless and published internally within 48 hours of incident resolution.
