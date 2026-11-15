# Engineering case study — auditable lead-triage workflow

## Business problem

Teams often receive inquiries across several channels, but automating classification must not mean automatically emailing leads, mutating CRM records or advancing high-risk requests without review. The problem is **deterministic business logic with observable approval boundaries**.

## Example workflow

A synthetic inbound inquiry carries a name, optional email and declared budget. A declarative graph branches on an illustrative threshold of 1500 (not a sales-performance predictor). A high-value branch writes `priority=high` to run-local state and pauses for an explicit reviewer decision; a standard branch continues. Once approved, an outbox row is inserted with the text of a simulated notification. Rejection ends the run without any outbox entry.

## Evidence supplied

- Source: `nexusflow/graph.py`, `engine.py`, `store.py`, `api.py`.
- Example spec: `examples/lead-triage.json`.
- Deterministic local demo: `python scripts/demo.py`.
- Contract/security tests: `tests/test_api.py`, `test_security.py`, `test_graph.py`.
- GitHub Actions: automated pytest, demo, FastAPI smoke, built Python wheel content verification.
- Dashboard captures are **synthetic UI data**, not client screenshots.

## Engineering decisions

| Risk | Design response |
|---|---|
| Ambiguous expressions | Validated nodes and bounded reference paths, no eval/code execution |
| Duplicate inbound signals | Per-workflow idempotency constraint, collision conflict on changed payload |
| Unapproved actions | Review gate persists a pending approval; run remains paused |
| Worker restart | Run cursor/context persist in SQLite transactions (MVP single writer) |
| Connector side effects | Local outbox only, no network dispatch |
| Tenant data leakage | Every control-plane read/write checks tenant ID |
| Evidence inflation | Explicit distinction between simulated outbox and connected integrations |

## Outcomes actually demonstrated

A local synthetic input can be processed through a typed graph, paused for human authorization, approved/rejected and traced to durable records. Automated tests cover these state transitions. No live CRM accounts, customer-specific integrations, revenue growth, cost reduction or enterprise uptime have been measured or claimed.
