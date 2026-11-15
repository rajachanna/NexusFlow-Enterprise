# NexusFlow Enterprise — milestone roadmap

| Milestone | Scope | Status |
|---|---|---|
| M0 | Declarative DAG validator, deterministic set/condition/notify/approval/end nodes, SQLite runs | **Implemented** |
| M0 | Tenant keys/RBAC, signed webhooks/idempotency, audit, simulated outbox, responsive admin UI | **Implemented** |
| M0 | Synthetic tests, CI, Python package, Docker configuration | **Implemented**; remote CI & Docker runtime must be verified separately |
| M1 | PostgreSQL, transactionally claimed distributed jobs, leases and retry/backoff semantics | Planned |
| M1 | Rate limiting, backpressure, dead-letter queue, concurrency fairness | Planned |
| M2 | Versioned workflow designer (visual drag/drop with graph validation) | Planned |
| M2 | Real connector SDK + credential vault: webhooks, Slack, email, Google Sheets, CRM | Planned, **no live connectors in MVP** |
| M2 | Per-tenant OAuth scopes, egress policy, SSRF prevention, external-call timeout/replay rules | Planned |
| M3 | OpenTelemetry, dashboard alerts, signed/tamper-evident audit streams, retention | Planned |
| M3 | OIDC/SAML SSO, SCIM provisioning, enterprise RBAC, delegated approval | Planned |
| M3 | Multi-zone failover, backup/restore drills, integration load benchmarks | Planned |

## Acceptance gates before commercial deployment

1. Have integration owners authorize each required provider account and rate/permission scopes.
2. Prove automated tests for success, timeout, retry, idempotency, compensation and rollback cases on the real provider sandbox.
3. Conduct independent security review, key management review, privacy assessment and data retention plan.
4. Measure queue latency, failure rates, worker restart recovery and result reconciliation in staging.
5. Validate operator usability and approve the service level objectives with the actual customer.

The roadmap is a plan, not a claim of completed deliverables or timeline commitments.
