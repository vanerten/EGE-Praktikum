function bindUntimed(form){
 const input=form.elements.duration;if(!input||form.elements.untimed)return;
 const label=document.createElement('label');label.innerHTML='<input type="checkbox" name="untimed"> Без ограничения времени';input.closest('label').before(label);
 const toggle=form.elements.untimed;toggle.checked=Number(input.value)===0;if(toggle.checked)input.value='60';
 const update=()=>{input.disabled=toggle.checked};toggle.onchange=update;update();
}
function variantDuration(form){return form.elements.untimed?.checked?0:Number(form.elements.duration.value)}
// Independent pages and filters. Detached panels retain unsaved forms.
let teacherReady=false,teacherGeneration=0,studentListGeneration=0;
const teacherLists={bank:{page:1,page_size:20,q:'',pool:0,topic:'',difficulty:'',max_minutes:0},works:{page:1,page_size:20,q:'',day:'',archive:'active',class_filter:'*',subgroup_filter:'*',manual_review:false},students:{page:1,page_size:20,q:'',class_filter:'*',subgroup_filter:'*',order:'surname-asc',archive:'active'},history:{page:1,page_size:20}};
const rememberedWorkFilters=['q','day','archive','class_filter','subgroup_filter','manual_review'];
try{
 const saved=JSON.parse(sessionStorage.getItem('ege-work-filters')||'{}');
 for(const key of rememberedWorkFilters){
  if(typeof saved[key]===typeof teacherLists.works[key])teacherLists.works[key]=saved[key];
 }
}catch{}
function rememberWorkFilters(){
 try{
  sessionStorage.setItem('ege-work-filters',JSON.stringify(
   Object.fromEntries(rememberedWorkFilters.map(key=>[key,teacherLists.works[key]]))));
 }catch{}
}
const teacherExpanded=new Map();
const selectedWorks=new Map();
async function showClassroomConnection(){
 const {port,addresses}=await api('/admin/connection');
 const dialog=contentDialog('Подключение класса');
 dialog.classList.add('classroom-connection-dialog');
 const body=dialog.querySelector('#content-dialog-body');
 if(!addresses.length){
  body.innerHTML='<p>Сетевой адрес не найден. Проверьте, что компьютер подключён к школьной сети. Возможные адреса также указаны в окне запуска сервера.</p>';
  dialog.showModal();
  return;
 }
 body.innerHTML=`<div data-connection-controls>
  <label for="classroom-address">Адрес компьютера учителя</label>
  <select id="classroom-address">${addresses.map(address=>`<option>${esc(address)}</option>`).join('')}</select>
  <p class="muted">Если адресов несколько, выберите адрес школьной сети. Перед уроком откройте его с одного компьютера ученика.</p>
  <label for="classroom-url">Ссылка для учеников</label>
  <input id="classroom-url" type="text" readonly>
  <button type="button" id="copy-classroom-url">Скопировать адрес</button>
  <button type="button" id="show-classroom-url" class="secondary">Показать на проекторе</button>
  <p id="classroom-copy-status" role="status"></p>
 </div>
 <div data-connection-projector hidden>
  <p>Откройте этот адрес в браузере</p>
  <p class="classroom-projected-url"></p>
  <p>Войдите по фамилии и пятизначному коду или зарегистрируйтесь.</p>
  <button type="button" id="leave-classroom-projector" class="secondary">Вернуться к выбору адреса</button>
 </div>`;
 const address=body.querySelector('#classroom-address');
 const field=body.querySelector('#classroom-url');
 const status=body.querySelector('#classroom-copy-status');
 const controls=body.querySelector('[data-connection-controls]');
 const projector=body.querySelector('[data-connection-projector]');
 const show=body.querySelector('#show-classroom-url');
 const leave=body.querySelector('#leave-classroom-projector');
 if(addresses.includes(location.hostname))address.value=location.hostname;
 function update(){
  field.value='http://'+address.value+':'+port;
  projector.querySelector('.classroom-projected-url').textContent=field.value;
  status.textContent='';
 }
 address.onchange=update;
 update();
 const copy=body.querySelector('#copy-classroom-url');
 copy.onclick=async()=>{
  if(navigator.clipboard?.writeText){
   try{
    await navigator.clipboard.writeText(field.value);
    status.textContent='Адрес скопирован.';
    return;
   }catch{} // On a plain HTTP LAN, use the selected text.
  }
  field.focus();
  field.select();
  let copied=false;
  try{copied=document.execCommand?.('copy')===true}catch{}
  if(copied){
   status.textContent='Адрес скопирован.';
   copy.focus();
  }else status.textContent='Адрес выделен. Нажмите Ctrl+C, чтобы скопировать.';
 };
 function projection(active){
  controls.hidden=active;
  projector.hidden=!active;
  dialog.classList.toggle('classroom-projector',active);
  (active?leave:show).focus();
 }
 show.onclick=()=>projection(true);
 leave.onclick=()=>projection(false);
 dialog.showModal();
}
function printLinks(scope,id){return `<div class="content-tools print-links">${[['tasks','Печать заданий'],['answers','Лист ответов'],['reference','Эталон учителя']].map(([kind,title])=>`<a class="button-link" href="/api/admin/print/${scope}/${id}?kind=${kind}" target="_blank" rel="noopener">${title}</a>`).join('')}</div>`}
async function openInlineWork(button){
 const panel=button.closest('[data-admin-section]'),target=panel.querySelector('#results');
 ensureSavedFeedback(target);
 const previous=panel.querySelector('[data-work-results]'),row=document.createElement('tr'),cell=document.createElement('td');
 row.dataset.workResults=button.dataset.result;cell.colSpan=button.closest('tr').children.length;row.append(cell);
 const tools=document.createElement('div'),collapse=document.createElement('button');
 tools.className='work-result-tools';collapse.type='button';collapse.className='secondary';collapse.textContent='Свернуть';collapse.disabled=true;
 collapse.onclick=run(()=>{
  ensureSavedFeedback(target);target.dataset.examId='0';target.replaceChildren();panel.append(target);row.remove();button.focus();
 });
 tools.append(collapse);cell.append(tools);
 cell.append(target);previous?.remove();button.closest('tr').after(row);
 target.dataset.examId=button.dataset.result;
 target.innerHTML='<p role="status">Загрузка работы…</p>';
 const buttons=[...panel.querySelectorAll('[data-result]')].map(item=>[item,item.disabled]);
 buttons.forEach(([item])=>item.disabled=true);
 try{await showResults(Number(button.dataset.result),'#results')}
 catch(error){target.textContent='Не удалось загрузить работу. Повторите просмотр.';throw error}
 finally{buttons.forEach(([item,disabled])=>item.disabled=disabled);collapse.disabled=false}
}
function bindReviewQueue(target,result){
 if(!result.closed)return;
 if(result.review){
  const open=document.createElement('button');
  open.type='button';
  open.textContent='Ручная проверка';
  open.dataset.manualOpen='';
  open.onclick=run(()=>{ensureSavedFeedback(target);openManualReview(result)});
  target.prepend(open);
 }
 const inQueue=teacherLists.works.manual_review;
 const count=target.querySelectorAll('[data-pending-grade]').length;
 if(!inQueue&&!count)return;
 function focusPending(){
  const unanswered=target.querySelector('[data-pending-grade]');
  if(!unanswered)return false;
  unanswered.open=true;
  unanswered.querySelector('[name=score]').focus();
  return true;
 }
 const next=document.createElement('button');
 next.type='button';
 next.className='secondary';
 next.textContent=inQueue?'Следующий непроверенный ответ':'К непроверенным ответам ('+count+')';
 next.onclick=run(async()=>{
  ensureSavedFeedback(target);
  if(focusPending())return;
  if(!inQueue)return;
  next.disabled=true;
  try{
   teacherLists.works.page=1;
   await teacher(true);
   const first=document.querySelector('#admin-panel-works [data-result]');
   if(first)await openInlineWork(first);
   else notice('По выбранным фильтрам все работы проверены.');
  }finally{next.disabled=false}
 });
 target.prepend(next);
 if(inQueue&&!focusPending())next.focus();
}
function openWorkTimeDialog(exam){
 const dialog=contentDialog('Добавить время'),body=dialog.querySelector('#content-dialog-body');
 dialog.classList.add('work-time-dialog');
 body.innerHTML=`<p>Работа №${exam.id} · ${esc(exam.name)}</p><form data-resume-exam="${exam.id}"><label>Дополнительное время, минут<input name="minutes" type="number" min="1" max="1440" step="1" value="30" required></label><p class="muted">Отсчёт начнётся сразу после разрешения. Вариант и ответы сохранятся. Ученик уже мог видеть результат проверки.</p><button>Добавить время</button></form>`;
 const form=body.querySelector('form');
 form.onsubmit=run(async()=>{
  const minutes=Number(new FormData(form).get('minutes'));
  if(!confirm(`Разрешить ученику «${exam.name}» доделать работу №${exam.id}? Дополнительные ${minutes} мин. начнутся сейчас. Вариант и ответы сохранятся. После завершения ученик уже мог видеть результат проверки.`))return;
  const button=form.querySelector('button');button.disabled=true;
  try{
   const result=await api('/admin/exams/'+exam.id+'/resume',{minutes});dialog.close();await teacher();
   notice((result.deadline!==-1?'Работа возобновлена до '+new Date(result.deadline*1000).toLocaleString('ru'):'Работа возобновлена без ограничения времени')+'. Попросите ученика обновить статус работы. Изменённые ответы потребуют повторной оценки.');
  }finally{button.disabled=false}
 });
 dialog.showModal();form.elements.minutes.focus();form.elements.minutes.select();
}
function bindVariantActions(panel,variants,groups){
 panel.querySelectorAll('[data-edit-variant]').forEach(button=>button.onclick=()=>openVariantEditor(variants.find(v=>v.id===Number(button.dataset.editVariant)),groups));
 panel.querySelectorAll('[data-delete-variant]').forEach(button=>button.onclick=run(async()=>{
  const variant=variants.find(v=>v.id===Number(button.dataset.deleteVariant));
  if(!confirm(`Удалить из списка вариант «${variant.title}» (код ${variant.variant_code})?\nВход по коду закроется, неначатые назначения будут отменены. Начатые работы, ответы и задания банка сохранятся.\nВариант из незавершённой сессии сначала нужно снять с проведения, закрыв сессию.`))return;
  button.disabled=true;try{await api('/admin/fixed-variants/'+variant.id,{revision:variant.revision},'DELETE');await teacher();notice('Вариант удалён из списка и закрыт для новой выдачи. Начатые работы сохранены.')}finally{button.disabled=false}
 }));
}
function bindVariantProgress(form,currentLinked=true){
 const bar=document.createElement('div');
 bar.className='variant-progress';
 bar.innerHTML='<span role="status"></span><button type="button" class="secondary">К пропуску</button>';
 form.prepend(bar);
 const jump=bar.querySelector('button'),group=form.elements.linked_group;
 const slots=Array.from({length:27},(_,i)=>form.elements['task_'+(i+1)]);
 const linkedSelected=()=>group.value==='current'?currentLinked:!!group.value;
 function update(){
  const missing=slots.filter(field=>!field.value);
  const linked=linkedSelected();
  const numbers=missing.filter(field=>!field.disabled).map(field=>field.name.slice(5));
  const text=[`Выбрано: ${slots.length-missing.length} из 27`,linked?'Связка 19–21 выбрана':'Связка 19–21 не выбрана'];
  if(numbers.length)text.push('Не выбрано: '+numbers.slice(0,5).join(', ')+(numbers.length>5?'…':''));
  bar.querySelector('span').textContent=text.join(' · ');
  jump.hidden=linked&&!missing.length;
 }
 jump.onclick=()=>{
  const target=linkedSelected()?slots.find(field=>!field.value):group;
  if(target){
   target.scrollIntoView({block:'center'});
   target.focus({preventScroll:true});
  }
 };
 form.addEventListener('change',event=>{
  if(event.target===group||slots.includes(event.target))update();
 });
 update();
}
function openVariantEditor(variant,groups){
 if(variant.practice)return openPracticeEditor(variant);
 const dialog=contentDialog('Редактирование варианта №'+variant.id),body=dialog.querySelector('#content-dialog-body'),original=new Map(variant.tasks.map(task=>[task.pool,task]));
 const available=groups.filter(g=>g.enabled&&!g.deleted&&g.tasks.length===3&&g.tasks.every(t=>t.enabled&&!t.deleted));
 body.innerHTML=`<p>Текущий код: <strong>${esc(variant.variant_code)}</strong>. Если есть назначения, начатые работы или сессии, сохранение создаст отдельный вариант с новым кодом. Иначе код сохранится. Начатые работы и время учеников не меняются.</p><form id="edit-fixed-variant"><label>Название<input name="title" maxlength="200" value="${esc(variant.title)}" required></label><label>Время, минут<input name="duration" type="number" min="1" max="1440" value="${variant.duration}" required></label><label>Задания 19–21<select name="linked_group"><option value="current">Сохранить текущие задания 19–21</option>${variant.practice?'<option value="none">Не включать 19–21</option>':''}${available.map(g=>`<option value="${g.id}">${esc(g.title)}</option>`).join('')}</select></label>${Array.from({length:27},(_,i)=>{const n=i+1,task=original.get(n);return `<label>№${n}<select name="task_${n}" ${n>=19&&n<=21?'disabled':!variant.practice?'required':''}><option value="">${variant.practice?'Не включать':'Выберите задание'}</option>${task?`<option value="${task.id}" selected>№${task.id} · ${esc(task.title)}</option>`:''}</select></label>`}).join('')}<button>Сохранить вариант</button><p id="variant-edit-status" role="status"></p></form>`;
 const form=body.querySelector('form'),status=body.querySelector('#variant-edit-status');bindUntimed(form);
 form.elements.linked_group.onchange=()=>{const choice=form.elements.linked_group.value,group=available.find(g=>g.id===Number(choice));for(const n of [19,20,21]){const select=form.elements['task_'+n],task=choice==='current'?original.get(n):group?.tasks.find(t=>t.pool===n);select.replaceChildren(new Option(variant.practice?'Не включать':'Выберите задание',''));if(task)select.add(new Option('№'+task.id+' · '+task.title,task.id));select.value=task?String(task.id):''}};
 form.onsubmit=async event=>{event.preventDefault();const values={title:form.elements.title.value,duration:variantDuration(form),revision:variant.revision,task_ids:Array.from({length:27},(_,i)=>Number(form.elements['task_'+(i+1)].value)).filter(Boolean)},button=form.querySelector('button:not([type])');button.disabled=true;
  try{const result=await api('/admin/fixed-variants/'+variant.id,values,'PUT');dialog.close();await teacher();notice(result.unchanged?'Изменений нет.':result.versioned?'Создана новая редакция №'+result.id+'. Новый код: '+result.variant_code+'. Прежние назначения и работы сохранены.':'Вариант обновлён. Код сохранён: '+result.variant_code)}catch(error){status.textContent=error.message}finally{button.disabled=false}
 };bindVariantProgress(form,variant.linked_group_valid);bindTaskChoices(body);dialog.showModal();
}
function setupPracticePicker(form,initial=[]){
 const chosen=new Map(initial.map(task=>[task.id,{id:task.id,pool:(task.pool-1)%27+1,title:task.title}]));
 form.practiceTasks=chosen;
 const basket=document.createElement('div');basket.className='practice-selection';basket.innerHTML='<h4>Выбранные задания <span data-count></span></h4><p class="muted">До 27 разных заданий, в том числе несколько из одного пула. Добавляйте задания кнопкой рядом с выбором. Задания 19–21 выбирайте из соответствующих связок.</p><ul data-practice-selected></ul><p data-picker-status role="status"></p>';
 form.querySelector('button:not([type])').before(basket);
 function render(){basket.querySelector('[data-count]').textContent=chosen.size+'/27';basket.querySelector('ul').innerHTML=Array.from(chosen.values()).sort((a,b)=>a.pool-b.pool||a.id-b.id).map(task=>`<li>Пул ${task.pool} · ${esc(task.title)} <button type="button" class="secondary" data-remove-practice="${task.id}">Убрать №${task.id}</button></li>`).join('');basket.querySelectorAll('[data-remove-practice]').forEach(button=>button.onclick=()=>{chosen.delete(Number(button.dataset.removePractice));render()})}
 form.querySelectorAll('select[name^="task_"]').forEach(select=>{const button=document.createElement('button');button.type='button';button.className='secondary';button.textContent='Добавить из пула '+select.name.split('_')[1];select.closest('label').after(button);button.onclick=()=>{const id=Number(select.value);if(!id){basket.querySelector('[data-picker-status]').textContent='Сначала выберите задание.';return}if(!chosen.has(id)&&chosen.size>=27){basket.querySelector('[data-picker-status]').textContent='В подборке может быть не более 27 заданий.';return}chosen.set(id,{id,pool:Number(select.name.split('_')[1]),title:select.selectedOptions[0].textContent});basket.querySelector('[data-picker-status]').textContent='Задание добавлено.';render()}});
 render();
}
function explanationPolicyField(value=null){
 return `<label>Пояснения к решению<select name="show_explanations"><option value="" ${value==null?'selected':''}>По настройкам проведения</option><option value="1" ${value==1?'selected':''}>Показывать</option><option value="0" ${value==0&&value!=null?'selected':''}>Скрывать</option></select></label>`;
}
function readExplanationPolicy(form){const value=form.elements.show_explanations.value;return value===''?null:value==='1'}
function explanationEditor(task){
 return `<details><summary>Пояснение к решению</summary><form data-edit-explanation="${task.id}"><label>Как решить задание<textarea name="solution_explanation" maxlength="20000" rows="4">${esc(task.solution_explanation||'')}</textarea></label><p class="muted">Текст общий для тренировок с этой версией задания. Пустое поле удаляет пояснение.</p><button>Сохранить пояснение</button><span role="status"></span></form></details>`;
}
function bindExplanationEditors(container){
 container.querySelectorAll('[data-edit-explanation]').forEach(form=>form.onsubmit=run(async()=>{
  const explanation=form.elements.solution_explanation.value;
  await api('/admin/tasks/'+form.dataset.editExplanation+'/explanation',{solution_explanation:explanation},'PUT');
  container.querySelectorAll('[data-edit-explanation]').forEach(other=>{if(other.dataset.editExplanation===form.dataset.editExplanation&&other.elements.solution_explanation.value===other.elements.solution_explanation.defaultValue){other.elements.solution_explanation.defaultValue=explanation}});
  form.elements.solution_explanation.defaultValue=explanation;
  form.querySelector('[role=status]').textContent='Пояснение сохранено';
 }));
}
function openPracticeEditor(variant){
 const dialog=contentDialog('Редактирование подборки №'+variant.id),body=dialog.querySelector('#content-dialog-body');
 body.innerHTML=`<p>Начатые работы сохранят прежние задания. При наличии назначений или работ будет создана новая редакция с новым кодом.</p><form><label>Название<input name="title" maxlength="200" value="${esc(variant.title)}" required></label><label>Время, минут<input name="duration" type="number" min="1" max="1440" value="${variant.duration}" required></label>${explanationPolicyField(variant.show_explanations)}${Array.from({length:27},(_,i)=>`<label>Пул ${i+1}<select name="task_${i+1}"><option value="">Выберите задание</option></select></label>`).join('')}<button>Сохранить подборку</button><p data-edit-status role="status"></p></form>`;
 const form=body.querySelector('form');form.id='edit-fixed-variant';bindUntimed(form);setupPracticePicker(form,variant.tasks);bindTaskChoices(body);
 form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector('button:not([type])');button.disabled=true;try{const result=await api('/admin/fixed-variants/'+variant.id,{title:form.elements.title.value,duration:variantDuration(form),revision:variant.revision,task_ids:Array.from(form.practiceTasks.keys()),show_explanations:readExplanationPolicy(form)},'PUT');dialog.close();await teacher();notice(result.versioned?'Создана новая редакция. Код: '+result.variant_code:result.unchanged?'Изменений нет.':'Подборка сохранена.')}catch(error){form.querySelector('[data-edit-status]').textContent=error.message}finally{button.disabled=false}};dialog.showModal();
}
function teacherCommentForm(answer){return `<form data-feedback-comment="${answer.pool}" data-revision="${answer.comment_revision||0}"><label>Комментарий учителя<textarea name="text" maxlength="5000" rows="3">${esc(answer.teacher_comment||'')}</textarea></label><p class="muted">Ученик увидит комментарий после завершения работы и публикации разбора. Сохраните перед переходом.</p><button>Сохранить комментарий</button><button type="button" class="secondary" data-reset-comment>Отменить правку</button><span data-comment-status role="status"></span></form>`}
function ensureSavedFeedback(container){if(container.querySelector('[data-feedback-comment][data-dirty="true"]'))throw Error('Сначала сохраните комментарии или отмените их правки.')}
function bindTeacherFeedback(id,target,result){
 const host=document.querySelector(target);
 host.querySelectorAll('[data-feedback-comment]').forEach(form=>{
  const field=form.elements.text,status=form.querySelector('[data-comment-status]');let saved=field.value;
  field.oninput=()=>{form.dataset.dirty=String(field.value!==saved);status.textContent=field.value!==saved?'Не сохранено':''};
  form.querySelector('[data-reset-comment]').onclick=()=>{field.value=saved;field.oninput()};
  form.onsubmit=async event=>{event.preventDefault();const controls=[...form.elements];controls.forEach(control=>control.disabled=true);try{const response=await api(`/admin/feedback/exams/${id}/comments/${form.dataset.feedbackComment}`,{text:field.value,base_revision:Number(form.dataset.revision)},'PUT');form.dataset.revision=response.revision;saved=field.value;form.dataset.dirty='false';status.textContent='Комментарий сохранён'}catch(error){status.textContent=error.message}finally{controls.forEach(control=>control.disabled=false)}};
 });
 const button=document.createElement('button');button.className='secondary';button.dataset.remedialPractice=id;button.textContent='Создать подготовку по ошибкам';button.disabled=!result.closed;button.onclick=run(()=>{ensureSavedFeedback(host);openRemedialPractice(id)});host.prepend(button);
}
function openRemedialPractice(id){
 const dialog=contentDialog('Подготовка по ошибкам работы №'+id),body=dialog.querySelector('#content-dialog-body');
 body.innerHTML=`<p>После подтверждения новая подборка будет сразу назначена этому ученику, независимо от публикации исходной работы. Если установлен лимит, таймер начнётся при открытии подборки учеником.</p><form id="remedial-form"><label>Название<input name="title" required maxlength="180" value="Разбор работы №${id}"></label><label>Время, минут<input name="duration" type="number" min="1" max="1440" value="60" required></label><button>Предпросмотр подборки</button></form><div id="remedial-preview"></div><p id="remedial-error" role="status"></p>`;
 const form=body.querySelector('form'),target=body.querySelector('#remedial-preview'),error=body.querySelector('#remedial-error');bindUntimed(form);let busy=false;
 form.oninput=()=>target.replaceChildren();
 form.onsubmit=async event=>{event.preventDefault();if(busy)return;busy=true;error.textContent='';target.replaceChildren();const controls=[...form.elements];controls.forEach(control=>control.disabled=true);
  try{
   const values={title:form.elements.title.value,duration:variantDuration(form)},preview=await api(`/admin/feedback/exams/${id}/practice/preview`,values);
   target.innerHTML=`<p class="remedial-recipient">Ученик: <strong>${esc(preview.student_name)}</strong></p><p>Ошибочные номера: ${preview.failed_pools.join(', ')||'нет'}. Ожидают оценки и не учитываются: ${preview.pending.join(', ')||'нет'}. Нет доступных заданий: ${preview.missing.join(', ')||'нет'}.</p>${preview.warnings.map(warning=>`<p class="python-notice">${esc(warning)}</p>`).join('')}<div class="scroll"><table><thead><tr><th>№</th><th>Выбрано из банка</th><th>Темы</th><th>Новизна</th></tr></thead><tbody>${preview.rows.map(row=>`<tr><td>${row.pool}</td><td>№${row.task_id} · ${esc(row.title)}</td><td>${esc(row.topics.join(', '))||'Не указаны'}</td><td>${row.repeat?'Повторение / уже назначено':'Новое для ученика'}</td></tr>`).join('')}</tbody></table></div><button id="confirm-remedial" ${preview.rows.length?'':'disabled'}>Создать и назначить подборку</button>`;
   target.querySelector('button').onclick=async event=>{if(busy)return;busy=true;event.target.disabled=true;controls.forEach(control=>control.disabled=true);try{const saved=await api(`/admin/feedback/exams/${id}/practice/apply`,{...values,digest:preview.digest,request_id:preview.request_id});target.innerHTML=`<p>Подборка №${saved.id} создана и назначена ученику. Код: <strong>${esc(saved.variant_code)}</strong>. Она появится в его кабинете после обновления списка.</p>`;form.hidden=true;const fixed=document.querySelector('#variant-panel-fixed');if(fixed)fixed.dataset.ready='false'}catch(problem){error.textContent=problem.message;event.target.disabled=false;if(problem.status===409)target.replaceChildren()}finally{busy=false;controls.forEach(control=>control.disabled=false);form.elements.untimed.onchange()}};
  }catch(problem){error.textContent=problem.message}finally{busy=false;controls.forEach(control=>control.disabled=false);form.elements.untimed.onchange()}
 };dialog.showModal();
}
function teacherPanelKey(){return teacherSection==='variants'?'variant-panel-'+variantSection:'admin-panel-'+teacherSection}
function archiveOptions(value){return `<label>Список<select name="archive">${[['active','Текущие'],['archived','Архивные'],['all','Все']].map(([key,title])=>`<option value="${key}" ${key===value?'selected':''}>${title}</option>`).join('')}</select></label>`}
function listQuery(state){return new URLSearchParams(state).toString()}
function placementQuery({class_filter,subgroup_filter,...params}){
 const query=new URLSearchParams(params);
 if(class_filter!=='*')query.set('class_name',class_filter.slice(1));
 if(subgroup_filter!=='*')query.set('subgroup',subgroup_filter.slice(1));
 return query;
}
function placementFilters(data,state){
 function options(values,current,all,none){
  const items=[...values];
  if(current!=='*'&&current!=='='&&!items.includes(current.slice(1)))items.push(current.slice(1));
  return `<option value="*" ${current==='*'?'selected':''}>${all}</option><option value="=" ${current==='='?'selected':''}>${none}</option>`
   +items.map(value=>`<option value="=${esc(value)}" ${current==='='+value?'selected':''}>${esc(value)}</option>`).join('');
 }
 return `<label>Класс<select name="class_filter" aria-label="Класс">${options(data.classes||[],state.class_filter,'Все классы','Без класса')}</select></label><label>Подгруппа<select name="subgroup_filter" aria-label="Подгруппа">${options(data.subgroups||[],state.subgroup_filter,'Все подгруппы','Без подгруппы')}</select></label>`;
}

