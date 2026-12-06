const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('static/app.js','utf8');
const submit=source.slice(source.indexOf("async function submitRun("),source.indexOf('async function finishSamimate('));
let batchEnabled=true,watched=0,refreshed=0,payload;
const status={};
const scope={chk:()=>batchEnabled,setOutputWaiting(){},estimateSecFor:()=>10,targetStatusEl:()=>status,fmtDurationSec:()=>'',targetLabel:x=>x,log(){},$:()=>null,
window:{refreshRunpodBatches(){refreshed++}},watch(){watched++},JSON,
api:async(url,opts)=>{payload=JSON.parse(opts.body);return batchEnabled?{batch:{id:'draft',requestTotal:2},job:{id:'draft'}}:{job:{id:'job'},endpoint_id:'ep',payload_keys:[]}}};
vm.createContext(scope);vm.runInContext(submit,scope);
(async()=>{
  await scope.submitRun('/api/run/h3',{prompt:'robot'},'h3');assert.equal(payload.batch_mode,true);assert.equal(watched,0);assert.equal(refreshed,1);assert.match(status.textContent,/Batch draft/);
  await scope.submitRun('/api/run/prompt-book',{},'promptbook');assert.equal(payload.batch_mode,true);assert.equal(watched,0);
  batchEnabled=false;await scope.submitRun('/api/run/h3',{},'h3');assert.equal(payload.batch_mode,false);assert.equal(watched,1);
  await scope.submitRun('/api/run/samimate',{},'samimate');assert.equal(payload.batch_mode,undefined);
  console.log('H3 and Prompt Book batch toggles queue without polling; standard generation still watches jobs');
})().catch(e=>{console.error(e);process.exitCode=1});
