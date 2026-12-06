const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const root = path.resolve(__dirname, '..');
const catalog = JSON.parse(fs.readFileSync(path.join(root, 'h3_sampling.json'), 'utf8'));
const source = fs.readFileSync(path.join(root, 'static', 'prompt_book.js'), 'utf8');

function select(initial) {
  let current = initial;
  return {
    tagName: 'SELECT',
    options: [{value: initial}],
    get value() { return current; },
    set value(value) { current = value; },
    set innerHTML(html) {
      this.options = [...html.matchAll(/<option value="([^"]*)"/g)].map(match => ({value: match[1]}));
      current = this.options[0]?.value || '';
    },
    add(option) { this.options.push(option); },
    replaceChildren(...options) { this.options = options; current = options[0]?.value || ''; },
  };
}

const elements = {
  pb_latent_upscale_model: select('minimax_h3_latent_upscaler_3d_bf16.safetensors'),
  pb_latent_upscale_precision: select('bf16'),
  pb_sampler: select('euler'), pb_scheduler: select('simple'),
  pb_model: select('10Eros_Max_h3_TURBO-hybrid_beta5.safetensors'),
  pb_text_encoder: select(''), pb_video_vae_choice: select('sol_int8'), pb_audio_vae: select(''),
  pb_aspect_ratio: select('9:16 (Portrait Widescreen)'),
  pb_h3_settings_summary: {textContent: ''},
};
const values = {
  pb_steps: '20', pb_pass1_split: '14', pb_second_pass_sigma: '5',
  pb_megapixels: '0.2', pb_final_megapixels: '1.0',
  pb_seed: '42', pb_attention: 'sage', pb_cache_threshold: '0.18',
  pb_loras: '[]',
};
const checked = {pb_latent_upscale: true, pb_seed_random: false};
const context = {
  localStorage: {getItem(){return this.saved||null},setItem(key,value){this.saved=value}},
  document: {readyState: 'loading', addEventListener() {}},
  $: id => elements[id] || (id in checked ? {checked: checked[id], closest: () => null} : undefined),
  val: id => values[id] ?? elements[id]?.value ?? '',
  set: (id, value) => { if(elements[id]) elements[id].value=String(value); else values[id] = String(value); },
  setChk: (id, value) => { checked[id] = value; },
  chk: id => !!checked[id],
  payloadSettings: () => ({}),
  h3ContextSettings: () => ({context_length:107, context_overlap:22}),
  alert: message => { throw new Error(message); },
  api: async route => route === '/api/h3/sampling'
    ? catalog
    : {categories: {ref2va: ['selected-ref2v.safetensors'], text_encoders: ['encoder.safetensors'],
      video_vaes: ['video-vae.safetensors'], audio_vaes: ['audio-vae.safetensors']}},
  Option: function Option(label, value) { this.label = label; this.value = value; },
  log: message => { throw new Error(message); },
  h3Settings: () => { throw new Error('Prompt Book must not read the H3 tab'); },
};
vm.createContext(context);
const app=fs.readFileSync(path.join(root,'static','app.js'),'utf8');
vm.runInContext(app.slice(app.indexOf('const H3_DEFAULT_VIDEO_VAE'),app.indexOf('const H3_REFINEMENT_FIELDS')),context);
vm.runInContext(app.slice(app.indexOf('const H3_REFINEMENT_FIELDS'),app.indexOf('function h3ContextSettings')),context);
vm.runInContext(source, context);

