let PB = {catalog: null, subject: '', subjectB: '', video: '', family: '', person: '', subjectFolder: '', sceneFolder: 'inspected', dirty: false, aspectTouched: false, aspectSceneId: '', durationTouched: false, startTouched: false, syncing: false};
const PB_ASPECTS = [[1, 1, '1:1 (Square)'], [2, 3, '2:3 (Portrait Photo)'], [3, 2, '3:2 (Photo)'], [3, 4, '3:4 (Portrait Standard)'], [4, 3, '4:3 (Standard)'], [9, 16, '9:16 (Portrait Widescreen)'], [16, 9, '16:9 (Widescreen)'], [21, 9, '21:9 (Ultrawide)']];
const PB_GENERATION_STORE = 'prompt-book-h3-generation-v1';
const PB_DEFAULT_MODEL = '10Eros_Max_h3_TURBO-hybrid_beta5.safetensors';
const PB_DEFAULT_ENCODER = 'qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors';
const PB_DEFAULT_AUDIO_VAE = 'minimax_h3_audio_vae_fp32.safetensors';
const PB_GENERATION_FIELDS = ['context_windows', 'context_length', 'context_overlap', 'context_fuse_method', 'context_freenoise', 'context_split_conds', 'aspect_ratio', 'model', 'text_encoder', 'audio_vae', 'sampler', 'scheduler', 'shift_video', 'shift_audio', 'steps', ...H3_REFINEMENT_FIELDS, 'megapixels', 'latent_upscale', 'latent_upscale_model', 'final_megapixels', 'rtx_upscale', 'rtx_long_edge', 'save_last_frame', 'diagnostic_frames', 'seed_random', 'seed', 'attention', 'attention_profile', 'cache_enabled', 'cache_threshold', 'reference_resolution', 'acceleration_recipe', 'scene_audio_mode'];

