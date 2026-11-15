"""SQLite persistence with tenant-scoped queries and serialized state transitions.

MVP design: one SQLite writer. Multi-instance deployments require a distributed queue,
leases and PostgreSQL. A transaction isolates each workflow step and approval decision.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .security import digest_key, new_id


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS tenants(
 id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS credentials(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 digest TEXT UNIQUE NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','editor','viewer')),
 name TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS workflows(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
 spec_json TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1,
 enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS workflows_tenant_idx ON workflows(tenant_id);
CREATE TABLE IF NOT EXISTS runs(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 workflow_id TEXT NOT NULL REFERENCES workflows(id),
 workflow_revision INTEGER NOT NULL, workflow_name TEXT NOT NULL,
 spec_json TEXT NOT NULL, context_json TEXT NOT NULL,
 cursor TEXT, status TEXT NOT NULL, idempotency_key TEXT NOT NULL,
 origin TEXT NOT NULL CHECK(origin IN ('manual','webhook')),
 error TEXT NOT NULL DEFAULT '', steps_count INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 UNIQUE(tenant_id, workflow_id, idempotency_key));
CREATE INDEX IF NOT EXISTS runs_tenant_idx ON runs(tenant_id, created_at DESC);
CREATE TABLE IF NOT EXISTS steps(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id), run_id TEXT NOT NULL REFERENCES runs(id),
 node_id TEXT NOT NULL, node_type TEXT NOT NULL, outcome TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(run_id,node_id));
CREATE TABLE IF NOT EXISTS approvals(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 run_id TEXT NOT NULL REFERENCES runs(id), node_id TEXT NOT NULL, message TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'pending', decided_by TEXT, decided_at TEXT,
 created_at TEXT NOT NULL, UNIQUE(run_id,node_id));
CREATE INDEX IF NOT EXISTS approvals_pending_idx ON approvals(tenant_id,status);
CREATE TABLE IF NOT EXISTS outbox(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 run_id TEXT NOT NULL REFERENCES runs(id), node_id TEXT NOT NULL, message TEXT NOT NULL,
 status TEXT NOT NULL DEFAULT 'simulated', created_at TEXT NOT NULL,
 UNIQUE(run_id,node_id));
CREATE TABLE IF NOT EXISTS audit(
 id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL REFERENCES tenants(id),
 actor TEXT NOT NULL, event TEXT NOT NULL, subject TEXT NOT NULL,
 summary TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS audit_tenant_idx ON audit(tenant_id,created_at DESC);
"""


class NotFound(LookupError):
    pass


class Conflict(ValueError):
    pass


