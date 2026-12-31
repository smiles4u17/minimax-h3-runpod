/* Task-derived routing; legacy remains available to API clients and SAMimate. */
(() => {
  const models=document.querySelector('[data-h3-section="models"]');
  const generation=document.querySelector('[data-h3-section="generation"]');
  models.querySelector('strong').textContent='Generation & models';
  models.querySelector('small').textContent='Checkpoints, adapters, and sampling';
  models.open=true;
  generation.querySelector('strong').textContent='Runtime';
  generation.querySelector('small').textContent='Delivery, performance, and limits';
  const modelBody=models.querySelector('.h3SectionBody');
  const runtimeBody=generation.querySelector('.h3SectionBody');
  const legacyRuntimeFields=runtimeBody.querySelector('.fields');
  const panel=document.createElement('div');panel.id='h3_variant_controls';panel.className='';
  panel.innerHTML=`<h3>Output</h3><p id="h3_variant_notice" class="hint"></p><fieldset class="fields" style="border:0;padding:0;margin:0;min-width:0">
    <label title="Use percentage keyframes instead of independent Ref2V references."><input type="checkbox" role="switch" id="h3_use_multi_image"> Use Multi IMG (percentage keyframes)</label>
    <label title="Use the Larry adapter and dedicated sampler. Turn off for LightX2V."><input type="checkbox" role="switch" id="h3_use_larry"> Larry Turbo (off = LightX2V)</label>
    <label title="Upscale the latent and run a second sampling pass before decoding."><input type="checkbox" role="switch" id="h3_latent_upscale" checked> Use latent upscale</label>
    <label title="Apply RTX video upscaling to the decoded output."><input type="checkbox" role="switch" id="h3_rtx_upscale" checked> RTX upscale</label>
    <label title="RTX output long edge in pixels. The other edge follows the generation aspect ratio; 1920 gives 1920×1080 for 16:9.">RTX output long edge (px)<input id="h3_rtx_long_edge" type="number" min="256" max="4096" step="8" value="1920"></label>
    <label title="Export a separate PNG from the final video frames."><input type="checkbox" role="switch" id="h3_save_last_frame" checked> Save final frame as PNG</label>
    <label title="Save stills from the first pass, learned upscale, and pre-RTX output."><input type="checkbox" role="switch" id="h3_diagnostic_frames"> Save first-pass, learned-upscale and pre-RTX diagnostic frames</label>
    <label>FINAL SIZE (MP)<input id="h3_final_megapixels" type="number" min="0.2" max="2" step="0.1" value="1"></label>
    <label>Reference video detail<select id="h3_reference_resolution"><option value="generation">Match first-pass size</option></select></label>
    <label class="h3Switch"><input id="h3_pass1_split_enabled" type="checkbox" role="switch"> Split first-pass sigmas</label>
    <label title="Number of steps before the split. Turn off the split to use the complete schedule.">First-pass steps before split<input id="h3_pass1_split" type="number" min="1" step="1" value="3"></label>
    <label>Second-pass schedule<select id="h3_second_pass_schedule"><option value="sigmas" selected>Existing sigma schedule</option><option value="basic">BasicScheduler after latent upscale</option></select></label>
    <label>Refinement steps<select id="h3_second_pass_sigma"><option value="1" selected>3 steps</option><option value="2">4 steps</option><option value="3">5 steps</option><option value="4">Use remaining first-pass steps</option><option value="5">8 steps</option><option value="6">Custom steps and starting sigma</option><option value="7">Custom sigma list</option></select></label>
    <label>Refinement steps<input id="h3_refine_steps" type="number" min="1" max="1000" step="1" value="4"></label>
    <label>Starting sigma<input id="h3_refine_start_sigma" type="number" min="0.000001" max="1" step="any" value="0.45"></label>
    <label title="Enter a strictly decreasing list from at most 1 to 0. The step count is one fewer than the number of values.">Custom sigmas<input id="h3_refine_sigmas" type="text" value="0.45, 0.3, 0.15, 0"></label>
    <label>Second-pass scheduler<select id="h3_second_pass_scheduler"><option value="linear_quadratic" selected>Linear Quadratic</option><option value="simple">Simple</option><option value="beta">Beta</option><option value="normal">Normal</option><option value="sgm_uniform">SGM Uniform</option><option value="karras">Karras</option><option value="exponential">Exponential</option><option value="ddim_uniform">DDIM Uniform</option><option value="kl_optimal">KL Optimal</option></select></label>
    <label>Second-pass steps<input id="h3_second_pass_steps" type="number" min="1" max="1000" step="1" value="3"></label>
    <label>Second-pass denoise<input id="h3_second_pass_denoise" type="number" min="0.001" max="1" step="any" value="0.3"></label>
    <label>Latent upscale model<select id="h3_latent_upscale_model">
      <option value="minimax_h3_latent_upscaler_3d_bf16.safetensors">Original BF16 (legacy checkpoint)</option>
      <option value="minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors">v1 BF16 — 691 MB</option>
      <option value="minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors">v1 FP16 — 691 MB</option>
      <option value="minimax_h3_latent_upscaler_3d_conv_v1_fp32.pth">v1 FP32 — 1.38 GB</option>
    </select><small>Native H3 upscaler; same checkpoints on the RunPod volume. ComfyUI chooses inference precision automatically.</small></label>
    </fieldset>`;
  modelBody.appendChild(panel);
  const photos=document.createElement('details');photos.id='h3_variant_photos';photos.className='hidden h3MediaSection';photos.open=true;
  photos.innerHTML='<summary>Photo references <span class="h3Limit">Ref2V up to 9</span></summary><p class="hint">Leave unused photo slots and their percentages empty. Photos 3 and 4 in FFLF require Use Multi IMG. Leave Use Multi IMG off for nine Ref2V references. Ref2V supports up to 9 independent reference images, alongside the video/audio references below. Prompt tags follow the filled images in order: &lt;Picture 1&gt; through &lt;Picture 9&gt;.</p><div class="fields">'+Array.from({length:9},(_,i)=>`<div class="variantPhoto"><label>Photo ${i+1}<input id="h3_photo${i+1}" placeholder="Local image path"></label><button type="button" data-photo="${i+1}">Choose image</button><input type="file" id="h3_photo_file${i+1}" accept="image/*" hidden><label>Keyframe percentage<input id="h3_keyframe${i+1}" placeholder="${i===0?'0%':i===1?'100%':'Leave empty if unused'}"></label></div>`).join('')+'</div>';
  $('h3_task').closest('.cardTitleRow').after(photos);
  for(let i=1;i<=9;i++){
    const path=$('h3_photo'+i),card=path.closest('.variantPhoto'),picker=$('h3_photo_file'+i);
    const preview=document.createElement('img');preview.className='variantPhotoPreview h3PreviewArea hidden';preview.alt='Photo '+i;preview.draggable=false;card.appendChild(preview);
    const refresh=async()=>{const saved=path.value.trim();preview.classList.toggle('hidden',!saved);if(!saved){preview.removeAttribute('src');return}try{const url=await previewUrlForPath(saved);if(path.value.trim()===saved)preview.src=url}catch(e){log('Photo preview: '+e.message)}};
    path.addEventListener('change',()=>{if(!path.value.trim())set('h3_keyframe'+i,'');void refresh();persistSettingsSoon()});
    card.querySelector('[data-photo]').onclick=()=>picker.click();
    const upload=async file=>{if(!file)return;if(file.type&&!file.type.startsWith('image/')){log('Choose an image for Photo '+i);return}try{await uploadFileToTarget(file,path.id,'image');await refresh()}catch(e){log('Photo upload: '+e.message)}};
    picker.onchange=async()=>{await upload(picker.files[0]);picker.value=''};
    bindMediaDrop(card,upload);
    const clear=document.createElement('button');clear.type='button';clear.textContent='Clear';clear.onclick=()=>{path.value='';set('h3_keyframe'+i,'');void refresh();persistSettingsSoon()};picker.after(clear);
    path.refreshPreview=refresh;
  }
  function variant(){return val('h3_task')==='fl2v'?'fflf_20260920':val('h3_task')==='r2v'?'ref2v_20260920':'legacy'}
  function isNew(){return variant()!=='legacy'}
  const taskUI=updateH3TaskUI;
  window.updateH3TaskUI=()=>{taskUI();if(isNew())$('h3_fl2v_inputs').classList.add('hidden')};
  function sync(change=false){
    const active=isNew(),fflf=variant().startsWith('fflf');
    photos.classList.toggle('hidden',!active);
    const independentRefs = !fflf && !chk('h3_use_multi_image');
    for(let i=1;i<=9;i++){
      $('h3_photo'+i).closest('.variantPhoto').classList.toggle('hidden',i>4&&!independentRefs);
      $('h3_keyframe'+i).closest('label').classList.toggle('hidden',independentRefs);
    }
    updateH3TaskUI();
    $('h3_reference_grid').classList.toggle('hidden',active);
    for(const el of [$('h3_reference_grid').previousElementSibling,$('h3_reference_grid').previousElementSibling.previousElementSibling,document.querySelector('.h3SubjectBookBar')])el?.classList.toggle('hidden',active);
    if(change&&chk('h3_turbo_enabled'))selectH3TurboFamily(chk('h3_use_larry')?'larry':'lightx2v');
    set('h3_turbo_family',chk('h3_use_larry')?'larry':'lightx2v');
    if(chk('h3_turbo_enabled')&&chk('h3_use_larry'))set('h3_sampler','h3_turbo');
    if(!chk('h3_use_larry')&&val('h3_sampler')==='h3_turbo')set('h3_sampler','euler');
    updateH3TurboUI(false);
    syncRuntime();
    $('h3_use_larry').disabled=!chk('h3_turbo_enabled');
    $('h3_sampler').disabled=chk('h3_turbo_enabled')&&chk('h3_use_larry');
    $('h3_use_multi_image').disabled=!active;
    const refine=chk('h3_latent_upscale');
    for(const id of ['h3_final_megapixels','h3_latent_upscale_model'])$(id).disabled=!refine;
    syncH3RefinementControls('h3',refine);
    const firstPass=refine&&chk('h3_pass1_split_enabled') ? val('h3_pass1_split') : val('h3_steps');
    $('h3_variant_notice').textContent=`First pass: ${firstPass} steps.${refine?' Latent upscale to '+val('h3_final_megapixels')+' MP, then '+(val('h3_second_pass_schedule')==='basic'?`${val('h3_second_pass_scheduler')} BasicScheduler, ${val('h3_second_pass_steps')} steps at denoise ${val('h3_second_pass_denoise')}`:$('h3_second_pass_sigma').selectedOptions[0]?.textContent.toLowerCase())+'.':''}${chk('h3_rtx_upscale')?' RTX ULTRA.':''}`;
  }
  $('h3_task').addEventListener('change',()=>{sync(true);persistSettingsSoon()});
  $('h3_use_larry').onchange=()=>{selectH3TurboFamily(chk('h3_use_larry')?'larry':'lightx2v');sync();persistSettingsSoon()};
  for(const id of ['h3_turbo_enabled','h3_latent_upscale','h3_rtx_upscale','h3_use_multi_image'])$(id).onchange=()=>{sync();persistSettingsSoon()};
  for(const field of H3_REFINEMENT_FIELDS)$('h3_'+field).onchange=()=>{sync();persistSettingsSoon()};
  $('h3_reference_resolution').onchange=()=>persistSettingsSoon();
  $('h3_save_last_frame').onchange=()=>persistSettingsSoon();
  $('h3_diagnostic_frames').onchange=()=>persistSettingsSoon();
  for(const id of ['h3_steps','h3_megapixels','h3_final_megapixels','h3_sampler','h3_scheduler'])$(id).addEventListener('change',()=>sync());
  function group(parent,title,ids,collapsible=true){
    const section=document.createElement(collapsible?'details':'section');
    section.className=collapsible?'h3ControlGroup h3ModelGroup':'h3ControlGroup';
    const heading=document.createElement(collapsible?'summary':'h3');
    heading.textContent=title;
    if(collapsible){
      const slug=title.toLowerCase().replace(/[^a-z0-9]+/g,'-');
      section.id='h3-group-'+slug;
      section.dataset.layoutDetails='';
      section.dataset.layoutSubsection='';
      section.open=parent!==panel||localStorage.getItem('h3-model-group-'+slug)!=='closed';
    }
    const fields=document.createElement('div');fields.className='fields h3PairedFields';
    section.append(heading,fields);
    for(const id of ids){const field=$(id);if(field?.closest('label'))fields.appendChild(field.closest('label'))}
    parent.appendChild(section);
    return fields;
  }
  const nativeVae=$('h3_video_vae');
  const decoder=$('h3_video_decoder');
  const decoderLabel=document.createElement('label');
  decoderLabel.title='The selected VAE handles video reference encoding and every video decode pass.';
  decoderLabel.textContent='Video VAE';
  const choice=document.createElement('select');choice.id='h3_video_vae_choice';
  decoderLabel.append(choice);
  nativeVae.closest('label').before(decoderLabel);
  modelBody.appendChild(decoder.closest('label'));
  for(const field of [nativeVae,decoder,$('h3_turbo_family'),$('h3_sampling_preset')])field.closest('label').classList.add('hidden');
  window.refreshH3VideoVaeChoice=()=>{
    const selected=decoder.value==='original'?(nativeVae.value||H3_DEFAULT_VIDEO_VAE):decoder.value;
    fillH3VideoVaeChoices(choice,Array.from(nativeVae.options,option=>option.value),selected);
  };
  choice.onchange=()=>{
    const {video_decoder,video_vae}=h3VideoVaeSettings(choice.value,nativeVae.value);
    if(!Array.from(nativeVae.options).some(option=>option.value===video_vae))nativeVae.add(new Option(video_vae,video_vae));
    nativeVae.value=video_vae;
    decoder.value=video_decoder;
    persistSettingsSoon();
  };
  group(panel,'Frame size & duration',['h3_megapixels','h3_aspect_ratio','h3_duration','h3_reference_resolution']);
  const mainFields=group(panel,'Main models',['h3_fl2va_model','h3_ref2va_model','h3_text_encoder','h3_video_vae_choice','h3_audio_vae']);
  const modelStatus=$('h3_model_status').closest('.runBar');
  mainFields.after(modelStatus);
  // Keep the compatibility controls for saved presets and SAMimate's independent settings.
  const legacyModelFields=modelBody.querySelector(':scope > .fields');
  const workflowLinks=legacyModelFields.querySelector('.hint');
  if(workflowLinks)modelStatus.after(workflowLinks);
  const modelIntro=modelBody.querySelector(':scope > .hint');
  if(modelIntro)modelIntro.remove();
  $('h3_turbo_enabled').setAttribute('role','switch');
  const turboFields=group(panel,'Turbo LoRA',['h3_turbo_enabled','h3_use_larry','h3_turbo_lora','h3_turbo_strength']);
  const turboNotice=$('h3_turbo_notice');
  const oldBaseline=turboNotice.parentElement;
  turboFields.after(turboNotice);
  group(panel,'Upscale models',['h3_latent_upscale_model']);
  group(panel,'Acceleration recipe',[]).id='h3_acceleration_fields';
  group(panel,'Sampling',['h3_steps','h3_sampler','h3_scheduler','h3_shift_video','h3_shift_audio','h3_seed','h3_seed_random']);
  group(panel,'Upscale & refinement',['h3_latent_upscale','h3_rtx_upscale','h3_rtx_long_edge','h3_final_megapixels',...H3_REFINEMENT_FIELDS.map(field=>'h3_'+field),'h3_save_last_frame','h3_diagnostic_frames']);
  const sparse=$('h3_sparse_tau').closest('details');
  const performance=group(runtimeBody,'Performance',['h3_attention']);
  const contextFields=group(runtimeBody,'Context Windows',['h3_context_windows',...Object.keys(H3_CONTEXT_FIELDS).map(key=>'h3_'+key)]);
  $('h3_context_options').remove();
  contextFields.id='h3_context_options';
  const sparseFields=group(performance.parentElement,'Sparse attention',['h3_sparse_keep_percent','h3_sparse_tau','h3_sparse_start_percent','h3_sparse_end_percent','h3_sparse_trained_weights'],false);
  sparse.remove();
  function syncRuntime(){
    const mode=val('h3_attention');
    sparseFields.parentElement.classList.toggle('hidden',!['spark-attn','sol-attn','sla','vsa'].includes(mode));
    for(const [id,show] of [['h3_sparse_keep_percent',mode!=='sol-attn'],['h3_sparse_tau',mode==='sol-attn'],['h3_sparse_trained_weights',mode==='vsa']])$(id).closest('label').classList.toggle('hidden',!show);
  }
  $('h3_attention').addEventListener('change',()=>{
    if(val('h3_attention')==='spark-attn'){
      $('h3_sparse_keep_percent').value='20';
      $('h3_sparse_start_percent').value='0';
      $('h3_sparse_end_percent').value='1';
    }
    syncRuntime();persistSettingsSoon();
  });
  group(runtimeBody,'Delivery & Overrides',['h3_delivery','h3_filename_prefix','h3_advanced']);
  group(runtimeBody,'Time Limits',[]).id='h3_time_limit_fields';
  legacyRuntimeFields.remove();
  const oldAdvanced=document.querySelector('#h3 .h3InlineDetails');
  if(oldAdvanced&&!oldAdvanced.querySelector('textarea'))oldAdvanced.remove();
  for(const input of document.querySelectorAll('#h3 .h3SectionBody input[type="checkbox"]')){
    input.setAttribute('role','switch');
    input.closest('label')?.classList.add('h3Switch');
  }
  document.querySelector('[onclick="applyH3CleanBaseline()"]')?.remove();
  oldBaseline.remove();
  $('h3_latent_upscale_model').onchange=()=>persistSettingsSoon();
  photos.querySelector('summary').after($('h3_use_multi_image').closest('label'));
  $('h3_use_multi_image').closest('label').classList.add('h3Switch');
  panel.querySelector('fieldset').remove();panel.querySelector('h3').remove();
  modelBody.appendChild($('h3_quality_notice'));
  const tips={
    h3_second_pass_sigma:'Choose a fixed refinement schedule or use the sigmas remaining after the first pass.',
    h3_final_megapixels:'Latent resolution in megapixels after the learned upscale, before RTX.',
    h3_latent_upscale_model:'Checkpoint for the learned latent upscale before refinement.',
    h3_reference_resolution:'Match video references to the generation size or preserve their original detail.',
    h3_sparse_keep_percent:'Fraction of attention blocks kept for each query, as a percentage.',
    h3_sparse_tau:'Sol-Attn threshold for choosing which attention blocks to keep.',
    h3_sparse_start_percent:'Fraction of the sampling schedule at which sparse attention starts.',
    h3_sparse_end_percent:'Fraction of the sampling schedule at which sparse attention ends.',
    h3_sparse_trained_weights:'Confirm the checkpoint and adapter match the selected VSA attention method.',
    h3_filename_prefix:'Prefix used to name generated files.',
  };
  for(const [id,description] of Object.entries(tips))$(id).closest('label').title=description;
  for(const section of [modelBody,runtimeBody])section.addEventListener('change',persistSettingsSoon);
  runtimeBody.id='h3_runtime_body';
  refreshH3VideoVaeChoice();
  const original=h3Settings;
  window.h3Settings=()=>{const legacy=original();const settings={...legacy,legacy_inputs:{first_frame_path:legacy.first_frame_path,last_frame_path:legacy.last_frame_path,reference_paths:legacy.reference_paths,reference_subjects:legacy.reference_subjects},workflow_variant:variant(),use_multi_image:chk('h3_use_multi_image'),use_larry:chk('h3_use_larry'),latent_upscale:chk('h3_latent_upscale'),rtx_upscale:chk('h3_rtx_upscale'),rtx_long_edge:Number(val('h3_rtx_long_edge')||1920),final_megapixels:Number(val('h3_final_megapixels')),...h3RefinementSettings('h3'),latent_upscale_model:val('h3_latent_upscale_model'),latent_upscale_precision:'auto',photo_paths:Array.from({length:variant()==='ref2v_20260920'&&!chk('h3_use_multi_image')?9:4},(_,i)=>val('h3_photo'+(i+1)).trim()),keyframe_positions:Array.from({length:4},(_,i)=>val('h3_keyframe'+(i+1)).trim())};
    if(isNew()){settings.task=settings.workflow_variant==='fflf_20260920'?'fl2v':'r2v';settings.first_frame_path=settings.use_multi_image?settings.photo_paths.find(Boolean)||'':settings.photo_paths[0];settings.last_frame_path=settings.photo_paths[1];settings.reference_paths=settings.photo_paths.filter(Boolean);settings.turbo_enabled=!!chk('h3_turbo_enabled');settings.sampling_preset='custom';settings.pdd_enabled=false;settings.turbo_family=settings.use_larry?'larry':'lightx2v'}
    settings.reference_resolution=val('h3_reference_resolution')||'generation';
    settings.save_last_frame=chk('h3_save_last_frame');
    settings.diagnostic_frames=chk('h3_diagnostic_frames');
    return settings;
  };
  const apply=applyH3Settings;
  window.applyH3Settings=(h3={},storage={})=>{
    apply({...h3,...(h3.legacy_inputs||{})},storage);
    setChk('h3_save_last_frame',h3.save_last_frame??(h3.workflow_variant!=='legacy'&&h3.task!=='t2v'));
    setChk('h3_diagnostic_frames',h3.diagnostic_frames===true);
    set('h3_reference_resolution',h3.reference_resolution||'generation');
    if(h3.latent_upscale_model&&!Array.from($('h3_latent_upscale_model').options).some(o=>o.value===h3.latent_upscale_model)){
      const option=document.createElement('option');option.value=h3.latent_upscale_model;option.textContent=h3.latent_upscale_model;$('h3_latent_upscale_model').appendChild(option);
    }
    setChk('h3_pass1_split_enabled',h3.pass1_split_enabled??(h3.second_pass_schedule!=='basic'&&h3.task!=='t2v'&&(Number(h3.second_pass_sigma)===4||h3.turbo_enabled!==false)));
    for(const [name,defaultValue] of Object.entries({use_multi_image:false,use_larry:(h3.turbo_family==='larry'||(!h3.turbo_family&&h3.sampler==='h3_turbo')),latent_upscale:h3.task!=='t2v',rtx_upscale:h3.task!=='t2v'}))setChk('h3_'+name,(h3.task==='t2v'&&h3.pass1_split_enabled===undefined&&['latent_upscale','rtx_upscale'].includes(name))?false:(h3[name]??defaultValue));
    for(const [name,defaultValue] of Object.entries({final_megapixels:1,rtx_long_edge:1920,pass1_split:val('h3_task')==='r2v'?6:3,second_pass_schedule:'sigmas',second_pass_sigma:1,refine_steps:4,refine_start_sigma:.45,refine_sigmas:'0.45, 0.3, 0.15, 0',second_pass_scheduler:'linear_quadratic',second_pass_steps:3,second_pass_denoise:.3,latent_upscale_model:'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors'}))set('h3_'+name,h3[name]??defaultValue);
    const paths=h3.photo_paths||(h3.task==='r2v'?h3.reference_paths:[h3.first_frame_path,h3.last_frame_path])||[];
    for(let i=1;i<=9;i++){set('h3_photo'+i,paths[i-1]||'');set('h3_keyframe'+i,(h3.keyframe_positions||[])[i-1]||'');void $('h3_photo'+i).refreshPreview()}
    if(h3.video_vae&&!Array.from(nativeVae.options).some(option=>option.value===h3.video_vae))nativeVae.add(new Option(h3.video_vae,h3.video_vae));
    if(h3.video_vae)nativeVae.value=h3.video_vae;
    refreshH3VideoVaeChoice();
    syncRuntime();
    sync();
  };
  window.addEventListener('console-ready',()=>{applyH3Settings(SETTINGS.h3||{},SETTINGS.h3_storage||{});sync()},{once:true});
})();
