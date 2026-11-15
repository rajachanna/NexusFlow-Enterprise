# Security model, limits & responsible reporting

**Not production-hardened.** This reference uses a strong `NF_SIGNING_KEY` and bearer API keys for an operator-controlled environment. Do not expose it on the open internet without an external threat model, HTTPS termination, identity provider, rate limits, backups and security audit.

## Controls implemented

- Every authenticated API request is scoped to the owning tenant ID. Cross-tenant IDs return 404 rather than disclosing other tenants' records.
- API tokens are randomly generated and only SHA-256 digests are stored. Admins may issue and revoke keys; the final active admin key cannot be revoked accidentally.
- Editor/viewer/admin RBAC, with HMAC signing key retrieval restricted to admins.
- Signed webhook verifies exact raw payload bytes, 5-minute timestamp window, required idempotency key and constant-time digest comparison. The HTTP request body is limited to 64 KiB.
- Workflow DSL validates node IDs/edges, acyclic structure, allowed types and bounded execution; no arbitrary code evaluation, scripting or HTTP requests.
- Every step is committed transactionally with the new cursor; duplicate source events do not produce repeated outbox entries.
- Approvals require explicit authorized action, with status transitions and audit events stored in the same database transaction.
- Basic security response headers and restrictive content security policy are applied. The dashboard escapes user-controlled display strings.
- Outbox is **simulation only**. No external email, webhook, Slack, Stripe or trading action executes.

## Known limits

- SQLite is single-writer. Do not run independent distributed workers against it. PostgreSQL and durable distributed work leases are needed before multi-node hosting.
- Webhook secrets derive from one master. Rotation is global; store the master outside source control and make a backup/rekey plan.
- API keys are stored in sessionStorage in the optional dashboard. Browser XSS/extension compromise could expose them; for a public SaaS, use a managed session flow with HttpOnly cookies and CSRF protection, and independently audit dependencies.
- Workflow runtime is synchronous and inbound requests have a bounded node count. API per-key rate limits and backpressure are not yet implemented.
- Tenant-scoped run payloads and message outbox may contain personal information. SQLite disk encryption, automated deletion/retention controls and compliant data processing are not yet present.
- Audit events are append-only through the app but are **not tamper-evident** against administrators with direct database access.
- No secret vault, SSO, SCIM, 2FA, external SIEM, HSM, IAM or provider-connected integration is claimed.
- No SSRF vulnerabilities from HTTP connector nodes because none exist. A future HTTP connector must enforce egress allowlists and private-IP blocking.
- No real production pentest, external load test, browser compatibility matrix, accessibility certification, or disaster recovery simulation has been conducted.

## Security issue reporting

Please avoid publishing live secrets, exploit payloads or private customer records in public issues. Open an initial GitHub security advisory/private vulnerability report when supported by the repository, or privately contact the project owner via the public business website. We do not promise a response SLA.
