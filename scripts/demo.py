"""Run a synthetic end-to-end business workflow without network calls or credentials."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from nexusflow.config import Settings
from nexusflow.engine import decide, pump
from nexusflow.security import issue_key
from nexusflow.store import Store


EXAMPLE=json.loads((Path(__file__).resolve().parents[1]/'examples/lead-triage.json').read_text())


def main():
    with TemporaryDirectory(prefix='nexusflow-') as tmp:
        store=Store(str(Path(tmp)/'demo.sqlite3'))
        tenant=store.create_tenant('Synthetic Demo Tenant',issue_key())
        wf=store.create_workflow(tenant,EXAMPLE['name'],EXAMPLE['description'],EXAMPLE['spec'],'demo-operator')
        rid,new=store.new_run(tenant,wf['id'],{'name':'Demo high value client','email':'demo@example.invalid','budget':4200},'synthetic-event-001','manual','demo-operator')
        assert new
        paused=pump(store,tenant,rid)
        assert paused['status']=='waiting_approval'
        assert store.list_outbox(tenant)==[]
        approval=store.list_approvals(tenant)[0]
        complete=decide(store,tenant,approval['id'],'demo-operator',True)
        assert complete['status']=='completed'
        assert len(store.list_outbox(tenant))==1
        low,_=store.new_run(tenant,wf['id'],{'name':'Demo standard client','budget':150},'synthetic-event-002','manual','demo-operator')
        assert pump(store,tenant,low)['status']=='completed'
        assert len(store.list_outbox(tenant))==2
        print(json.dumps({'demo':'passed','mode':'synthetic_only','workflow_revision':wf['revision'],
            'high_value_status':complete['status'],'low_value_status':'completed','outbox_simulated':2,
            'audit_events':len(store.list_audit(tenant))},indent=2))


if __name__=='__main__':
    main()
