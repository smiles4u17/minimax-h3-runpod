const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const source=fs.readFileSync('static/app.js','utf8');
const block=source.slice(source.indexOf('let BROWSER_LIST_REQUEST='),source.indexOf('function browseHome()'));
const elements=new Map();
const get=id=>{if(!elements.has(id))elements.set(id,{value:'',innerHTML:'',children:[],appendChild(x){this.children.push(x)}});return elements.get(id)};
get('browser_source').value='s3';get('browser_storage').value='h3';get('browser_sort_by').value='name';
let calls=[],resetCount=0;
const item=name=>({name,path:'s3://bucket/'+name,key:name,source:'s3',kind:'video',is_dir:false});
const scope={$:get,val:id=>get(id).value,chk:()=>false,SETTINGS:{},BROWSER_SOURCE:'s3',BROWSER_STORAGE:'h3',URLSearchParams,AbortController,Date,Number,String,document:{createElement:()=>({})},
  updateBrowserSourceUI(){},clearBrowserSelection(){resetCount++},updateBrowserSelectionClasses(){},applyTooltips(){},browserSortMark:()=>'',jsString:JSON.stringify,escapeHtml:x=>x,browserIcon:()=>'',hashString:x=>x,browserSizeText:()=>'',browserDateText:()=>'',browserCommentText:()=>'',log(){},mediaKindFromPath:()=> 'video',
  api:async url=>{calls.push(url);return calls.length===1?{path:'',parent:'',items:[item('z.mp4')],next_token:'next'}:{path:'',parent:'',items:[item('a.mp4')]}}};
vm.createContext(scope);vm.runInContext(block,scope);
(async()=>{await scope.browse();assert.match(get('browser_list').children.at(-1).textContent,/Load next page/);await scope.browse(undefined,true);assert.match(calls[1],/continuation_token=next/);assert.equal(resetCount,1);assert(get('browser_list').innerHTML.indexOf('a.mp4')<get('browser_list').innerHTML.indexOf('z.mp4'));assert.equal(get('browser_list').children.at(-1).disabled,true);console.log('Browser continuation, combined sorting and selection preservation passed')})().catch(e=>{console.error(e);process.exitCode=1});
