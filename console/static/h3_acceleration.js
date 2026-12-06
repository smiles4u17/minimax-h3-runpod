/* Explicit presets. Loading this file never changes the user's LCM/custom setup. */
(() => {
  const snapshots = {};
  try { Object.assign(snapshots, JSON.parse(localStorage.getItem('h3-acceleration-custom-settings-v1') || '{}')); } catch {}
  const saveSnapshots = () => { try { localStorage.setItem('h3-acceleration-custom-settings-v1', JSON.stringify(snapshots)); } catch {} };
  const mode = prefix => val(prefix + '_acceleration_recipe') || 'custom';
  const wrap = (name, prefix) => {
    const original = window[name];
    window[name] = (...args) => ({...original(...args), acceleration_recipe: mode(prefix)});
  };
  wrap('h3Settings', 'h3'); wrap('pbGenerationSettings', 'pb');
  const applySaved = window.applyH3Settings;
  window.applyH3Settings = (settings, ...args) => {
    const result = applySaved(settings, ...args);
    set('h3_acceleration_recipe', settings?.acceleration_recipe || 'custom');
    return result;
  };
  function fields(prefix) {
    const names = ['sampler','scheduler','steps','pass1_split','second_pass_sigma','attention',
      'attention_profile','cache_enabled','latent_upscale','megapixels'];
    if (prefix === 'h3') names.push('turbo_enabled','use_larry','sparse_trained_weights',
      'sparse_keep_percent','sparse_start_percent','sparse_end_percent',
      'fl2va_model','ref2va_model','loras');
    else names.push('model','loras');
    return names.map(name => prefix + '_' + name).filter(id => $(id));
  }
  function persist(prefix) {
    if (prefix === 'h3') persistSettingsSoon(); else pbSaveGeneration();
  }
  async function choose(prefix) {
    const selected = mode(prefix), status = $(prefix + '_acceleration_status');
    const task = prefix === 'pb' ? 'r2v' : val('h3_task');
    if (selected === 'sla4' && task === 'r2v') {
      set(prefix + '_acceleration_recipe', 'custom');
      status.textContent = 'This four-step SLA LoRA preset is FL2V/T2V only. For Ref2V, choose SLA in Attention workflow.';
      return;
    }
    if (selected === 'custom') {
      for (const [id, value] of Object.entries(snapshots[prefix] || {})) {
        if ($(id)?.type === 'checkbox') setChk(id, value); else set(id, value);
      }
      delete snapshots[prefix];
      saveSnapshots();
      if (prefix === 'h3') {
        $('h3_turbo_enabled')?.dispatchEvent(new Event('change', {bubbles: true}));
        renderH3LoraActive();
      }
      status.textContent = 'Custom settings restored. No acceleration preset is applied.';
      persist(prefix); return;
    }
    if (!snapshots[prefix]) snapshots[prefix] = Object.fromEntries(fields(prefix).map(id =>
      [id, $(id).type === 'checkbox' ? chk(id) : val(id)]));
    saveSnapshots();
    // Switch recipes from the saved custom settings, avoiding stacked adapters.
    for (const [id, value] of Object.entries(snapshots[prefix])) {
      if ($(id)?.type === 'checkbox') setChk(id, value); else set(id, value);
    }
    const pdd = selected === 'pdd8', steps = pdd ? 8 : 4;
    const model = task === 'r2v' ? 'minimax_h3_ref2va_pruned_int8_convrot.safetensors'
      : 'minimax_h3_fl2va_pruned_int8_convrot.safetensors';
    const modelControl = prefix === 'pb' ? 'pb_model' : task === 'r2v' ? 'h3_ref2va_model' : 'h3_fl2va_model';
    const select = $(modelControl);
    if (select && !Array.from(select.options).some(option => option.value === model)) select.add(new Option(model, model));
    set(modelControl, model);
    set(prefix + '_sampler', 'euler'); set(prefix + '_scheduler', 'simple');
    set(prefix + '_steps', steps);
    setChk(prefix + '_cache_enabled', false);
    set(prefix + '_attention', pdd ? 'auto' : 'sla');
    set(prefix + '_attention_profile', pdd ? 'auto' : 'sla');
    if (prefix === 'h3') {
      setChk('h3_turbo_enabled', false); setChk('h3_use_larry', false);
      setChk('h3_sparse_trained_weights', !pdd);
      if (!pdd) {
        set('h3_sparse_keep_percent', 15); set('h3_sparse_start_percent', 0); set('h3_sparse_end_percent', 1);
        const items = h3Loras();
        const name = 'H3/minimax_h3_fl2v_turbo_4step_v0.1_768p_sla_comfyui_bf16.safetensors';
        const existing = items.find(item => item.name.split('/').pop() === name.split('/').pop());
        if (existing) { existing.strength = 1; existing.enabled = true; }
        else items.push({name, strength: 1, enabled: true});
        setH3Loras(items, false);
      }
      $('h3_turbo_enabled').dispatchEvent(new Event('change', {bubbles: true}));
    }
    if (prefix === 'pb') pbUpdateGenerationControls();
    status.textContent = pdd
      ? 'PDD uses its full output heads and an 8-step Euler schedule. Its trained shifts are 12 video and 3 audio. Custom shifts are experimental. Refinement uses the dense base model.'
      : 'SLA uses the paired FL2VA model/LoRA, 15% exact blocks, and 4 Euler steps. Its default shifts are 6 video and 3 audio.';
    persist(prefix);
  }
  function install(prefix, saved) {
    const anchor = $(prefix + '_sampler');
    if (!anchor || $(prefix + '_acceleration_recipe')) return;
    const box = prefix==='h3'?$('h3_acceleration_fields'):document.createElement('div');
    if(prefix==='pb')box.className='card';
    box.innerHTML = `${prefix==='pb'?'<h4>Acceleration recipe</h4>':''}<label title="Apply the model, sampler, and step count for a supported acceleration recipe.">Recipe<select id="${prefix}_acceleration_recipe"><option value="custom">Custom — keep current sampler/model</option><option value="pdd8">PDD — full head bank, Euler 8 steps</option><option value="sla4" ${prefix === 'pb' ? 'disabled' : ''}>SLA — paired FL2V weights, Euler 4 steps</option></select></label><p id="${prefix}_acceleration_status" class="hint" role="status">Choose a recipe to apply its settings.</p>`;
    if(prefix==='pb')anchor.closest('.fields').after(box);
    set(prefix + '_acceleration_recipe', saved || 'custom');
    $(prefix + '_acceleration_recipe').onchange = () => void choose(prefix);
  }
  window.addEventListener('console-ready', () => {
    install('h3', SETTINGS.h3?.acceleration_recipe);
    let saved = {}; try { saved = JSON.parse(localStorage.getItem('prompt-book-h3-generation-v1') || '{}'); } catch {}
    install('pb', saved.acceleration_recipe);
  }, {once: true});
})();
