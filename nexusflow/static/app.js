/* NexusFlow Enterprise operator UI. All displayed remote strings are HTML-escaped. */
(() => {
  'use strict';
  const state = {token: sessionStorage.getItem('nxf_token') || '', me: null,
    summary: null, workflows: [], runs: [], approvals: [], outbox: [], audit: [], keys: [], selected: null};
  const byId = id => document.getElementById(id);
  const escape = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
  const short = id => String(id || '—').slice(0,17) + (String(id || '').length > 17 ? '…' : '');
  const stamp = value => {try{return value ? new Date(value).toLocaleString(undefined,{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'}) : '—';}catch{return '—';}};
  const badge = status => `<span class="status ${escape(status)}">${escape(String(status || '').replaceAll('_',' '))}</span>`;
  const empty = (title, desc) => `<div class="empty"><div class="empty-icon">◇</div><strong>${escape(title)}</strong><p>${escape(desc)}</p></div>`;
  let timer;
  function toast(message, error=false) {
    const target=byId('toast');target.textContent=message;target.className='toast show'+(error?' error':'');
    clearTimeout(timer);timer=setTimeout(()=>target.className='toast',4200);
  }
  async function api(path, options={}) {
    if(!state.token) throw new Error('Connect an API key first.');
    const response=await fetch(path,{...options,headers:{Authorization:'Bearer '+state.token,...(options.body?{'Content-Type':'application/json'}:{}),...(options.headers||{})}});
    let data;try{data=await response.json();}catch{data={detail:'Invalid server response'};}
    if(!response.ok) throw new Error((typeof data.detail==='string'?data.detail:'Request failed')+' (HTTP '+response.status+')');
    return data;
  }
  const renderTable = (columns, rows) => `<table class="data-table"><thead><tr>${columns.map(c=>'<th>'+escape(c)+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
  function switchView(name){
    for(const section of document.querySelectorAll('.section-view'))section.classList.toggle('active',section.id==='view-'+name);
    for(const button of document.querySelectorAll('.nav-item'))button.classList.toggle('active',button.dataset.view===name);
    byId('breadcrumb').textContent=name.replaceAll('-',' ').toUpperCase();
    if(window.innerWidth<800)window.scrollTo({top:0,behavior:'smooth'});
  }
  function render() {
    byId('workspace-id').textContent=state.me?.tenant_id||'Connect to workspace';
    byId('role-caption').textContent=state.me?state.me.role.toUpperCase()+' ACCESS':'Not authenticated';
    const c=state.summary||{};
    for(const [id,key] of [['stat-workflows','workflows'],['stat-runs','runs'],['stat-approvals','pending_approvals'],['stat-outbox','outbox'],['nav-workflows','workflows'],['nav-approvals','pending_approvals']])byId(id).textContent=c[key]??'—';
    byId('activity-preview').innerHTML=state.audit.length?state.audit.slice(0,5).map(a=>`<div class="activity-item"><div><strong>${escape(a.event)}</strong><small>${escape(short(a.subject))} · ${escape(stamp(a.created_at))}</small></div></div>`).join(''):'<p class="muted">No events recorded yet.</p>';
    byId('approval-preview').innerHTML=state.approvals.length?state.approvals.slice(0,1).map(a=>`<div class="approval-mini"><strong>${escape(a.message)}</strong><p>${escape(short(a.run_id))} · ${escape(stamp(a.created_at))}</p><button class="btn btn-secondary btn-tiny" data-view="approvals">Review approval ↗</button></div>`).join(''):'<p class="muted">All clear—no pending decisions.</p>';
    renderWorkflows(); renderRuns(); renderApprovals(); renderOutbox(); renderAudit(); renderKeys();
  }
  function renderWorkflows(){const el=byId('workflow-list');if(!state.workflows.length){el.innerHTML=empty('No workflows yet','Create a sample workflow to explore the engine.');return;}
    el.innerHTML=renderTable(['Workflow','Status','Revision','Nodes','Actions'],state.workflows.map(w=>`<tr><td><strong>${escape(w.name)}</strong><br><code title="${escape(w.id)}">${escape(short(w.id))}</code></td><td>${badge(w.enabled?'enabled':'disabled')}</td><td>v${w.revision}</td><td>${w.spec.nodes.length}</td><td><div class="small-actions"><button class="btn btn-secondary btn-tiny" data-trigger="${escape(w.id)}">Run</button><button class="btn btn-secondary btn-tiny" data-secret="${escape(w.id)}">Webhook</button></div></td></tr>`));}
  function renderRuns(){const el=byId('run-list');if(!state.runs.length){el.innerHTML=empty('No executions yet','Trigger a sample workflow from the Workflows page.');return;}
    el.innerHTML=renderTable(['Run','Workflow','Origin','Status','Steps','Created'],state.runs.map(r=>`<tr><td><code title="${escape(r.id)}">${escape(short(r.id))}</code></td><td>${escape(r.workflow_name)}</td><td>${escape(r.origin)}</td><td>${badge(r.status)}</td><td>${Number(r.steps_count)}</td><td>${escape(stamp(r.created_at))}</td></tr>`));}
  function renderApprovals(){const el=byId('approval-list');if(!state.approvals.length){el.innerHTML=empty('No pending approvals','High-value events will pause here until you decide.');return;}
    el.innerHTML=state.approvals.map(a=>`<article class="approval-card"><span class="status waiting_approval">Awaiting decision</span><h3>${escape(a.message)}</h3><p>Run ${escape(short(a.run_id))} · Node ${escape(a.node_id)} · ${escape(stamp(a.created_at))}</p><div class="small-actions"><button class="btn btn-primary btn-tiny" data-approval="${escape(a.id)}" data-decision="approve">✓ Approve &amp; continue</button><button class="btn btn-danger btn-tiny" data-approval="${escape(a.id)}" data-decision="reject">× Reject</button></div></article>`).join('');}
  function renderOutbox(){const el=byId('outbox-list');if(!state.outbox.length){el.innerHTML=empty('No simulated dispatches','Run a workflow to enqueue reviewable outbound messages.');return;}
    el.innerHTML=renderTable(['Run','Message (never sent)','Status','Created'],state.outbox.map(m=>`<tr><td><code>${escape(short(m.run_id))}</code></td><td>${escape(m.message)}</td><td>${badge(m.status)}</td><td>${escape(stamp(m.created_at))}</td></tr>`));}
  function renderAudit(){const el=byId('audit-list');if(!state.audit.length){el.innerHTML=empty('No audit events','Tenant and run operations appear here.');return;}
    el.innerHTML=renderTable(['Event','Actor','Subject','Details','Timestamp'],state.audit.map(a=>`<tr><td><strong>${escape(a.event)}</strong></td><td><code>${escape(short(a.actor))}</code></td><td><code>${escape(short(a.subject))}</code></td><td>${escape(a.summary)}</td><td>${escape(stamp(a.created_at))}</td></tr>`));}
  function renderKeys(){const el=byId('keys-list');if(!state.me||state.me.role!=='admin'){el.innerHTML=empty('Admin access required','Only workspace admins can view and manage keys.');return;}
    if(!state.keys.length){el.innerHTML=empty('No keys loaded','Refresh the workspace.');return;}
    el.innerHTML=renderTable(['Key ID','Name','Role','Status','Action'],state.keys.map(k=>`<tr><td><code>${escape(short(k.id))}</code></td><td>${escape(k.name)}</td><td>${escape(k.role)}</td><td>${badge(k.revoked_at?'disabled':'enabled')}</td><td>${k.revoked_at?'Revoked':`<button class="btn btn-danger btn-tiny" data-revoke="${escape(k.id)}">Revoke</button>`}</td></tr>`));}
  async function load(){
    if(!state.token){byId('auth-modal').showModal();render();return;}
    try {
      state.me=await api('/api/me');
      const paths=['/api/summary','/api/workflows','/api/runs','/api/approvals','/api/outbox','/api/audit'];
      if(state.me.role==='admin')paths.push('/api/keys');
      const results=await Promise.all(paths.map(path=>api(path)));
      [state.summary,{items:state.workflows},{items:state.runs},{items:state.approvals},{items:state.outbox},{items:state.audit}]=results;
      state.keys=results[6]?.items||[];render();
    }catch(err){if(String(err.message).includes('401')){sessionStorage.removeItem('nxf_token');state.token='';state.me=null;byId('auth-modal').showModal();}toast(err.message,true);}
  }
  const example = {start:'start',nodes:[
    {id:'start',type:'start',next:'classify'},
    {id:'classify',type:'condition',field:'$.payload.budget',operator:'gte',value:1500,if_true:'vip',if_false:'standard'},
    {id:'vip',type:'set',assign:{priority:'high',lead_email:'$.payload.email'},next:'human_review'},
    {id:'human_review',type:'approval',message:'Review high-value inquiry from {{payload.name}}',next:'notify'},
    {id:'standard',type:'set',assign:{priority:'normal'},next:'notify'},
    {id:'notify',type:'notify',message:'[SIMULATED] Lead: {{payload.name}} priority {{vars.priority}}',next:'done'},
    {id:'done',type:'end'}]};
  function showWorkflowModal(){byId('wf-spec').value=JSON.stringify(example,null,2);byId('workflow-modal').showModal();}
  async function submitWorkflow(){
    const spec=JSON.parse(byId('wf-spec').value);
    await api('/api/workflows',{method:'POST',body:JSON.stringify({name:byId('wf-name').value,description:byId('wf-desc').value,spec})});
    byId('workflow-modal').close();toast('Workflow created successfully.');await load();switchView('workflows');
  }
  async function startRun(){
    const payload=JSON.parse(byId('run-payload').value);
    if(!payload||Array.isArray(payload)||typeof payload!=='object')throw new Error('Payload must be a JSON object.');
    const idem='demo-'+(crypto.randomUUID?crypto.randomUUID():String(Date.now())+'-'+String(Math.random()).slice(2));
    const result=await api('/api/workflows/'+encodeURIComponent(state.selected)+'/runs',{method:'POST',body:JSON.stringify({payload,idempotency_key:idem})});
    byId('run-modal').close();toast('Run status: '+result.run.status);await load();switchView(result.run.status==='waiting_approval'?'approvals':'runs');
  }
  async function showWebhook(id){
    const obj=await api('/api/workflows/'+encodeURIComponent(id)+'/webhook-key');
    const box=byId('auth-modal');const el=box.querySelector('p');
    const message='Webhook secret for '+short(id)+' (admin only, sensitive).\n\n'+obj.secret+'\n\nSign: HMAC_SHA256(secret, timestamp + "." + raw JSON body). Header X-Nexus-Timestamp, X-Nexus-Signature and X-Idempotency-Key required.';
    const dialog=document.createElement('dialog');dialog.className='modal';dialog.innerHTML='<div class="modal-top"><div class="eyebrow">WEBHOOK CREDENTIAL</div><button class="modal-close" aria-label="Close" type="button">×</button></div><h2>Signed trigger setup</h2><pre class="key-one-time"></pre><div class="modal-actions"><button class="btn btn-secondary" type="button">Close</button></div>';
    dialog.querySelector('pre').textContent=message;
    dialog.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>dialog.close()));
    dialog.addEventListener('close',()=>dialog.remove());document.body.appendChild(dialog);dialog.showModal();
  }
  async function doAction(node){
    if(node.dataset.view){switchView(node.dataset.view);return;}
    const action=node.dataset.action;
    if(action==='create-workflow'){showWorkflowModal();return;}
    if(action==='refresh'){await load();toast('Workspace refreshed.');return;}
    if(action==='demo-seed'){const wf=await api('/api/workflows',{method:'POST',body:JSON.stringify({name:'Lead triage · sample',description:'Synthetic sample. High-value leads need approval.',spec:example})});toast('Sample created: '+wf.name);await load();switchView('workflows');return;}
    if(action==='create-key'){byId('key-modal').showModal();return;}
    if(node.dataset.trigger){state.selected=node.dataset.trigger;const wf=state.workflows.find(x=>x.id===state.selected);byId('run-target-name').textContent='Executing '+(wf?.name||'workflow')+' using synthetic data.';byId('run-modal').showModal();return;}
    if(node.dataset.secret){await showWebhook(node.dataset.secret);return;}
    if(node.dataset.approval){const approving=node.dataset.decision==='approve';if(!confirm((approving?'Approve and continue':'Reject')+' this workflow run?'))return;const result=await api('/api/approvals/'+encodeURIComponent(node.dataset.approval)+'/decide',{method:'POST',body:JSON.stringify({approve:approving})});toast('Run '+result.status);await load();return;}
    if(node.dataset.revoke){if(!confirm('Revoke this credential? This action cannot be undone.'))return;await api('/api/keys/'+encodeURIComponent(node.dataset.revoke),{method:'DELETE'});toast('Credential revoked.');await load();}
  }
  document.addEventListener('click',async ev=>{
    const target=ev.target.closest('[data-view], [data-action], [data-trigger], [data-secret], [data-approval], [data-revoke]');
    if(!target)return;
    try{await doAction(target);}catch(err){toast(err.message,true);}
  });
  byId('refresh-btn').addEventListener('click',()=>load());
  byId('settings-btn').addEventListener('click',()=>byId('auth-modal').showModal());
  byId('auth-save').addEventListener('click',async ev=>{ev.preventDefault();const token=byId('auth-token').value.trim();if(!token){toast('Enter an API key.',true);return;}state.token=token;sessionStorage.setItem('nxf_token',token);byId('auth-token').value='';byId('auth-modal').close();await load();});
  byId('wf-submit').addEventListener('click',async ev=>{ev.preventDefault();try{await submitWorkflow();}catch(err){toast(err.message,true);}});
  byId('run-submit').addEventListener('click',async ev=>{ev.preventDefault();try{await startRun();}catch(err){toast(err.message,true);}});
  byId('key-submit').addEventListener('click',async ev=>{
    ev.preventDefault();try{
      const result=await api('/api/keys',{method:'POST',body:JSON.stringify({name:byId('new-key-name').value,role:byId('new-key-role').value})});
      byId('key-modal').close();toast('API key issued. Save the secret shown in the dialog.');await load();
      const dialog=document.createElement('dialog');dialog.className='modal';dialog.innerHTML='<h2>Save this API key now</h2><p>It will not be shown again. Do not share it in chat, screenshots or code.</p><pre class="key-one-time"></pre><div class="modal-actions"><button class="btn btn-primary">I have saved this securely</button></div>';dialog.querySelector('pre').textContent=result.key;dialog.querySelector('button').addEventListener('click',()=>dialog.close());dialog.addEventListener('close',()=>dialog.remove());document.body.appendChild(dialog);dialog.showModal();
    }catch(err){toast(err.message,true);}
  });
  render();load();
})();