function pbEsc(value) {
  return String(value || '').replace(/[&<>"']/g, (ch) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[ch]));
}

function pbChecked(id) {
  return !!$(id)?.checked;
}

function pbLoras() {
  try {
    const parsed = JSON.parse(val('pb_loras') || '[]');
    return Array.isArray(parsed) ? parsed.filter(item => item && typeof item.name === 'string') : [];
  } catch {
    return [];
  }
}

function pbRenderLoras() {
  const box = $('pb_lora_active');
  if (!box) return;
  const items = pbLoras();
  box.innerHTML = items.length
    ? items.map((item, index) => `<div class="h3LoraActiveRow"><label class="loraToggle h3Switch"><input type="checkbox" role="switch" ${item.enabled !== false ? 'checked' : ''} data-pb-lora-enabled="${index}"> On</label><span><strong>${pbEsc(item.name.split('/').pop().replace(/\.safetensors$/i, ''))}</strong><small>${pbEsc(item.name)}</small></span><label>Strength<input type="number" min="0" max="2" step="0.05" value="${Number(item.strength ?? 1)}" data-pb-lora-strength="${index}"></label><button type="button" data-pb-lora-move="${index}">Move to Power</button><button type="button" data-pb-lora-remove="${index}">Remove</button></div>`).join('')
    : '<span class="loraEmpty">No active Prompt Book LoRAs</span>';
}

async function pbLoadLoraLibrary(force = false) {
  const select = $('pb_lora_library_select');
  const status = $('pb_lora_status');
  if (!select || (select.dataset.loaded && !force)) return;
  select.dataset.loaded = '1';
  try {
    const result = await api('/api/h3/loras');
    const items = Array.isArray(result.items) ? result.items : [];
    select.innerHTML = '<option value="">Choose a LoRA from the H3 volume...</option>' + items.map(item => `<option value="${pbEsc(item.name)}">${pbEsc(item.name)}${item.size_mb ? ` (${pbEsc(item.size_mb)} MB)` : ''}</option>`).join('');
    if (status) status.textContent = `${items.length} H3 LoRA${items.length === 1 ? '' : 's'} available. Uploaded/imported LoRAs appear here after refresh.`;
  } catch (error) {
    delete select.dataset.loaded;
    if (status) status.textContent = 'H3 LoRA library unavailable: ' + error.message;
    select.innerHTML = '<option value="">LoRA library unavailable</option>';
  }
}

function pbAddLora() {
  const name = String(val('pb_lora_library_select') || '').trim();
  const strength = Number(val('pb_lora_strength') || 1);
  if (!name) return alert('Choose an H3 LoRA first.');
  if (!Number.isFinite(strength) || strength < 0 || strength > 2) return alert('LoRA strength must be between 0 and 2.');
  const items = pbLoras();
  const existing = items.find(item => item.name === name);
  if (existing) { existing.strength = strength; existing.enabled = true; }
  else items.push({name, strength, enabled: true});
  set('pb_loras', JSON.stringify(items));
  pbRenderLoras();
  pbSaveGeneration();
}

function pbRemoveLora(index) {
  const items = pbLoras();
  items.splice(index, 1);
  set('pb_loras', JSON.stringify(items));
  pbRenderLoras();
  pbSaveGeneration();
}

async function pbTransferLora(kind, overwrite = false) {
  const status = $('pb_lora_status');
  const buttons = document.querySelectorAll('[data-pb-transfer]');
  let retry = false;
  try {
    let body, route, headers;
    if (kind === 'upload') {
      const file = $('pb_lora_file')?.files?.[0];
      if (!file || !file.name.toLowerCase().endsWith('.safetensors'))
        throw new Error('Choose a local .safetensors file first.');
      body = new FormData();
      body.append('file', file, file.name);
      body.append('overwrite', String(overwrite));
      route = '/api/h3/loras/upload';
    } else {
      const url = val('pb_lora_remote_url').trim(), name = val('pb_lora_remote_name').trim();
      if (!url) throw new Error('Enter a remote LoRA download URL first.');
      if (name && !name.toLowerCase().endsWith('.safetensors'))
        throw new Error('Filename must end with .safetensors.');
      body = JSON.stringify({url, name, overwrite});
      headers = {'Content-Type': 'application/json'};
      route = '/api/h3/loras/import';
    }
    buttons.forEach(button => { button.disabled = true; });
    status.textContent = 'Transferring LoRA to the H3 volume…';
    await saveSettings();
    const result = await api(route, {method: 'POST', body, ...(headers ? {headers} : {})});
    await pbLoadLoraLibrary(true);
    set('pb_lora_library_select', result.item.name);
    pbAddLora();
    void loadH3LoraLibrary(true);
    status.textContent = `Added ${result.item.name} to Prompt Book.`;
    if (kind === 'upload') $('pb_lora_file').value = '';
    else { set('pb_lora_remote_url', ''); set('pb_lora_remote_name', ''); }
  } catch (error) {
    if (error.status === 409 && !overwrite)
      retry = confirm(`${error.message}. Replace the existing file?`);
    status.textContent = 'LoRA transfer: ' + error.message;
  } finally { buttons.forEach(button => { button.disabled = false; }); }
  if (retry) return pbTransferLora(kind, true);
}

function loadPromptBook() {
  if (!PB.catalog) pbLoadCatalog();
  void pbLoadLoraLibrary();
  void pbLoadGenerationOptions();
  pbRenderLoras();
  pbH3Summary();
}

async function pbLoadCatalog() {
  const status = $('promptbook_status');
  try {
    if (status) status.textContent = 'Loading prompt book...';
    PB.catalog = await api('/api/prompt-book/catalog');
    if (typeof pbRenderRefmodGirls === 'function') pbRenderRefmodGirls();
    pbRenderFolders();
    pbRenderSubjects();
    pbRenderScenes();
    if (status) status.textContent = `${PB.catalog.subjects.length} subjects · ${PB.catalog.videos.length} scenes`;
  } catch (error) {
    if (status) status.textContent = error.message;
    log('Prompt book: ' + error.message);
  }
}

function pbChip(label, on, onClick) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = on ? 'on' : '';
  button.textContent = label;
  button.onclick = onClick;
  return button;
}

function pbRenderFolders() {
  const subjects = $('pb_subject_folders');
  const scenes = $('pb_scene_folders');
  if (!subjects || !scenes || !PB.catalog) return;
  subjects.innerHTML = '';
  subjects.appendChild(pbChip('All', !PB.subjectFolder, () => { PB.subjectFolder = ''; pbRenderFolders(); pbRenderSubjects(); }));
  for (const name of PB.catalog.subject_folders || []) {
    subjects.appendChild(pbChip(name, PB.subjectFolder === name, () => { PB.subjectFolder = name; pbRenderFolders(); pbRenderSubjects(); }));
  }
  scenes.innerHTML = '';
  scenes.appendChild(pbChip('Inspected', PB.sceneFolder === 'inspected', () => { PB.sceneFolder = 'inspected'; pbRenderFolders(); pbRenderScenes(); }));
  scenes.appendChild(pbChip('All', PB.sceneFolder === '', () => { PB.sceneFolder = ''; pbRenderFolders(); pbRenderScenes(); }));
  for (const name of PB.catalog.scene_folders || []) {
    scenes.appendChild(pbChip(name, PB.sceneFolder === name, () => { PB.sceneFolder = name; pbRenderFolders(); pbRenderScenes(); }));
  }
}

function pbFiltered(kind) {
  const rows = kind === 'subject' ? PB.catalog.subjects : PB.catalog.videos;
  if (kind === 'subject') return PB.subjectFolder ? rows.filter(row => row.folder === PB.subjectFolder) : rows;
  if (PB.sceneFolder === 'inspected') return rows.filter(row => row.inspected);
  if (!PB.sceneFolder) return rows;
  return rows.filter(row => row.folder === PB.sceneFolder);
}

function pbTile(row, kind) {
  const button = document.createElement('button');
  button.type = 'button';
  button.className = 'pbTile';
  button.dataset.id = row.id;
  if (kind === 'subject' && row.id === PB.subject) button.classList.add('on');
  if (kind === 'subject' && row.id === PB.subjectB) button.classList.add('onb');
  if (kind === 'scene' && row.id === PB.video) button.classList.add('on');
  const image = kind === 'subject'
    ? (row.thumb ? `<img src="/api/prompt-book/media/subject/${encodeURIComponent(row.thumb)}" alt="${pbEsc(row.label)}">` : `<div class="pbPh">${pbEsc(row.label)}</div>`)
    : `<img src="/api/prompt-book/media/scene/${encodeURIComponent(row.id + '.jpg')}" alt="${pbEsc(row.label)}">`;
  const meta = kind === 'subject'
    ? (row.pair ? 'pair' : (row.image_count > 1 ? `${row.image_count} photos` : ''))
    : [row.duration, row.width && row.height ? `${row.width}×${row.height}` : '', row.inspected ? '' : 'uninspected'].filter(Boolean).join(' · ');
  button.innerHTML = `${image}<div class="pbCap">${pbEsc(row.label)}${meta ? `<div class="pbMeta">${pbEsc(meta)}</div>` : ''}</div>`;
  return button;
}

function pbPersonKey(row) {
  return row.person_id || row.id;
}

function pbLooks(key) {
  return (PB.catalog?.subjects || []).filter(row => pbPersonKey(row) === key);
}

function pbPersonLabel(looks) {
  const pid = looks.find(row => row.person_id)?.person_id || '';
  if (pid) {
    const person = (PB.catalog.people || []).find(item => item.id === pid);
    if (person?.label) return person.label;
  }
  return looks[0]?.label || '';
}

function pbMoveChoices(filter) {
  const query = filter.trim().toLowerCase();
  const people = (PB.catalog?.people || []).map(item => ({id: item.id, label: item.label}));
  const solos = (PB.catalog?.subjects || []).filter(row => !row.person_id).map(row => ({id: row.id, label: row.label}));
  const items = [...people, ...solos].sort((a, b) => a.label.localeCompare(b.label));
  return query ? items.filter(item => item.label.toLowerCase().includes(query)) : items;
}

function pbFillMoveSelect(select, filter) {
  if (!select) return;
  const current = select.value;
  select.innerHTML = '<option value="">Move a look into…</option><option value="__solo">Its own folder</option><option value="__new">New girl…</option>';
  for (const item of pbMoveChoices(filter)) {
    const option = document.createElement('option');
    option.value = item.id;
    option.textContent = item.label;
    select.appendChild(option);
  }
  if ([...select.options].some(option => option.value === current)) select.value = current;
}

function pbRenderSubjects() {
  const box = $('pb_subjects');
  if (!box || !PB.catalog) return;
  box.innerHTML = '';
  const seen = new Set();
  for (const row of pbFiltered('subject')) {
    const key = pbPersonKey(row);
    if (seen.has(key)) continue;
    seen.add(key);
    const looks = pbLooks(key);
    const cover = looks.find(item => item.id === PB.subject) || looks.find(item => item.id === PB.subjectB) || looks[0];
    const tile = pbTile({...cover, label: pbPersonLabel(looks)}, 'subject');
    tile.dataset.id = key;
    if (looks.some(item => item.id === PB.subject)) tile.classList.add('on');
    if (looks.some(item => item.id === PB.subjectB)) tile.classList.add('onb');
    if (looks.length > 1) {
      let meta = tile.querySelector('.pbMeta');
      if (!meta) {
        meta = document.createElement('div');
        meta.className = 'pbMeta';
        tile.querySelector('.pbCap')?.appendChild(meta);
      }
      meta.textContent = `${looks.length} looks`;
    }
    box.appendChild(tile);
  }
  pbRenderLookPanel();
}

function pbRenderLookPanel() {
  const panel = $('pb_look_panel');
  const layout = $('pb_subject_layout');
  if (!panel || !layout || !PB.catalog) return;
  const looks = PB.person ? pbLooks(PB.person) : [];
  if (!looks.length) {
    panel.hidden = true;
    panel.innerHTML = '';
    layout.classList.remove('open');
    if (PB.person) PB.person = '';
    return;
  }
  panel.hidden = false;
  layout.classList.add('open');
  const filter = '';
  panel.innerHTML = `
    <div class="pbSceneHead">
      <div><h4>${pbEsc(pbPersonLabel(looks))}</h4><p>${looks.length} look${looks.length === 1 ? '' : 's'}</p></div>
      <button type="button" data-pb-close>Close</button>
    </div>
    <div class="pbMoveRow">
      <input id="pb_person_name" value="${pbEsc(pbPersonLabel(looks))}" aria-label="Girl name">
      <button type="button" data-rename-person>Rename</button>
    </div>
    <div class="pbMoveRow">
      <input id="pb_move_filter" placeholder="Find a girl" value="${pbEsc(filter)}">
      <select id="pb_move_target"></select>
    </div>`;
  pbFillMoveSelect($('pb_move_target'), filter);
  for (const row of looks) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'pbSpanCard' + (row.id === PB.subject ? ' on' : '') + (row.id === PB.subjectB ? ' onb' : '');
    button.dataset.look = row.id;
    const image = row.thumb
      ? `<img src="/api/prompt-book/media/subject/${encodeURIComponent(row.thumb)}" alt="">`
      : '<img alt="">';
    const detail = (row.identity || '').replace(/^Preserve her facial identity,?\s*/i, '');
    button.innerHTML = `${image}<div class="pbSpanBody"><div class="pbSpanLabel">${pbEsc(row.label)}${row.pair ? ' · pair' : ''}</div><div class="pbSpanAction">${pbEsc(detail)}</div><span class="pbLookMove" data-move-look="${pbEsc(row.id)}">Move</span></div>`;
    panel.appendChild(button);
  }
  panel.insertAdjacentHTML('beforeend', '<details class="pbLookRefmods" open><summary>RefMods for this girl</summary><div class="h3LoraPanel" data-refmod-prefix="pb"></div></details>');
  if (typeof refmodMountPanel === 'function') refmodMountPanel('pb');
}

