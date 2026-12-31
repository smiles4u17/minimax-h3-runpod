/* Batch drafts are local until explicitly started; status polling never submits work. */
(() => {
  const element=id=>document.getElementById(id);
  const toggle=element('h3_batch_mode');
  const mobile=element('mobile_batches');
  if(!toggle&&!mobile)return;
  const request=(url,options)=>mobile?api(url.slice(5),options?.method==='POST'?{}:undefined):api(url,options);
  if(toggle){
  const hint=document.createElement('p');hint.className='hint';
  hint.textContent='Batch: queue H3 / Prompt Book requests, then Start batch in Run monitor. Starts may take hours. Local references use volume storage; web references must remain available until execution.';
  toggle.closest('.h3RunTop').after(hint);
  const promptButton=element('pb_run_button');
  let promptToggle;
  if(promptButton){const label=document.createElement('label');label.className='check h3Switch';promptToggle=document.createElement('input');promptToggle.type='checkbox';promptToggle.setAttribute('role','switch');label.append(promptToggle,document.createTextNode('Queue as batch'));promptButton.before(label)}
  function sync(source){toggle.checked=source.checked;if(promptToggle)promptToggle.checked=source.checked;if(promptButton)promptButton.textContent=source.checked?'Add to batch':'Send to MiniMax H3';element('h3_run_button').textContent=source.checked?'Add to batch':(window.h3Extending?'Extend video':'Run MiniMax H3')}
  toggle.onchange=()=>sync(toggle);if(promptToggle)promptToggle.onchange=()=>sync(promptToggle);
  window.syncBatchTarget=dest=>{
    const local=dest==='local';
    toggle.disabled=local;
    if(promptToggle)promptToggle.disabled=local;
    hint.hidden=local;
    if(local&&toggle.checked){toggle.checked=false;sync(toggle)}
  };
  window.syncBatchTarget(document.querySelector('[data-generation-target]')?.value);
  }
  const card=document.createElement('div');card.className='card';card.id='runpod_batches';
  const title=document.createElement('h3');title.textContent='Batch queue';
  const refresh=document.createElement('button');refresh.type='button';refresh.textContent='Refresh batches';
  const status=document.createElement('p');status.setAttribute('role','status');status.textContent='No batch queue loaded.';
  const list=document.createElement('div');card.append(title,refresh,status,list);if(mobile)mobile.append(card);else element('monitor').querySelector('h2').after(card);
  let busy=false;
  const label=status=>({LOCAL_DRAFT:'Draft',DRAFT:'Draft on RunPod',FINALIZED:'Queued / processing',SUBMIT_UNCONFIRMED:'Submission needs checking',COMPLETED:'Completed',FAILED:'Failed',CANCELLED:'Cancelled'})[status]||status;
  const path=id=>'/api/batches/'+encodeURIComponent(id);
  function button(label,action){const b=document.createElement('button');b.type='button';b.textContent=label;b.onclick=async()=>{b.disabled=true;try{await action()}catch(e){status.textContent=e.message}finally{b.disabled=false}};return b}
  async function details(batch,box,offset=0){
    const result=await request(path(batch.id)+'?offset='+offset),summary=result.batch;
    box.replaceChildren();
    const text=document.createElement('p');text.textContent=`${label(summary.status)} · ${summary.requestCompleted||0} completed · ${summary.requestInProgress||0} running · ${summary.requestFailed||0} failed / ${summary.requestTotal||0}`;box.appendChild(text);
    for(const request of result.requests||[]){const line=document.createElement('p');line.textContent=`${request.id} · ${request.status}${request.duration?' · '+request.duration+'s':''}${request.seed!=null?' · seed '+request.seed:''}${request.prompt?' · '+request.prompt:''}${request.error?' · '+request.error:''}`;box.appendChild(line)}
    if(offset>0)box.appendChild(button('Previous results',()=>details(batch,box,Math.max(0,offset-50))));
    if(result.hasMore)box.appendChild(button('Next results',()=>details(batch,box,offset+50)));
  }
  async function refreshBatches(){
    if(busy)return;busy=true;refresh.disabled=true;
    try{
      const result=await request('/api/batches');list.replaceChildren();
      for(const batch of result.items||[]){
        const row=document.createElement('section');row.className='outputRunFrame';
        const heading=document.createElement('h4');heading.textContent=`${batch.requestTotal} request(s) · ${label(batch.status)} · ${new Date(batch.created_at).toLocaleString()}`;
        const identity=document.createElement('small');identity.textContent=`${batch.endpoint_id} · ${batch.remote_id||batch.id}`;
        const actions=document.createElement('div');actions.className='monitorControls';const box=document.createElement('div');
        if(['LOCAL_DRAFT','DRAFT'].includes(batch.status))actions.appendChild(button('Start batch',async()=>{if(!confirm('Start '+batch.requestTotal+' paid RunPod request(s) from this batch?'))return;const r=await request(path(batch.id)+'/start?expected_count='+batch.requestTotal,{method:'POST'});status.textContent=`Batch ${r.remote_id||r.id}: ${r.status}`;await refreshBatches()}));
        if(batch.status==='SUBMIT_UNCONFIRMED'){box.textContent='Check Bulk Requests in RunPod before retrying. Submission is unconfirmed.'}
        if(!['SUBMIT_UNCONFIRMED','COMPLETED','FAILED','CANCELLED'].includes(batch.status))actions.appendChild(button('Cancel batch',async()=>{if(!confirm(batch.remote_id?'Cancel this batch? Running requests remain billed.':'Cancel this entire saved draft?'))return;await request(path(batch.id)+'/cancel',{method:'POST'});status.textContent='Cancellation requested. Running requests finish and remain billed.';await refreshBatches()}));
        actions.appendChild(button(batch.remote_id?'Refresh progress / results':'Review queued requests',()=>details(batch,box)));
        if(batch.remote_id){
          actions.appendChild(button('Download completed outputs',async()=>{status.textContent='Downloading completed batch outputs…';const r=await request(path(batch.id)+'/download',{method:'POST'});if(mobile){
            box.replaceChildren();
            for(const item of r.saved_items||[]){
              if(!item.url||!/^https?:|^\/api\//i.test(item.url))continue;
              const link=document.createElement('a');link.href=item.url;link.download='';
              link.textContent='Save to phone · '+(item.path?.split(/[\\/]/).pop()||item.kind||'Output');box.append(link);
            }
          }else if(r.saved_items?.length)showOutputPreview('h3',r.saved_items,true,{job:'batch:'+batch.id,title:'Batch outputs'});status.textContent=`${r.saved_items?.length||0} outputs available${r.errors?.length?' · '+r.errors.length+' download errors: '+JSON.stringify(r.errors):''}`}));
        }
        row.append(heading,identity,actions,box);list.appendChild(row);
        if(batch.remote_id&&!['COMPLETED','FAILED','CANCELLED'].includes(batch.status)){try{await details(batch,box)}catch(e){box.textContent=e.message}}
      }
      if(!result.items?.length)list.textContent=mobile?'Choose RunPod and tap Add to batch in Create or Prompt Book. Drafts wait here until you start them.':'Enable Queue as batch on H3 or Prompt Book. Drafts wait here until you start them.';
      status.textContent='Batch queue updated '+new Date().toLocaleTimeString();
    }catch(e){status.textContent='Batch queue unavailable: '+e.message}
    finally{busy=false;refresh.disabled=false}
  }
  window.refreshRunpodBatches=refreshBatches;refresh.onclick=refreshBatches;
  if(mobile){
    setInterval(()=>{if(!document.hidden&&!mobile.hidden&&!card.contains(document.activeElement))void refreshBatches()},60000);
    return;
  }
  const show=window.showTab;window.showTab=(id,...args)=>{const result=show(id,...args);if(id==='monitor')void refreshBatches();return result};
  // Batch start times are measured in hours; avoid individual job-status polling.
  setInterval(()=>{if(!document.hidden&&element('monitor').classList.contains('active'))void refreshBatches()},60000);
})();
