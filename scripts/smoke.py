"""FastAPI in-process smoke check, no real network or services used."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from nexusflow.api import create_app
from nexusflow.config import Settings
from nexusflow.security import issue_key

EXAMPLE=json.loads((Path(__file__).resolve().parents[1]/'examples/lead-triage.json').read_text())

with TemporaryDirectory() as folder:
    app=create_app(Settings(str(Path(folder)/'nexus.sqlite'),'smoke-secret-012345678901234567890123456789'))
    key=issue_key(); app.state.store.create_tenant('Synthetic smoke',key)
    c=TestClient(app); h={'Authorization':'Bearer '+key}
    assert c.get('/healthz').status_code==200
    assert c.get('/').status_code==200
    assert c.get('/static/styles.css').status_code==200
    wf=c.post('/api/workflows',json=EXAMPLE,headers=h)
    assert wf.status_code==201, wf.text
    r=c.post('/api/workflows/'+wf.json()['id']+'/runs',headers=h,json={
        'payload':{'name':'SMOKE','budget':500},'idempotency_key':'smoke-test-00001'})
    assert r.status_code==201 and r.json()['run']['status']=='completed',r.text
    print('PASS: live FastAPI routes, authenticated graph creation, and synthetic run')