function pbOpenPerson(key) {
  const looks = pbLooks(key);
  if (!looks.length) return;
  PB.person = key;
  const staying = looks.some(row => row.id === PB.subject || row.id === PB.subjectB);
  if (staying) pbRenderSubjects();
  else pbPickSubject(looks[0].id);
}

async function pbRenamePerson() {
  const label = ($('pb_person_name')?.value || '').trim();
  if (!label || !PB.person) return;
  const person = PB.person;
  try {
    await api('/api/prompt-book/subject-person-name', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: person, label}),
    });
    await pbLoadCatalog();
    PB.person = person;
    pbRenderSubjects();
  } catch (error) {
    const status = $('promptbook_status');
    if (status) status.textContent = error.message;
  }
}

async function pbMoveLook(subjectId) {
  const select = $('pb_move_target');
  const target = select?.value || '';
  if (!target) return;
  let label = '';
  let personTarget = target;
  if (target === '__new') {
    label = window.prompt('Girl name') || '';
    if (!label.trim()) return;
    personTarget = '';
  }
  try {
    const result = await api('/api/prompt-book/subject-person', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: subjectId, target: personTarget === '__solo' ? '' : personTarget, label}),
    });
    PB.person = result.person_id || subjectId;
    await pbLoadCatalog();
    PB.person = result.person_id || subjectId;
    pbRenderSubjects();
  } catch (error) {
    const status = $('promptbook_status');
    if (status) status.textContent = error.message;
  }
}

function pbRoot(row, byId) {
  let cur = row;
  const guard = new Set();
  while (cur.parent_id && byId.get(cur.parent_id) && !guard.has(cur.id)) {
    guard.add(cur.id);
    cur = byId.get(cur.parent_id);
  }
  return cur;
}

function pbKids(root, all) {
  const kids = [];
  const walk = (id) => {
    all.filter(item => item.parent_id === id)
      .sort((a, b) => (Number(a.start_sec) || 0) - (Number(b.start_sec) || 0))
      .forEach(item => {
        kids.push(item);
        walk(item.id);
      });
  };
  walk(root.id);
  return kids;
}

function pbGroups(rows) {
  const all = PB.catalog?.videos || [];
  const byId = new Map(all.map(row => [row.id, row]));
  const seen = new Set();
  const groups = [];
  for (const row of rows) {
    const parent = pbRoot(row, byId);
    if (seen.has(parent.id)) continue;
    seen.add(parent.id);
    groups.push({ parent, kids: pbKids(parent, all) });
  }
  return groups;
}

function pbSpanRange(row) {
  const start = Number(row.start_sec) || 0;
  const end = Number(row.end_sec) || 0;
  return end > start ? `${start.toFixed(0)}–${end.toFixed(0)}s` : (row.duration || 'Full clip');
}

