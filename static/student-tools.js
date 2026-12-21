let toolsConnected=true,toolsRetryBusy=false,toolsStorageError=false,toolsFlagsBusy=false;
function toolKey(kind,eid){return 'ege-'+kind+':'+me.id+':'+eid}
function readToolValue(key,fallback){try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}}
function writeToolValue(key,value){try{localStorage.setItem(key,JSON.stringify(value));return true}catch{toolsStorageError=true;return false}}
function readDraft(eid,pool){const v=readToolValue(toolKey('draft',eid)+':'+pool,null);return v&&v.exam_id===eid&&typeof v.text==='string'?v:null}
function storeDraft(pool,payload,rev){if(!me?.id)return;const a=examData?.exam?.id===payload.exam_id?examData.answers.find(a=>a.pool===pool):null;const saved=writeToolValue(toolKey('draft',payload.exam_id)+':'+pool,{...payload,rev,base_revision:payload.base_revision??a?.answer_revision??0,task_id:a?.task_id??payload.task_id,updated_at:Date.now()});toolsStatus();return saved}
function removeDraft(eid,pool,rev,requestId){const draft=readDraft(eid,pool);if(draft&&(!requestId||draft.request_id===requestId)&&(rev===undefined||draft.rev===rev))try{localStorage.removeItem(toolKey('draft',eid)+':'+pool)}catch{}}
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
function restoreLocalDrafts(previous){
 const {id,closed}=examData.exam;
 for(const a of examData.answers){
  delete a.unresolvedDraft;
  const entry=previous?.get(a.pool);
  const memory=entry?.exam_id===id&&entry.local_saved===false;
  const cached=memory?entry:readDraft(id,a.pool);
  if(!cached||(!memory&&cached.task_id!==a.task_id))continue;
  version=Math.max(version,cached.rev||0);
  if(cached.request_id&&cached.request_id===a.last_request_id){
   removeDraft(id,a.pool,cached.rev,cached.request_id);
   continue;
  }
  if(closed||cached.base_revision!==(a.answer_revision||0)){
   a.unresolvedDraft=true;
   if(memory)dirty.set(a.pool,{...entry,blocked:true});
   continue;
  }
  for(const field of ['text','scratch_code','stdin','program_output']){
   if(typeof cached[field]==='string')a[field]=cached[field];
  }
  a.savedAnswer=false;
  dirty.set(a.pool,{text:a.text,scratch_code:a.scratch_code||'',stdin:a.stdin||'',program_output:a.program_output||'',
   exam_id:id,base_revision:a.answer_revision||0,request_id:cached.request_id,rev:cached.rev||++version,local_saved:!memory});
 }
}
function toolsDownload(filename,text,type='text/plain;charset=utf-8'){const blob=new Blob([text],{type}),url=URL.createObjectURL(blob),link=document.createElement('a');link.href=url;link.download=filename;document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000)}
function pendingAnswerDrafts(){
 const eid=examData.exam.id;
 return examData.answers.flatMap(answer=>{
  const entry=dirty.get(answer.pool);
  const draft=entry?.exam_id===eid?entry:readDraft(eid,answer.pool);
  return draft?[{pool:answer.pool,draft}]:[];
 });
}
function updateDraftCount(){
 const button=document.querySelector('#download-drafts');
 if(!button||!examData?.exam)return;
 const count=pendingAnswerDrafts().length;
 button.textContent='↓ Черновики · '+count;
 button.title=count?'Скачать неотправленные ответы (JSON)':'Неотправленных ответов нет. Заметки и рисунок скачиваются отдельно в «Заметках».';
 button.setAttribute?.('aria-label',button.title+' Не отправлено: '+count);
}
function draftText(value){
 return [['text','Ответ'],['scratch_code','Python'],['stdin','Ввод'],['program_output','Вывод']]
  .filter(([key])=>value[key]).map(([key,title])=>title+': '+value[key]).join('\n')||'Пустой ответ';
}
async function showDraftConflict(a,local,server){
 const eid=examData.exam.id,box=document.querySelector('#local-draft-actions');
 const apply=document.querySelector('#apply-local-draft'),discard=document.querySelector('#discard-local-draft');
 const warning=document.querySelector('#local-draft-warning');
 box.hidden=false;
 apply.hidden=discard.hidden=true;
 for(const field of document.querySelectorAll('#answer,[data-answer-cell],#python-code,#python-stdin,#python-files,#run-python,#copy-output,#training-check,#training-check-all'))field.disabled=true;
 document.querySelector('#saved').textContent='Выберите версию ответа. Черновик не отправлен.';
 warning.textContent='Ответ изменён в другом окне. Сравните версии перед выбором.';
 if(!server){
  try{
   const fresh=await api('/exam?exam_id='+eid);
   if(!box.isConnected||dirty.get(a.pool)!==local)return;
   server=fresh.answers.find(x=>x.pool===a.pool&&x.task_id===a.task_id);
   if(!server||fresh.exam.closed)throw Error('Проверьте состояние работы.');
  }catch(error){
   warning.textContent+=' '+error.message+' Откройте задание повторно для сравнения.';
   return;
  }
 }
 const comparison=document.querySelector('#draft-comparison');
 comparison.innerHTML='<div><strong>Ваш черновик</strong><pre></pre></div><div><strong>На сервере</strong><pre></pre></div>';
 const [left,right]=comparison.querySelectorAll('pre');
 left.textContent=draftText(local);
 right.textContent=draftText(server);
 function unchanged(){
  const latest=dirty.get(a.pool)||readDraft(eid,a.pool);
  if(box.isConnected&&!examData.exam.closed&&latest&&latest.request_id===local.request_id)return true;
  notice('Версии изменились. Откройте задание заново.');
  return false;
 }
 apply.hidden=discard.hidden=false;
 apply.onclick=run(async()=>{
  if(!unchanged()||!confirm('Заменить показанный серверный ответ вашим черновиком?'))return;
  for(const key of ['text','scratch_code','stdin','program_output'])a[key]=local[key]||'';
  a.answer_revision=server.answer_revision;
  delete a.unresolvedDraft;
  delete a.check_result;
  delete a.review;
  rememberAnswerChange(a);
  renderExam();
  await flush();
 });
 discard.onclick=run(async()=>{
  if(!unchanged()||!confirm('Удалить показанный черновик и оставить серверный ответ?'))return;
  removeDraft(eid,a.pool,local.rev,local.request_id);
  dirty.delete(a.pool);
  delete a.unresolvedDraft;
  delete a.check_result;
  delete a.review;
  Object.assign(a,server);
  pending=pending.catch(()=>{});
  renderExam();
 });
}
function downloadPendingDrafts(){
 const drafts=pendingAnswerDrafts();
 if(drafts.length)toolsDownload('ege-'+examData.exam.id+'-unsaved.json',JSON.stringify(drafts,null,2),'application/json;charset=utf-8');
 else notice('Неотправленных ответов нет. Заметки и рисунок можно скачать отдельно в «Заметках».');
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
 updateDraftCount();
 const cached=dirty.get(a.pool)||readDraft(eid,a.pool),box=document.querySelector('#local-draft-actions');
 box.hidden=!cached;
 if(cached){
  const closed=examData.exam.closed;
  document.querySelector('#apply-local-draft').hidden=document.querySelector('#discard-local-draft').hidden=true;
  document.querySelector('#local-draft-warning').textContent=closed?'Работа закрыта. Остался неотправленный ответ. Скачайте черновики и обратитесь к учителю.':'Ответ ещё не отправлен. Заметки и рисунок сохраняются отдельно.';
  if(!closed&&cached.blocked)showDraftConflict(a,cached);
  else if(!closed&&cached.base_revision!==(a.answer_revision||0))showDraftConflict(a,cached,a);
 }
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
