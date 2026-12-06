/* Batch drafts are local until explicitly started; status polling never submits work. */
(() => {
  const element=id=>document.getElementById(id);
  const toggle=element('h3_batch_mode');
  if(!toggle)return;
  const hint=document.createElement('p');hint.className='hint';
  hint.textContent='Batch: queue H3 / Prompt Book requests, then Start batch in Run monitor. Starts may take hours. Local references use volume storage; web references must remain available until execution.';
  toggle.closest('.h3RunTop').after(hint);
  const promptButton=document.querySelector('[onclick*="runPromptBook"]');
  let promptToggle;
  if(promptButton){const label=document.createElement('label');label.className='check h3Switch';promptToggle=document.createElement('input');promptToggle.type='checkbox';promptToggle.setAttribute('role','switch');label.append(promptToggle,document.createTextNode('Queue as batch'));promptButton.before(label)}
  function sync(source){toggle.checked=source.checked;if(promptToggle)promptToggle.checked=source.checked;if(promptButton)promptButton.textContent=source.checked?'Add to batch':'Send to MiniMax H3';element('h3_run_button').textContent=source.checked?'Add to batch':'Run MiniMax H3'}
  toggle.onchange=()=>sync(toggle);if(promptToggle)promptToggle.onchange=()=>sync(promptToggle);
  const card=document.createElement('div');card.className='card';card.id='runpod_batches';
  const title=document.createElement('h3');title.textContent='Batch queue';
  const refresh=document.createElement('button');refresh.type='button';refresh.textContent='Refresh batches';
  const status=document.createElement('p');status.setAttribute('role','status');status.textContent='No batch queue loaded.';
  const list=document.createElement('div');card.append(title,refresh,status,list);element('monitor').querySelector('h2').after(card);
  let busy=false;
  const label=status=>({LOCAL_DRAFT:'Draft',DRAFT:'Draft on RunPod',FINALIZED:'Queued / processing',SUBMIT_UNCONFIRMED:'Submission needs checking',COMPLETED:'Completed',FAILED:'Failed',CANCELLED:'Cancelled'})[status]||status;
  const path=id=>'/api/batches/'+encodeURIComponent(id);
  function button(label,action){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=async()=>{b.disabled=true;try{await action()}catch(e){status.textContent=e.message}finally{b.disabled=false}};return b}
  async function details(batch,box,offset=0){
    const result=await api(path(batch.id)+'?offset='+offset),summary=result.batch;
    box.replaceChildren();
    const text=document.createElement('p');text.textContent=`${label(summary.status)} · ${summary.requestCompleted||0} completed · ${summary.requestInProgress||0} running · ${summary.requestFailed||0} failed / ${summary.requestTotal||0}`;box.appendChild(text);
    for(const request of result.requests||[]){const line=document.createElement('p');line.textContent=`${request.id} · ${request.status}${request.duration?' · '+request.duration+'s':''}${request.seed!=null?' · seed '+request.seed:''}${request.prompt?' · '+request.prompt:''}${request.error?' · '+request.error:''}`;box.appendChild(line)}
    if(offset>0)box.appendChild(button('Previous results',()=>details(batch,box,Math.max(0,offset-50))));
    if(result.hasMore)box.appendChild(button('Next results',()=>details(batch,box,offset+50)));
  }
  async function refreshBatches(){
    if(busy)return;busy=true;refresh.disabled=true;
    try{
      const result=await api('/api/batches');list.replaceChildren();
      for(const batch of result.items||[]){
        const row=document.createElement('section');row.className='outputRunFrame';
        const heading=document.createElement('h4');heading.textContent=`${batch.requestTotal} request(s) · ${label(batch.status)} · ${new Date(batch.created_at).toLocaleString()}`;
        const identity=document.createElement('small');identity.textContent=`${batch.endpoint_id} · ${batch.remote_id||batch.id}`;
        const actions=document.createElement('div');actions.className='monitorControls';const box=document.createElement('div');
        if(['LOCAL_DRAFT','DRAFT'].includes(batch.status))actions.appendChild(button('Start batch',async()=>{const r=await api(path(batch.id)+'/start',{method:'POST'});status.textContent=`Batch ${r.remote_id||r.id}: ${r.status}`;await refreshBatches()}));
        if(!['COMPLETED','FAILED','CANCELLED'].includes(batch.status))actions.appendChild(button('Cancel batch',async()=>{await api(path(batch.id)+'/cancel',{method:'POST'});status.textContent='Cancellation requested. Running requests finish and remain billed.';await refreshBatches()}));
        actions.appendChild(button(batch.remote_id?'Refresh progress / results':'Review queued requests',()=>details(batch,box)));
        if(batch.remote_id){
          actions.appendChild(button('Download completed outputs',async()=>{status.textContent='Downloading completed batch outputs…';const r=await api(path(batch.id)+'/download',{method:'POST'});if(r.saved_items?.length)showOutputPreview('h3',r.saved_items,true,{job:'batch:'+batch.id,title:'Batch outputs'});status.textContent=`${r.saved_items?.length||0} outputs available${r.errors?.length?' · '+r.errors.length+' download errors: '+JSON.stringify(r.errors):''}`}));
        }
        row.append(heading,identity,actions,box);list.appendChild(row);
        if(batch.remote_id&&!['COMPLETED','FAILED','CANCELLED'].includes(batch.status)){try{await details(batch,box)}catch(e){box.textContent=e.message}}
      }
      if(!result.items?.length)list.textContent='Enable Queue as batch on H3 or Prompt Book and submit requests. Drafts are saved until you start them.';
      status.textContent='Batch queue updated '+new Date().toLocaleTimeString();
    }catch(e){status.textContent='Batch queue unavailable: '+e.message}
    finally{busy=false;refresh.disabled=false}
  }
  window.refreshRunpodBatches=refreshBatches;refresh.onclick=refreshBatches;
  const show=window.showTab;window.showTab=(id,...args)=>{const result=show(id,...args);if(id==='monitor')void refreshBatches();return result};
  // Batch start times are measured in hours; avoid individual job-status polling.
  setInterval(()=>{if(!document.hidden&&element('monitor').classList.contains('active'))void refreshBatches()},60000);
})();
