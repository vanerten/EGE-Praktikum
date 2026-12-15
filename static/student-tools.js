let toolsConnected=true,toolsRetryBusy=false,toolsStorageError=false,toolsFlagsBusy=false;
function toolKey(kind,eid){return 'ege-'+kind+':'+me.id+':'+eid}
function readToolValue(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
function writeToolValue(key,value){try{localStorage.setItem(key,JSON.stringify(value));return true}catch{toolsStorageError=true;return false}}
function readDraft(eid,pool){const v=readToolValue(toolKey('draft',eid)+':'+pool,null);return v&&v.exam_id===eid&&typeof v.text==='string'?v:null}
function storeDraft(pool,payload,rev){if(!me?.id)return;const a=examData?.exam?.id===payload.exam_id?examData.answers.find(a=>a.pool===pool):null;const saved=writeToolValue(toolKey('draft',payload.exam_id)+':'+pool,{...payload,rev,base_revision:payload.base_revision??a?.answer_revision??0,task_id:a?.task_id??payload.task_id,updated_at:Date.now()});toolsStatus();return saved}
function removeDraft(eid,pool,rev){const draft=readDraft(eid,pool);if(draft&&(rev===undefined||draft.rev===rev))try{localStorage.removeItem(toolKey('draft',eid)+':'+pool)}catch{}}
function cleanLocalWorkData(exams,deletedIds=[],expiredIds){
 const expired=new Set(expiredIds??exams.filter(exam=>exam.local_drafts_expired).map(exam=>exam.id));
 const deleted=new Set(deletedIds);
 if(!expired.size&&!deleted.size)return;
 const prefix=new RegExp('^ege-(draft|notes|flags):'+me.id+':(\\d+)(?::\\d+)?$');
 try{
  for(let index=localStorage.length-1;index>=0;index--){
   const key=localStorage.key(index),match=prefix.exec(key);
   if(!match)continue;
   const id=Number(match[2]);
   if(deleted.has(id)||(match[1]!=='flags'&&expired.has(id)))localStorage.removeItem(key);
  }
 }catch{}
}
function toolsConnection(ok){toolsConnected=ok;toolsStatus()}
function toolsStatus(){
 if(typeof backgroundShowStatus==='function')backgroundShowStatus();
 const target=document.querySelector('#connection-status');if(!target)return;
 const paused=typeof backgroundJobs!=='undefined'&&backgroundJobs.get('drafts')?.paused;
 const wait=typeof backgroundRetrySeconds==='function'?backgroundRetrySeconds():0;
 let text;
 if(toolsStorageError)text='Память браузера недоступна или заполнена. Скачайте черновик.';
 else if(paused)text='Черновик сохранён в браузере. Проверьте вход и доступ к работе, затем обновите страницу.';
 else if(!toolsConnected)text='Нет связи с сервером. Черновики сохраняются в этом браузере.'+(wait?' Пауза перед повтором: '+wait+' с.':'');
 else if([...dirty.values()].some(value=>value.blocked))text='Черновик сохранён в браузере. Требуется сравнение с ответом на сервере.';
 else text=dirty.size?'Связь есть. Отправка сохранённых черновиков…':'Связь с сервером есть';
 if(target.textContent!==text)target.textContent=text;
 target.className='connection-status '+(toolsConnected&&!toolsStorageError&&!paused?'connected':'disconnected');
}
function restoreLocalDrafts(){for(const a of examData.answers){const cached=readDraft(examData.exam.id,a.pool);if(!cached||cached.task_id!==a.task_id)continue;version=Math.max(version,cached.rev||0);if(cached.request_id&&cached.request_id===a.last_request_id){removeDraft(examData.exam.id,a.pool);continue}if(examData.exam.closed||cached.base_revision!==(a.answer_revision||0))continue;for(const field of ['text','scratch_code','stdin','program_output'])if(typeof cached[field]==='string')a[field]=cached[field];a.savedAnswer=false;dirty.set(a.pool,{text:a.text,scratch_code:a.scratch_code||'',stdin:a.stdin||'',program_output:a.program_output||'',exam_id:examData.exam.id,base_revision:a.answer_revision||0,request_id:cached.request_id,rev:cached.rev||++version,local_saved:true})}}
function toolsDownload(filename,text,type='text/plain;charset=utf-8'){const blob=new Blob([text],{type}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function pendingAnswerDrafts(){
 const eid=examData.exam.id;
 return examData.answers.flatMap(answer=>{
  const entry=dirty.get(answer.pool);
  const draft=entry?.exam_id===eid?entry:readDraft(eid,answer.pool);
  return draft?[{pool:answer.pool,draft}]:[];
 });
}
function downloadPendingDrafts(){
 const drafts=pendingAnswerDrafts();
 if(drafts.length)toolsDownload('ege-'+examData.exam.id+'-unsaved.json',JSON.stringify(drafts,null,2),'application/json;charset=utf-8');
}
function applyStudentPreferences(){const p=readToolValue('ege-preferences:'+me?.id,{}),rootStyle=document.documentElement.style;rootStyle.setProperty('--condition-font',Math.max(14,Math.min(32,Number(p.condition)||18))+'px');rootStyle.setProperty('--code-font',Math.max(12,Math.min(28,Number(p.code)||15))+'px');rootStyle.setProperty('--dock-top',Math.max(25,Math.min(85,Number(p.split)||70))+'dvh')}
function bindStudentTools(){
 applyStudentPreferences();toolsStatus();const a=examData.answers.find(a=>a.pool===current),eid=examData.exam.id;
 const emergency=document.querySelector('#emergency-draft-download');
 if(emergency){
  emergency.hidden=![...dirty.values()].some(value=>value.local_saved===false);
  emergency.onclick=downloadPendingDrafts;
 }
 const prefs=readToolValue('ege-preferences:'+me.id,{});
 for(const [id,key,initial] of [['#condition-font','condition',18],['#code-font','code',15]]){const input=document.querySelector(id);input.value=prefs[key]||initial;input.oninput=()=>{const p=readToolValue('ege-preferences:'+me.id,{});p[key]=Number(input.value);writeToolValue('ege-preferences:'+me.id,p);applyStudentPreferences()}}
 const flags=readToolValue(toolKey('flags',eid),{});for(const answer of examData.answers)if(Object.hasOwn(flags,answer.pool))answer.flagged=flags[answer.pool];
 function showFlags(){for(const answer of examData.answers){const b=document.querySelector('[data-pool="'+answer.pool+'"]');if(b){b.classList.toggle('flagged',!!answer.flagged);labelTaskButton(b,answer)}}const button=document.querySelector('#flag-task');button.textContent=a.flagged?'★ Отмечено: вернуться позже':'☆ Вернуться позже';button.setAttribute('aria-pressed',String(!!a.flagged))}
 showFlags();document.querySelector('#flag-task').onclick=()=>{a.flagged=!a.flagged;const flags=readToolValue(toolKey('flags',eid),{});flags[a.pool]=a.flagged;writeToolValue(toolKey('flags',eid),flags);showFlags();syncStudentFlags().catch(()=>{})};
 document.querySelector('#download-code').onclick=()=>toolsDownload('ege-'+eid+'-task-'+a.pool+'.py',a.kind==='code'?a.text:a.scratch_code||'');
 document.querySelector('#download-drafts').onclick=downloadPendingDrafts;
 const cached=readDraft(eid,a.pool),box=document.querySelector('#local-draft-actions');box.hidden=!cached;
 if(cached){document.querySelector('#local-draft-warning').textContent=examData.exam.closed?'В браузере остался неотправленный черновик. Работа закрыта: скачайте его и обратитесь к учителю.':cached.base_revision!==(a.answer_revision||0)?'На сервере ответ изменён в другом окне. Локальный черновик не заменяет его автоматически.':'Есть локальный черновик, ожидающий отправки.';
 document.querySelector('#apply-local-draft').hidden=examData.exam.closed;document.querySelector('#apply-local-draft').onclick=async()=>{if(!confirm('Использовать локальный черновик вместо текущего ответа на сервере?'))return;for(const field of ['text','scratch_code','stdin','program_output'])if(typeof cached[field]==='string')a[field]=cached[field];const rev=++version,payload={text:a.text,scratch_code:a.scratch_code||'',stdin:a.stdin||'',program_output:a.program_output||'',exam_id:eid,base_revision:a.answer_revision||0,request_id:Date.now()+'-'+Math.random()};dirty.set(a.pool,{...payload,rev,local_saved:storeDraft(a.pool,payload,rev)===true});renderExam();try{await flush()}catch(error){if(!error.answerSave)notice(error.message)}};
 document.querySelector('#discard-local-draft').onclick=run(async()=>{if(!confirm('Удалить локальный черновик этого задания и загрузить ответ с сервера?'))return;removeDraft(eid,a.pool);dirty.delete(a.pool);await student(eid)});}
 bindDockDivider();
}
async function syncStudentFlags(){if(toolsFlagsBusy||me?.role!=='student'||!examData?.exam)return;toolsFlagsBusy=true;try{const eid=examData.exam.id,key=toolKey('flags',eid),flags=readToolValue(key,{});for(const [pool,flagged] of Object.entries(flags)){await api('/exams/'+eid+'/flags/'+pool,{flagged},'PUT');const latest=readToolValue(key,{});if(latest[pool]===flagged){delete latest[pool];writeToolValue(key,latest)}}}finally{toolsFlagsBusy=false}}
function bindDockDivider(){let divider=document.querySelector('#dock-divider');if(!divider){divider=document.createElement('div');divider.id='dock-divider';divider.tabIndex=0;divider.setAttribute('role','separator');divider.setAttribute('aria-orientation','horizontal');divider.setAttribute('aria-label','Высота окон Python и заметок');divider.setAttribute('aria-valuemin','25');divider.setAttribute('aria-valuemax','85');document.body.append(divider)}
 function change(value){const p=readToolValue('ege-preferences:'+me.id,{});p.split=Math.max(25,Math.min(85,value));writeToolValue('ege-preferences:'+me.id,p);applyStudentPreferences();divider.setAttribute('aria-valuenow',Math.round(p.split))}
 divider.setAttribute('aria-valuenow',readToolValue('ege-preferences:'+me.id,{}).split||70);
 divider.onpointerdown=e=>{e.preventDefault();divider.setPointerCapture(e.pointerId);divider.dragging=true};divider.onpointermove=e=>{if(divider.dragging)change(e.clientY/window.innerHeight*100)};divider.onpointerup=divider.onpointercancel=divider.onlostpointercapture=()=>divider.dragging=false;
 divider.onkeydown=e=>{const old=Number(readToolValue('ege-preferences:'+me.id,{}).split)||70;if(['ArrowUp','ArrowDown','Home','End'].includes(e.key)){e.preventDefault();change(e.key==='Home'?25:e.key==='End'?85:old+(e.key==='ArrowUp'?-5:5))}};
}
async function retryStudentDrafts(){
 if(toolsRetryBusy||me?.role!=='student'||!examData?.exam)return;
 toolsRetryBusy=true;
 try{
  if(!examData.exam.closed&&[...dirty.values()].some(value=>!value.blocked))await flush();
  await syncStudentFlags();
  if(notesState?.dirty)await saveNotesNow();
 }finally{toolsRetryBusy=false;toolsStatus()}
}
startBackgroundJob('drafts',retryStudentDrafts,5000,()=>{
 if(typeof me==='undefined'||me?.role!=='student'||!examData?.exam)return false;
 const flags=readToolValue(toolKey('flags',examData.exam.id),{});
 return (!examData.exam.closed&&[...dirty.values()].some(value=>!value.blocked))||Object.keys(flags).length>0||!!notesState?.dirty;
},{visibleOnly:false});
