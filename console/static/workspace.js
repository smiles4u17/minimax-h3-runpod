/* Keep existing tabs and console; arrange the sections within each tab. */
(() => {
  const main=document.querySelector('main');
  const monitor=document.createElement('section');monitor.id='monitor';monitor.className='tab panel';
  monitor.innerHTML=`<h2>Run monitor</h2><div class="card"><h3>Job controls</h3><div class="monitorControls"><label>Job<select id="monitor_job"><option value="">Select a recent job</option></select></label><button id="monitor_history" type="button">Load history</button><button id="monitor_refresh" type="button">Refresh logs</button><button id="monitor_cancel" type="button" disabled>Cancel job</button><a id="monitor_runpod" target="_blank" rel="noopener">Open RunPod</a></div><p id="monitor_status" role="status">Choose a job to inspect its worker.</p><progress id="monitor_progress" max="100" hidden></progress><p id="monitor_stage"></p></div><div class="card"><h3>Endpoint worker logs</h3><div class="monitorControls"><label>Worker<select id="monitor_worker"><option value="">All endpoint workers</option></select></label><label>Log source<select id="monitor_worker_source"><option value="both">Container + system</option><option value="container">Container only</option><option value="system">System only</option></select></label><button id="monitor_worker_refresh" type="button">Refresh worker logs</button></div><p id="monitor_worker_status" role="status">Select a job, or load endpoint history, to inspect the workers that actually ran it.</p></div><div class="card"><h3>Worker output</h3><pre id="monitor_logs">No logs loaded.</pre></div><div class="card"><h3>Endpoint worker output</h3><pre id="monitor_worker_logs">No endpoint worker logs loaded.</pre></div><div class="card"><h3>Model storage & runtime details</h3><pre id="monitor_details"></pre></div>`;
  main.appendChild(monitor);
  const mb=document.createElement('button');mb.dataset.tab='monitor';mb.textContent='Run monitor';mb.onclick=()=>showTab('monitor');document.querySelector('header .tabs').insertBefore(mb,document.getElementById('restart_console'));
  const sections=new Map([...main.querySelectorAll(':scope > .tab')].map(s=>[s.id,s]));
  const jobs=new Map();let busy=false,selected='',lastLogs=0,workerBusy=false,selectedWorker='',lastWorkerLogs=0,currentWorkerEndpoint='';
  function addJob(endpoint,job,target){if(!endpoint||!job||target==='status')return;const id=endpoint+':'+job;if(!jobs.has(id)){jobs.set(id,{endpoint,job,target});const opt=document.createElement('option');opt.value=id;opt.textContent=`${target||'Job'} · ${job}`;document.getElementById('monitor_job').appendChild(opt)}return id}
  window.attachJobMonitor=(endpoint,job,target)=>{selected=addJob(endpoint,job,target);if(!selected)return;currentWorkerEndpoint=endpoint;selectedWorker='';lastWorkerLogs=0;document.getElementById('monitor_worker').replaceChildren(new Option('All endpoint workers',''));document.getElementById('monitor_job').value=selected;document.getElementById('monitor_cancel').disabled=false;lastLogs=0;if(sections.get('monitor').classList.contains('active'))void refreshMonitor()};
  async function history(){try{const r=await api('/api/jobs/history');for(const j of r.items||[])addJob(j.endpoint_id,j.job_id,j.target);if(!selected&&jobs.size){selected=jobs.keys().next().value;document.getElementById('monitor_job').value=selected;}}catch(e){document.getElementById('monitor_status').textContent=e.message}}
  function addWorker(worker){if(!worker)return;const select=document.getElementById('monitor_worker');if(![...select.options].some(o=>o.value===worker)){select.add(new Option(worker,worker))}return worker}
  async function endpointWorkerLogs(force=false){const j=jobs.get(selected);const endpoint=currentWorkerEndpoint||j?.endpoint;if(!endpoint||workerBusy)return;if(!force&&Date.now()-lastWorkerLogs<5000)return;workerBusy=true;lastWorkerLogs=Date.now();try{const source=document.getElementById('monitor_worker_source').value||'both';const worker=selectedWorker;const query=new URLSearchParams({source,tail:'300'});if(worker)query.set('worker_id',worker);const r=await api(`/api/endpoint/${encodeURIComponent(endpoint)}/workers/logs?${query}`);if(endpoint!==(currentWorkerEndpoint||jobs.get(selected)?.endpoint)||worker!==selectedWorker||source!==document.getElementById('monitor_worker_source').value)return;for(const id of r.worker_ids||[])addWorker(id);const lines=r.items||[];document.getElementById('monitor_worker_logs').textContent=lines.length?lines.map(x=>`${x.ts} [${x.worker_id||'worker'}] [${x.source}] ${x.line}`).join('\n'):'No endpoint worker logs returned yet.';document.getElementById('monitor_worker_status').textContent=r.message||`Reading ${worker||'all endpoint workers'} from ${endpoint}`}catch(e){document.getElementById('monitor_worker_status').textContent='Endpoint worker logs unavailable: '+e.message}finally{workerBusy=false}}
  function display(d){
    const stage=document.getElementById('monitor_stage'),bar=document.getElementById('monitor_progress');
    if(!d||!d.stage){stage.textContent=d?.message||'Waiting for worker diagnostics';bar.hidden=true;return}
    const age=Math.max(0,Math.round((Date.now()-Date.parse(d.updated_at))/1000));
    const current=jobs.get(selected),historical=!Number.isFinite(age)||age>120||(current?.status&&current.status!=='IN_PROGRESS');
    const label=historical?'Last recorded activity (not live): ':'';
    stage.textContent=`${label}${d.stage.replaceAll('_',' ')}${d.node?' · '+(d.node_name||'node '+d.node):''}${d.total_steps?' · step '+d.step+' / '+d.total_steps:''} · ${d.worker_id||'worker'} · updated ${age}s ago${d.oom?' · OUT OF MEMORY':''}${d.refresh_worker?' · worker refresh requested':''}`;
    bar.hidden=historical||!d.total_steps;if(d.total_steps)bar.value=100*Number(d.step)/Number(d.total_steps);
    if(d.logs?.length)document.getElementById('monitor_logs').textContent=d.logs.join('\n');
    document.getElementById('monitor_details').textContent=JSON.stringify({started_at:d.started_at,finished_at:d.finished_at,elapsed_seconds:d.elapsed_seconds,node_timings:d.node_timings,metadata:d.metadata,models:d.models,capabilities:d.capabilities,max_runtime_seconds:d.max_seconds,idle_timeout_seconds:d.idle_seconds,inactive_seconds:d.inactive_seconds,error:d.error,events:d.events},null,2);
  }
  async function refreshMonitor(forceLogs=false){
    const j=jobs.get(selected);if(!j||busy||(!forceLogs&&j.terminal))return;busy=true;
    document.getElementById('monitor_runpod').href='https://console.runpod.io/serverless/user/endpoint/'+encodeURIComponent(j.endpoint);
    try{
      const selection=selected;const d=await api(`/api/job/${j.endpoint}/${j.job}/diagnostics`);if(selection!==selected)return;j.diagnostic=d;display(d);j.terminal=['completed','failed','invalid_input','diagnostics_complete','cancelled','timed_out'].includes(d.stage);document.getElementById('monitor_status').textContent=j.status?(j.status.replaceAll('_',' ')+' · '+j.job):(j.terminal?'Job finished · '+d.stage:'Live job status not yet confirmed · '+j.job);currentWorkerEndpoint=j.endpoint;if(d.worker_id){addWorker(d.worker_id)}
      document.getElementById('monitor_cancel').disabled=j.status?!['IN_QUEUE','IN_PROGRESS'].includes(j.status):true;
      if(forceLogs){lastLogs=Date.now();const r=await api(`/api/job/${j.endpoint}/${j.job}/logs`);if(selection!==selected)return;if(r.items?.length){const provider=r.items.map(x=>`${x.ts} [${x.source}] ${x.line}`).join('\n');document.getElementById('monitor_logs').textContent=provider+(d.logs?.length?'\n\nCOMFYUI JOB LOG\n'+d.logs.join('\n'):'')}document.getElementById('monitor_status').textContent=r.message||'Connected to RunPod worker logs'}
      if(forceLogs)void endpointWorkerLogs(true);
    }catch(e){document.getElementById('monitor_status').textContent='Logs unavailable: '+e.message}finally{busy=false}
  }
  document.getElementById('monitor_job').onchange=e=>{selected=e.target.value;selectedWorker='';currentWorkerEndpoint='';lastLogs=0;lastWorkerLogs=0;document.getElementById('monitor_worker').replaceChildren(new Option('All endpoint workers',''));document.getElementById('monitor_logs').textContent='Loading…';document.getElementById('monitor_worker_logs').textContent='Loading endpoint worker logs…';void refreshMonitor(true)};
  document.getElementById('monitor_worker').onchange=e=>{selectedWorker=e.target.value;lastWorkerLogs=0;document.getElementById('monitor_worker_logs').textContent='Loading…';void endpointWorkerLogs(true)};
  document.getElementById('monitor_worker_source').onchange=()=>{lastWorkerLogs=0;void endpointWorkerLogs(true)};
  document.getElementById('monitor_refresh').onclick=()=>refreshMonitor(true);
  document.getElementById('monitor_worker_refresh').onclick=()=>endpointWorkerLogs(true);
  document.getElementById('monitor_history').onclick=history;
  document.getElementById('monitor_cancel').onclick=async()=>{const j=jobs.get(selected);if(!j)return;try{const r=await api(`/api/job/${j.endpoint}/${j.job}/cancel`,{method:'POST'});document.getElementById('monitor_status').textContent=r.message||'Cancellation sent to RunPod';document.getElementById('monitor_cancel').disabled=true}catch(e){document.getElementById('monitor_status').textContent=e.message}};
  setInterval(()=>{if(!document.hidden&&sections.get('monitor').classList.contains('active')){void refreshMonitor()}},15000);
  window.updateMonitorRequests=rows=>{
    for(const row of rows){const id=addJob(row.endpoint_id,row.job_id,row.target||row.task);if(!id)continue;const j=jobs.get(id);j.status=row.status;j.terminal=['COMPLETED','FAILED','CANCELLED','TIMED_OUT','UNAVAILABLE'].includes(row.status);if(id===selected){display(j.diagnostic);document.getElementById('monitor_cancel').disabled=!row.can_cancel;document.getElementById('monitor_status').textContent=(row.status||'UNKNOWN').replaceAll('_',' ')+' · '+row.job_id;}}
  };
  const originalShowTab=window.showTab;
  window.showTab=(id,...args)=>{const result=originalShowTab(id,...args);if(id==='monitor')void refreshMonitor();return result};
  void history();

  // Load the full pinned runtime list, preserving saved/custom selections.
  async function samplers(){try{const data=await api('/api/h3/sampling');for(const prefix of ['h3','samimate_h3'])for(const kind of ['sampler','scheduler']){const el=document.getElementById(prefix+'_'+kind);if(!el)continue;const current=el.value;for(const value of data[kind+'s'])if(![...el.options].some(o=>o.value===value))el.add(new Option(value.replaceAll('_',' '),value));el.value=current}}catch(e){log('Sampler list unavailable: '+e.message)}}
  void samplers();
  // Independent maximum and inactivity limits apply to H3 and H3-backed SAMimate.
  let controls=document.getElementById('h3_time_limit_fields');
  if(!controls){controls=document.createElement('div');controls.id='h3_time_limit_fields';document.querySelector('#h3 .h3SectionBody')?.append(controls)}
  controls.innerHTML='<label title="Maximum runtime from execution start.">Maximum run time (minutes)<input id="h3_max_minutes" type="number" min="1" max="1440" value="240"></label><label title="Time without worker activity before the run is stopped.">No activity timeout (minutes)<input id="h3_idle_minutes" type="number" min="1" max="1440" value="30"></label><p class="hint">Model-loading logs and real progress reset inactivity. The maximum is a separate hard limit. OOM/crashed workers refresh after saving diagnostics.</p>';
  let limits={};try{limits=JSON.parse(localStorage.getItem('h3-run-limits')||'{}')}catch{}
  for(const [id,max] of [['h3_max_minutes',90],['h3_idle_minutes',15]]){
    const input=document.getElementById(id);
    input.max=String(max);
    input.value=String(Math.min(max,Math.max(1,Number(limits[id])||max)));
    input.onchange=()=>{
      input.value=String(Math.min(max,Math.max(1,Number(input.value)||max)));
      limits[id]=input.value;
      localStorage.setItem('h3-run-limits',JSON.stringify(limits));
    };
  }
  function withLimits(p){return {...p,max_runtime_seconds:Number(document.getElementById('h3_max_minutes').value)*60,idle_timeout_seconds:Number(document.getElementById('h3_idle_minutes').value)*60}}
  const originalH3Settings=window.h3Settings;window.h3Settings=(...args)=>withLimits(originalH3Settings(...args));
  const originalPayload=window.currentPayload;window.currentPayload=(target,...args)=>{const p=originalPayload(target,...args);return target==='h3'?withLimits(p):p};
  const originalSam=window.samimateH3Payload;if(originalSam)window.samimateH3Payload=(...args)=>withLimits(originalSam(...args));
  window.addEventListener('console-ready',()=>{initializeDashboard();void samplers()},{once:true});
})();
