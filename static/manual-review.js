// One teacher dialog. The selection is frozen to the visible page at opening.
function openManualReview(initial){
 const names=new Map(Array.from(document.querySelectorAll('#admin-panel-works [data-review-id]'),row=>[+row.dataset.reviewId,row.dataset.reviewName]));
 const ids=[...names.keys()];
 let current=initial.review.id, busy=false, changed=false, items=[];
 if(!ids.includes(current))ids.unshift(current);
 const dialog=contentDialog('Ручная проверка');
 dialog.id='manual-review';
 const body=dialog.querySelector('#content-dialog-body');
 let mode='student',filter='pending';
 body.innerHTML=`
 <div class="review-bar">
  <div class="review-tabs" role="group" aria-label="Режим проверки">
   <button data-mode="student">По ученикам</button><button data-mode="task">По заданиям</button>
  </div>
  <button class="secondary" data-reload>Обновить</button>
 </div>
 <div class="review-picker">
  <button class="secondary" data-prev aria-label="Предыдущий ученик">‹</button>
  <select id="review-person" aria-label="Ученик и работа"></select>
  <button class="secondary" data-next aria-label="Следующий ученик">›</button>
  <select id="review-slot" aria-label="Номер задания" hidden></select>
 </div>
 <div data-summary></div>
 <div class="review-bar">
  <div class="review-tabs" role="group" aria-label="Показать">
   <button data-filter="pending">Требуют проверки</button><button data-filter="manual">Все ручные</button><button data-filter="all">Все задания</button>
  </div>
  <button class="secondary" data-pending>Следующий непроверенный</button>
 </div>
 <div class="review-list" tabindex="0" aria-label="Ответы и баллы"></div>`;
 body.insertAdjacentHTML('afterend',`<div class="review-bar review-footer">
  <span data-notice role="status"></span>
  <button class="secondary" data-save>Сохранить</button>
  <button data-save-next>Сохранить и перейти к следующему</button>
 </div>`);
 const q=sel=>dialog.querySelector(sel), picker=q('#review-person'),slot=q('#review-slot');
 picker.replaceChildren(...ids.map(id=>new Option((names.get(id)||initial.review.name)+' · №'+id,id)));
 const list=q('.review-list'),info=q('[data-notice]'),summary=q('[data-summary]');
 const records=new Map([[current,initial]]);
 const byTask=()=>mode==='task';
 const dirty=item=>item.input.value!==item.original;
 const edited=()=>items.some(dirty);
 const discard=()=>!edited()||confirm('Есть несохранённые баллы. Отменить эти изменения?');
 const load=id=>api('/admin/results/'+id);
 const person=r=>[r.name,r.class_name,r.subgroup].filter(Boolean).map(esc).join(' · ');
 const work=r=>'Работа №'+r.id+' · Вариант: '+esc(r.variant)+' · '+esc(r.status);
 const value=(a,reference)=>{
  const values=reference?a.reference_answers:[a.kind==='code'?a.program_output:a.text];
  if(!values?.some(v=>v?.trim()))return reference?'Нет эталона':'Нет ответа';
  const html=formatAnswerReferences(a,values,esc);
  return reference?html:html.replaceAll('aria-label="Табличный эталон"','aria-label="Ответ ученика"');
 };
 function state(item,text,kind=''){
  item.status.textContent=text;
  item.status.dataset.state=kind;
 }
 function controls(){
  const index=ids.indexOf(current);
  q('[data-prev]').disabled=busy||index===0;
  q('[data-next]').disabled=busy||index===ids.length-1;
  q('[data-pending]').disabled=busy||ids.length<2;
  q('[data-save]').disabled=busy||!edited();
  q('[data-save-next]').disabled=busy||!edited();
  q('[data-save-next]').hidden=byTask();
  for(const el of [picker,q('[data-prev]'),q('[data-next]'),q('[data-pending]')])el.hidden=byTask();
  slot.hidden=!byTask();
 }
 const manual=a=>a.grading_mode==='manual'||a.score_source!=='auto';
 function totals(){
  const r=records.get(current),s=r.scoring;
  const answers=byTask()?[...records.values()].filter(v=>v.closed).flatMap(v=>v.answers.filter(a=>a.pool===+slot.value)):r.answers;
  const rows=answers.filter(manual);
  const done=rows.filter(a=>a.score_source!=='pending').length;
  const sum=rows.reduce((n,a)=>n+(a.score_source==='manual'?a.score:0),0);
  const max=rows.reduce((n,a)=>n+a.max_score,0);
  const different=byTask()&&new Set(answers.map(a=>a.task_id+':'+a.task_revision)).size>1;
  const context=byTask()?`Задание №${taskNumber(+slot.value)} · Работ: ${answers.length}`:
    [r.review.class_name,r.review.subgroup].filter(Boolean).map(esc).concat(work(r.review)).join(' · ');
  summary.innerHTML=`
   <div class="review-meta"><span>${context}</span><span>Завершённые работы на странице с учётом фильтров: ${ids.length}</span></div>
   ${different?'<p>Разные задания или редакции. Сверяйте эталон в каждой строке.</p>':''}
   <div class="review-stats">
    <div>Проверено <strong>${done}/${rows.length}</strong></div>
    <div>Осталось: <strong>${rows.length-done}</strong></div>
    <div>Ручные баллы <strong>${sum}/${max}</strong></div>
   </div>
   <progress aria-label="Проверено ручных заданий" value="${done}" max="${rows.length||1}"></progress>
   ${byTask()?'':`<div class="review-meta">Первичный балл: ${s.primary}/${s.maximum} · Тестовый: ${s.test??'—'}</div>`}`;
 }
 function toggleFull(item,button){
  const {a,r,tr}=item;
  if(button.getAttribute('aria-expanded')==='true'){
   tr.nextElementSibling.remove();
   button.setAttribute('aria-expanded','false');
   button.setAttribute('aria-label',item.openLabel);
   list.scrollTop=item.scroll;
   body.scrollTop=item.outerScroll;
   button.focus({preventScroll:true});
   return;
  }
  item.scroll=list.scrollTop;
  item.outerScroll=body.scrollTop;
  const full=document.createElement('tr');
  full.dataset.full='';
  const extra=[['Код Python',a.kind==='code'?a.text:a.scratch_code],['Ввод',a.stdin],['Вывод',a.program_output]];
  full.innerHTML=`<td colspan="5"><h3>№${taskNumber(a.pool)} · ${esc(a.title)}</h3>
   <div class="body">${formatCondition(a.body)}</div>
   ${links(r.files.filter(f=>f.task_id===a.task_id||f.pool===a.pool))}
   <h4>Ответ ученика</h4>${value(a,false)}<h4>Персональный эталон</h4>${value(a,true)}
   <p>Допустим целый балл от 0 до ${a.max_score}.</p>
   ${extra.filter(([,v])=>v).map(([label,v])=>'<h4>'+label+'</h4><pre>'+esc(v)+'</pre>').join('')}
   <button class="secondary">Свернуть задание</button></td>`;
  tr.after(full);
  button.setAttribute('aria-expanded','true');
  button.setAttribute('aria-label','Свернуть задание №'+taskNumber(a.pool));
  full.querySelector('button').onclick=()=>toggleFull(item,button);
  list.scrollTop=tr.offsetTop-list.querySelector('thead').offsetHeight-list.querySelector('table').offsetTop;
 }
 function render(){
  items=[];
  picker.value=String(current);
  slot.dataset.last=slot.value;
  for(const b of dialog.querySelectorAll('[data-mode],[data-filter]')){
   b.setAttribute('aria-pressed',String(b.dataset.mode===mode||b.dataset.filter===filter));
  }
  list.innerHTML=`<table><thead><tr><th>№</th><th>${byTask()?'Ученик / ответ':'Задание / ответ'}</th><th>Персональный эталон</th><th>Баллы</th><th aria-label="Условие"></th></tr></thead><tbody></tbody></table>`;
  for(const id of byTask()?ids:[current]){
   const r=records.get(id);
   if(!r.closed)continue;
   for(const a of r.answers){
    if(byTask()&&a.pool!==+slot.value)continue;
    if(filter==='pending'&&a.score_source!=='pending')continue;
    if(filter==='manual'&&!manual(a))continue;
    const tr=list.querySelector('tbody').insertRow(),n=taskNumber(a.pool);
    const title=byTask()?person(r.review)+'<br>'+work(r.review)+'<br>'+esc(a.title):esc(a.title);
    const label='Балл за №'+n+', работа №'+id;
    tr.innerHTML=`<td>№${n}</td><td><strong>${title}</strong>
     <small class="muted"> · ID ${a.task_id} · ред. ${a.task_revision}</small>
     <div class="review-value">${value(a,false)}</div><span data-state role="status"></span></td>
     <td data-label="Эталон"><div class="review-value">${value(a,true)}</div></td>
     <td><select data-score aria-label="${label}"></select></td>
     <td><button class="secondary" data-expand-grade aria-expanded="false" title="Показать или свернуть задание"></button></td>`;
    const input=tr.querySelector('[data-score]'),status=tr.querySelector('[data-state]'),button=tr.querySelector('button');
    input.add(new Option('— / '+a.max_score,''));
    for(let i=0;i<=a.max_score;i++)input.add(new Option(i+' / '+a.max_score,i));
    input.value=a.score??'';
    const item={a,r,tr,input,status,original:input.value};
    item.openLabel='Открыть задание №'+n+', работа №'+id;
    button.setAttribute('aria-label',item.openLabel);
    items.push(item);
    item.baseText=a.score_source==='pending'?'Ожидает проверки':a.score_source==='manual'?'Оценено вручную':'Автоматически: '+a.awarded_score;
    state(item,item.baseText,a.score_source==='manual'?'saved':'');
    button.onclick=()=>toggleFull(item,button);
    input.onchange=()=>{
     if(!input.value)input.value=item.original;
     state(item,dirty(item)?'Не сохранено':item.baseText,dirty(item)?'dirty':'');
     info.textContent=edited()?'Изменено: '+items.filter(dirty).length:'';
     controls();
    };
    input.onkeydown=e=>{
     if(e.key==='Enter'){
      e.preventDefault();
      const next=items[items.indexOf(item)+1];
      if(next)next.input.focus();else q('[data-save]').focus();
     }
    };
   }
  }
  if(!items.length)list.innerHTML='<p>Нет заданий по выбранному фильтру. Выберите другой режим показа.</p>';
  list.scrollTop=0;
  body.scrollTop=0;
  totals();
  controls();
 }
 async function locked(action){
  if(busy)return;
  busy=true;
  const blocked=[...dialog.querySelectorAll('button,select,input')].filter(el=>!el.disabled);
  blocked.forEach(e=>e.disabled=true);
  controls();
  try{await action()}catch(error){info.textContent=error.message}
  finally{busy=false;blocked.forEach(e=>e.disabled=false);controls()}
 }
 async function move(step,pending){
  const start=ids.indexOf(current);
  for(let n=1;n<ids.length;n++){
   const id=ids[(start+n*step+ids.length)%ids.length];
   const r=await load(id);
   if(!r.closed||pending&&!r.scoring.pending)continue;
   current=id; records.set(id,r);
   render();
   items[0]?.input.focus();
   return;
  }
  info.textContent='Других подходящих работ на странице нет.';
 }
 for(const [selector,step,pending] of [['[data-prev]',-1,false],['[data-next]',1,false],['[data-pending]',1,true]]){
  q(selector).onclick=()=>{if(discard())locked(async()=>{info.textContent='';await move(step,pending)})};
 }
 async function refresh(){
  info.textContent='Загрузка…';
  const fresh=new Map();
  for(const id of byTask()?ids:[current]){
   if(byTask())info.textContent='Загрузка работ: '+fresh.size+' из '+ids.length;
   fresh.set(id,await load(id));
  }
  fresh.forEach((v,k)=>records.set(k,v));
  if(byTask()){
   const selected=+slot.value;
   const numbers=[...new Set([...fresh.values()].flatMap(r=>r.answers.map(a=>a.pool)))].sort((a,b)=>(a-1)%27-(b-1)%27||a-b);
   slot.replaceChildren(...numbers.map(n=>new Option('№'+taskNumber(n),n)));
   if(numbers.includes(selected))slot.value=String(selected);
  }
  render();
  info.textContent='';
 }
 for(const b of dialog.querySelectorAll('[data-mode]')){
  b.onclick=()=>{
   if(mode===b.dataset.mode||!discard())return;
   const previous=mode;
   locked(async()=>{
    mode=b.dataset.mode;
    try{await refresh()}catch(error){mode=previous;throw error}
   });
  };
 }
 for(const b of dialog.querySelectorAll('[data-filter]')){
  b.onclick=()=>{
   if(filter===b.dataset.filter||!discard())return;
   filter=b.dataset.filter;
   info.textContent='';
   render();
   b.focus({preventScroll:true});
  };
 }
 picker.onchange=()=>{
  const id=+picker.value;
  picker.value=String(current);
  if(!discard())return;
  locked(async()=>{
   info.textContent='Загрузка…';
   const r=await load(id);
   if(!r.closed)throw Error('Работа снова открыта. Обновите список.');
   records.set(id,r);
   current=id;
   info.textContent='';
   render();
  });
 };
 slot.onchange=()=>{
  if(!discard()){slot.value=slot.dataset.last;return}
  info.textContent='';
  render();
 };
 q('[data-reload]').onclick=()=>{if(discard())locked(refresh)};
 async function save(next){
  const updates=items.filter(dirty);
  let failed=0,saved=0;
  info.textContent='Сохранение…';
  for(const item of updates){
   const {input,a,r}=item;
   const score=input.value===''?NaN:Number(input.value),id=r.review.id;
   if(!Number.isInteger(score)||score<0||score>a.max_score){
    state(item,'Не сохранено. Введите целое число от 0 до '+a.max_score,'error');failed++;continue;
   }
   state(item,'Сохранение…','dirty');
   try{
    const confirmed=await api('/admin/results/'+id+'/'+a.pool,{score,review_token:a.review_token});
    if(!confirmed?.ok||!confirmed.review_token)throw Error('Нет подтверждения сервера. Обновите работу.');
    a.review_token=confirmed.review_token;
    a.score=a.awarded_score=score;
    a.score_source='manual';
    item.baseText='Сохранено';
    item.original=input.value;
    changed=true;
    saved++;
    state(item,'Сохранено','saved');
   }catch(error){
    failed++;
    state(item,'Не сохранено. '+error.message,'error');
   }
  }
  info.textContent='Сохранено: '+saved+' · Не сохранено: '+failed;
  if(saved&&byTask())totals();
  if(saved&&!byTask()){
   try{
    const fresh=await load(current);
    records.get(current).scoring=fresh.scoring;
    totals();
   }catch(error){
    summary.textContent='Баллы записаны, итоги не обновились. '+error.message;
    return;
   }
  }
  if(next&&!failed)await move(1,true);
 }
 q('[data-save]').onclick=()=>locked(()=>save(false));
 q('[data-save-next]').onclick=()=>locked(()=>save(true));
 function guard(e){if(edited()||busy){e.preventDefault();e.returnValue=true}}
 window.addEventListener('beforeunload',guard);
 function close(){if(!busy&&discard())dialog.close()}
 q('[data-close-content]').onclick=close;
 dialog.oncancel=e=>{e.preventDefault();close()};
 dialog.onclose=run(async()=>{
  window.removeEventListener('beforeunload',guard);
  dialog.remove();
  if(changed){
   await teacher(true);
   const button=document.querySelector('[data-result="'+current+'"]')||document.querySelector('#admin-panel-works [data-result]');
   button?.focus();
  }
 });
 render();
 dialog.showModal();
 items[0]?.input.focus();
}
