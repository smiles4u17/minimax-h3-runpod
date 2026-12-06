// MiniMax H3 MLP energy patches. Descriptions and starting strengths come from
// TenStrip's model card; no patch is enabled until the user chooses it.
const H3_POWER_PATCHES = [
  ['NSFWunlocked3_e995_r12.safetensors','NSFW Unlocked','General explicit concepts, motion and audio; noticeable prompt and visual impact at 1.0. Suggested 0.4–0.8.',0.6],
  ['animeNSFW_e995_r8.safetensors','Anime NSFW','Loose anime styling with audio and motion reinforcement for image to video. Suggested 0.7–1.0+.',0.8],
  ['ass_jiggle_e995_r13.safetensors','Ass Jiggle','Rear view thrusting, contact jiggle and audio; can look more 3D. Suggested 0.4–1.0.',0.7],
  ['breastplay_e995_r8.safetensors','Breast Play','Prompt guided hand interaction and jiggle detail. Suggested 0.4–1.0+.',0.7],
  ['cum_merge_e995_r8.safetensors','Cum Merge','Ejaculation motion and appearance reinforcement; prompt the direction and result explicitly. Suggested 1.0.',1],
  ['female_masturbation_e995_r8.safetensors','Female Masturbation','Female solo concept patch. The model card gives no specific strength guidance.',1],
  ['final_cut_e995_r6.safetensors','Final Cut','General adult motion, sound and aroused voice boost. Suggested 0.2–1.0.',0.6],
  ['lactation-minimax_h3-v1.e02850_rank6.safetensors','Lactation','Lactation concept patch. The model card gives no specific strength guidance.',1],
  ['motion_booster_v2_mlp_e995_r8.safetensors','Motion Booster V2','Overall motion slider: about −2 for slow through +2 for intense motion. Negative strengths are intentional for this patch.',1],
  ['plora_mlp_e995_r4.safetensors','Penis LoRA','Frontal underside view and anatomy helper. Suggested 0.7–1.0+.',0.8],
  ['silver_anel_warmup_mlp_e995_r8.safetensors','Anel','Anal penetration and scene reinforcement, mainly heterosexual. Suggested 0.6–1.0.',0.8],
  ['slop_bounce_e995_r8.safetensors','Slop Bounce','Slow, stylized bounce motion. Suggested 0.3–1.0+.',0.7],
  ['slop_twerk_e995_r8.safetensors','Slop Twerk','Twerking and flesh motion; stronger effects around 1.5. Suggested 0.5–2.0+.',1],
  ['smooth_slowmotion_e995_r8.safetensors','Smooth Slow Motion','Slower solo movement, modeling or dancing; also changes prompt and audio response. Suggested 0.4–1.0+.',0.7],
  ['synth_pussy_e995_r8.safetensors','Synth Pussy','Concept patch included in the repository. The model card does not give an individual description or strength range.',1],
  ['titfuck101_e995_r8.safetensors','Titfuck 101','Paizuri motion reinforcement to help keep anatomy and movement coherent. No specific strength guidance.',1],
  ['tongue_kiss_merge_e995_r8.safetensors','Tongue Kiss Merge','Erotic kissing motion and audio, guided by the prompt. Suggested 0.2–1.0.',0.6],
];
const H3_POWER_BY_NAME = new Map(H3_POWER_PATCHES.map(p => [p[0],p]));
function powerEsc(value) { return String(value).replace(/[&<>"']/g,ch=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch])); }
function powerLorasData(prefix) {
  try { const data=JSON.parse(document.getElementById(prefix+'_power_loras')?.value||'[]'); return Array.isArray(data)?data:[]; }
  catch { return []; }
}
function powerLoraBalance(prefix) { return document.getElementById(prefix+'_power_balance')?.value==='balanced'; }
function powerLoraOptions(prefix) { return {power_loras:powerLorasData(prefix),power_lora_balance:powerLoraBalance(prefix),power_lora_quantized:document.getElementById(prefix+'_power_quantized')?.value||'auto',power_lora_adaln:document.getElementById(prefix+'_power_adaln')?.value||'auto'}; }
function setPowerLoras(prefix,items,mode='manual',quantized='auto',adaln='auto') {
  const root=document.querySelector(`[data-power-prefix="${prefix}"]`); if (!root) return;
  root.querySelector(`#${prefix}_power_loras`).value=JSON.stringify(Array.isArray(items)?items:[]);
  root.querySelector(`#${prefix}_power_balance`).value=mode==='balanced'?'balanced':'manual';
  root.querySelector(`#${prefix}_power_quantized`).value=['auto','branch','merge'].includes(quantized)?quantized:'auto';
  root.querySelector(`#${prefix}_power_adaln`).value=['auto','strip','off'].includes(adaln)?adaln:'auto';
  renderPowerLoras(prefix);
}
function renderPowerLoras(prefix) {
  const root=document.querySelector(`[data-power-prefix="${prefix}"]`); if (!root) return;
  const rows=powerLorasData(prefix), map=new Map(rows.map(r=>[r.name,r]));
  const list=root.querySelector('.h3PowerRows');
  const extras=rows.filter(row=>!H3_POWER_BY_NAME.has(row.name)).map(row=>[row.name,row.name.replace(/^.*\//,'').replace(/\.safetensors$/i,''),'Custom LoRA moved from the original loader.',1]);
  list.innerHTML=[...H3_POWER_PATCHES,...extras].map(([name,label,description,starting])=>{
    const row=map.get(name)||{name,enabled:false,strength:starting};
    const min=name.startsWith('motion_booster')?'-2':'0';
    const detail=description.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
    return `<div class="h3PowerRow${row.enabled?' isOn':''}" data-power-name="${powerEsc(name)}"><label class="loraToggle"><input type="checkbox" role="switch" aria-label="Enable ${powerEsc(label)}" ${row.enabled?'checked':''}> <span class="h3PowerName">${powerEsc(label)}</span></label><button type="button" class="h3PowerHelp" title="${detail}" aria-label="About ${powerEsc(label)}" aria-expanded="false">?</button><input type="number" aria-label="${powerEsc(label)} strength" min="${min}" max="2" step="0.05" value="${Number(row.strength)}"><button type="button" class="h3PowerMove" data-move-original="${powerEsc(name)}">Move to Original</button><small>${powerEsc(name)}</small><p class="h3PowerDescription" hidden>${detail}</p></div>`;
  }).join('');
  const count=rows.filter(r=>r.enabled).length;
  root.querySelector('.h3PowerCount').textContent=`${count} enabled · ${rows.length} configured`;
  root.querySelector('.h3PowerMode').textContent=powerLoraBalance(prefix)?'Balanced at render time; manual strengths are kept for restore.':'Manual strengths';
  root.querySelector('[data-power-mode="balanced"]').classList.toggle('selected',powerLoraBalance(prefix));
  root.querySelector('[data-power-mode="manual"]').classList.toggle('selected',!powerLoraBalance(prefix));
}
function powerLoraChanged(prefix) { if(prefix==='h3') window.persistSettingsSoon?.(); else window.pbSaveGeneration?.(); }
function moveLoraToPower(prefix,index) {
  const field=document.getElementById(prefix+'_loras');
  let ordinary=[];try{ordinary=JSON.parse(field.value||'[]')}catch{return;}
  const item=ordinary[index];if(!item)return;
  ordinary.splice(index,1);field.value=JSON.stringify(ordinary);
  const rows=powerLorasData(prefix), existing=rows.find(row=>row.name===item.name);
  if(existing)Object.assign(existing,{enabled:item.enabled!==false,strength:Number(item.strength??1)});
  else rows.push({name:item.name,enabled:item.enabled!==false,strength:Number(item.strength??1)});
  document.getElementById(prefix+'_power_loras').value=JSON.stringify(rows);
  renderPowerLoras(prefix);
  if(prefix==='h3')window.renderH3LoraActive?.();else window.pbRenderLoras?.();
  powerLoraChanged(prefix);
}
function movePowerToOriginal(prefix,name) {
  const rows=powerLorasData(prefix),index=rows.findIndex(row=>row.name===name);
  const source=index>=0?rows[index]:{name,enabled:false,strength:H3_POWER_BY_NAME.get(name)?.[3]??1};
  if(index>=0)rows.splice(index,1);
  document.getElementById(prefix+'_power_loras').value=JSON.stringify(rows);
  const field=document.getElementById(prefix+'_loras');
  let ordinary=[];try{ordinary=JSON.parse(field.value||'[]')}catch{}
  const existing=ordinary.find(row=>row.name===name);
  if(existing)Object.assign(existing,{strength:Math.max(0,Number(source.strength??1)),enabled:source.enabled!==false});
  else ordinary.push({name,strength:Math.max(0,Number(source.strength??1)),enabled:source.enabled!==false});
  field.value=JSON.stringify(ordinary);
  renderPowerLoras(prefix);
  if(prefix==='h3')window.renderH3LoraActive?.();else window.pbRenderLoras?.();
  powerLoraChanged(prefix);
}
function initPowerLoras() {
  for(const root of document.querySelectorAll('[data-power-prefix]')) {
    const prefix=root.dataset.powerPrefix;
    root.innerHTML=`<p class="hint">MLP energy patches from TenStrip. Turn on only the patches you want. Balanced trims unusually strong patches using PowerLoraStack's measured weight energy; manual keeps your exact strengths.</p><input id="${prefix}_power_loras" type="hidden" value="[]"><input id="${prefix}_power_balance" type="hidden" value="manual"><div class="h3PowerToolbar"><button type="button" data-power-mode="balanced">⚖ Balanced</button><button type="button" data-power-mode="manual">Restore manual strengths</button><span class="h3PowerMode"></span><span class="h3PowerCount"></span></div><div class="h3PowerAdvanced"><label title="Auto branches supported quantized layers and merges the rest.">Quantized layers<select id="${prefix}_power_quantized"><option value="auto">Auto</option><option value="branch">Branch</option><option value="merge">Merge</option></select></label><label title="Auto rebases adaLN pairs between dense and curve checkpoints.">adaLN port<select id="${prefix}_power_adaln"><option value="auto">Auto</option><option value="strip">Strip mismatches</option><option value="off">Off</option></select></label></div><div class="h3PowerRows"></div><p class="h3PowerAvailability" role="status">Checking network volume…</p>`;
    root.addEventListener('click',e=>{const moved=e.target.closest('[data-move-original]');if(moved){movePowerToOriginal(prefix,moved.dataset.moveOriginal);return;}const help=e.target.closest('.h3PowerHelp');if(help){const detail=help.closest('.h3PowerRow').querySelector('.h3PowerDescription');detail.hidden=!detail.hidden;help.setAttribute('aria-expanded',String(!detail.hidden));return;}const mode=e.target.closest('[data-power-mode]');if(mode){root.querySelector(`#${prefix}_power_balance`).value=mode.dataset.powerMode;renderPowerLoras(prefix);powerLoraChanged(prefix)}});
    root.addEventListener('change',e=>{
      if(e.target.matches('select')){powerLoraChanged(prefix);return;}
      const row=e.target.closest('[data-power-name]');if(!row)return;
      const name=row.dataset.powerName, items=powerLorasData(prefix), item=items.find(x=>x.name===name)||{name,enabled:false,strength:H3_POWER_BY_NAME.get(name)?.[3]??1};
      if(e.target.type==='checkbox')item.enabled=e.target.checked;
      else {const strength=Number(e.target.value),min=name.startsWith('motion_booster')?-2:0;if(!Number.isFinite(strength)||strength<min||strength>2){e.target.reportValidity();return;}item.strength=strength;}
      if(!items.some(x=>x.name===name))items.push(item);
      root.querySelector(`#${prefix}_power_loras`).value=JSON.stringify(items);renderPowerLoras(prefix);powerLoraChanged(prefix);
    });
    renderPowerLoras(prefix);
  }
  void fetch('/api/h3/loras').then(r=>r.ok?r.json():Promise.reject(r.status)).then(data=>{const names=new Set((data.items||[]).map(x=>x.name));const present=H3_POWER_PATCHES.filter(p=>names.has(p[0])).length;for(const root of document.querySelectorAll('[data-power-prefix]'))root.querySelector('.h3PowerAvailability').textContent=`${present}/${H3_POWER_PATCHES.length} energy patches on the H3 volume`;}).catch(()=>{for(const root of document.querySelectorAll('[data-power-prefix]'))root.querySelector('.h3PowerAvailability').textContent='Volume inventory unavailable';});
}
initPowerLoras();
