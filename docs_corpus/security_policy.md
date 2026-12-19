# NebulaCloud Security & Data Handling Policy

## Data Classification
- **Tier 1 (Restricted)**: Customer API keys, OAuth secrets, billing credentials. Encrypted at rest with AES-256-GCM using customer-managed KMS keys and never logged.
- **Tier 2 (Confidential)**: Customer prompts, model completions, and RAG documents. Zero data retention by default unless the tenant explicitly opts into observability trace logging.
- **Tier 3 (Internal)**: Aggregate latency metrics, token counts, and error codes.

## Key Rotation & Access Control
- Service-to-service mTLS certificates rotate automatically every 24 hours.
- Production SSH access is disabled; engineers use short-lived OIDC tokens (max 4-hour TTL) via bastion audit proxies.
- External security researchers can report vulnerabilities via the public Security Policy; critical remote code execution findings qualify for up to $15,000 bounty.

## Appendix: Compliance Certifications
NebulaCloud maintains SOC 2 Type II, ISO 27001, and GDPR compliance. Penetration tests are conducted semi-annually by independent CREST-accredited firms. All dependencies are scanned on every pull request with automated SBOM generation and CVE gating for CVSS >= 7.0 vulnerabilities.