function pbRenderScenes() {
  const box = $('pb_scenes');
  if (!box || !PB.catalog) return;
  document.getElementById('pb_spans')?.remove();
  box.innerHTML = '';
  const groups = pbGroups(pbFiltered('scene'));
  for (const group of groups) {
    const tile = pbTile(group.parent, 'scene');
    const selected = PB.family === group.parent.id || PB.video === group.parent.id || group.kids.some(kid => kid.id === PB.video);
    if (selected) tile.classList.add('on');
    if (group.kids.length) {
      const meta = tile.querySelector('.pbMeta');
      const count = group.kids.length;
      if (meta) meta.textContent = `${meta.textContent} · ${count} span${count === 1 ? '' : 's'}`;
    }
    box.appendChild(tile);
  }
  pbRenderScenePanel();
}

function pbRenderScenePanel() {
  const panel = $('pb_scene_panel');
  const layout = $('pb_video_layout');
  if (!panel || !layout || !PB.catalog) return;
  const all = PB.catalog.videos || [];
  const byId = new Map(all.map(row => [row.id, row]));
  const root = byId.get(PB.family);
  if (!root) {
    panel.hidden = true;
    panel.innerHTML = '';
    layout.classList.remove('open');
    return;
  }
  const kids = pbKids(root, all).sort((a, b) => (Number(a.start_sec) || 0) - (Number(b.start_sec) || 0));
  const cards = [root, ...kids];
  panel.hidden = false;
  layout.classList.add('open');
  panel.innerHTML = `
    <div class="pbSceneHead">
      <div><h4>${pbEsc(root.label)}</h4><p>${kids.length ? kids.length + (kids.length === 1 ? ' span' : ' spans') : 'This clip'}</p></div>
      <button type="button" data-pb-close>Close</button>
    </div>`;
  for (const row of cards) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'pbSpanCard' + (row.id === PB.video ? ' on' : '');
    button.dataset.scene = row.id;
    const range = row.id === root.id ? 'Full clip' : pbSpanRange(row);
    const action = row.action ? `<div class="pbSpanAction">${pbEsc(row.action)}</div>` : '';
    button.innerHTML = `<img src="/api/prompt-book/media/scene/${encodeURIComponent(row.id + '.jpg')}" alt="">
      <div class="pbSpanBody"><div class="pbSpanTime">${pbEsc(range)}</div><div class="pbSpanLabel">${pbEsc(row.label)}</div>${action}</div>`;
    panel.appendChild(button);
  }
}

function pbOpenScene(id) {
  const all = PB.catalog?.videos || [];
  const byId = new Map(all.map(row => [row.id, row]));
  const row = byId.get(id);
  if (!row) return;
  const root = pbRoot(row, byId);
  PB.family = root.id;
  const current = byId.get(PB.video);
  const staying = current && pbRoot(current, byId).id === root.id;
  if (staying) pbRenderScenes();
  else pbPickScene(root.id);
}

function pbNearestAspect(width, height) {
  const w = Number(width) || 0;
  const h = Number(height) || 0;
  if (w <= 0 || h <= 0) return '16:9 (Widescreen)';
  const ratio = w / h;
  return PB_ASPECTS.slice().sort((a, b) => Math.abs(ratio - a[0] / a[1]) - Math.abs(ratio - b[0] / b[1]))[0][2];
}

function pbPickSubject(id) {
  const three = pbChecked('pb_threesome');
  const subject = (PB.catalog?.subjects || []).find(row => row.id === id);
  if (!three || subject?.pair) {
    PB.subject = id;
    PB.subjectB = '';
  } else if (id === PB.subject) {
    PB.subject = PB.subjectB;
    PB.subjectB = '';
  } else if (id === PB.subjectB) {
    PB.subjectB = '';
  } else if (!PB.subject) {
    PB.subject = id;
  } else {
    PB.subjectB = id;
  }
  PB.dirty = false;
  pbRenderSubjects();
  if (typeof pbRenderRefmodGirls === 'function') pbRenderRefmodGirls();
  pbBake(true);
}

function pbClipSeconds() {
  const video = $('pb_trim_video_preview');
  if (video && Number.isFinite(video.duration) && video.duration > 0) return video.duration;
  const scene = (PB.catalog?.videos || []).find(row => row.id === PB.video);
  return Number(scene?.duration_sec) || 0;
}

function pbApplyWindow(startSeconds, durationSeconds, clipOverride) {
  const clip = clipOverride == null ? pbClipSeconds() : clipOverride;
  let duration = Number(durationSeconds);
  if (!Number.isFinite(duration) || duration <= 0) duration = 15;
  duration = Math.max(1, duration);
  let start = Number(startSeconds);
  if (!Number.isFinite(start) || start < 0) start = 0;
  if (clip > 1) start = Math.min(start, clip - 1);
  else if (clip > 0) start = 0;
  const room = clip > 0 ? Math.max(0, clip - start) : Infinity;
  if (room > 0) duration = Math.min(duration, room);
  duration = Math.max(1, duration);
  start = Math.round(start * 10) / 10;
  duration = Math.round(duration * 10) / 10;
  PB.syncing = true;
  set('pb_start', start);
  set('pb_video_start', String(start));
  set('pb_duration', duration);
  set('pb_length', duration);
  set('pb_video_end', String(Math.round((start + duration) * 10) / 10));
  const video = $('pb_trim_video_preview');
  if (video && Number.isFinite(video.duration) && video.duration > 0) {
    const playhead = Math.min(start, Math.max(0, video.duration - 0.05));
    if (Math.abs((video.currentTime || 0) - playhead) > 0.05) video.currentTime = playhead;
  }
  if (typeof updateTimeline === 'function') updateTimeline('pb');
  PB.syncing = false;
  return duration;
}

function pbWriteDuration(seconds, clipOverride) {
  const start = Number(val('pb_start') || val('pb_video_start')) || 0;
  return pbApplyWindow(start, seconds, clipOverride);
}

function pbSyncDurationFromTrim() {
  if (PB.syncing) return;
  const start = Math.max(0, Number(val('pb_video_start')) || 0);
  const startShown = Math.round(start * 10) / 10;
  const endRaw = val('pb_video_end').trim();
  if (!endRaw) {
    if (Math.abs((Number(val('pb_start')) || 0) - startShown) < 0.05) return;
    PB.startTouched = true;
    PB.syncing = true;
    set('pb_start', startShown);
    PB.syncing = false;
    return;
  }
  const length = Number(endRaw) - start;
  if (!Number.isFinite(length) || length <= 0) return;
  const clip = pbClipSeconds();
  const room = clip > 0 ? Math.max(0, clip - start) : Infinity;
  let value = length;
  if (room > 0) value = Math.min(value, room);
  value = Math.max(1, Math.round(value * 10) / 10);
  const startChanged = Math.abs((Number(val('pb_start')) || 0) - startShown) >= 0.05;
  const durationChanged = Math.abs((Number(val('pb_duration')) || 0) - value) >= 0.05;
  if (!startChanged && !durationChanged) return;
  if (startChanged) PB.startTouched = true;
  if (durationChanged) PB.durationTouched = true;
  PB.syncing = true;
  set('pb_start', startShown);
  set('pb_video_start', String(startShown));
  set('pb_duration', value);
  set('pb_length', value);
  PB.syncing = false;
}

