let saveTimer, pending=Promise.resolve(), version=0;
const dirty=new Map();

function setSaveStatus(text){
 for(const selector of ['#saved','#python-save-status','#compact-save-status']){
  const target=document.querySelector(selector);
  if(target)target.textContent=text;
 }
 document.querySelector('#finish-review')?.dispatchEvent?.(new Event('answer-save-status'));
}
function showEmergencyDraftDownload(){
 const download=document.querySelector('#emergency-draft-download');
 if(download)download.hidden=![...dirty.values()].some(value=>value.local_saved===false);
}

function rememberAnswerChange(answer){
 const rev=++version;
 const payload={
  text:answer.text,
  program_output:answer.program_output,
  scratch_code:answer.scratch_code||'',
  stdin:answer.stdin||'',
  exam_id:examData.exam.id,
  base_revision:answer.answer_revision||0,
  request_id:Date.now()+'-'+Math.random(),
  rev
 };
 const firstChange=!dirty.has(answer.pool);
 dirty.set(answer.pool,payload);
 if(firstChange&&typeof updateDraftCount==='function')updateDraftCount();
 payload.local_saved=typeof storeDraft==='function'&&storeDraft(answer.pool,payload,rev)===true;
 if(typeof labelTaskButton==='function'){
  const button=document.querySelector('[data-pool="'+answer.pool+'"]');
  if(button)labelTaskButton(button,answer);
 }
 showEmergencyDraftDownload();
 setSaveStatus('Сохранение…');
}

function scheduleAnswerSave(){
 clearTimeout(saveTimer);
 saveTimer=setTimeout(async()=>{
  if(!dirty.size)return;
  if(typeof backgroundAllowsAttempt==='function'&&!backgroundAllowsAttempt()){
   setSaveStatus([...dirty.values()].every(value=>value.local_saved)
    ?'Сохранено в браузере. Ожидаем восстановление связи…'
    :'Черновик только в открытой вкладке. Скачайте его перед выходом.');
   showEmergencyDraftDownload();
   return;
  }
  // Ошибка PUT показывается в очереди, где известна конкретная правка.
  await flush().catch(error=>{if(!error.answerSave)notice(error.message)});
 },600);
}

function queueSave(pool,payload,rev){
 pending=pending.catch(()=>{}).then(async()=>{
  const answer=examData?.exam?.id===payload.exam_id?examData.answers.find(a=>a.pool===pool):null;
  if(!answer||examData.exam.closed)return;
  try{
   const base_revision=answer?.answer_revision??payload.base_revision??0;
   const result=await api('/answers/'+pool,{...payload,base_revision},'PUT');
   if(result?.ok===false||!Number.isSafeInteger(result?.answer_revision)||result.answer_revision<base_revision||
      (result.answer_revision===base_revision&&dirty.get(pool)?.rev===rev)){
    throw Error('Сервер не подтвердил запись ответа. Повторите отправку.');
   }
   if(answer)answer.answer_revision=result.answer_revision;

   const entry=dirty.get(pool);
   if(entry?.exam_id===payload.exam_id&&entry.rev===rev){
    dirty.delete(pool);
    const owner=message.saveOwner;
    if(owner?.exam_id===payload.exam_id&&owner.pool===pool&&owner.rev<=rev)notice('');
    if(answer)answer.savedAnswer=hasAnswer(payload,answer.kind);
    if(typeof removeDraft==='function')removeDraft(payload.exam_id,pool,rev,payload.request_id);
    if(typeof updateDraftCount==='function')updateDraftCount();
   }else if(entry?.exam_id===payload.exam_id&&answer){
    entry.base_revision=answer.answer_revision;
    if(typeof storeDraft==='function')entry.local_saved=storeDraft(pool,entry,entry.rev)===true;
   }

   if(answer){
    updateTaskColors();
    const box=document.querySelector('#local-draft-actions');
    if(box&&current===pool&&typeof readDraft==='function')box.hidden=!readDraft(payload.exam_id,pool);
   }
  }catch(error){
   const entry=dirty.get(pool);
   error.answerSave=true;
   if(entry?.exam_id!==payload.exam_id||entry.rev!==rev||examData?.exam?.id!==payload.exam_id||examData.exam.closed)throw error;
   const owner={exam_id:payload.exam_id,pool,rev};
   entry.failed=true;
   updateTaskColors();
   setSaveStatus('Ошибка сохранения: '+error.message);
   if(error.status===409){
    entry.blocked=true;
    if(typeof showDraftConflict==='function'&&current===pool)showDraftConflict(answer,entry);
    notice((entry.local_saved?'Черновик сохранён в браузере, но не отправлен: '
     :'Черновик остался в открытой вкладке. Скачайте его перед выходом. ')+error.message,owner);
   }else notice('Ответ не сохранён: '+error.message,owner);
   throw error;
  }
 });
 return pending;
}

async function flush(){
 clearTimeout(saveTimer);
 for(const [pool,value] of [...dirty]){
  if(value.blocked)continue;
  const {rev,blocked,local_saved,failed,...payload}=value;
  await queueSave(pool,payload,rev);
 }
 await pending;
 if([...dirty.values()].some(value=>value.blocked)){
  throw Error('Есть неотправленный черновик. Скачайте его или обновите работу для сравнения с ответом на сервере.');
 }
 if(!dirty.size){
  if(document.querySelector('#saved')&&!examData?.exam?.closed)setSaveStatus('Сохранено');
 }
 showEmergencyDraftDownload();
 if(typeof toolsStatus==='function')toolsStatus();
}

