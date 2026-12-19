# NebulaCloud Platform Architecture

## Overview
NebulaCloud is a multi-region serverless inference and vector retrieval platform built for low-latency AI workloads. The control plane runs in `us-east-1` and `eu-central-1`, while stateless inference workers auto-scale across 4 regional clusters.

## Core Services
- **Gateway API**: Envoy-based edge proxy enforcing TLS 1.3, JWT authentication, and per-tenant token bucket rate limits.
- **Query Router**: Routes incoming prompts to either the Fast Path (small open-weight models, p95 target 420ms) or the Reasoning Path (large models, p95 target 1800ms).
- **Vector Index**: HNSW sharded index storing 1536-dimensional embeddings with 32 shards per cluster and 2x replication.
- **Telemetry Pipeline**: Streams OpenTelemetry and Sentry v2 spans to centralized storage with 100% head sampling on error traces and 20% tail sampling on healthy traces.

## Deployment Topology
Each regional cluster runs Kubernetes 1.31 with 3 availability zones. Stateless worker pods use vertical pod autoscaling with a minimum of 6 replicas per region and a maximum of 120 replicas. Cold start time for a worker container image (1.4 GB compressed) averages 4.2 seconds.

## Appendix: Historical Migration Notes
In Q1 2025, NebulaCloud migrated from a monolithic PostgreSQL queue to NATS JetStream for asynchronous batch jobs. Legacy cron workers were retired in Q3 2025 after 99.98% delivery verification across 14 billion messages. Additional historical diagrams, terraform module inventories, and deprecated VPC peering tables are archived in the internal platform wiki for compliance auditing. Standard operational runbooks require two engineer approvals before modifying ingress weights across regions, and all canary rollouts hold at 5% traffic for 30 minutes before advancing to 25%, 50%, and 100%.