function pbLoadPreview(id) {
  const video = $('pb_trim_video_preview');
  if (!video) return;
  const keep = PB.durationTouched ? Number(val('pb_duration')) : 0;
  const keepStart = PB.startTouched ? Number(val('pb_start')) : 0;
  set('pb_video_start', '');
  set('pb_video_end', '');
  video.onloadedmetadata = null;
  video.removeAttribute('src');
  const scene = (PB.catalog?.videos || []).find(row => row.id === id);
  const catalogLength = Number(scene?.duration_sec) || 0;
  pbApplyWindow(keepStart, keep || Math.min(15, catalogLength || 15), catalogLength);
  video.onloadedmetadata = () => {
    const length = PB.durationTouched ? Number(val('pb_duration')) : Math.min(15, video.duration);
    const start = PB.startTouched ? Number(val('pb_start')) : 0;
    pbApplyWindow(start, length, video.duration);
  };
  video.classList.remove('hidden');
  video.src = '/api/prompt-book/media/video/' + encodeURIComponent(id) + '.mp4';
  video.load();
}

function pbPickScene(id) {
  PB.video = id;
  PB.dirty = false;
  const scene = (PB.catalog?.videos || []).find(row => row.id === id);
  if (scene && !(PB.aspectTouched && PB.aspectSceneId === id)) {
    set('pb_aspect_ratio', pbNearestAspect(scene.width, scene.height));
    PB.aspectTouched = false;
    PB.aspectSceneId = '';
    pbSaveGeneration();
  }
  pbRenderScenes();
  const all = PB.catalog?.videos || [];
  const byId = new Map(all.map(row => [row.id, row]));
  const picked = byId.get(id);
  const rootId = picked ? pbRoot(picked, byId).id : id;
  const tile = document.querySelector(`#pb_scenes .pbTile[data-id="${CSS.escape(rootId)}"]`);
  tile?.scrollIntoView({inline: 'nearest', block: 'nearest'});
  pbLoadPreview(id);
  pbBake(true);
}

function pbPromptQuery() {
  return new URLSearchParams({
    subject: PB.subject,
    video: PB.video,
    panties: pbChecked('pb_panties') ? '1' : '0',
    sound: pbChecked('pb_sound') ? '1' : '0',
    identity_only: pbChecked('pb_identity_only') ? '1' : '0',
    bare_breasts: pbChecked('pb_bare_breasts') ? '1' : '0',
    test_mode: pbChecked('pb_test_mode') ? '1' : '0',
    video_editing: pbChecked('pb_video_editing') ? '1' : '0',
    threesome: pbChecked('pb_threesome') ? '1' : '0',
    subject_b: pbChecked('pb_threesome') ? PB.subjectB : '',
    beta: pbChecked('pb_beta') ? '1' : '0',
    character_swap: pbChecked('pb_character_swap') ? '1' : '0',
    opening_frame: pbChecked('pb_opening_frame') ? '1' : '0',
  });
}

async function pbBake(force) {
  const note = $('pb_prompt_note');
  if (!PB.subject || !PB.video) {
    if (note) note.textContent = 'Pick a subject and a scene. Edits here are for this send only.';
    return;
  }
  if (PB.dirty && !force) return;
  try {
    const baked = await api('/api/prompt-book/prompt?' + pbPromptQuery().toString());
    set('pb_prompt', baked.prompt || '');
    $('pb_prompt')?.classList.remove('dirty');
    PB.dirty = false;
    if (note) note.textContent = 'Edits here are for this send only. Reset reloads the baked prompt.';
  } catch (error) {
    if (note) note.textContent = error.message;
  }
}

function pbResetPrompt() {
  PB.dirty = false;
  pbBake(true);
}

function pbGenerationNumber(id, label, low, high, whole = false) {
  const raw = val(id).trim();
  const number = Number(raw);
  if (!raw || !Number.isFinite(number) || number < low || number > high || (whole && !Number.isInteger(number)))
    throw new Error(`${label} must be ${whole ? 'a whole number' : 'a number'} from ${low} to ${high}.`);
  return number;
}


function pbVideoVaeSettings() {
  const settings = h3VideoVaeSettings(val('pb_video_vae_choice') || 'sol_int8', PB.videoVaeEncoder);
  PB.videoVaeEncoder = settings.video_vae;
  return settings;
}

