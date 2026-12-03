# NexusFlow Enterprise

**Auditable, tenant-isolated workflow orchestration foundation for custom business automation.**

[![NexusFlow Enterprise CI](https://github.com/rajachanna/NexusFlow-Enterprise/actions/workflows/ci.yml/badge.svg)](https://github.com/rajachanna/NexusFlow-Enterprise/actions/workflows/ci.yml)

> **Engineering prototype — not a hosted enterprise SaaS product.** Real-world connectors, production SSO, distributed workers, scheduling and network delivery are not yet implemented. This release is local-first, with real persistence, RBAC and deterministic business-logic execution.

![NexusFlow operator dashboard](docs/assets/dashboard-preview.webp)

[Mobile dashboard preview](docs/assets/dashboard-mobile-preview.webp)

## What actually works

| Capability | Implementation |
|---|---|
| Tenant isolation | Separate tenant IDs enforced in workflow, run, approval, outbox, audit and key queries |
| API keys | Random bearer credentials, SHA-256 hashes at rest, admin/editor/viewer role checks, revocation |
| Declarative workflow engine | Bounded DAG, no `eval`, six node types: start, set, condition, approval, notify, end |
| Durable execution | SQLite transactions per node, stored input context, step history and workflow revision snapshots |
| Human-in-the-loop | Approval pauses execution; reviewer can approve/resume or reject permanently |
| Idempotency | One run per tenant/workflow/key; reused key + different input yields HTTP 409 |
| Signed webhooks | Per-workflow HMAC-SHA256 secrets, timestamp window, signature and replay protection by idempotency key |
| Notification outbox | Recorded **simulated** messages only; no email, CRM or chat messages are sent |
| Operations dashboard | Responsive local dashboard for stats, workflows, runs, approvals, audit, outbox and credentials |
| Traceability | Append-only application audit event records and per-step results |
| CI and packaging | Automated tests, safe sample execution, FastAPI smoke checks and Python wheel verification |

## Run locally in minutes

Requires Python 3.11+ (3.12 recommended). Never commit secrets.

```bash
python -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -e '.[dev]'
export NF_SIGNING_KEY="$(python -c 'import secrets;print(secrets.token_hex(32))')"
export NF_DB_PATH=./data/nexusflow.sqlite3
nexusflow tenant-create --name 'My Studio'
# Copy the ADMIN_API_KEY printed ONCE into a secure password manager.
nexusflow serve
```

Open **http://127.0.0.1:8080/**, choose **Connect your workspace**, paste the one-time admin key and click **Create sample workflow**. Run a synthetic event with a `budget` of 2800 to pause at the **Approval inbox**. Approve to resume and see the **SIMULATED ONLY** outbox. A budget below 1500 runs through the standard branch.

**Docker (local-only port binding):**

```bash
cp .env.example .env
# Replace NF_SIGNING_KEY in .env with a 64-character random hex secret.
docker compose build
docker compose run --rm nexusflow nexusflow tenant-create --name 'My Studio'
docker compose up -d
```

For Docker Compose, the database is persisted in `nexusflow_data`; do not remove it without backups. Docker integration has not been run in this environment and should be verified where Docker is available. The container listens only on the local machine by default.

### Testing without credentials or external services

```bash
python -m pytest -q
python scripts/demo.py
python scripts/smoke.py
```

`docs/assets/dashboard-preview.webp` and the mobile preview use synthetic demonstration data, **not actual business leads**.

## REST API and RBAC

All `/api/*` endpoints require `Authorization: Bearer <NEXUSFLOW_API_KEY>` except `/healthz` and the public static dashboard. Role levels:

- `viewer`: reads tenant-scoped records, cannot trigger or approve runs.
- `editor`: creates/updates workflows, starts runs, approves/rejects decisions.
- `admin`: editor rights plus issue/revoke tenant API keys and read workflow webhook signing keys.

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/summary` | Workspace totals and pending approvals |
| GET/POST | `/api/workflows` | List/create validated workflow definitions |
| GET/PUT | `/api/workflows/{id}` | Fetch or revision-check update |
| POST | `/api/workflows/{id}/runs` | Start an idempotent manual run |
| GET | `/api/workflows/{id}/webhook-key` | Admin-only signing secret retrieval |
| POST | `/hook/{id}` | Signed inbound webhook trigger |
| GET | `/api/runs` | Tenant-scoped execution list |
| GET | `/api/runs/{id}` | Run context and step outcomes |
| GET | `/api/approvals` | Pending human decisions |
| POST | `/api/approvals/{id}/decide` | Resume or reject a waiting run |
| GET | `/api/outbox` | Simulated outbound messages |
| GET | `/api/audit` | Tenant audit events |
| GET/POST | `/api/keys` | Admin-only key list and issue |
| DELETE | `/api/keys/{id}` | Admin-only key revocation |

The optional FastAPI OpenAPI spec is at `/docs` on the local server.

### Create a workflow

Sample spec: [`examples/lead-triage.json`](examples/lead-triage.json). Nodes are explicitly typed; conditions are built from safe JSON paths (`$.payload.amount`, `$.vars.priority`) and supported comparisons. Workflow graphs must be acyclic and have bounded node counts. There is **no arbitrary Python, JavaScript or network request node**.

```bash
curl -X POST 'http://127.0.0.1:8080/api/workflows' \\
  -H "Authorization: Bearer $NEXUSFLOW_API_KEY" \\
  -H 'Content-Type: application/json' \\
  --data-binary @examples/lead-triage.json
```

Manual run (use the workflow ID returned by creation):

```bash
curl -X POST 'http://127.0.0.1:8080/api/workflows/WORKFLOW_ID/runs' \\
  -H "Authorization: Bearer $NEXUSFLOW_API_KEY" \\
  -H 'Content-Type: application/json' \\
  -d '{"payload":{"name":"Example Client","budget":2200},"idempotency_key":"demo-event-0001"}'
```

### Signed webhook

Admins obtain a signing secret at `/api/workflows/WORKFLOW_ID/webhook-key`. Derive the body HMAC with the secret, an integer UNIX timestamp, and the **exact** raw JSON body bytes: `HMAC_SHA256(secret, "<timestamp>." + raw_body)`; send lowercase hex via `X-Nexus-Signature`, timestamp via `X-Nexus-Timestamp`, and a unique key via `X-Idempotency-Key`. Requests outside the five-minute window or with a changed body fail. HMAC key rotation is **global** in the MVP: changing `NF_SIGNING_KEY` invalidates all webhook secrets.

## Architecture

```
Browser dashboard (authenticated operator)
     |
FastAPI control plane + signed webhook route
     |
Tenant-scoped authorization + graph schema validator
     |
SQLite transactional workflow engine
     |-- snapshot of graph revision + input context
     |-- branch and set nodes
     |-- human approval pause/resume
     |-- simulated notification outbox
     |-- per-step history + audit events
```

**Safety boundaries:** No unbounded loops, `eval`, arbitrary shell commands, browser-side secret provisioning, public outbound HTTP or automated prospect spam. User input is data, not executable code.

## Transparency about limitations

This is a serious **working orchestration foundation**, not a production enterprise automation suite. For commercial deployment, complete: PostgreSQL + distributed leased queue, retries/backoff, dead-letter queues, network egress restrictions, secure connector credentials and per-tenant encryption, full SSO/SCIM, secrets rotation, observability, data retention tooling, accessibility audit, incident response, backups and real integration benchmarks. See [ROADMAP](docs/ROADMAP.md), [SECURITY](SECURITY.md), and [CASE STUDY](docs/CASE_STUDY.md).

## Development & license

Built for the [NextGen Tech Solutions engineering portfolio](https://www.nextgentechdev.com/portfolio) by [Raja Channa](https://github.com/rajachanna). **MIT licensed**; the demo does not represent any verified production client integration or revenue results.

---

### Contact & Collaboration

**Telegram:** [@Mukhtiarali_99](https://t.me/Mukhtiarali_99)