async function flushForNavigation(){
 if(examData?.exam?.closed){
  if([...dirty.values()].some(value=>!value.local_saved))
   throw Error('Черновик только в этой вкладке. Скачайте его перед выходом.');
  return;
 }
 if(typeof toolsConnected!=='undefined'&&!toolsConnected){
  for(const [pool,value] of dirty){
   if(!storeDraft(pool,value,value.rev))throw Error('Память браузера недоступна. Скачайте черновик.');
  }
  return;
 }
 try{
  await flush();
 }catch(error){
  if(typeof storeDraft!=='function')throw error;
  for(const [pool,value] of dirty){
   if(!storeDraft(pool,value,value.rev)){
    throw Error('Не удалось сохранить черновик в браузере. Скачайте его перед выходом.');
   }
  }
  if(!error.answerSave)notice('Неотправленные ответы сохранены в этом браузере. Отправка повторится после восстановления связи.');
 }
}

function confirmFinish(){
 return new Promise(resolve=>{
  const examId=examData.exam.id;
  const training=examData.exam.mode==='training';
  const dialog=document.createElement('dialog');
  dialog.id='finish-review';
  dialog.setAttribute('aria-labelledby','finish-review-title');
  dialog.innerHTML=`<h2 id="finish-review-title">Завершить ${training?'тренировку':'экзамен'}?</h2>
   <p>После сдачи редактирование ответов будет закрыто.</p>
   <div id="finish-review-tasks"></div>
   <p id="finish-review-status" role="status"></p>
   <div class="finish-review-actions">
    <button type="button" id="retry-finish-save" class="secondary">Повторить отправку</button>
    <button type="button" id="download-finish-drafts" class="secondary">Скачать черновики (JSON)</button>
    <button type="button" id="cancel-finish" class="secondary" autofocus>Продолжить работу</button>
    <button type="button" id="confirm-finish">Завершить и заблокировать ответы</button>
   </div>`;
  const summary=dialog.querySelector('#finish-review-tasks');
  const status=dialog.querySelector('#finish-review-status');
  const retry=dialog.querySelector('#retry-finish-save');
  const download=dialog.querySelector('#download-finish-drafts');
  const confirm=dialog.querySelector('#confirm-finish');
  let summaryHtml='';
  let saving=false;
  const isCurrent=()=>examData?.exam?.id===examId&&!examData.exam.closed;
  const drafts=()=>typeof pendingAnswerDrafts==='function'
   ?pendingAnswerDrafts():[...dirty].map(([pool,draft])=>({pool,draft}));
  function group(title,items){
   return `<div class="finish-review-group" role="group" aria-label="${title}"><h3>${title} · ${items.length}</h3><div class="finish-review-numbers">${items.map(({pool})=>
    `<button type="button" class="secondary" data-review-task="${pool}" aria-label="Перейти к заданию ${taskNumber(pool)}">${taskNumber(pool)}</button>`
   ).join('')||'<span class="muted">Нет</span>'}</div></div>`;
  }
  function update(){
   const pendingDrafts=isCurrent()?drafts():[];
   retry.hidden=download.hidden=!pendingDrafts.length;
   download.textContent='Скачать черновики ('+pendingDrafts.length+', JSON)';
   retry.disabled=saving;
   confirm.disabled=saving||!isCurrent();
   if(!isCurrent())return;
   const unanswered=examData.answers.filter(a=>!hasAnswer(a));
   const flagged=examData.answers.filter(a=>a.flagged);
   const filled=examData.answers.length-unanswered.length;
   const html='<p><strong>С ответом: '+filled+' из '+examData.answers.length+'</strong> · Без ответа: '+unanswered.length+'</p>'+
    (pendingDrafts.length?group('Не отправлены',pendingDrafts):'')+
    (unanswered.length?group('Без ответа',unanswered):'')+
    (flagged.length?group('Вернуться позже',flagged):'');
   if(html!==summaryHtml){
    const focused=summary.contains(document.activeElement);
    summary.innerHTML=summaryHtml=html;
    if(focused)dialog.querySelector('#cancel-finish').focus();
   }
  }
  async function send(finish){
   if(saving||!isCurrent())return;
   saving=true;
   let submitting=false;
   stopPython();
   status.textContent='Сохраняем ответы…';
   update();
   try{
    await flush();
    if(!isCurrent()){
     status.textContent='Работа уже закрыта. Вернитесь к работе, чтобы проверить её статус.';
    }else if(drafts().length){
     status.textContent='Остались локальные черновики. Откройте отмеченные задания и сравните ответы с сервером.';
    }else if(finish&&dialog.open){
     submitting=true;
     status.textContent='Сдаём работу…';
     await api('/finish?exam_id='+examId,{});
     dialog.close('finish');
    }else{
     status.textContent='Все ответы сохранены.';
    }
   }catch(error){
    status.textContent=error.message;
    if(submitting){
     confirm.textContent='Повторить сдачу';
     confirm.parentElement.prepend(confirm);
     status.textContent+=' Сдача не подтверждена.';
    }
   }finally{
    saving=false;
    if(dialog.open){
     update();
     if(submitting)confirm.focus();
    }
   }
  }
  summary.onclick=event=>{
   const button=event.target.closest('[data-review-task]');
   if(button&&!saving)dialog.close(button.dataset.reviewTask);
  };
  retry.onclick=()=>send(false);
  download.onclick=()=>downloadPendingDrafts();
  confirm.onclick=()=>send(true);
  dialog.querySelector('#cancel-finish').onclick=()=>{if(!saving)dialog.close()};
  dialog.oncancel=event=>{if(saving)event.preventDefault()};
  dialog.addEventListener('answer-save-status',update);
  dialog.onclose=()=>{const decision=dialog.returnValue;dialog.remove();resolve(decision)};
  document.body.append(dialog);
  update();
  dialog.showModal();
 });
}