class Store:
    def __init__(self, path: str):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10.0)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=10000")
        try:
            yield db
        finally:
            db.close()

    @contextmanager
    def tx(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.commit()
            except Exception:
                db.rollback()
                raise

    def audit(self, db, tenant, actor, event, subject, summary=""):
        db.execute("INSERT INTO audit VALUES(?,?,?,?,?,?,?)", (
            new_id("evt"), tenant, actor, event, subject, summary[:300], now_iso()))

    def create_tenant(self, name, token, key_name="owner"):
        if not 1 <= len(name) <= 100:
            raise ValueError("tenant name required")
        tenant = new_id("tnt")
        key_id = new_id("key")
        with self.tx() as db:
            db.execute("INSERT INTO tenants VALUES(?,?,?)", (tenant, name, now_iso()))
            db.execute("INSERT INTO credentials VALUES(?,?,?,?,?,?,NULL)", (
                key_id, tenant, digest_key(token), "admin", key_name, now_iso()))
            self.audit(db, tenant, key_id, "tenant.created", tenant)
        return tenant

    def authenticate(self, token):
        if not isinstance(token, str) or len(token) < 30 or len(token) > 200:
            return None
        with self.connect() as db:
            row = db.execute("SELECT id,tenant_id,role,name FROM credentials WHERE digest=? AND revoked_at IS NULL", (digest_key(token),)).fetchone()
            return dict(row) if row else None

    def add_key(self, tenant, role, name, token, actor):
        if role not in {"admin", "editor", "viewer"} or not 1 <= len(name) <= 90:
            raise ValueError("invalid role or name")
        kid = new_id("key")
        with self.tx() as db:
            db.execute("INSERT INTO credentials VALUES(?,?,?,?,?,?,NULL)", (
                kid, tenant, digest_key(token), role, name, now_iso()))
            self.audit(db, tenant, actor, "credential.issued", kid, role)
        return kid

    def revoke_key(self, tenant, key_id, actor):
        with self.tx() as db:
            row = db.execute("SELECT role,revoked_at FROM credentials WHERE id=? AND tenant_id=?", (key_id, tenant)).fetchone()
            if not row:
                raise NotFound("Key not found")
            if row["revoked_at"]:
                raise Conflict("Key already revoked")
            active = db.execute("SELECT count(*) FROM credentials WHERE tenant_id=? AND role='admin' AND revoked_at IS NULL", (tenant,)).fetchone()[0]
            if row["role"] == "admin" and active <= 1:
                raise Conflict("Cannot revoke the last admin key")
            db.execute("UPDATE credentials SET revoked_at=? WHERE id=?", (now_iso(), key_id))
            self.audit(db, tenant, actor, "credential.revoked", key_id)

    def list_keys(self, tenant):
        with self.connect() as db:
            return [dict(x) for x in db.execute("SELECT id,name,role,created_at,revoked_at FROM credentials WHERE tenant_id=? ORDER BY created_at DESC", (tenant,))]

    def create_workflow(self, tenant, name, description, spec, actor):
        wf = new_id("wf")
        when = now_iso()
        with self.tx() as db:
            db.execute("INSERT INTO workflows VALUES(?,?,?,?,?,?,?,?,?)", (
                wf, tenant, name, description, json.dumps(spec), 1, 1, when, when))
            self.audit(db, tenant, actor, "workflow.created", wf, name)
        return self.get_workflow(tenant, wf)

    def get_workflow(self, tenant, wf):
        with self.connect() as db:
            row = db.execute("SELECT * FROM workflows WHERE id=? AND tenant_id=?", (wf, tenant)).fetchone()
            if not row:
                raise NotFound("Workflow not found")
            data = dict(row)
            data["spec"] = json.loads(data.pop("spec_json"))
            data["enabled"] = bool(data["enabled"])
            return data

    def list_workflows(self, tenant):
        with self.connect() as db:
            ids = [x[0] for x in db.execute("SELECT id FROM workflows WHERE tenant_id=? ORDER BY created_at DESC", (tenant,))]
        return [self.get_workflow(tenant, x) for x in ids]

    def update_workflow(self, tenant, wf, expected_revision, name, description, spec, enabled, actor):
        with self.tx() as db:
            row = db.execute("SELECT revision FROM workflows WHERE tenant_id=? AND id=?", (tenant,wf)).fetchone()
            if not row:
                raise NotFound("Workflow not found")
            if row["revision"] != expected_revision:
                raise Conflict("Revision conflict: reload workflow before editing")
            db.execute("UPDATE workflows SET name=?,description=?,spec_json=?,enabled=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND id=?", (
                name,description,json.dumps(spec),int(enabled),now_iso(),tenant,wf))
            self.audit(db, tenant, actor, "workflow.updated", wf, f"rev {expected_revision+1}")
        return self.get_workflow(tenant,wf)

    def new_run(self, tenant, wf, payload, idem, origin, actor):
        with self.tx() as db:
            record = db.execute("SELECT * FROM workflows WHERE tenant_id=? AND id=?", (tenant,wf)).fetchone()
            if not record:
                raise NotFound("Workflow not found")
            if not record["enabled"]:
                raise Conflict("Workflow is disabled")
            found = db.execute("SELECT id FROM runs WHERE tenant_id=? AND workflow_id=? AND idempotency_key=?", (tenant,wf,idem)).fetchone()
            if found:
                stored = db.execute("SELECT context_json FROM runs WHERE id=?", (found["id"],)).fetchone()
                if json.loads(stored["context_json"])["payload"] != payload:
                    raise Conflict("Idempotency key already used with different payload")
                return found["id"], False
            rid = new_id("run")
            spec = json.loads(record["spec_json"])
            context = {"payload":payload,"vars":{}}
            stamp = now_iso()
            db.execute("INSERT INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                rid,tenant,wf,record["revision"],record["name"],record["spec_json"],json.dumps(context),
                spec["start"],"queued",idem,origin,"",0,stamp,stamp))
            self.audit(db,tenant,actor,"run.created",rid,f"source={origin} workflow={wf}")
            return rid, True

    def get_run(self,tenant,rid):
        with self.connect() as db:
            row = db.execute("SELECT * FROM runs WHERE tenant_id=? AND id=?", (tenant,rid)).fetchone()
            if not row:
                raise NotFound("Run not found")
            result = dict(row)
            result["context"] = json.loads(result.pop("context_json"))
            result["spec"] = json.loads(result.pop("spec_json"))
            return result

    def list_runs(self,tenant,limit=100):
        with self.connect() as db:
            return [{k:v for k,v in dict(x).items() if k not in ("context_json","spec_json")} for x in db.execute(
                "SELECT * FROM runs WHERE tenant_id=? ORDER BY created_at DESC LIMIT ?",(tenant,limit))]

    def list_approvals(self,tenant,status="pending"):
        with self.connect() as db:
            return [dict(x) for x in db.execute(
                "SELECT * FROM approvals WHERE tenant_id=? AND status=? ORDER BY created_at DESC", (tenant,status))]

    def list_outbox(self,tenant,limit=100):
        with self.connect() as db:
            return [dict(x) for x in db.execute(
                "SELECT * FROM outbox WHERE tenant_id=? ORDER BY created_at DESC LIMIT ?",(tenant,limit))]

    def list_steps(self,tenant,rid):
        self.get_run(tenant,rid)
        with self.connect() as db:
            return [dict(x) for x in db.execute("SELECT * FROM steps WHERE tenant_id=? AND run_id=? ORDER BY created_at,id",(tenant,rid))]

    def list_audit(self,tenant,limit=100):
        with self.connect() as db:
            return [dict(x) for x in db.execute("SELECT * FROM audit WHERE tenant_id=? ORDER BY created_at DESC,id DESC LIMIT ?",(tenant,limit))]

    def get_counts(self,tenant):
        with self.connect() as db:
            tables = {"workflows":"workflows","runs":"runs","approvals":"approvals","outbox":"outbox"}
            return {key:db.execute(f"SELECT count(*) FROM {table} WHERE tenant_id=?",(tenant,)).fetchone()[0] for key,table in tables.items()}