function pbGenerationSettings() {
  const steps = pbGenerationNumber('pb_steps', 'Steps', 1, 1000, true);
  const latent = pbChecked('pb_latent_upscale');
  const refine = h3RefinementSettings('pb');
  if (latent && refine.second_pass_schedule === 'sigmas' && refine.second_pass_sigma === 4 && (!refine.pass1_split_enabled || refine.pass1_split >= steps))
    throw new Error('Remaining sigmas require an enabled first-pass split below the step count.');
  if (latent && refine.second_pass_schedule === 'basic') {
    refine.second_pass_steps = pbGenerationNumber('pb_second_pass_steps', 'Second-pass steps', 1, 1000, true);
    refine.second_pass_denoise = pbGenerationNumber('pb_second_pass_denoise', 'Second-pass denoise', .001, 1);
  }
  const sampler = val('pb_sampler').trim();
  const scheduler = val('pb_scheduler').trim();
  if (!sampler || sampler === 'h3_turbo') throw new Error('Choose a non-Turbo sampler for Prompt Book.');
  if (!scheduler) throw new Error('Choose a scheduler for Prompt Book.');
  const random = pbChecked('pb_seed_random') || val('pb_seed').trim() === '';
  return {
    context_windows: latent && pbChecked('pb_context_windows'),
    ...h3ContextSettings('pb'),
    ...pbVideoVaeSettings(),
    ref2va_model: val('pb_model').trim() || PB_DEFAULT_MODEL,
    text_encoder: val('pb_text_encoder') || PB_DEFAULT_ENCODER,
    audio_vae: val('pb_audio_vae') || PB_DEFAULT_AUDIO_VAE,
    shift_video: val('pb_shift_video') ? pbGenerationNumber('pb_shift_video', 'Video sigma shift', 0.01, 100) : undefined,
    shift_audio: val('pb_shift_audio') ? pbGenerationNumber('pb_shift_audio', 'Audio sigma shift', 0.01, 100) : undefined,
    steps, sampler, scheduler, ...refine,
    megapixels: pbGenerationNumber('pb_megapixels', 'First-pass size', 0.2, 2),
    latent_upscale: latent,
    latent_upscale_model: val('pb_latent_upscale_model') || 'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors',
    latent_upscale_precision: 'auto',
    final_megapixels: latent ? pbGenerationNumber('pb_final_megapixels', 'Final size', 0.2, 2) : 0.9,
    rtx_upscale: pbChecked('pb_rtx_upscale'),
    rtx_long_edge: $('pb_rtx_long_edge') ? pbGenerationNumber('pb_rtx_long_edge', 'RTX output long edge', 256, 4096, true) : 1920,
    reference_resolution: val('pb_reference_resolution') || 'generation',
    save_last_frame: pbChecked('pb_save_last_frame'),
    diagnostic_frames: pbChecked('pb_diagnostic_frames'),
    seed_random: random,
    seed: random ? -1 : pbGenerationNumber('pb_seed', 'Seed', 0, Number.MAX_SAFE_INTEGER, true),
    attention: val('pb_attention') || 'auto',
    cache_enabled: pbChecked('pb_cache_enabled'),
    cache_threshold: pbChecked('pb_cache_enabled') ? pbGenerationNumber('pb_cache_threshold', 'Cache threshold', 0, 1) : 0.18,
    scene_audio_mode: val('pb_scene_audio_mode') === 'reference' ? 'reference' : 'passthrough',
  };
}

function pbUpdateGenerationControls() {
  const latent = pbChecked('pb_latent_upscale');
  const contextToggle = $('pb_context_windows');
  if (contextToggle) contextToggle.disabled = !latent;
  for (const input of $('pb_context_options')?.querySelectorAll('input, select') || [])
    input.disabled = !latent || !contextToggle?.checked;
  for (const id of ['pb_final_megapixels', 'pb_latent_upscale_model']) if ($(id)) $(id).disabled = !latent;
  syncH3RefinementControls('pb',latent);
  if ($('pb_seed')) $('pb_seed').disabled = pbChecked('pb_seed_random');
  if ($('pb_cache_threshold')) $('pb_cache_threshold').disabled = !pbChecked('pb_cache_enabled');
  pbH3Summary();
}

function pbRestoreGeneration() {
  try {
    const saved=JSON.parse(localStorage.getItem(PB_GENERATION_STORE) || '{}');
    pbApplyGenerationSettings(saved);
  } catch (error) {
    log('Prompt Book generation settings could not be restored: ' + error.message);
  }
}

function pbApplyGenerationSettings(saved) {
  PB.aspectTouched = saved.aspect_explicit === true;
  PB.aspectSceneId = PB.aspectTouched ? String(saved.aspect_scene_id || '') : '';
  saved = {...saved, text_encoder:saved.text_encoder || PB_DEFAULT_ENCODER,
    audio_vae:saved.audio_vae || PB_DEFAULT_AUDIO_VAE};
  if(!Object.hasOwn(saved,'pass1_split_enabled'))setChk('pb_pass1_split_enabled',saved.second_pass_schedule!=='basic'&&Number(saved.second_pass_sigma)===4);
  if (Array.isArray(saved.loras)) set('pb_loras', JSON.stringify(saved.loras));
  if(typeof setPowerLoras==='function')setPowerLoras('pb',saved.power_loras||[],saved.power_lora_balance?'balanced':'manual',saved.power_lora_quantized||'auto',saved.power_lora_adaln||'auto');
  PB.videoVaeEncoder = h3NativeVideoVae(saved.video_vae) ? saved.video_vae : H3_DEFAULT_VIDEO_VAE;
  const videoVae = $('pb_video_vae_choice');
  if (videoVae) {
    const selection = saved.video_decoder === 'original' ? PB.videoVaeEncoder :
      Object.hasOwn(H3_SOL_VAE_CHOICES, saved.video_decoder) ? saved.video_decoder : 'sol_int8';
    fillH3VideoVaeChoices(videoVae, Array.from(videoVae.options, option => option.value), selection);
  }
  for (const name of PB_GENERATION_FIELDS) {
    const element = $('pb_' + name);
    if (!element || !Object.hasOwn(saved, name)) continue;
    if (element.type === 'checkbox') element.checked = saved[name] === true;
    else {
      const choice = String(saved[name]);
      if (element.tagName === 'SELECT' && !Array.from(element.options).some(option => option.value === choice))
        element.add(new Option(choice, choice));
      element.value = choice;
    }
  }
}

function pbCaptureGenerationSettings() {
  const saved = {aspect_explicit: PB.aspectTouched, aspect_scene_id: PB.aspectSceneId, loras: pbLoras(), ...(typeof powerLoraOptions==='function'?powerLoraOptions('pb'):{}), ...pbVideoVaeSettings()};
  for (const name of PB_GENERATION_FIELDS) {
    const element = $('pb_' + name);
    if (element) saved[name] = element.type === 'checkbox' ? element.checked : element.value;
  }
  return saved;
}

function pbSaveGeneration() {
  try { localStorage.setItem(PB_GENERATION_STORE, JSON.stringify(pbCaptureGenerationSettings())); } catch {}
  pbUpdateGenerationControls();
}

async function pbSaveGenerationPreset() {
  const name = window.prompt('Save Prompt Book preset as:', val('promptbook_preset_select'))?.trim();
  if (!name) return;
  if (window.PRESETS?.promptbook?.[name] && !window.confirm('Replace preset "' + name + '"?')) return;
  try {
    pbGenerationSettings();
    const settings = {...pbCaptureGenerationSettings(), duration: val('pb_duration')};
    const result = await api('/api/presets', {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({tab:'promptbook', name, settings})});
    await loadPresets();
    set('promptbook_preset_select', result.name);
    log('Saved Prompt Book preset: ' + result.name);
  } catch (error) { alert(error.message); }
}

