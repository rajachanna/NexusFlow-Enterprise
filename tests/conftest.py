import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nexusflow.api import create_app
from nexusflow.config import Settings
from nexusflow.security import issue_key
from nexusflow.store import Store


EXAMPLE = json.loads((Path(__file__).resolve().parents[1] / 'examples/lead-triage.json').read_text())


@pytest.fixture
def env(tmp_path):
    cfg=Settings(str(tmp_path/'nexusflow.sqlite3'),'test-signing-key-0123456789-01234567890123456789')
    app=create_app(cfg)
    db=app.state.store
    key1=issue_key();tenant1=db.create_tenant('NextGen',key1)
    key2=issue_key();tenant2=db.create_tenant('Acme',key2)
    client=TestClient(app)
    headers={'Authorization':'Bearer '+key1}
    other={'Authorization':'Bearer '+key2}
    return {'client':client,'db':db,'settings':cfg,'admin':headers,'other':other,'t1':tenant1,'t2':tenant2,'token1':key1,'token2':key2}


@pytest.fixture
def workflow(env):
    r=env['client'].post('/api/workflows',json=EXAMPLE,headers=env['admin'])
    assert r.status_code==201,r.text
    return r.json()


def manual(env,wf,**payload):
    from uuid import uuid4
    return env['client'].post('/api/workflows/'+wf+'/runs',headers=env['admin'],json={'payload':payload,'idempotency_key':'test-'+uuid4().hex})
