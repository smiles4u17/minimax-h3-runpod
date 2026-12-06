// Shared H3 RefMod library. Prompt Book assignments live on the H3 volume.
const H3_REFMODS = {items: [], assignments: {}};
function refmodEsc(value) { return String(value ?? '').replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }
function refmodRoot(prefix) { return document.querySelector(`[data-refmod-prefix="${prefix}"]`); }
function refmodRows(prefix) {
  if(prefix!=='pb') { try { const rows=JSON.parse(document.getElementById(prefix+'_refmods')?.value||'[]'); return Array.isArray(rows)?rows:[]; } catch { return []; } }
  const girl=document.getElementById('pb_refmod_girl')?.value;
  return Array.isArray(H3_REFMODS.assignments[girl])?H3_REFMODS.assignments[girl]:[];
}
function refmodStatus(prefix,message) { const el=refmodRoot(prefix)?.querySelector('.h3RefmodStatus');if(el)el.textContent=message; }
async function refmodRequest(url,options) {
  const response=await fetch(url,options);
  const body=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(body.detail||`Request failed (${response.status})`);
  return body;
}
function refmodPaintLibrary() {
  for(const root of document.querySelectorAll('[data-refmod-prefix]')) {
    const select=root.querySelector('.h3RefmodLibrary'),chosen=select?.value||'';
    if(!select)continue;
    select.innerHTML='<option value="">Select a saved RefMod…</option>'+H3_REFMODS.items.map(item=>`<option value="${refmodEsc(item.name)}">${refmodEsc(item.label||item.name)}</option>`).join('');
    if(H3_REFMODS.items.some(item=>item.name===chosen))select.value=chosen;
  }
}
async function loadRefmods() {
  try {
    const data=await refmodRequest('/api/h3/refmods');
    H3_REFMODS.items=Array.isArray(data.items)?data.items:[];
    H3_REFMODS.assignments=data.assignments&&typeof data.assignments==='object'?data.assignments:{};
    refmodPaintLibrary();for(const prefix of ['h3','pb','samimate_h3'])refmodPaintRows(prefix);
    for(const prefix of ['h3','pb','samimate_h3'])refmodStatus(prefix,`${H3_REFMODS.items.length} RefMods on the H3 volume`);
  } catch(error) { for(const prefix of ['h3','pb','samimate_h3'])refmodStatus(prefix,error.message); }
}
function pbRenderRefmodGirls() {
  const select=document.getElementById('pb_refmod_girl');
  if(!select||typeof PB==='undefined'||!PB.catalog)return;
  const current=PB.subject||select.value;
  select.innerHTML='<option value="">Choose a girl…</option>'+PB.catalog.subjects.map(row=>`<option value="${refmodEsc(row.id)}">${refmodEsc(row.label||row.id)}</option>`).join('');
  if([...select.options].some(option=>option.value===current))select.value=current;
  refmodPaintRows('pb');
}
function refmodPaintRows(prefix) {
  const root=refmodRoot(prefix),box=root?.querySelector('.h3RefmodRows');if(!box)return;
  const rows=refmodRows(prefix);
  box.innerHTML=rows.length?rows.map((row,index)=>{
    const item=H3_REFMODS.items.find(candidate=>candidate.name===row.name);
    const label=item?.label||row.name.replace(/^.*\//,'').replace(/\.safetensors$/i,'');
    return `<div class="h3LoraActiveRow h3RefmodRow" data-refmod-index="${index}"><label class="loraToggle"><input type="checkbox" data-refmod-field="enabled" ${row.enabled!==false?'checked':''}> On</label><span title="${refmodEsc(row.name)}"><strong>${refmodEsc(label)}</strong><small>${refmodEsc(row.name)}</small></span><label>Strength<input type="number" min="0" max="1" step="0.05" data-refmod-field="strength" value="${Number(row.strength??1)}"></label><label>Copies<input type="number" min="1" max="10" step="1" data-refmod-field="copies" value="${Number(row.copies??1)}"></label>${prefix==='pb'?`<label>Description<input type="text" maxlength="600" data-refmod-field="description" value="${refmodEsc(row.description||'')}" placeholder="Describe this RefMod as a subject"></label>`:''}<button type="button" data-refmod-remove="${index}">Remove</button></div>`;
  }).join(''):'<span class="loraEmpty">No RefMods attached</span>';
}
async function refmodPersist(prefix,rows) {
  if(prefix!=='pb') {
    document.getElementById(prefix+'_refmods').value=JSON.stringify(rows);
    window.persistSettingsSoon?.();
    refmodPaintRows(prefix);return;
  }
  const girl=document.getElementById('pb_refmod_girl')?.value;
  if(!girl)throw new Error('Choose a Prompt Book girl first');
  const result=await refmodRequest('/api/h3/refmods/assign',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({subject_id:girl,refmods:rows})});
  H3_REFMODS.assignments[girl]=result.refmods;
  refmodPaintRows('pb');
  if(typeof pbResetPrompt==='function'&&typeof PB!=='undefined'&&(girl===PB.subject||girl===PB.subjectB))void pbResetPrompt();
}
async function refmodAdd(prefix) {
  try {
    const root=refmodRoot(prefix),name=root.querySelector('.h3RefmodLibrary').value;
    if(!name)throw new Error('Select a RefMod first');
    const strength=Number(root.querySelector('.h3RefmodStrength').value),copies=Number(root.querySelector('.h3RefmodCopies').value);
    if(!Number.isFinite(strength)||strength<0||strength>1||!Number.isInteger(copies)||copies<1||copies>10)throw new Error('Strength must be 0–1 and copies 1–10');
    const rows=refmodRows(prefix).slice();
    const item=H3_REFMODS.items.find(row=>row.name===name);
    const girl=document.getElementById('pb_refmod_girl')?.value;
    const identity=prefix==='pb'&&typeof PB!=='undefined'?PB.catalog?.subjects?.find(row=>row.id===girl)?.identity||'':'';
    const description=identity||(item?.description&&item.description!==item.label?item.description:'');
    const existing=rows.find(row=>row.name===name);
    if(existing)Object.assign(existing,{strength,copies,enabled:true});
    else rows.push({name,strength,copies,enabled:true,description:description||'',label:item?.label||name});
    if(rows.length>8)throw new Error('At most eight RefMods can be applied');
    await refmodPersist(prefix,rows);
    refmodStatus(prefix,`${item?.label||name} attached`);
  } catch(error) { refmodStatus(prefix,error.message); }
}
async function refmodUpload(prefix) {
  const root=refmodRoot(prefix),file=root.querySelector('.h3RefmodFile')?.files?.[0];
  if(!file)return refmodStatus(prefix,'Choose a .safetensors RefMod file first');
  const form=new FormData();form.append('file',file,file.name);
  refmodStatus(prefix,'Uploading RefMod to the H3 volume…');
  try {
    if(typeof saveSettings==='function')await saveSettings();
    const result=await refmodRequest('/api/h3/refmods/upload',{method:'POST',body:form});
    await loadRefmods();
    root.querySelector('.h3RefmodLibrary').value=result.item.name;
    root.querySelector('.h3RefmodFile').value='';
    refmodStatus(prefix,result.deduplicated?'Already on server; selected existing RefMod.':'Uploaded and verified on server.');
  } catch(error) { refmodStatus(prefix,error.message); }
}
function initRefmods() {
  for(const root of document.querySelectorAll('[data-refmod-prefix]')) {
    const prefix=root.dataset.refmodPrefix;
    root.innerHTML=`<p class="hint">Saved H3 reference mods live on the RunPod network volume. Upload once, then attach any combination. Disabled rows are bypassed.</p>${prefix==='pb'?'<label>Girl<select id="pb_refmod_girl"><option value="">Choose a girl…</option></select></label>':`<textarea id="${prefix}_refmods" class="hidden" aria-hidden="true">[]</textarea>`}<div class="h3LoraSource"><label>Upload .safetensors from this PC<input class="h3RefmodFile" type="file" accept=".safetensors"></label><button type="button" class="h3RefmodUpload">Upload RefMod</button></div><div class="h3LoraPicker"><label>Server RefMod<select class="h3RefmodLibrary"><option value="">Loading…</option></select></label><label>Strength<input class="h3RefmodStrength" type="number" min="0" max="1" step="0.05" value="1"></label><label>Copies<input class="h3RefmodCopies" type="number" min="1" max="10" step="1" value="1"></label><button type="button" class="h3RefmodAdd">${prefix==='pb'?'Attach to girl':'Add to workflow'}</button><button type="button" class="h3RefmodRefresh">Refresh</button></div><div class="h3RefmodRows h3LoraActive"></div><p class="trimMeta h3RefmodStatus">Loading server library…</p>`;
    root.querySelector('.h3RefmodUpload').addEventListener('click',()=>void refmodUpload(prefix));
    root.querySelector('.h3RefmodAdd').addEventListener('click',()=>void refmodAdd(prefix));
    root.querySelector('.h3RefmodRefresh').addEventListener('click',()=>void loadRefmods());
    root.querySelector('.h3RefmodRows').addEventListener('click',event=>{const button=event.target.closest('[data-refmod-remove]');if(!button)return;const rows=refmodRows(prefix).slice();rows.splice(Number(button.dataset.refmodRemove),1);void refmodPersist(prefix,rows).catch(error=>refmodStatus(prefix,error.message));});
    root.querySelector('.h3RefmodRows').addEventListener('change',event=>{const field=event.target.dataset.refmodField;if(!field)return;const index=Number(event.target.closest('[data-refmod-index]').dataset.refmodIndex),rows=refmodRows(prefix).map(row=>({...row}));if(!rows[index])return;const value=field==='enabled'?event.target.checked:field==='description'?event.target.value:Number(event.target.value);if(field==='strength'&&(!Number.isFinite(value)||value<0||value>1))return event.target.reportValidity();if(field==='copies'&&(!Number.isInteger(value)||value<1||value>10))return event.target.reportValidity();rows[index][field]=value;void refmodPersist(prefix,rows).catch(error=>refmodStatus(prefix,error.message));});
  }
  document.getElementById('pb_refmod_girl')?.addEventListener('change',()=>refmodPaintRows('pb'));
  refmodPaintRows('h3');refmodPaintRows('samimate_h3');void loadRefmods();
}
initRefmods();