(async () => {
  vm.runInContext('PB.aspectTouched=true; pbSaveGeneration()', context);
  elements.pb_aspect_ratio.value='16:9 (Widescreen)';
  vm.runInContext('PB.aspectTouched=false; pbRestoreGeneration()', context);
  assert.equal(elements.pb_aspect_ratio.value,'9:16 (Portrait Widescreen)');
  assert.equal(vm.runInContext('PB.aspectTouched',context),true,'Explicit ratio stays locked after reload');
  context.document.querySelector = () => null;
  context.CSS = {escape: value => value};
  vm.runInContext("pbRenderScenes=()=>{}; pbLoadPreview=()=>{}; pbBake=()=>{}; PB.catalog={videos:[{id:'portrait',width:720,height:1280},{id:'landscape',width:1920,height:1080}]}; PB.video='portrait'; PB.aspectSceneId='portrait';", context);
  elements.pb_aspect_ratio.value = '4:3 (Standard)';
  vm.runInContext('pbSaveGeneration(); PB.aspectTouched=false; PB.aspectSceneId=""; pbRestoreGeneration(); pbPickScene("portrait")', context);
  assert.equal(elements.pb_aspect_ratio.value, '4:3 (Standard)', 'A manual choice survives reload for its video');
  vm.runInContext('pbPickScene("landscape")', context);
  assert.equal(elements.pb_aspect_ratio.value, '16:9 (Widescreen)', 'A different video selects its own aspect');
  assert.equal(vm.runInContext('PB.aspectTouched', context), false, 'A new video clears the old manual lock');
  vm.runInContext('pbPickScene("portrait")', context);
  assert.equal(elements.pb_aspect_ratio.value, '9:16 (Portrait Widescreen)', 'Returning to the old video detects its aspect');
  vm.runInContext('PB.aspectTouched=true; PB.aspectSceneId=""; pbSaveGeneration(); pbPickScene("landscape")', context);
  assert.equal(elements.pb_aspect_ratio.value, '16:9 (Widescreen)', 'Legacy saved manual settings cannot lock every video');
  await vm.runInContext('pbLoadGenerationOptions()', context);
  assert.deepEqual(elements.pb_sampler.options.map(option => option.value),
    catalog.samplers.filter(name => name !== 'h3_turbo'));
  assert.deepEqual(elements.pb_scheduler.options.map(option => option.value), catalog.schedulers);
  assert.deepEqual(elements.pb_model.options.map(option => option.value),
    ['10Eros_Max_h3_TURBO-hybrid_beta5.safetensors', 'selected-ref2v.safetensors']);
  for (const [field, name] of Object.entries({text_encoder:'encoder', audio_vae:'audio-vae'})) {
    const element = elements['pb_' + field];
    assert(element.options.some(option => option.value === name + '.safetensors'));
    assert(!element.options.some(option => !option.value));
    element.value = name + '.safetensors';
  }
  assert.deepEqual(elements.pb_video_vae_choice.options.map(option => option.value),
    ['sol_int8', 'sol_fp16', 'minimax_h3_video_vae_fp16.safetensors', 'video-vae.safetensors']);
  elements.pb_video_vae_choice.value = 'video-vae.safetensors';
  assert.equal(vm.runInContext('pbGenerationSettings()', context).video_decoder, 'original');
  elements.pb_video_vae_choice.value = 'sol_fp16';
  const sol = vm.runInContext('pbGenerationSettings()', context);
  assert.equal(sol.video_decoder, 'sol_fp16');
  assert.equal(sol.video_vae, 'video-vae.safetensors', 'Sol keeps the stored reference encoder');
  elements.pb_video_vae_choice.value = 'video-vae.safetensors';
  elements.pb_latent_upscale_model.value = 'minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors';
  vm.runInContext('pbSaveGeneration()', context);
  elements.pb_latent_upscale_model.value = 'reset';
  vm.runInContext('pbRestoreGeneration()', context);
  assert.equal(elements.pb_latent_upscale_model.value, 'minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors');
  elements.pb_sampler.value = 'res_multistep';
  elements.pb_scheduler.value = 'karras';
  const generation = vm.runInContext('pbGenerationSettings()', context);
  assert.equal(generation.latent_upscale_model, 'minimax_h3_latent_upscaler_3d_conv_v1_fp16.safetensors');
  assert.equal(generation.latent_upscale_precision, 'auto');
  assert.equal(generation.sampler, 'res_multistep');
  assert.equal(generation.context_length, 107);
  assert.equal(generation.context_overlap, 22);
  assert.equal(generation.scheduler, 'karras');
  assert.equal(generation.steps, 20);
  assert.equal(generation.pass1_split, 14, 'Keep the stored split point even when the switch is off');
  assert.equal(generation.pass1_split_enabled, false);
  assert.equal(generation.second_pass_sigma, 5);
  assert.equal(generation.reference_resolution, 'generation');
  values.pb_reference_resolution = 'original';
  assert.equal(vm.runInContext('pbGenerationSettings()', context).reference_resolution, 'original');
  assert.equal(generation.seed, 42);
  checked.pb_seed_random = true;
  assert.equal(vm.runInContext('pbGenerationSettings()', context).seed, -1);
  checked.pb_seed_random = false;
  values.pb_seed = '';
  const blankSeed = vm.runInContext('pbGenerationSettings()', context);
  assert.equal(blankSeed.seed, -1);
  assert.equal(blankSeed.seed_random, true);
  values.pb_seed = '42';
  values.pb_second_pass_sigma = '4';
  assert.throws(() => vm.runInContext('pbGenerationSettings()', context), /enabled first-pass split/);
  checked.pb_pass1_split_enabled=true;
  assert.equal(vm.runInContext('pbGenerationSettings()', context).pass1_split, 14,
    'Explicit remaining sigmas retain the user split');
  values.pb_second_pass_sigma = '5';
  assert.equal(elements.pb_h3_settings_summary.textContent.includes('separate Turbo off'), true);
  Object.assign(values, {pb_duration: '15', pb_video_start: '145', pb_video_end: '147',
    pb_start: '145', pb_prompt: 'A neutral reference test.'});
  vm.runInContext("PB.subject = 'neutral'; PB.video = 'neutral'; PB.catalog = {videos: [{id: 'neutral', duration_sec: 200}]};", context);
  let sent;
  context.submitRun = async (route, payload) => { sent = payload; };
  await vm.runInContext('runPromptBook()', context);
  assert.equal(sent.duration, 2, 'Submission must read the visible trim rather than stale duration');
  assert.equal(sent.trim_start, '145');
  assert.equal(sent.trim_end, '147');
  assert.equal(sent.reference_resolution, 'original');
  assert.equal(sent.latent_upscale_model, generation.latent_upscale_model);
  assert.equal(sent.latent_upscale_precision, 'auto');
  assert.equal(sent.video_vae, 'video-vae.safetensors');
  assert.equal(sent.video_decoder, 'original');
  const preset = vm.runInContext('pbCaptureGenerationSettings()', context);
  assert.equal(preset.text_encoder, 'encoder.safetensors');
  assert.equal(preset.audio_vae, 'audio-vae.safetensors');
  assert.equal(preset.prompt, undefined);
  assert.equal(preset.video_start, undefined);
  elements.pb_audio_vae.value = '';
  context.savedPreset = preset;
  vm.runInContext('pbApplyGenerationSettings(savedPreset)', context);
  assert.equal(elements.pb_audio_vae.value, 'audio-vae.safetensors');
  assert.equal(values.pb_prompt, 'A neutral reference test.');
  vm.runInContext("pbApplyGenerationSettings({...savedPreset, video_decoder:'sol_fp16',audio_vae:'',text_encoder:''})", context);
  assert.equal(elements.pb_video_vae_choice.value, 'sol_fp16');
  assert.equal(elements.pb_text_encoder.value, 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors');
  assert.equal(elements.pb_audio_vae.value, 'minimax_h3_audio_vae_fp32.safetensors');
  for (const duration of [20, 30, 60]) {
    Object.assign(values, {pb_duration: String(duration), pb_video_start: '10',
      pb_video_end: String(10 + duration), pb_start: '10'});
    await vm.runInContext('runPromptBook()', context);
    assert.equal(sent.duration, duration, 'Send-time trim sync must preserve long durations');
    assert.equal(sent.trim_start, '10');
    assert.equal(sent.trim_end, String(10 + duration));
  }
  Object.assign(values, {pb_video_start: '145', pb_start: '145'});
  values.pb_video_end = '145';
  sent = null;
  await assert.rejects(vm.runInContext('runPromptBook()', context), /Trim end must be after/);
  assert.equal(sent, null);
  process.stdout.write(`Prompt Book UI: ${elements.pb_sampler.options.length} samplers, ${elements.pb_scheduler.options.length} schedulers; independent controls OK\n`);
})().catch(error => { console.error(error); process.exitCode = 1; });
