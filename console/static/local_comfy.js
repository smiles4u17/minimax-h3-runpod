/* Separate model profile for direct ComfyUI generation. */
const LOCAL_COMFY_FIELDS=['fl2va_model','ref2va_model','text_encoder','video_vae','audio_vae','decoder_vae','turbo_lora','latent_upscale_model','clip_projection'];
function gatherLocalComfySettings(){
  return {generation_target:document.querySelector('[data-generation-target]')?.value||'runpod',local_comfy:{url:val('local_comfy_url').trim()||'http://127.0.0.1:8188',low_vram:chk('local_comfy_low_vram'),models:Object.fromEntries(LOCAL_COMFY_FIELDS.map(key=>[key,val('local_comfy_'+key).trim()]))}};
}
function applyLocalComfySettings(settings){
  const config=settings.local_comfy||{};
  syncGenerationTarget(settings.generation_target||'runpod');
  set('local_comfy_url',config.url||'http://127.0.0.1:8188');
  setChk('local_comfy_low_vram',config.low_vram!==false);
  for(const key of LOCAL_COMFY_FIELDS)set('local_comfy_'+key,config.models?.[key]||'');
}
function syncGenerationTarget(target){
  globalThis.syncBatchTarget?.(target);
  document.querySelectorAll('[data-generation-target]').forEach(el=>el.value=target);
  for(const id of ['h3_local_target','pb_local_target']){
    const toggle=document.getElementById(id);
    if(toggle)toggle.checked=target==='local';
  }
  globalThis.updateH3VideoOutputAudioOptions?.();
}
function setGenerationTarget(target){
  syncGenerationTarget(target);
  persistSettingsSoon();
  log('Generation destination: '+(target==='local'?'Local ComfyUI':'RunPod'));
}
document.querySelectorAll('[data-generation-target]').forEach(el=>el.addEventListener('change',()=>setGenerationTarget(el.value)));
for(const id of ['local_comfy_url','local_comfy_low_vram',...LOCAL_COMFY_FIELDS.map(key=>'local_comfy_'+key)])document.getElementById(id)?.addEventListener('change',()=>persistSettingsSoon());
async function checkLocalComfy(){
  const status=document.getElementById('local_comfy_status');
  status.textContent=' Connecting...';
  try{
    const result=await api('/api/local-comfy/check',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(gatherLocalComfySettings())});
    for(const [key,names] of Object.entries(result.models||{})){
      const list=document.getElementById('local_models_'+key);if(!list)continue;
      list.replaceChildren(...names.map(name=>{const option=document.createElement('option');option.value=name;return option}));
    }
    status.textContent=` Connected: ${result.node_count} node types. Local model choices loaded.`;
  }catch(error){status.textContent=' '+error.message;}
}
