"""Bounded, durable deterministic orchestration. No arbitrary code/network execution."""
import json
import re

from .graph import compare, get_path, value_of
from .security import new_id
from .store import Conflict, NotFound, now_iso

TOKEN = re.compile(r"\{\{\s*((?:payload|vars)(?:\.[A-Za-z_][A-Za-z0-9_]*){0,7})\s*\}\}")
TERMINAL = {"completed", "rejected", "failed"}


def message_template(template, ctx):
    def render(match):
        raw = get_path(ctx, "$." + match.group(1))
        if isinstance(raw, (str,int,float,bool)):
            return str(raw)[:120]
        return ""
    return TOKEN.sub(render, template)[:500]


def pump(store, tenant, rid, max_steps=64):
    """At-most-once local side effects, serialized in SQLite transactions.

    Every step is atomic, with the outbox and audit committed together.
    Multi-process/distributed workers and network connectors are future work.
    """
    for _ in range(max_steps + 1):
        with store.tx() as db:
            row = db.execute("SELECT * FROM runs WHERE id=? AND tenant_id=?", (rid,tenant)).fetchone()
            if not row:
                raise NotFound("Run not found")
            if row["status"] in TERMINAL | {"waiting_approval"}:
                return store.get_run(tenant,rid)
            if row["steps_count"] >= max_steps:
                db.execute("UPDATE runs SET status='failed',error='Step limit reached',updated_at=? WHERE id=?",(now_iso(),rid))
                store.audit(db,tenant,"engine","run.failed",rid,"step limit")
                continue
            nodes = {n["id"]:n for n in json.loads(row["spec_json"])["nodes"]}
            cursor = row["cursor"]
            if cursor not in nodes:
                db.execute("UPDATE runs SET status='failed',error='Invalid cursor',updated_at=? WHERE id=?",(now_iso(),rid))
                store.audit(db,tenant,"engine","run.failed",rid,"invalid cursor")
                continue
            node = nodes[cursor]
            kind = node["type"]
            ctx = json.loads(row["context_json"])
            following = node.get("next")
            status = "running"
            result = "ok"
            if kind == "condition":
                left = get_path(ctx,node["field"])
                hit = compare(left,node["operator"],node["value"])
                following = node["if_true"] if hit else node["if_false"]
                result = "true" if hit else "false"
            elif kind == "set":
                for key, raw in node["assign"].items():
                    ctx["vars"][key] = value_of(ctx,raw)
            elif kind == "notify":
                msg = message_template(node["message"],ctx)
                db.execute("INSERT OR IGNORE INTO outbox VALUES(?,?,?,?,?,?,?)", (
                    new_id("msg"),tenant,rid,node["id"],msg,"simulated",now_iso()))
                result = "outbox_only"
            elif kind == "approval":
                db.execute("INSERT OR IGNORE INTO approvals VALUES(?,?,?,?,?,'pending',NULL,NULL,?)", (
                    new_id("apr"),tenant,rid,node["id"],message_template(node["message"],ctx),now_iso()))
                status = "waiting_approval"
                result = "paused"
            elif kind == "end":
                status = "completed"
                result = "completed"
                following = None
            db.execute("INSERT INTO steps VALUES(?,?,?,?,?,?,?)", (
                new_id("stp"),tenant,rid,node["id"],kind,result,now_iso()))
            db.execute("UPDATE runs SET context_json=?,cursor=?,status=?,steps_count=steps_count+1,updated_at=? WHERE id=? AND tenant_id=?", (
                json.dumps(ctx),following,status,now_iso(),rid,tenant))
            if status in {"completed","waiting_approval"}:
                store.audit(db,tenant,"engine","run." + status,rid, node["id"])
        if status in {"completed","waiting_approval"}:
            return store.get_run(tenant,rid)
    return store.get_run(tenant,rid)


def decide(store, tenant, approval_id, actor, approve: bool, max_steps=64):
    with store.tx() as db:
        approval = db.execute("SELECT * FROM approvals WHERE id=? AND tenant_id=?",(approval_id,tenant)).fetchone()
        if not approval:
            raise NotFound("Approval not found")
        if approval["status"] != "pending":
            raise Conflict("Approval already decided")
        rid = approval["run_id"]
        run = db.execute("SELECT status FROM runs WHERE id=? AND tenant_id=?",(rid,tenant)).fetchone()
        if not run or run["status"] != "waiting_approval":
            raise Conflict("Run is not waiting for this approval")
        outcome = "approved" if approve else "rejected"
        db.execute("UPDATE approvals SET status=?,decided_by=?,decided_at=? WHERE id=?",(outcome,actor,now_iso(),approval_id))
        db.execute("UPDATE runs SET status=?,updated_at=? WHERE id=?",("queued" if approve else "rejected", now_iso(),rid))
        store.audit(db,tenant,actor,"approval."+outcome,approval_id,"run="+rid)
    return pump(store,tenant,rid,max_steps) if approve else store.get_run(tenant,rid)