function pbLoadGenerationPreset() {
  const name = val('promptbook_preset_select');
  const saved = window.PRESETS?.promptbook?.[name];
  if (!saved) return alert('Choose a Prompt Book generation preset.');
  pbApplyGenerationSettings(saved);
  if (saved.duration) {
    PB.durationTouched = true;
    pbWriteDuration(saved.duration);
  }
  pbRenderLoras();
  pbSaveGeneration();
  log('Loaded Prompt Book preset: ' + name);
}

function pbFillOptions(id, names) {
  const select = $(id);
  if (!select || !Array.isArray(names) || !names.length) return;
  const selected = select.value;
  const unique = [...new Set(names.filter(name => typeof name === 'string' && name.trim()))];
  select.innerHTML = unique.map(name => `<option value="${pbEsc(name)}">${pbEsc(name)}</option>`).join('');
  if (selected && !unique.includes(selected)) select.add(new Option(`${selected} (not in current catalog)`, selected));
  select.value = selected || unique[0];
}

async function pbLoadGenerationOptions() {
  try {
    const sampling = await api('/api/h3/sampling');
    pbFillOptions('pb_sampler', (sampling.samplers || []).filter(name => name !== 'h3_turbo'));
    pbFillOptions('pb_scheduler', sampling.schedulers || []);
  } catch (error) { log('Prompt Book sampling list unavailable: ' + error.message); }
  try {
    const status = $('pb_model_status');
    if (status) status.textContent = 'Loading model library…';
    const models = await api('/api/h3/models');
    const categories = models.categories || {};
    pbFillOptions('pb_model', [PB_DEFAULT_MODEL, ...(categories.ref2va || [])]);
    pbFillOptions('pb_text_encoder', categories.text_encoders);
    const videoVae = $('pb_video_vae_choice');
    fillH3VideoVaeChoices(videoVae, categories.video_vaes || categories.vaes || [], videoVae?.value);
    pbFillOptions('pb_audio_vae', categories.audio_vaes || categories.vaes);
    if (status) status.textContent = 'Models loaded from ' + models.bucket;
  } catch (error) {
    if ($('pb_model_status')) $('pb_model_status').textContent = 'Model library unavailable: ' + error.message;
    log('Prompt Book model list unavailable: ' + error.message);
  }
  pbH3Summary();
}

function pbH3Summary() {
  const note = $('pb_h3_settings_summary');
  if (!note) return;
  try {
    const h3 = pbGenerationSettings();
    note.textContent = `Prompt Book Ref2V · separate Turbo off · ${h3.sampler}/${h3.scheduler} · ${h3.steps} steps · ${h3.megapixels} MP${h3.latent_upscale ? ` → ${h3.final_megapixels} MP (${h3.pass1_split_enabled ? `first pass split at ${h3.pass1_split}` : 'complete first pass'}; ${h3.second_pass_schedule==='basic'?`${h3.second_pass_scheduler} BasicScheduler ${h3.second_pass_steps} steps, denoise ${h3.second_pass_denoise}`:'sigma schedule'})` : ''}${h3.rtx_upscale ? ' → RTX' : ''} · ${pbLoras().filter(item => item.enabled !== false).length} enabled / ${pbLoras().length} added Prompt Book LoRA(s).`;
  } catch (error) { note.textContent = 'Prompt Book settings need attention: ' + error.message; }
}

async function runPromptBook() {
  const button = $('pb_run_button');
  const status = $('promptbook_status');
  try {
    if (!PB.subject || !PB.video) return alert('Pick a subject and a scene.');
    if (!val('pb_prompt').trim()) return alert('The prompt is empty.');
    // Read the visible trim endpoints at send time, even if the last timeline
    // update has not fired yet. A stale output duration must not widen a trim.
    pbSyncDurationFromTrim();
    const trimStart = Number(val('pb_video_start') || 0);
    const trimEndRaw = val('pb_video_end').trim();
    const trimEnd = trimEndRaw ? Number(trimEndRaw) : null;
    if (!Number.isFinite(trimStart) || trimStart < 0 ||
        (trimEnd !== null && (!Number.isFinite(trimEnd) || trimEnd <= trimStart)))
      throw new Error('Trim end must be after a valid trim start.');
    const generation = pbGenerationSettings();
    if (button) {
      button.disabled = true;
      button.textContent = 'Submitting...';
    }
    if (status) status.textContent = 'Trimming the reference video and audio, uploading, then sending to MiniMax H3...';
    const payload = {
      settings: payloadSettings(),
      h3_endpoint_id: val('h3_endpoint_id'),
      ...generation,
      subject_id: PB.subject,
      video_id: PB.video,
      subject_b: pbChecked('pb_threesome') ? PB.subjectB : '',
      use_prompt_override: true,
      prompt: val('pb_prompt'),
      panties: pbChecked('pb_panties'),
      sound: pbChecked('pb_sound'),
      identity_only: pbChecked('pb_identity_only'),
      bare_breasts: pbChecked('pb_bare_breasts'),
      test_mode: pbChecked('pb_test_mode'),
      video_editing: pbChecked('pb_video_editing'),
      threesome: pbChecked('pb_threesome'),
      beta: pbChecked('pb_beta'),
      character_swap: pbChecked('pb_character_swap'),
      opening_frame: pbChecked('pb_opening_frame'),
      duration: Number(val('pb_duration')) || 15,
      trim_start: val('pb_video_start') || '0',
      trim_end: val('pb_video_end') || '',
      aspect_ratio: val('pb_aspect_ratio'),
      loras: pbLoras(),
      ...(typeof powerLoraOptions==='function'?powerLoraOptions('pb'):{}),
    };
    const result=await submitRun('/api/run/prompt-book', payload, 'promptbook');
    if (status) status.textContent = result.batch?'Added to batch draft · Start in Run monitor':'Job submitted';
  } catch (error) {
    log('Prompt Book ERROR: ' + error.message);
    alert(error.message);
    if (status) status.textContent = 'Error';
  } finally {
    if (button) {
      button.disabled = false;
      button.textContent = chk('h3_batch_mode')?'Add to batch':'Send to MiniMax H3';
    }
  }
}

