import copy
import json
import time
import uuid

import pytest

from nexusflow.security import sign_webhook, workflow_secret
from .conftest import EXAMPLE, manual


def test_homepage_and_headers(env):
    c=env['client']
    h=c.get('/healthz')
    assert h.status_code==200 and h.json()['status']=='ok'
    assert h.headers['x-content-type-options']=='nosniff'
    assert "frame-ancestors 'none'" in h.headers['content-security-policy']
    root=c.get('/')
    assert root.status_code==200 and 'NEXUSFLOW' in root.text
    assert c.get('/static/app.js').status_code==200
    assert c.get('/static/styles.css').status_code==200


def test_authentication_required(env):
    c=env['client']
    for path in ['/api/me','/api/summary','/api/workflows','/api/runs','/api/approvals','/api/outbox','/api/audit','/api/keys']:
        assert c.get(path).status_code==401
    assert c.get('/api/me',headers={'Authorization':'Bearer fake'}).status_code==401
    assert c.get('/api/me',headers=env['admin']).json()['tenant_id']==env['t1']


def test_create_workflow_and_read(env,workflow):
    c=env['client'];h=env['admin']
    assert workflow['revision']==1 and workflow['enabled']
    assert c.get('/api/workflows',headers=h).json()['items'][0]['id']==workflow['id']
    assert c.get('/api/workflows/'+workflow['id'],headers=h).json()['spec']==EXAMPLE['spec']
    assert c.get('/api/workflows/unknown',headers=h).status_code==404
    assert c.get('/api/summary',headers=h).json()['workflows']==1


def test_validation_error_for_bad_graph(env):
    bad=copy.deepcopy(EXAMPLE)
    bad['spec']['nodes'][1]['field']='invalid'
    res=env['client'].post('/api/workflows',headers=env['admin'],json=bad)
    assert res.status_code==422


def test_role_permissions_and_tenant_isolation(env,workflow):
    c=env['client'];admin=env['admin'];other=env['other']
    assert c.get('/api/workflows/'+workflow['id'],headers=other).status_code==404
    assert c.get('/api/workflows',headers=other).json()['items']==[]
    assert c.get('/api/runs',headers=other).json()['items']==[]
    assert c.get('/api/audit',headers=other).json()['items']!=c.get('/api/audit',headers=admin).json()['items']
    key=c.post('/api/keys',headers=admin,json={'name':'auditor','role':'viewer'})
    assert key.status_code==201
    viewer={'Authorization':'Bearer '+key.json()['key']}
    assert c.get('/api/workflows',headers=viewer).status_code==200
    assert c.post('/api/workflows',headers=viewer,json=EXAMPLE).status_code==403
    assert c.post('/api/workflows/'+workflow['id']+'/runs',headers=viewer,json={'payload':{},'idempotency_key':'viewer-123'}).status_code==403
    assert c.get('/api/keys',headers=viewer).status_code==403
    assert c.get('/api/workflows/'+workflow['id']+'/webhook-key',headers=viewer).status_code==403
    assert c.get('/api/workflows/'+workflow['id']+'/webhook-key',headers=other).status_code==404


def test_editor_can_approve_but_not_manage_keys(env,workflow):
    c=env['client'];admin=env['admin']
    kid=c.post('/api/keys',headers=admin,json={'name':'team','role':'editor'}).json()
    editor={'Authorization':'Bearer '+kid['key']}
    assert c.post('/api/workflows',headers=editor,json=EXAMPLE).status_code==201
    assert c.post('/api/keys',headers=editor,json={'name':'team2','role':'viewer'}).status_code==403
    assert c.get('/api/workflows/'+workflow['id']+'/webhook-key',headers=editor).status_code==403
    result=manual(env,workflow['id'],name='Tara',budget=6500).json()['run']
    aid=c.get('/api/approvals',headers=editor).json()['items'][0]['id']
    r=c.post('/api/approvals/'+aid+'/decide',headers=editor,json={'approve':True})
    assert r.status_code==200 and r.json()['status']=='completed'


def test_disabled_workflow_blocks_new_runs(env,workflow):
    c=env['client'];h=env['admin']
    r=c.put('/api/workflows/'+workflow['id'],headers=h,json={**EXAMPLE,'expected_revision':1,'enabled':False})
    assert r.status_code==200 and not r.json()['enabled']
    assert manual(env,workflow['id'],name='Test',budget=100).status_code==409