function detailKey(detail){return detail.dataset.bankPool?'pool:'+detail.dataset.bankPool:detail.querySelector(':scope > summary')?.textContent.trim()}
function captureTeacherPanels(navigate){
 const panels=[...document.querySelectorAll('[data-admin-section]:not([data-admin-section="variants"]),[data-variant-panel]')];
 for(const panel of panels)if(panel.dataset.ready==='true')teacherExpanded.set(panel.id,new Set([...panel.querySelectorAll('details[open]')].map(detailKey)));
 return panels.filter(panel=>panel.dataset.ready==='true'&&panel.id!==teacherPanelKey()&&
  (navigate||(panel.id==='admin-panel-settings'&&panel.querySelector('form[data-unsaved=true]'))));
}
async function teacherPageData(){
 const overview=await api('/admin/lists/overview'),data={...overview,tasks:[],files:[],exams:[]};
 if(teacherSection==='works'){
  data.examPage=await api('/admin/lists/exams?'+placementQuery({...teacherLists.works,order:examsSort}));
  data.exams=data.examPage.exams;
 }else if(teacherSection==='variants'&&variantSection==='bank'){
  data.taskPage=await api('/admin/lists/tasks?'+listQuery(teacherLists.bank));
  Object.assign(data,{tasks:data.taskPage.tasks,files:data.taskPage.files,pools:data.taskPage.pools});
 }
 return data;
}
async function teacherNavigate(){
 if(document.getElementById(teacherPanelKey())?.dataset.ready!=='true'){await teacher(true);return}
 stopBackgroundJob('monitor');
 if(teacherSection==='works'&&document.querySelector('#exam-sessions-section')?.open){
  await refreshSessionMonitor();startSessionMonitor();
 }
}
async function loadActiveTeacherSection(data){
 if(teacherSection==='settings')await enhanceSettingsPanel();
 if(teacherSection==='students')await renderStudents();
 if(teacherSection==='variants'&&variantSection==='fixed')await renderFixedVariants(data);
 if(teacherSection==='variants'&&variantSection==='linked')await renderLinkedGroups(data);
}
function startSessionMonitor(){startBackgroundJob('monitor',refreshSessionMonitor,5000,()=>me?.role==='teacher'&&teacherSection==='works'&&!!selectedExamSession&&!!document.querySelector('#exam-sessions-section')?.open)}
async function refreshSessionMonitor(){
 const sid=selectedExamSession;
 if(!sid)return;
 let data;
 try{data=await api('/admin/exam-sessions/'+sid+'/monitor')}
 catch(error){
  if(sid===selectedExamSession){
   const panel=document.querySelector('#session-monitor');
   if(panel){panel.dataset.stale='true';backgroundShowStatus()}
  }
  throw error;
 }
 if(sid!==selectedExamSession)return;
 const panel=document.querySelector('#session-monitor');
 if(!panel)return;
 const filters=[
  ['all','Все',()=>true],
  ['waiting','Не приступили',s=>!s.exam_id],
  ['working','В работе',s=>s.exam_id&&!s.closed],
  ['finished','Завершены',s=>s.closed],
  ['offline','Нет сигнала',s=>s.exam_id&&!s.closed&&!s.online],
 ];
 if(panel.dataset.sessionId!==String(sid)){
  panel.dataset.sessionId=String(sid);
  panel.dataset.filter='all';
  panel.innerHTML=`<h3 id="session-monitor-title"></h3>
   <div class="monitor-filters" role="group" aria-label="Фильтр участников">${filters.map(([key])=>
    `<button type="button" class="secondary" data-monitor-filter="${key}"></button>`
   ).join('')}</div>
   <p class="muted">Ученики без сигнала входят в «В работе». Сигнала нет 45 секунд или дольше. Это не означает завершение работы или потерю ответов.</p>
   <p id="session-monitor-connection" role="status"></p>
   <div class="scroll"><table class="works-table"><thead><tr>
    <th>Ученик</th><th>Статус</th><th>Начало</th><th>Ответы</th><th>Осталось</th>
    <th>Последнее сохранение</th><th>Сигнал браузера</th><th>Действия</th>
   </tr></thead><tbody></tbody></table></div>`;
 }
 delete panel.dataset.stale;
 panel.dataset.updatedAt=String(Date.now());
 panel.querySelector('#session-monitor-title').textContent=
  [data.session.title,data.session.group_name].filter(Boolean).join(' · ');
 const body=panel.querySelector('tbody');
 const date=value=>value?new Date(value*1000).toLocaleString('ru'):'—';
 const buttons=[...panel.querySelectorAll('[data-monitor-filter]')];
 function renderRows(){
  const key=panel.dataset.filter;
  const students=data.students.filter(filters.find(([value])=>value===key)[2]);
  const focused=document.activeElement?.dataset.sessionResult;
  const rows=students.map(s=>`<tr${s.exam_id&&!s.closed&&!s.online?' class="monitor-no-signal"':''}>
   <td>${esc(s.name)}</td><td>${esc(s.status)}</td><td>${date(s.started)}</td><td>${s.answered}/${s.total||'—'}</td>
   <td>${s.exam_id?formatTime(s.remaining):'—'}</td><td>${date(s.last_saved)}</td>
   <td>${s.exam_id&&!s.closed?(s.online?'Есть сигнал':'Нет сигнала')+' · ':''}${date(s.last_seen)}</td>
   <td>${s.exam_id?`<button type="button" data-session-result="${s.exam_id}">Просмотр</button>`:''}</td>
  </tr>`).join('')||'<tr><td colspan="8">В этой группе пока нет учеников.</td></tr>';
  if(body.innerHTML!==rows){
   body.innerHTML=rows;
   if(focused)(body.querySelector(`[data-session-result="${focused}"]`)||
    buttons.find(button=>button.dataset.monitorFilter===key))?.focus({preventScroll:true});
  }
  for(const button of buttons)button.setAttribute('aria-pressed',String(button.dataset.monitorFilter===key));
 }
 for(const button of buttons){
  const [key,label,accept]=filters.find(([value])=>value===button.dataset.monitorFilter);
  const text=label+' · '+data.students.filter(accept).length;
  if(button.textContent!==text)button.textContent=text;
  button.onclick=()=>{panel.dataset.filter=key;renderRows()};
 }
 body.onclick=run(async event=>{
  const button=event.target.closest('[data-session-result]');
  if(!button)return;
  const id=Number(button.dataset.sessionResult),dialog=contentDialog('Работа №'+id);
  dialog.querySelector('#content-dialog-body').innerHTML='<div id="session-work-result"></div>';
  await showResults(id,'#session-work-result');
  dialog.showModal();
 });
 renderRows();
 if(typeof backgroundShowStatus==='function')backgroundShowStatus();
}
function pager(container,info,state,refresh){
 const bar=document.createElement('div');bar.className='list-pagination';bar.setAttribute('aria-label','Страницы списка');
 bar.innerHTML=`<button type="button" class="secondary" data-page-prev ${info.page<=1?'disabled':''}>← Назад</button><span role="status">Страница ${info.page} из ${info.pages} · Найдено: ${info.total}</span><button type="button" class="secondary" data-page-next ${info.page>=info.pages?'disabled':''}>Далее →</button><label>На странице<select aria-label="Записей на странице">${[10,20,50,100].map(n=>`<option value="${n}" ${n===state.page_size?'selected':''}>${n}</option>`).join('')}</select></label>`;
 bar.querySelector('[data-page-prev]').onclick=run(async()=>{state.page=Math.max(1,info.page-1);await refresh()});
 bar.querySelector('[data-page-next]').onclick=run(async()=>{state.page=info.page+1;await refresh()});
 bar.querySelector('select').onchange=run(async event=>{state.page_size=Number(event.target.value);state.page=1;await refresh()});container.append(bar);
}
function bindListSearch(container,state,label,extra,refresh){
 const form=document.createElement('form');form.className='list-filters';
 form.innerHTML=`<label>${label}<input name="q" type="search" value="${esc(state.q)}" maxlength="200"></label>${extra}<button>Найти</button><button type="button" class="secondary" data-reset-search>Сбросить</button>`;container.prepend(form);
 async function apply(){
 if(form.elements.manual_review)state.manual_review=form.elements.manual_review.checked;
 if(form.elements.class_filter){
  state.class_filter=form.elements.class_filter.value;
  state.subgroup_filter=form.elements.subgroup_filter.value;
 }
 state.q=form.elements.q.value.trim();if(form.elements.pool)state.pool=Number(form.elements.pool.value);for(const key of ['topic','difficulty'])if(form.elements[key])state[key]=form.elements[key].value;if(form.elements.max_minutes)state.max_minutes=Number(form.elements.max_minutes.value);if(form.elements.day)state.day=form.elements.day.value;if(form.elements.archive)state.archive=form.elements.archive.value;state.page=1;await refresh()
 }
 form.onsubmit=run(apply);
 if(form.elements.manual_review)form.elements.manual_review.onchange=run(apply);
 if(form.elements.class_filter){
  form.elements.class_filter.onchange=run(async()=>{form.elements.subgroup_filter.value='*';await apply()});
  form.elements.subgroup_filter.onchange=run(apply);
 }
 form.querySelector('[data-reset-search]').onclick=run(async()=>{Object.assign(state,{q:'',page:1});if('pool'in state)state.pool=0;if('topic'in state)Object.assign(state,{topic:'',difficulty:'',max_minutes:0});if('day'in state)state.day='';if('archive'in state)state.archive='active';if('manual_review'in state)state.manual_review=false;if('class_filter'in state)Object.assign(state,{class_filter:'*',subgroup_filter:'*'});await refresh()});
}
function finishTeacherPage(data,retained){
 if(data.examPage)teacherLists.works.page=data.examPage.page;if(data.taskPage)teacherLists.bank.page=data.taskPage.page;
 const active=document.getElementById(teacherPanelKey());active.dataset.ready='true';
 if(data.taskPage){
  const panel=document.querySelector('#bank-list-controls'),state=teacherLists.bank;
  bindListSearch(panel,state,'Название, номер или тема',`<label>Тема<select name="topic"><option value="">Все темы</option>${[...new Set([...(data.taskPage.topics||[]),...(state.topic?[state.topic]:[])])].map(topic=>`<option value="${esc(topic)}" ${topic===state.topic?'selected':''}>${esc(topic)}</option>`).join('')}</select></label><label>Сложность<select name="difficulty">${[['','Любая'],['basic','Базовая'],['medium','Средняя'],['hard','Высокая'],['unset','Не указана']].map(([value,title])=>`<option value="${value}" ${value===state.difficulty?'selected':''}>${title}</option>`).join('')}</select></label><label>Не дольше, минут<input name="max_minutes" type="number" min="0" max="1440" value="${state.max_minutes}" title="0 — без ограничения; задания без оценки времени при ограничении не включаются"></label><label>Пул<select name="pool"><option value="0">Все пулы</option>${Array.from({length:27},(_,i)=>`<option value="${i+1}" ${state.pool===i+1?'selected':''}>№${i+1}</option>`).join('')}</select></label>`,()=>teacher(true));pager(panel,data.taskPage,state,()=>teacher(true));
  const bar=panel.querySelector('.list-pagination');
  const total=Object.values(data.pools).reduce((sum,n)=>sum+n,0);
  bar.querySelector('[role=status]').append(' · Показано: '+data.tasks.length+' · В банке: '+total);
  const first=active.querySelector('[data-bank-pool] .task-entry');
  if(first){
   const jump=document.createElement('button');
   jump.type='button';jump.textContent='К заданиям на странице';
   jump.onclick=()=>{
    first.closest('[data-bank-pool]').open=true;
    first.querySelector('summary').focus();
    first.scrollIntoView({block:'start'});
   };
   bar.append(jump);
  }else if(!data.taskPage.total){
   bar.querySelector('[role=status]').append(total?' · Ничего не найдено. Измените или сбросьте фильтры.':' · Банк пока пуст.');
  }
  active.querySelectorAll('[data-bank-pool]').forEach(detail=>{
   const pool=Number(detail.dataset.bankPool),shown=data.tasks.filter(task=>task.pool===pool).length;
   detail.querySelector(':scope > summary').append(document.createTextNode(' · На странице: '+shown));
   detail.querySelector(':scope > summary').addEventListener('click',event=>{
    if(state.pool!==pool&&data.pools[pool]){event.preventDefault();detail.open=true;Object.assign(state,{pool,page:1});run(()=>teacher(true))()}
   });
   if(data.pools[pool]){
    const tools=document.createElement('div');tools.className='content-tools';const button=document.createElement('button');button.type='button';button.className='secondary';button.dataset.showAllPool=pool;button.textContent='Показать все задания пула';button.title='Сбросить поиск, тему, сложность и ограничение времени; открыть первую страницу выбранного пула';
    button.onclick=run(async()=>{detail.open=true;Object.assign(state,{pool,page:1,q:'',topic:'',difficulty:'',max_minutes:0});await teacher(true)});
    tools.append(button);detail.insertBefore(tools,detail.querySelector(':scope > summary').nextSibling);
   }
  });
 }
 if(data.examPage){
  const panel=document.querySelector('#works-list-controls'),state=teacherLists.works,filter=document.createElement('div');document.querySelector('#exams-sort').closest('label').before(filter);
  bindListSearch(filter,state,'Фамилия, имя или номер работы',`<label>Дата начала (Москва)<input name="day" type="date" value="${esc(state.day)}"></label>${archiveOptions(state.archive)}${placementFilters(data.examPage,state)}<label><input type="checkbox" name="manual_review" ${state.manual_review?'checked':''}> Требуют ручной проверки</label>`,()=>{rememberWorkFilters();return teacher(true)});if(data.examPage.total){pager(filter,data.examPage,state,()=>teacher(true));pager(panel,data.examPage,state,()=>teacher(true))}bindBulkWorkActions(data.exams,filter);
  const order=filter.querySelector('.list-pagination')||filter.appendChild(document.createElement('div'));
  order.classList.add('list-pagination');
  order.append(document.querySelector('#exams-sort').closest('label'),document.querySelector('#refresh'));
  const headings=[...document.querySelectorAll('.works-table thead th')];
  for(const row of document.querySelectorAll('[data-exam-row]')){
   [...row.cells].slice(2,7).forEach(cell=>cell.dataset.label=headings[cell.cellIndex].textContent);
  }
 }
 const analytics=document.querySelector('#analytics-section');analytics.ontoggle=run(async()=>{if(analytics.open&&!analytics.dataset.loaded){await renderAnalyticsControls(data.examPage);analytics.dataset.loaded='true'}});
 const sessions=document.querySelector('#exam-sessions-section');
 let sessionsLoading;
 async function loadSessions(){
  if(sessions.dataset.loaded)return;
  sessionsLoading??=renderExamSessions().then(()=>{sessions.dataset.loaded='true'}).finally(()=>{sessionsLoading=null});
  await sessionsLoading;
 }
 sessions.ontoggle=run(async()=>{if(sessions.open)await loadSessions()});
 const probnik=document.querySelector('#start-probnik');
 if(probnik)probnik.onclick=run(async()=>{
  sessions.open=true;
  await loadSessions();
  const form=document.querySelector('#create-exam-session'),home=form.parentElement;
  const dialog=document.createElement('dialog');
  dialog.className='student-work-dialog probnik-dialog';
  dialog.setAttribute('aria-labelledby','probnik-title');
  dialog.innerHTML='<header class="student-work-dialog-header"><h2 id="probnik-title">Провести пробник</h2><button type="button" class="secondary">Закрыть</button></header><div class="student-work-dialog-content"></div>';
  dialog.querySelector('button').onclick=()=>dialog.close();
  dialog.querySelector('.student-work-dialog-content').append(form);
  home.after(dialog);
  dialog.onclose=()=>{home.append(form);dialog.remove();probnik.focus()};
  dialog.showModal();
  form.querySelector('[name=title]').focus();
 });
 bindTaskChoices(active);bindSourceImport(active);if(teacherSection==='settings')bindSettingsDirtyState();
 for(const detail of active.querySelectorAll('details'))if(teacherExpanded.get(active.id)?.has(detailKey(detail)))detail.open=true;
 for(const panel of retained){const replacement=document.getElementById(panel.id);if(replacement)replacement.replaceWith(panel)}teacherReady=true;
}
function bindBulkWorkActions(exams,container){
 const table=document.querySelector('.works-table'),heading=document.createElement('th');heading.textContent='Выбор';table.querySelector('thead tr').prepend(heading);
 const toolbar=document.createElement('div');toolbar.className='bulk-work-actions';
 toolbar.innerHTML='<label><input type="checkbox" data-select-page> Выбрать все на странице</label><span data-selection-count role="status"></span><button type="button" class="secondary" data-clear-work-selection>Снять выбор</button><button type="button" data-work-action="time">Добавить время выбранным</button><button type="button" data-work-action="publish">Опубликовать выбранные</button><button type="button" class="danger" data-delete-selected-works>Удалить выбранные</button>';
 container.append(toolbar);
 const selectPage=toolbar.querySelector('[data-select-page]'),remove=toolbar.querySelector('[data-delete-selected-works]');
 const inputs=[];
 for(const exam of exams){
  if(selectedWorks.has(exam.id))selectedWorks.set(exam.id,exam);
  const row=document.querySelector(`[data-exam-row="${exam.id}"]`),cell=document.createElement('td'),input=document.createElement('input');input.type='checkbox';input.dataset.selectWork=exam.id;input.setAttribute('aria-label','Выбрать работу №'+exam.id+' — '+exam.name);input.checked=selectedWorks.has(exam.id);cell.append(input);row.prepend(cell);inputs.push(input);
  if(exam.closed){row.dataset.reviewId=exam.id;row.dataset.reviewName=exam.name}
  input.onchange=()=>{if(input.checked&&selectedWorks.size>=500){input.checked=false;notice('Можно выбрать не более 500 работ за один раз.');return}if(input.checked)selectedWorks.set(exam.id,exam);else selectedWorks.delete(exam.id);update()};
 }
 table.querySelectorAll('[data-day-heading] th').forEach(cell=>cell.colSpan=8);
 function update(){
  let visible=0;for(const input of inputs){input.checked=selectedWorks.has(Number(input.dataset.selectWork));if(input.checked)visible++}
  selectPage.checked=inputs.length>0&&visible===inputs.length;selectPage.indeterminate=visible>0&&visible<inputs.length;selectPage.disabled=!inputs.length;
  toolbar.querySelector('[data-selection-count]').textContent=`Выбрано: ${selectedWorks.size}${selectedWorks.size>visible?' · Вне этой страницы: '+(selectedWorks.size-visible):''}`;remove.disabled=!selectedWorks.size;toolbar.querySelector('[data-clear-work-selection]').disabled=!selectedWorks.size;toolbar.querySelectorAll('[data-work-action], [data-clear-work-selection], [data-delete-selected-works]').forEach(button=>button.hidden=!selectedWorks.size);toolbar.hidden=!inputs.length&&!selectedWorks.size;
 }
 selectPage.onchange=()=>{for(const exam of exams){if(selectPage.checked){if(selectedWorks.size>=500&&!selectedWorks.has(exam.id)){notice('Можно выбрать не более 500 работ за один раз.');break}selectedWorks.set(exam.id,exam)}else selectedWorks.delete(exam.id)}update()};
 toolbar.querySelector('[data-clear-work-selection]').onclick=()=>{selectedWorks.clear();update()};
 toolbar.querySelectorAll('[data-work-action]').forEach(button=>button.onclick=()=>openWorkAction(button.dataset.workAction));
 remove.onclick=run(async()=>{
  const chosen=[...selectedWorks.values()],running=chosen.filter(exam=>!exam.closed).length;
  const details=chosen.slice(0,12).map(exam=>'№'+exam.id+' — '+exam.name).join('\n');
  if(!confirm(`Удалить выбранные работы (${chosen.length})?\n${details}${chosen.length>12?'\n… и ещё '+(chosen.length-12):''}\n${running?'Среди выбранных есть текущие работы: '+running+'. Сначала предупредите учеников.\n':''}Ответы, оценки, заметки и файлы решений будут удалены без возможности восстановления. Учётные записи учеников сохранятся.`))return;
  remove.disabled=true;
  try{
   const result=await api('/admin/exams/bulk-delete',{exam_ids:chosen.map(exam=>exam.id)});for(const id of [...result.deleted,...result.missing])selectedWorks.delete(id);
   await teacher();notice(`Удалено работ: ${result.deleted.length}.${result.missing.length?' Уже отсутствовали: '+result.missing.length+'.':''}${result.cleanup_failed?' Некоторые файлы не удалось удалить с диска; записи и доступ к ним удалены.':''}`);
  }finally{if(remove.isConnected)update()}
 });
 update();
}
function openWorkAction(action){
 const ids=[...selectedWorks.keys()];if(!ids.length)return;
 const dialog=contentDialog(action==='time'?'Дополнительное время выбранным работам':'Публикация выбранных работ'),body=dialog.querySelector('#content-dialog-body');
 body.innerHTML=`<p>Выбрано: ${ids.length}. Выбор включает отмеченные работы на других страницах и под другими фильтрами. Перед применением проверьте полный список ниже.</p><form id="work-action-form">${action==='time'?'<label>Дополнительное время каждой работе, минут<input name="minutes" type="number" min="1" max="1440" value="30" required></label><p>Завершённые работы будут открыты с момента подтверждения; текущие получат добавку к сроку. У приостановленных увеличится остаток, пауза сохранится. Общее окончание сессии не меняется — разрешение касается только выбранных работ.</p>':'<p>Разрешение даётся только завершённым экзаменам. Сохраняются правила видимости баллов, ошибок и эталонов каждой работы. Тренировки пропускаются: разбор в них уже доступен.</p>'}<button>Предпросмотр изменений</button></form><div id="work-action-preview"></div><p id="work-action-error" role="status"></p>`;
 const form=body.querySelector('form'),target=body.querySelector('#work-action-preview'),error=body.querySelector('#work-action-error');let busy=false;
 if(form.elements.minutes)form.elements.minutes.oninput=()=>target.replaceChildren();
 form.onsubmit=async event=>{
  event.preventDefault();if(busy)return;busy=true;error.textContent='';target.replaceChildren();const button=form.querySelector('button');button.disabled=true;if(form.elements.minutes)form.elements.minutes.disabled=true;
  try{
   const values={exam_ids:ids,action};if(action==='time')values.minutes=Number(form.elements.minutes.value);
   const preview=await api('/admin/work-actions/preview',values);
   target.innerHTML=`<p>Будут изменены: ${preview.eligible}. Пропущены: ${preview.rows.length-preview.eligible}. Отсутствуют: ${preview.missing.length}${preview.missing.length?' (№'+preview.missing.join(', №')+')':''}.</p><div class="scroll"><table><thead><tr><th>Работа / ученик</th><th>Состояние</th><th>Изменение</th></tr></thead><tbody>${preview.rows.map(row=>`<tr><td>№${row.id} · ${esc(row.name)}<small>${esc(row.variant_title)||'Случайный вариант'}${row.session_id?' · Сессия №'+row.session_id:''}</small></td><td>${esc(row.status)}${row.paused?' · Остаток '+formatTime(row.remaining):''}</td><td>${row.eligible?'Применить: ':'Пропустить: '}${esc(row.effect)}</td></tr>`).join('')}</tbody></table></div><button id="confirm-work-action" ${preview.eligible?'':'disabled'}>Подтвердить изменения (${preview.eligible})</button>`;
   target.querySelector('button').onclick=async event=>{
    if(busy)return;busy=true;event.target.disabled=true;button.disabled=true;if(form.elements.minutes)form.elements.minutes.disabled=true;
    try{
     const result=await api('/admin/work-actions/apply',{...values,digest:preview.digest});selectedWorks.clear();dialog.close();
     const summary=`Изменено работ: ${result.changed}. Пропущено: ${result.skipped.length}. Отсутствует: ${result.missing.length}.`;
     try{await teacher();notice(summary)}catch(problem){notice(summary+' Обновите список: '+problem.message)}
    }catch(problem){error.textContent=problem.message;target.replaceChildren()}
    finally{busy=false;button.disabled=false;if(form.elements.minutes)form.elements.minutes.disabled=false}
   };
  }catch(problem){error.textContent=problem.message}
  finally{busy=false;button.disabled=false;if(form.elements.minutes)form.elements.minutes.disabled=false}
 };
 dialog.showModal();
}
async function studentPageData(){
 if(selectedStudentId){try{return await api('/admin/lists/students/'+selectedStudentId+'?'+listQuery(teacherLists.history))}catch(error){if(error.status!==404)throw error;selectedStudentId=null}}
 const query=placementQuery(teacherLists.students);
 const data=await api('/admin/lists/students?'+query);teacherLists.students.page=data.page;return data;
}
function bindStudentPagination(data,panel){
 if(selectedStudentId){teacherLists.history.page=data.page;pager(panel,data,teacherLists.history,renderStudents);return}
 panel.querySelector('#student-search')?.closest('label').remove();
 const state=teacherLists.students;
 const extra=`${archiveOptions(state.archive)}${placementFilters(data,state)}<label>Сортировка<select name="order">${[['surname-asc','Фамилия: А–Я'],['surname-desc','Фамилия: Я–А'],['class-asc','Класс: по возрастанию'],['class-desc','Класс: по убыванию'],['subgroup-asc','Подгруппа: по возрастанию'],['subgroup-desc','Подгруппа: по убыванию'],['date-desc','Регистрация: сначала новые'],['date-asc','Регистрация: сначала старые']].map(([value,title])=>`<option value="${value}">${title}</option>`).join('')}</select></label>`;
 bindListSearch(panel,state,'Поиск по фамилии или имени',extra,renderStudents);
 const form=panel.querySelector('.list-filters');
 for(const key of ['class_filter','subgroup_filter','order','archive'])form.elements[key].value=state[key];
 async function apply(){for(const key of ['class_filter','subgroup_filter','order','archive'])state[key]=form.elements[key].value;state.q=form.elements.q.value.trim();state.page=1;await renderStudents()}
 form.onsubmit=run(apply);
 form.elements.class_filter.onchange=run(async()=>{form.elements.subgroup_filter.value='*';await apply()});
 form.elements.subgroup_filter.onchange=run(apply);form.elements.archive.onchange=run(apply);form.elements.order.onchange=run(apply);
 form.querySelector('[data-reset-search]').onclick=run(async()=>{Object.assign(state,{page:1,q:'',class_filter:'*',subgroup_filter:'*',order:'surname-asc',archive:'active'});await renderStudents()});
 pager(panel,data,state,renderStudents);
 if(typeof bindRoster==='function')bindRoster(data,panel);
}
function bindTaskChoices(panel){
 panel.querySelectorAll('#create-practice select,#create-fixed-variant select[name^="task_"],#edit-fixed-variant select[name^="task_"],#create-linked-group select').forEach(select=>{
  if(select.disabled||select.dataset.picker)return;select.dataset.picker='true';const pool=Number(select.name.match(/\d+/)?.[0]);if(!pool)return;
  const tools=document.createElement('div');tools.className='task-picker';tools.innerHTML='<input type="search" maxlength="200" placeholder="Поиск задания по названию или номеру" aria-label="Поиск в пуле"><label>Тема<input data-choice-topic maxlength="60" placeholder="Точное название темы"></label><label>Сложность<select data-choice-difficulty><option value="">Любая</option><option value="basic">Базовая</option><option value="medium">Средняя</option><option value="hard">Высокая</option><option value="unset">Не указана</option></select></label><label>Не дольше, минут<input data-choice-minutes type="number" min="0" max="1440" value="0"></label><button type="button" class="secondary">Найти</button><button type="button" class="secondary" data-prev>←</button><span role="status"></span><button type="button" class="secondary" data-next>→</button>';(select.closest('label')||select).after(tools);const topicId='choice-topics-'+panel.id+'-'+pool;tools.querySelector('[data-choice-topic]').setAttribute('list',topicId);const topics=document.createElement('datalist');topics.id=topicId;tools.append(topics);
  let page=1,request=0,loaded=false;
  async function load(){
   const id=++request;
   const result=await api('/admin/lists/tasks?'+listQuery({pool,choices:true,page,page_size:20,q:tools.querySelector('input').value,topic:tools.querySelector('[data-choice-topic]').value,difficulty:tools.querySelector('[data-choice-difficulty]').value,max_minutes:Number(tools.querySelector('[data-choice-minutes]').value)}));if(id!==request)return;
   // Пока шёл поиск, преподаватель мог изменить или снять выбор.
   const chosen=select.selectedOptions[0],value=select.value;
   topics.innerHTML=(result.topics||[]).map(topic=>`<option value="${esc(topic)}"></option>`).join('');page=result.page;loaded=true;select.replaceChildren(new Option('Выберите задание',''));for(const task of result.tasks)select.add(new Option('№'+task.id+' · '+task.title+(task.difficulty?' · '+difficultyTitle(task.difficulty):'')+(task.estimated_minutes?' · '+task.estimated_minutes+' мин.':''),task.id));
   if(value&&!result.tasks.some(t=>String(t.id)===value))select.add(chosen);select.value=value;tools.querySelector('span').textContent=page+'/'+result.pages+' · '+result.total+(value&&!result.tasks.some(t=>String(t.id)===value)?' · Выбранное задание вне фильтра/страницы сохранено':'');tools.querySelector('[data-prev]').disabled=page<=1;tools.querySelector('[data-next]').disabled=page>=result.pages;
  }
  select.addEventListener('focus',run(async()=>{if(!loaded)await load()}));tools.querySelector('[data-choice-topic]').onfocus=run(async()=>{if(!loaded)await load()});tools.querySelector('button').onclick=run(async()=>{page=1;await load()});
  tools.querySelectorAll('input').forEach(input=>input.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();tools.querySelector('button').click()}});tools.querySelector('[data-choice-difficulty]').onchange=run(async()=>{page=1;await load()});
  tools.querySelector('[data-prev]').onclick=run(async()=>{page=Math.max(1,page-1);await load()});tools.querySelector('[data-next]').onclick=run(async()=>{page++;await load()});
 });
}