function bindPromptBook() {
  const button = $('pb_run_button');
  if (!button || button.dataset.bound) return;
  button.dataset.bound = '1';
  pbRestoreGeneration();
  $('pb_video_vae_choice')?.addEventListener('change', pbSaveGeneration);
  for (const name of PB_GENERATION_FIELDS) {
    const element = $('pb_' + name);
    element?.addEventListener('change', () => {
      if (name === 'aspect_ratio') { PB.aspectTouched = true; PB.aspectSceneId = PB.video; }
      pbSaveGeneration();
    });
    if (element?.type === 'number') element.addEventListener('input', pbUpdateGenerationControls);
  }
  pbUpdateGenerationControls();
  if (document.querySelector('.videoTools[data-prefix="pb"]')) {
    buildVideoTools('pb');
    mountTrimVideoPreview('pb');
    const fields = document.querySelector('#promptbook .videoTools .fields.compact');
    if (fields && !$('pb_length')) {
      const label = document.createElement('label');
      label.title = 'Generated video length, at least 1 second. This is the MiniMax H3 duration.';
      label.innerHTML = 'Length (seconds)<input id="pb_length" type="number" min="1" step="0.1" value="15">';
      fields.prepend(label);
    }
    const startInput = $('pb_video_start');
    const startLabel = startInput?.closest('label');
    if (startLabel) {
      startLabel.title = 'Where the source clip begins, in seconds.';
      if (startLabel.firstChild) startLabel.firstChild.textContent = 'Start (seconds)';
    }
    if (startInput) {
      startInput.type = 'number';
      startInput.min = '0';
      startInput.step = '0.1';
      startInput.value = val('pb_start') || '0';
      startInput.placeholder = '0';
    }
  }
  if (!PB._timelineWrapped && typeof updateTimeline === 'function') {
    const inner = updateTimeline;
    updateTimeline = function (prefix) {
      inner(prefix);
      if (prefix === 'pb') pbSyncDurationFromTrim();
    };
    PB._timelineWrapped = true;
  }
  $('pb_subjects')?.addEventListener('click', (event) => {
    const tile = event.target.closest('.pbTile');
    if (tile) pbOpenPerson(tile.dataset.id);
  });
  $('pb_look_panel')?.addEventListener('click', (event) => {
    if (event.target.closest('[data-pb-close]')) {
      PB.person = '';
      pbRenderSubjects();
      return;
    }
    if (event.target.closest('[data-rename-person]')) {
      event.preventDefault();
      pbRenamePerson();
      return;
    }
    const move = event.target.closest('[data-move-look]');
    if (move) {
      event.preventDefault();
      event.stopPropagation();
      pbMoveLook(move.dataset.moveLook);
      return;
    }
    const card = event.target.closest('[data-look]');
    if (card) pbPickSubject(card.dataset.look);
  });
  $('pb_look_panel')?.addEventListener('input', (event) => {
    if (event.target.id === 'pb_move_filter') pbFillMoveSelect($('pb_move_target'), event.target.value);
  });
  $('pb_look_panel')?.addEventListener('keydown', (event) => {
    if (event.target.id === 'pb_person_name' && event.key === 'Enter') {
      event.preventDefault();
      pbRenamePerson();
    }
  });
  $('pb_scenes')?.addEventListener('click', (event) => {
    const tile = event.target.closest('.pbTile');
    if (tile) pbOpenScene(tile.dataset.id);
  });
  $('pb_scene_panel')?.addEventListener('click', (event) => {
    if (event.target.closest('[data-pb-close]')) {
      PB.family = '';
      pbRenderScenes();
      return;
    }
    const card = event.target.closest('[data-scene]');
    if (card) pbPickScene(card.dataset.scene);
  });
  $('pb_prompt')?.addEventListener('input', () => {
    PB.dirty = true;
    $('pb_prompt').classList.add('dirty');
  });
  $('pb_reset_prompt')?.addEventListener('click', pbResetPrompt);
  $('pb_add_lora')?.addEventListener('click', pbAddLora);
  $('pb_lora_active')?.addEventListener('click', event => {
    const move = event.target.closest('[data-pb-lora-move]');
    if (move) { moveLoraToPower('pb', Number(move.dataset.pbLoraMove)); return; }
    const button = event.target.closest('[data-pb-lora-remove]');
    if (button) pbRemoveLora(Number(button.dataset.pbLoraRemove));
  });
  $('pb_lora_active')?.addEventListener('change', event => {
    const toggle = event.target.closest('[data-pb-lora-enabled]');
    if (toggle) {
      const items = pbLoras(), index = Number(toggle.dataset.pbLoraEnabled);
      if (items[index]) { items[index].enabled = toggle.checked; set('pb_loras', JSON.stringify(items)); pbSaveGeneration(); }
      return;
    }
    const input = event.target.closest('[data-pb-lora-strength]');
    if (!input) return;
    const index = Number(input.dataset.pbLoraStrength);
    const strength = Number(input.value);
    const items = pbLoras();
    if (!Number.isInteger(index) || !items[index] || !Number.isFinite(strength) || strength < 0 || strength > 2) return;
    items[index].strength = strength;
    set('pb_loras', JSON.stringify(items));
    pbSaveGeneration();
  });
  for (const id of ['pb_panties', 'pb_identity_only', 'pb_bare_breasts', 'pb_sound', 'pb_video_editing', 'pb_test_mode', 'pb_beta', 'pb_character_swap', 'pb_opening_frame']) {
    $(id)?.addEventListener('change', () => pbBake(false));
  }
  $('pb_threesome')?.addEventListener('change', () => {
    if (!pbChecked('pb_threesome')) PB.subjectB = '';
    pbRenderSubjects();
    pbBake(false);
  });
  for (const id of ['pb_duration', 'pb_length']) {
    $(id)?.addEventListener('input', () => {
      if (PB.syncing) return;
      const raw = val(id).trim();
      if (!raw || raw.endsWith('.')) return;
      PB.durationTouched = true;
      pbWriteDuration(raw);
    });
  }
  for (const id of ['pb_start', 'pb_video_start']) {
    $(id)?.addEventListener('input', () => {
      if (PB.syncing) return;
      const raw = val(id).trim();
      if (!raw || raw.endsWith('.')) return;
      PB.startTouched = true;
      pbApplyWindow(raw, Number(val('pb_duration')) || 15);
    });
  }
  pbH3Summary();
}

if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', bindPromptBook);
else bindPromptBook();