def test_revision_conflict_and_unknown_workflow(env,workflow):
    c=env['client'];h=env['admin'];path='/api/workflows/'+workflow['id']
    assert c.put(path,headers=h,json={**EXAMPLE,'expected_revision':7,'enabled':True}).status_code==409
    updated=c.put(path,headers=h,json={**EXAMPLE,'expected_revision':1,'enabled':True})
    assert updated.status_code==200 and updated.json()['revision']==2
    assert c.put(path,headers=h,json={**EXAMPLE,'expected_revision':1,'enabled':True}).status_code==409
    assert c.put('/api/workflows/unknown',headers=h,json={**EXAMPLE,'expected_revision':1,'enabled':True}).status_code==404


def test_low_value_branch_completes_and_emits_outbox(env,workflow):
    r=manual(env,workflow['id'],name='Sam',budget=100,email='sam@example.org')
    assert r.status_code==201
    run=r.json()['run']
    assert run['status']=='completed' and run['context']['vars']['priority']=='normal'
    assert run['steps_count']==5
    c=env['client'];h=env['admin']
    assert not c.get('/api/approvals',headers=h).json()['items']
    out=c.get('/api/outbox',headers=h).json()
    assert out['mode']=='SIMULATED_ONLY' and len(out['items'])==1
    assert 'Sam' in out['items'][0]['message']
    detail=c.get('/api/runs/'+run['id'],headers=h).json()
    assert len(detail['steps'])==5
    assert any(x['node_type']=='condition' and x['outcome']=='false' for x in detail['steps'])


def test_high_value_pauses_and_resumes(env,workflow):
    c=env['client'];h=env['admin']
    response=manual(env,workflow['id'],name='Alex',budget=2200,email='alex@example.org')
    run=response.json()['run']
    assert run['status']=='waiting_approval' and run['steps_count']==4
    assert c.get('/api/outbox',headers=h).json()['items']==[]
    approval=c.get('/api/approvals',headers=h).json()['items'][0]
    assert approval['status']=='pending' and 'Alex' in approval['message']
    finished=c.post('/api/approvals/'+approval['id']+'/decide',headers=h,json={'approve':True})
    assert finished.status_code==200 and finished.json()['status']=='completed'
    assert finished.json()['context']['vars']['priority']=='high'
    assert finished.json()['steps_count']==6
    assert len(c.get('/api/outbox',headers=h).json()['items'])==1
    assert c.post('/api/approvals/'+approval['id']+'/decide',headers=h,json={'approve':True}).status_code==409
    assert not c.get('/api/approvals',headers=h).json()['items']


def test_reject_approval_never_dispatches(env,workflow):
    c=env['client'];h=env['admin']
    run=manual(env,workflow['id'],name='Jamie',budget=10000).json()['run']
    approval=c.get('/api/approvals',headers=h).json()['items'][0]
    result=c.post('/api/approvals/'+approval['id']+'/decide',headers=h,json={'approve':False})
    assert result.json()['status']=='rejected'
    assert c.get('/api/outbox',headers=h).json()['items']==[]
    assert c.get('/api/approvals',headers=h).json()['items']==[]
    assert any(x['event']=='approval.rejected' for x in c.get('/api/audit',headers=h).json()['items'])


def test_idempotent_manual_runs(env,workflow):
    c=env['client'];h=env['admin'];uri='/api/workflows/'+workflow['id']+'/runs'
    data={'payload':{'name':'A','budget':50},'idempotency_key':'stable-request-00001'}
    a=c.post(uri,headers=h,json=data)
    b=c.post(uri,headers=h,json=data)
    assert a.json()['created'] and not b.json()['created']
    assert a.json()['run']['id']==b.json()['run']['id']
    assert len(c.get('/api/outbox',headers=h).json()['items'])==1


def test_idempotency_key_reuse_with_different_payload_is_rejected(env,workflow):
    c=env['client']; h=env['admin']; path='/api/workflows/'+workflow['id']+'/runs'
    data={'payload':{'name':'Original','budget':100},'idempotency_key':'stable-request-different'}
    assert c.post(path,headers=h,json=data).status_code==201
    assert c.post(path,headers=h,json={'payload':{'name':'Different','budget':100},'idempotency_key':'stable-request-different'}).status_code==409
    assert len(c.get('/api/outbox',headers=h).json()['items'])==1


