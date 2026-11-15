"""FastAPI control plane: tenant isolation, RBAC, webhook signatures and bounded runs."""
import hashlib
import json
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .config import Settings
from .engine import decide, pump
from .graph import InvalidGraph, validate
from .security import issue_key, safe_idempotency_key, verify_webhook, workflow_secret
from .store import Conflict, NotFound, Store

STATIC = Path(__file__).parent / "static"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkflowInput(StrictModel):
    name: str = Field(min_length=3,max_length=100)
    description: str = Field(default="",max_length=500)
    spec: dict[str,Any]


class WorkflowUpdate(WorkflowInput):
    expected_revision: int = Field(ge=1)
    enabled: bool = True


class RunInput(StrictModel):
    payload: dict[str, Any]
    idempotency_key: str = Field(min_length=6,max_length=120)


class DecisionInput(StrictModel):
    approve: bool


class KeyInput(StrictModel):
    name: str = Field(min_length=1,max_length=90)
    role: Literal["admin","editor","viewer"]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.validate()
    store = Store(settings.db_path)
    app = FastAPI(title="NexusFlow Enterprise", version="0.1.0", description="Local-first, auditable workflow orchestration foundation")
    app.state.store = store
    app.state.settings = settings

    def auth(authorization: str | None = Header(default=None)):
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401,"Bearer API key required")
        actor = store.authenticate(authorization[7:])
        if not actor:
            raise HTTPException(401,"Invalid or revoked API key")
        return actor

    def roles(*required):
        def checker(actor=Depends(auth)):
            if actor["role"] not in required:
                raise HTTPException(403,"Insufficient role")
            return actor
        return checker

    def render_error(exc):
        if isinstance(exc, NotFound):
            raise HTTPException(404,str(exc))
        if isinstance(exc, Conflict):
            raise HTTPException(409,str(exc))
        if isinstance(exc, InvalidGraph):
            raise HTTPException(422,str(exc))
        raise exc

    @app.middleware("http")
    async def safe_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"]="nosniff"
        response.headers["X-Frame-Options"]="DENY"
        response.headers["Referrer-Policy"]="no-referrer"
        response.headers["Cache-Control"]="no-store"
        response.headers["Content-Security-Policy"]="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
        return response

    @app.get("/healthz")
    def healthz():
        return {"status":"ok", "service":"nexusflow-enterprise","mode":"local-first"}

    @app.get("/api/me")
    def me(actor=Depends(auth)):
        return {"tenant_id":actor["tenant_id"],"role":actor["role"],"name":actor["name"],"key_id":actor["id"]}

    @app.get("/api/summary")
    def summary(actor=Depends(auth)):
        tenant=actor["tenant_id"]
        return {**store.get_counts(tenant),"pending_approvals":len(store.list_approvals(tenant)),"completed_runs":sum(x["status"]=="completed" for x in store.list_runs(tenant,100))}

    @app.get("/api/workflows")
    def list_workflows(actor=Depends(auth)):
        return {"items":store.list_workflows(actor["tenant_id"])}

    @app.post("/api/workflows",status_code=201)
    def create_workflow(data:WorkflowInput, actor=Depends(roles("admin","editor"))):
        try:
            spec=validate(data.spec)
            return store.create_workflow(actor["tenant_id"],data.name,data.description,spec,actor["id"])
        except (Conflict,NotFound,InvalidGraph) as exc:
            render_error(exc)

    @app.get("/api/workflows/{wf}")
    def get_workflow(wf: str, actor=Depends(auth)):
        try:
            return store.get_workflow(actor["tenant_id"],wf)
        except NotFound as exc:
            render_error(exc)

    @app.put("/api/workflows/{wf}")
    def update_workflow(wf:str,data:WorkflowUpdate,actor=Depends(roles("admin","editor"))):
        try:
            spec=validate(data.spec)
            return store.update_workflow(actor["tenant_id"],wf,data.expected_revision,data.name,data.description,spec,data.enabled,actor["id"])
        except (Conflict,NotFound,InvalidGraph) as exc:
            render_error(exc)

    @app.get("/api/workflows/{wf}/webhook-key")
    def webhook_key(wf: str,actor=Depends(roles("admin",))):
        try:
            store.get_workflow(actor["tenant_id"],wf)
        except NotFound as exc:
            render_error(exc)
        return {"workflow_id":wf,"secret":workflow_secret(settings.signing_key,wf),"note":"Treat this like a password. Rotate NF_SIGNING_KEY to invalidate ALL webhook keys."}

    def execute_new(tenant,wf,payload,idem,origin,actor):
        if not safe_idempotency_key(idem):
            raise HTTPException(422,"Invalid idempotency key (6..120 ASCII chars)")
        if len(json.dumps(payload).encode())>settings.max_payload_bytes:
            raise HTTPException(413,"Payload too large")
        try:
            rid,created=store.new_run(tenant,wf,payload,idem,origin,actor)
            run=pump(store,tenant,rid,settings.max_steps) if created else store.get_run(tenant,rid)
            return {"created":created,"run":run}
        except (Conflict,NotFound) as exc:
            render_error(exc)

    @app.post("/api/workflows/{wf}/runs", status_code=201)
    def run_manual(wf:str,data:RunInput,actor=Depends(roles("admin","editor"))):
        return execute_new(actor["tenant_id"],wf,data.payload,data.idempotency_key,"manual",actor["id"])

    @app.post("/hook/{wf}")
    async def run_hook(wf:str,request:Request,x_nexus_timestamp:str|None=Header(default=None),x_nexus_signature:str|None=Header(default=None),x_idempotency_key:str|None=Header(default=None)):
        # Signature verification precedes detailed workflow errors or payload parsing.
        if request.headers.get("content-length"):
            try:
                if int(request.headers["content-length"])>settings.max_payload_bytes:
                    raise HTTPException(413,"Payload too large")
            except ValueError:
                raise HTTPException(400,"Invalid Content-Length")
        body=await request.body()
        if len(body)>settings.max_payload_bytes:
            raise HTTPException(413,"Payload too large")
        if not verify_webhook(workflow_secret(settings.signing_key,wf),x_nexus_timestamp,x_nexus_signature,body,settings.webhook_window_seconds):
            raise HTTPException(401,"Invalid webhook signature or expired timestamp")
        if not safe_idempotency_key(x_idempotency_key or ""):
            raise HTTPException(422,"X-Idempotency-Key required (6..120 ASCII chars)")
        try:
            data=json.loads(body)
            if not isinstance(data,dict):
                raise ValueError()
        except (ValueError,UnicodeDecodeError):
            raise HTTPException(422,"Webhook body must be a JSON object")
        # Webhook auth scopes the workflow to its own tenant; no cross-tenant API key.
        with store.connect() as db:
            wfrow=db.execute("SELECT tenant_id FROM workflows WHERE id=?",(wf,)).fetchone()
        if not wfrow:
            raise HTTPException(404,"Workflow not found")
        return execute_new(wfrow["tenant_id"],wf,data,x_idempotency_key,"webhook","signed-webhook")

    @app.get("/api/runs")
    def list_runs(actor=Depends(auth)):
        return {"items":store.list_runs(actor["tenant_id"])}

    @app.get("/api/runs/{rid}")
    def get_run(rid:str,actor=Depends(auth)):
        try:
            result=store.get_run(actor["tenant_id"],rid)
            result["steps"]=store.list_steps(actor["tenant_id"],rid)
            return result
        except NotFound as exc:
            render_error(exc)

    @app.get("/api/approvals")
    def approvals(actor=Depends(auth)):
        return {"items":store.list_approvals(actor["tenant_id"])}

    @app.post("/api/approvals/{aid}/decide")
    def decide_approval(aid:str,data:DecisionInput,actor=Depends(roles("admin","editor"))):
        try:
            return decide(store,actor["tenant_id"],aid,actor["id"],data.approve,settings.max_steps)
        except (Conflict,NotFound) as exc:
            render_error(exc)

    @app.get("/api/outbox")
    def outbox(actor=Depends(auth)):
        return {"mode":"SIMULATED_ONLY","items":store.list_outbox(actor["tenant_id"])}

    @app.get("/api/audit")
    def audit(actor=Depends(auth)):
        return {"items":store.list_audit(actor["tenant_id"])}

    @app.get("/api/keys")
    def list_keys(actor=Depends(roles("admin",))):
        return {"items":store.list_keys(actor["tenant_id"])}

    @app.post("/api/keys", status_code=201)
    def create_key(data:KeyInput,actor=Depends(roles("admin",))):
        token=issue_key()
        kid=store.add_key(actor["tenant_id"],data.role,data.name,token,actor["id"])
        return {"id":kid,"key":token,"note":"Shown exactly once. Store securely; never commit API keys."}

    @app.delete("/api/keys/{kid}")
    def revoke_key(kid:str,actor=Depends(roles("admin",))):
        try:
            store.revoke_key(actor["tenant_id"],kid,actor["id"])
            return {"revoked":True}
        except (Conflict,NotFound) as exc:
            render_error(exc)

    app.mount("/static",StaticFiles(directory=STATIC),name="static")

    @app.get("/",include_in_schema=False)
    def home():
        return FileResponse(STATIC/"index.html",media_type="text/html")

    return app
