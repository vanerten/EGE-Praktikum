const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=(async()=>{
 const cache=new Map(),nodes=new Map(),styles={};let downloaded,blob;
 function element(){return {dataset:{},innerHTML:'',hidden:false,style:{},attributes:{},classList:{toggle(){},add(){},remove(){}},setAttribute(k,v){this.attributes[k]=v},setPointerCapture(){},click(){downloaded=this.download},remove(){}}}
 const node=s=>{if(!nodes.has(s))nodes.set(s,element());return nodes.get(s)};
 const context=vm.createContext({document:{querySelector:node,querySelectorAll:()=>[],documentElement:{style:{setProperty(k,v){styles[k]=v}}},body:{append(){}},createElement:element},window:{addEventListener(){},innerHeight:800},localStorage:{getItem:k=>cache.get(k)||null,setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)},setInterval:()=>1,setTimeout:()=>1,clearTimeout(){},clearInterval(){},Blob,URL:{createObjectURL(b){blob=b;return 'blob:test'},revokeObjectURL(){}},confirm:()=>true});
 const call=s=>vm.runInContext(s,context);
 call(fs.readFileSync(path.join(__dirname,'../static/answer-save.js'),'utf8'));
 call(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/boot\(\);\s*$/,''));
 call(fs.readFileSync(path.join(__dirname,'../static/background.js'),'utf8'));
 call(fs.readFileSync(path.join(__dirname,'../static/student-tools.js'),'utf8'));
 call("me={id:1,role:'student'};examData={exam:{id:7,closed:false},answers:[{pool:1,task_id:10,text:'server',scratch_code:'print(2)',stdin:'',program_output:'',answer_revision:0}]};current=1;api=async()=>{throw Error('offline')};const payload={exam_id:7,text:'local',scratch_code:'print(2)',stdin:'',program_output:'',base_revision:0,request_id:'r1'};dirty.set(1,{...payload,rev:1});storeDraft(1,payload,1)");
 await call('flush().catch(()=>{})');assert.equal(cache.size,1);
 call("dirty.clear();restoreLocalDrafts()");assert.equal(call('examData.answers[0].text'),'local');assert.equal(call('dirty.size'),1);
 call("api=async()=>({answer_revision:1})");await call('flush()');assert.equal(call('dirty.size'),0);assert.equal(cache.size,0);
 call("storeDraft(1,{exam_id:7,text:'stale',base_revision:0,request_id:'old'},2);examData.answers[0].text='new server';restoreLocalDrafts()");assert.equal(call('examData.answers[0].text'),'new server');assert(call('readDraft(7,1)'));
 call("examData.answers[0].last_request_id='old';restoreLocalDrafts()");assert.equal(call('readDraft(7,1)'),null);
 call("storeDraft(1,{exam_id:7,text:'late',base_revision:1},3);examData.exam.closed=true;restoreLocalDrafts()");assert.equal(call('examData.answers[0].text'),'new server');assert(call('readDraft(7,1)'));
 call('bindStudentTools()');node('#code-font').value='22';node('#code-font').oninput();assert.equal(styles['--code-font'],'22px');
 node('#dock-divider').onpointerdown({preventDefault(){},pointerId:1});node('#dock-divider').onpointermove({clientY:600});assert.equal(styles['--dock-top'],'75dvh');
 node('#flag-task').onclick();await call('syncStudentFlags()');assert(call('examData.answers[0].flagged'));
 node('#download-code').onclick();assert.equal(downloaded,'ege-7-task-1.py');assert.equal(await blob.text(),'print(2)');
 Object.defineProperty(context.localStorage,'length',{get:()=>cache.size});
 context.localStorage.key=index=>[...cache.keys()][index];
 for(const key of ['ege-notes:1:7','ege-flags:1:7','ege-draft:1:8:1','ege-notes:2:7','ege-draft:1:9:1'])cache.set(key,'{}');
 call('cleanLocalWorkData([{id:7,local_drafts_expired:true},{id:9,local_drafts_expired:false}],[8])');
 assert.deepEqual([...cache.keys()].sort(),['ege-draft:1:9:1','ege-flags:1:7','ege-notes:2:7','ege-preferences:1']);
 context.localStorage.setItem=()=>{throw Error('storage is disabled')};
 call('examData.exam.closed=false;rememberAnswerChange(examData.answers[0])');
 assert.equal(call('dirty.get(1).local_saved'),false);
 assert.equal(node('#emergency-draft-download').hidden,false);
 for(const response of [{}, {ok:false}, {answer_revision:0}]){
  context.reply=response;
  await assert.rejects(call('api=async()=>reply;flush()'),/не подтвердил/);
  assert.equal(call('dirty.size'),1);
 }
 call("api=async()=>({answer_revision:2});notice('Другой конфликт',{exam_id:7,pool:2,rev:1})");
 await call('flush()');
 assert.equal(node('#message').textContent,'Другой конфликт');
 return true;
})();