def test_running_snapshot_immutable_after_revision(env,workflow):
    c=env['client'];h=env['admin']
    run=manual(env,workflow['id'],name='A',budget=9000).json()['run']
    new=copy.deepcopy(EXAMPLE)
    new['spec']['nodes'][3]['message']='A DIFFERENT PROMPT'
    assert c.put('/api/workflows/'+workflow['id'],headers=h,json={**new,'expected_revision':1,'enabled':True}).status_code==200
    stored=c.get('/api/runs/'+run['id'],headers=h).json()
    assert stored['workflow_revision']==1
    assert stored['spec']['nodes'][3]['message']!='A DIFFERENT PROMPT'


def test_bad_input_payload_and_idempotency(env,workflow):
    c=env['client'];h=env['admin'];uri='/api/workflows/'+workflow['id']+'/runs'
    assert c.post(uri,headers=h,json={'payload':{},'idempotency_key':'bad'}).status_code==422
    assert c.post(uri,headers=h,json={'payload':{'massive':'x'*70000},'idempotency_key':'massive-123'}).status_code==413
    assert c.post(uri,headers=h,json={'payload':[],'idempotency_key':'array-123'}).status_code==422
    assert c.get('/api/runs/other-run',headers=h).status_code==404


def test_signed_webhook_roundtrip_and_replay(env,workflow):
    c=env['client'];h=env['admin'];wf=workflow['id'];path='/hook/'+wf
    info=c.get('/api/workflows/'+wf+'/webhook-key',headers=h)
    assert info.status_code==200
    secret=info.json()['secret']; ts=int(time.time());body=b'{"name":"Bea","budget":250}'
    headers={'X-Nexus-Timestamp':str(ts),'X-Nexus-Signature':sign_webhook(secret,ts,body),'X-Idempotency-Key':'customer-event-00001'}
    response=c.post(path,content=body,headers=headers)
    assert response.status_code==200 and response.json()['run']['status']=='completed'
    assert response.json()['run']['origin']=='webhook'
    assert not c.post(path,content=body,headers=headers).json()['created']
    assert c.post(path,content=b'{"budget":1}',headers=headers).status_code==401
    assert c.post(path,content=body,headers={**headers,'X-Nexus-Timestamp':str(ts-900)}).status_code==401
    assert c.post(path,content=body).status_code==401


def test_webhook_different_tenant_secret_fails(env,workflow):
    c=env['client'];wf=workflow['id'];body=b'{}';ts=int(time.time())
    wrong=workflow_secret(env['settings'].signing_key,'wf_other')
    assert c.post('/hook/'+wf,content=body,headers={'X-Nexus-Timestamp':str(ts),'X-Nexus-Signature':sign_webhook(wrong,ts,body),'X-Idempotency-Key':'opaque-test-0001'}).status_code==401


def test_webhook_malformed_json_and_idempotency(env,workflow):
    c=env['client'];wf=workflow['id'];secret=workflow_secret(env['settings'].signing_key,wf);ts=int(time.time())
    for payload,idem,want in [(b'{broken','event-123',422),(b'[1,2]','event-123',422),(b'{}','short',422)]:
        headers={'X-Nexus-Timestamp':str(ts),'X-Nexus-Signature':sign_webhook(secret,ts,payload),'X-Idempotency-Key':idem}
        assert c.post('/hook/'+wf,content=payload,headers=headers).status_code==want


def test_key_issue_revoke_and_last_admin_guard(env):
    c=env['client'];h=env['admin']
    token=c.post('/api/keys',headers=h,json={'name':'auditor','role':'viewer'}).json()
    assert len(token['key'])>30
    assert token['key'] not in str(c.get('/api/keys',headers=h).json())
    assert c.get('/api/me',headers={'Authorization':'Bearer '+token['key']}).status_code==200
    assert c.delete('/api/keys/'+token['id'],headers=h).status_code==200
    assert c.get('/api/me',headers={'Authorization':'Bearer '+token['key']}).status_code==401
    assert c.delete('/api/keys/'+token['id'],headers=h).status_code==409
    own=c.get('/api/me',headers=h).json()['key_id']
    assert c.delete('/api/keys/'+own,headers=h).status_code==409
    assert c.delete('/api/keys/missing',headers=h).status_code==404


def test_audit_has_no_full_payload(env,workflow):
    manual(env,workflow['id'],name='Client Example',budget=1000,email='secret@example.com')
    events=env['client'].get('/api/audit',headers=env['admin']).json()['items']
    assert events
    assert 'secret@example.com' not in json.dumps(events)
