const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('static/h3_variants.js', 'utf8');
const values = {h3_steps: '8', h3_pass1_split: '6', h3_second_pass_sigma: '3', h3_sampler: 'euler'};
const checked = {h3_turbo_enabled: false, h3_latent_upscale: true, h3_pass1_split_enabled: false};
const elements = {};
const node = () => ({classList: {toggle(){}, add(){}}, closest(){return this;}, selectedOptions:[{textContent:'5 steps'}]});
const get = id => elements[id] ||= node();
get('h3_reference_grid').previousElementSibling = node();
get('h3_reference_grid').previousElementSibling.previousElementSibling = node();
let saves = 0;
const ctx = {$: get, val: id => values[id] || '', chk: id => !!checked[id],
  set: (id, value) => values[id] = String(value), setChk: (id, value) => checked[id] = value,
  isNew: () => true, variant: () => 'fflf_20260920', photos: node(),
  document: {querySelector: () => node()}, updateH3TaskUI(){}, updateH3TurboUI(){}, syncRuntime(){},
  persistSettingsSoon(){saves++;}};
vm.createContext(ctx);
const app=fs.readFileSync('static/app.js','utf8');
vm.runInContext(app.slice(app.indexOf('const H3_REFINEMENT_FIELDS'),app.indexOf('function h3ContextSettings')),ctx);
vm.runInContext(source.slice(source.indexOf('  function sync('), source.indexOf("  $('h3_task').addEventListener")), ctx);
vm.runInContext('sync()', ctx);
assert.equal(get('h3_pass1_split').disabled, true);
assert.match(get('h3_variant_notice').textContent, /First pass: 8 steps/);
vm.runInContext(source.split('\n').find(line => line.includes("for(const field of H3_REFINEMENT_FIELDS)")), ctx);
checked.h3_pass1_split_enabled = true;
get('h3_pass1_split_enabled').onchange();
assert.equal(get('h3_pass1_split').disabled, false);
values.h3_pass1_split = '5';
get('h3_pass1_split').onchange();
assert.equal(values.h3_second_pass_sigma, '3', 'Editing split preserves the chosen schedule');
assert.equal(values.h3_pass1_split, '5');
assert.equal(values.h3_steps, '8');
assert.equal(saves, 2);
values.h3_second_pass_sigma = '6';
get('h3_second_pass_sigma').onchange();
assert.equal(get('h3_refine_steps').disabled, false);
assert.equal(get('h3_refine_sigmas').disabled, true);
values.h3_second_pass_schedule = 'basic';
get('h3_second_pass_schedule').onchange();
assert.equal(get('h3_second_pass_scheduler').disabled, false);
assert.equal(get('h3_second_pass_steps').disabled, false);
assert.equal(get('h3_second_pass_denoise').disabled, false);
assert.equal(get('h3_second_pass_sigma').disabled, true);
assert.equal(vm.runInContext("h3RefinementSettings('h3').pass1_split_enabled",ctx), false);
checked.h3_latent_upscale = false;
vm.runInContext('sync()', ctx);
assert.equal(get('h3_pass1_split').disabled, true);
assert.match(source, /value="5">8 steps/);
console.log('H3 split switch and custom refinement preserve steps and selection');
