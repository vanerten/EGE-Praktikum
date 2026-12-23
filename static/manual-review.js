// One teacher dialog. The selection is frozen to the visible page at opening.
function openManualReview(initial){
 const ids=Array.from(document.querySelectorAll('#admin-panel-works [data-review-id]'),row=>Number(row.dataset.reviewId));
 let current=initial.review.id, busy=false, changed=false, items=[];
 if(!ids.includes(current))ids.unshift(current);
 const dialog=contentDialog('Ручная проверка');
 dialog.id='manual-review';
 const body=dialog.querySelector('#content-dialog-body');
 body.innerHTML=`
 <div class="review-bar">
  <label>Проверять <select id="review-mode"><option value="student">По ученику</option><option value="task">По заданию</option></select></label>
  <label hidden>Задание <select id="review-slot"></select></label>
  <label>Показать <select id="review-filter"><option value="pending">Требуют проверки</option><option value="manual">Все задания ручной проверки</option><option value="all">Все задания работы</option></select></label>
  <button class="secondary" data-reload>Обновить</button>
 </div>
 <div data-summary></div>
 <div class="review-bar" data-navigation>
  <button class="secondary" data-prev>Предыдущий ученик</button>
  <button class="secondary" data-next>Следующий ученик</button>
  <button class="secondary" data-pending>Следующий непроверенный</button>
 </div>
 <p class="muted">Завершённые работы на текущей странице: ${ids.length}. Учитываются применённые фильтры.</p>
 <div class="review-list" tabindex="0" aria-label="Ответы и баллы"></div>
 <div class="review-bar">
  <button data-save>Сохранить</button>
  <button data-save-next>Сохранить и перейти к следующему</button>
  <span data-notice role="status"></span>
 </div>`;
 const q=sel=>dialog.querySelector(sel), mode=q('#review-mode'),filter=q('#review-filter'),slot=q('#review-slot');
 const list=q('.review-list'),info=q('[data-notice]'),summary=q('[data-summary]');
 const records=new Map([[current,initial]]);
 const byTask=()=>mode.value==='task';
 const dirty=item=>item.input.value!==item.original||item.input.validity.badInput;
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
  q('[data-navigation]').hidden=byTask();
  slot.parentElement.hidden=!byTask();
 }
 function totals(){
  if(byTask()){
   const different=new Set(items.map(({a})=>a.task_id+':'+a.task_revision)).size>1;
   summary.innerHTML='<h3>Задание №'+taskNumber(+slot.value)+' · Работ: '+items.length+'</h3>'+
    (different?'<p>Разные задания или редакции. Сверяйте эталон в каждой строке.</p>':'');
  }else{
   const r=records.get(current),s=r.scoring;
   const manual=r.answers.filter(a=>a.score_source==='manual').reduce((n,a)=>n+a.score,0);
   summary.innerHTML=`<h3>${person(r.review)}</h3><p>${work(r.review)}</p>
    <p>Проверено: ${r.answers.length-s.pending} · Осталось: ${s.pending} · Выставлено вручную: ${manual} · Первичный балл: ${s.primary}/${s.maximum} · Тестовый: ${s.test??'—'}</p>`;
  }
 }
 function toggleFull(item,button){
  const {a,r,tr}=item;
  if(button.getAttribute('aria-expanded')==='true'){
   tr.nextElementSibling.remove();
   button.setAttribute('aria-expanded','false');
   button.textContent='Открыть';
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
  full.innerHTML=`<td colspan="7"><h3>№${taskNumber(a.pool)} · ${esc(a.title)}</h3>
   <div class="body">${formatCondition(a.body)}</div>
   ${links(r.files.filter(f=>f.task_id===a.task_id||f.pool===a.pool))}
   <h4>Ответ ученика</h4>${value(a,false)}<h4>Персональный эталон</h4>${value(a,true)}
   <p>Допустим целый балл от 0 до ${a.max_score}.</p>
   ${extra.filter(([,v])=>v).map(([label,v])=>'<h4>'+label+'</h4><pre>'+esc(v)+'</pre>').join('')}
   <button class="secondary">Свернуть задание</button></td>`;
  tr.after(full);
  button.setAttribute('aria-expanded','true');
  button.textContent='Свернуть';
  button.setAttribute('aria-label','Свернуть задание №'+taskNumber(a.pool));
  full.querySelector('button').onclick=()=>toggleFull(item,button);
  list.scrollTop=tr.offsetTop-list.querySelector('thead').offsetHeight-list.querySelector('table').offsetTop;
 }
 function render(){
  items=[];
  list.innerHTML=`<table><thead><tr><th>№</th><th>${byTask()?'Ученик и работа':'Задание'}</th><th>Ответ ученика</th><th>Эталон</th><th>Балл / макс.</th><th>Проверка</th><th>Условие</th></tr></thead><tbody></tbody></table>`;
  for(const id of byTask()?ids:[current]){
   const r=records.get(id);
   if(!r.closed)continue;
   for(const a of r.answers){
    if(byTask()&&a.pool!==+slot.value)continue;
    if(filter.value==='pending'&&a.score_source!=='pending')continue;
    if(filter.value==='manual'&&a.grading_mode!=='manual'&&a.score_source==='auto')continue;
    const tr=list.querySelector('tbody').insertRow(),n=taskNumber(a.pool);
    const title=byTask()?person(r.review)+'<br>'+work(r.review)+'<br>'+esc(a.title):esc(a.title);
    const label='Балл за №'+n+', работа №'+id;
    tr.innerHTML=`<td>№${n}</td><td>${title}<small class="muted">ID ${a.task_id} · ред. ${a.task_revision}</small></td>
     <td data-label="Ответ"><div class="review-value">${value(a,false)}</div></td>
     <td data-label="Эталон"><div class="review-value">${value(a,true)}</div></td>
     <td data-label="Балл"><input data-score type="number" step="1" min="0" max="${a.max_score}" value="${a.score??''}" aria-label="${label}"> / ${a.max_score}</td>
     <td data-state role="status"></td><td><button class="secondary" data-expand-grade aria-expanded="false">Открыть</button></td>`;
    const input=tr.querySelector('input'),status=tr.querySelector('[data-state]'),button=tr.querySelector('button');
    const item={a,r,tr,input,status,original:input.value};
    item.openLabel='Открыть задание №'+n+', работа №'+id;
    button.setAttribute('aria-label',item.openLabel);
    items.push(item);
    item.baseText=a.score_source==='pending'?'Ожидает проверки':a.score_source==='manual'?'Оценено вручную':'Автоматически: '+a.awarded_score;
    state(item,item.baseText);
    button.onclick=()=>toggleFull(item,button);
    input.oninput=()=>{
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
 for(const select of [mode,filter,slot]){
  select.onchange=()=>{
   const before=select.dataset.last;
   if(!discard()){select.value=before;return}
   locked(async()=>{
    try{if(select===mode)await refresh();else{info.textContent='';render()}}
    catch(error){select.value=before;throw error}
    select.dataset.last=select.value;
    slot.dataset.last=slot.value;
   });
  };
  select.dataset.last=select.value;
 }
 q('[data-reload]').onclick=()=>{if(discard())locked(refresh)};
 async function save(next){
  const updates=items.filter(dirty);
  let failed=0,saved=0;
  info.textContent='Сохранение…';
  for(const item of updates){
   const {input,a,r}=item;
   const score=input.valueAsNumber,id=r.review.id;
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
