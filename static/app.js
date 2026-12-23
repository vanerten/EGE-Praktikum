function examUntimed(exam){return exam.mode==='training'||exam.deadline===-1}
function examTimeLabel(exam){
 if(exam.closed)return exam.finished?'Работа завершена':'Время истекло';
 if(examUntimed(exam))return exam.mode==='training'?'Без таймера':'Без ограничения времени';
 return 'Осталось '+formatTime(Math.ceil(exam.remaining));
}
function taskNumber(slot){return String((slot-1)%27+1)+(slot>27?" · "+(Math.floor((slot-1)/27)+1):"")}
const root=document.querySelector('#root'),message=document.querySelector('#message');
let me,examData,current=1,timer;
let selectedExamSession=null,studentViewGeneration=0;
let examsSort='date-desc',teacherSection='works',variantSection='bank';
let selectedStudentId=null;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function notice(s,owner=null){
 message.saveOwner=owner;
 message.textContent=s;
 message.style.display=s?'block':'none';
 const local=document.querySelector('#python-notice');
 if(local){local.textContent=s;local.hidden=!s}
}
async function api(url,data,method){
 const options={method:method||(data===undefined?'GET':'POST'),headers:{'X-Requested-With':'EGE'}};
 if(data!==undefined){options.body=data instanceof FormData?data:JSON.stringify(data);if(!(data instanceof FormData))options.headers['Content-Type']='application/json'}
 const controller=typeof AbortController==='function'?new AbortController():null;let timeout,response,value;
 if(controller){options.signal=controller.signal;timeout=setTimeout(()=>controller.abort(),/^\/admin\/(auto-backup\/run|backups|source-import\/preview|bank\/)/.test(url)?120000:10000)}
 try{
  response=await fetch('/api'+url,options);
  try{value=await response.json()}catch{throw Error('Сервер вернул некорректный ответ. Повторите попытку.')}
 }catch(error){
  if(typeof backgroundNetworkFailure==='function')backgroundNetworkFailure();
  if(typeof toolsConnection==='function')toolsConnection(false);
  if(error.name==='AbortError')throw Error('Сервер не ответил вовремя. Проверьте соединение и повторите попытку.');
  if(error instanceof TypeError)throw Error('Не удалось связаться с сервером. Проверьте соединение.');
  throw error;
 }finally{if(timeout)clearTimeout(timeout)}
 if(response.status>=500){if(typeof backgroundNetworkFailure==='function')backgroundNetworkFailure();if(typeof toolsConnection==='function')toolsConnection(false)}
 else{if(typeof backgroundNetworkSuccess==='function')backgroundNetworkSuccess();if(typeof toolsConnection==='function')toolsConnection(true)}
 if(!response.ok){const error=Error(response.status===405?'Сервер использует старую версию. Перезапустите start.bat и обновите страницу Ctrl+F5.':typeof value?.detail==='string'?value?.detail:JSON.stringify(value?.detail));error.status=response.status;throw error}
 return value;
}
function run(f){return async e=>{e?.preventDefault();try{notice('');await f(e)}catch(err){if(!err.answerSave)notice(err.message)}}}
function links(files){return files.map(f=>`${f.image_type&&f.task_id?`<figure class="task-image"><img src="/api/files/${esc(f.id)}?inline=true" alt="${esc(f.name)}" loading="lazy"><figcaption>${esc(f.name)}</figcaption></figure>`:''}<p><a href="/api/files/${esc(f.id)}">Скачать: ${esc(f.name)}</a></p>`).join('')}
function applyTheme(theme){
 const light=theme==='light';
 document.documentElement.dataset.theme=light?'light':'dark';
 document.querySelector('meta[name="theme-color"]').content=light?'#ffffff':'#202228';
 document.querySelector('#theme-toggle').textContent=light?'Тёмная тема':'Светлая тема';
}
async function switchTheme(event){
 const button=event.currentTarget,account=me;
 if(button.hasAttribute('aria-busy'))return;
 const status=document.querySelector('#theme-status');
 status.textContent='';
 const theme=document.documentElement.dataset.theme==='light'?'dark':'light';
 applyTheme(theme);
 if(!account){
  try{localStorage.setItem('ege.theme',theme)}
  catch{status.textContent='Тема экрана входа изменена до перезагрузки страницы.'}
  return;
 }
 button.setAttribute('aria-busy','true');
 try{
  await api('/me/theme',{user_id:account.id,theme},'PUT');
  account.theme=theme;
 }catch(error){
  if(me===account){
   applyTheme(account.theme);
   status.textContent='Не удалось подтвердить сохранение темы. '+error.message;
  }
 }finally{button.removeAttribute('aria-busy')}
}
async function boot(){
 clearInterval(timer);
 const themeButton=document.querySelector('#theme-toggle');
 document.querySelector('#theme-status').textContent='';
 themeButton.disabled=true;
 themeButton.onclick=switchTheme;
 applyTheme(document.documentElement.dataset.theme);
 const identity=document.querySelector('#identity'),logout=document.querySelector('#logout');
 document.querySelector('#teacher-entry').hidden=true;
 root.innerHTML='<p role="status">Проверяем вход…</p>';
 try{
  const account=await api('/me');
  if(!Number.isInteger(account?.id)||account.id<=0||typeof account.name!=='string'||!['teacher','student'].includes(account.role)){
   throw Error('Сервер вернул некорректный ответ. Проверьте подключение к школьной сети.');
  }
  me=account;
  applyTheme(me.theme);
  root.innerHTML='<p role="status">Открываем кабинет…</p>';
  await(me.role==='teacher'?teacher():studentHome());
  identity.textContent=me.name+' · '+(me.role==='teacher'?'Учитель':'Ученик');
  logout.hidden=false;
 }catch(error){
  const title=me?'Не удалось открыть кабинет':'Не удалось проверить вход';
  me=null;
  try{applyTheme(localStorage.getItem('ege.theme'))}catch{applyTheme('dark')}
  logout.hidden=true;
  if(error.status===401)return auth();
  const reason=error.status===403?'Доступ запрещён. Обратитесь к учителю или администратору.':
   error.status?'Сервер вернул ошибку '+error.status+'. Повторите попытку позже.':error.message;
  root.innerHTML=`<section class="auth"><h2>${title}</h2><p role="alert">${esc(reason)}</p><button id="retry-boot">Повторить</button></section>`;
  document.querySelector('#retry-boot').onclick=boot;
 }finally{themeButton.disabled=false}
}
function auth(){if(typeof stopBackgroundJob==='function'){for(const name of ['heartbeat','home','monitor'])stopBackgroundJob(name)}if(typeof selectedWorks!=='undefined')selectedWorks.clear();if(typeof selectedStudents!=='undefined')selectedStudents.clear();root.innerHTML=`<div class="auth-sections"><section class="auth"><h2>Вход ученика</h2><form id="student-login"><label>Фамилия<input name="last_name" required maxlength="100" autocomplete="family-name"></label><label>Введите код входа<input name="access_code" type="text" inputmode="numeric" pattern="[0-9]{5}" minlength="5" maxlength="5" autocomplete="off" required></label><button>Войти</button></form></section><section class="auth"><h2>Регистрация ученика</h2><form id="student-register"><label>Фамилия<input name="last_name" required maxlength="100" autocomplete="family-name"></label><label>Имя<input name="first_name" required maxlength="100" autocomplete="given-name"></label>
<fieldset><legend>Класс (необязательно)</legend>
<label>Номер класса<input name="class_number" type="number" min="1" max="11" step="1" inputmode="numeric" placeholder="Например, 10"></label>
<label>Буква класса<select name="class_letter"><option value="">Выберите букву</option><option>А</option><option>Б</option><option>В</option><option>Г</option><option>Д</option></select></label>
</fieldset><p class="muted">После регистрации вы получите личный пятизначный код для входа.</p><button class="secondary">Зарегистрироваться</button></form><div id="registration-result" role="status"></div></section><section class="auth teacher-auth"><details id="teacher-access"><summary>Данные для входа учителя</summary><form id="teacher-login"><label>Логин учителя<input name="login" required autocomplete="username"></label><label>Пароль учителя<input name="password" type="password" required autocomplete="current-password"></label><button>Войти как учитель</button></form></details></section></div>`;
document.querySelector('#student-login').onsubmit=run(async e=>{const button=e.target.querySelector('button');button.disabled=true;try{await api('/login',Object.fromEntries(new FormData(e.target)));await boot()}finally{button.disabled=false}});
const teacherEntry=document.querySelector('#teacher-entry');
if(teacherEntry){
 teacherEntry.hidden=false;
 teacherEntry.onclick=()=>{
  const access=document.querySelector('#teacher-access');
  access.open=true;
  access.querySelector('[name=login]').focus();
 };
}
document.querySelector('#student-register').onsubmit=run(async e=>{
 const form=e.target,button=form.querySelector('button');
 button.disabled=true;
 try{
  const submitted=Object.fromEntries(new FormData(form));
  const result=await api('/register',submitted);
  const schoolClass=submitted.class_number+submitted.class_letter;
  form.reset();
  form.hidden=true;
  const confirmation=document.querySelector('#registration-result');
  confirmation.innerHTML=`<h3 tabindex="-1">Регистрация завершена</h3><p>${esc(result.last_name)} ${esc(result.first_name)}</p>
   <p>${schoolClass?'Класс: '+esc(schoolClass):'Класс не указан'}</p>
   <label>Ваш код для входа<input class="access-code" type="text" value="${esc(result.access_code)}" readonly></label>
   <p>Сохраните код. Он понадобится при следующем входе вместе с фамилией.</p>
   <button type="button" id="use-registration-code">Перейти к моим работам</button>
   <button type="button" id="copy-registration-code" class="secondary">Скопировать код</button>
   <p class="muted" id="registration-copy-status"></p>`;
  confirmation.querySelector('h3').focus();
  confirmation.querySelector('#use-registration-code').onclick=run(async event=>{
   const next=event.currentTarget;
   next.disabled=true;
   try{await api('/login',{last_name:result.last_name,access_code:result.access_code});await boot()}
   finally{next.disabled=false}
  });
  confirmation.querySelector('#copy-registration-code').onclick=async()=>{
   const status=confirmation.querySelector('#registration-copy-status');
   try{await navigator.clipboard.writeText(result.access_code);status.textContent='Код скопирован.'}
   catch{
    const code=confirmation.querySelector('.access-code');
    code.focus();
    code.select();
    status.textContent='Код выделен. Нажмите Ctrl+C, чтобы скопировать.';
   }
  };
 }finally{button.disabled=false}
});
document.querySelector('#teacher-login').onsubmit=run(async e=>{await api('/login',Object.fromEntries(new FormData(e.target)));await boot()});}

document.querySelector('#logout').onclick=run(async()=>{if(me.role==='student'){stopPython();await flushForNavigation();if(typeof closeNotes==='function')await closeNotes()}await api('/logout',{});location.reload()});
let studentHistoryPage=1,studentViewPending=0;
const studentHomePath=page=>'/my-exams?history_page='+page;
const studentHomeSnapshot=data=>JSON.stringify(data,(key,value)=>key==='remaining'?undefined:value);
async function studentHome({page=studentHistoryPage,loaded=null,focusHistory=false}={}){
const generation=++studentViewGeneration;
studentViewPending=generation;
let data;
try{
 stopPython();if(dirty.size)await flushForNavigation();
 data=loaded??await api(studentHomePath(page));
}finally{if(studentViewPending===generation)studentViewPending=0}
if(generation!==studentViewGeneration)return;
const history=data.history;
studentHistoryPage=history?.page??1;
if(typeof cleanLocalWorkData==='function')cleanLocalWorkData(data.exams,data.deleted_exam_ids,history?.expired_exam_ids);
stopBackgroundJob('heartbeat');dirty.clear();closePythonWorkspace();if(typeof closeNotes==='function')closeNotes();clearInterval(timer);
const ongoing=data.exams.filter(e=>!e.closed),completed=data.exams.filter(e=>e.closed);
const active=ongoing.some(e=>e.mode!=='training');
const workCard=e=>`<article class="card"><h3>Работа №${e.id} · ${new Date(e.started*1000).toLocaleString('ru')}</h3><p>${e.mode==='training'?'Тренировка: '+esc(e.variant_title):e.variant_title?'Фиксированный вариант: '+esc(e.variant_title):'Случайный вариант'}</p><p>${esc(e.status)} · Ответы: ${e.answered}/${e.total||27}${e.closed?`${e.correct!==undefined?' · Верных: '+e.correct+', неверных: '+e.incorrect:''}${e.results_available===false?' · Результаты ещё не опубликованы':''}${e.scoring?` · Первичные: ${e.scoring.primary}/${e.scoring.maximum} · Итоговые: ${e.scoring.test??(e.mode==='training'||e.total<27?'не применяется к тренировке/подборке':'ожидают проверки')}`:''}`:' · '+examTimeLabel(e)}</p>${e.closed&&e.incorrect_pools?.length?`<p>Неверные задания: ${e.incorrect_pools.map(pool=>`<button class="secondary" data-open-exam="${e.id}" data-review-pool="${pool}">№${taskNumber(pool)}</button>`).join('')}</p>`:''}<button data-open-exam="${e.id}">${e.closed?(e.results_available===false?'Просмотр работы':'Просмотр и разбор'):'Продолжить'}</button></article>`;
root.innerHTML=`<section class="student-account" aria-label="Личный кабинет ученика"><div class="student-account-row"><h2>${esc(me.first_name)} ${esc(me.last_name)}</h2><div>Код входа: <strong class="student-account-code">${esc(me.access_code)}</strong> <button type="button" class="secondary" id="copy-own-code">Скопировать код</button></div></div></section>
<section><h2>Мои работы</h2>
${ongoing.length?`<h3>Продолжить работу</h3>${ongoing.map(workCard).join('')}`:''}
${data.sessions?.length?`<h3>Назначенные сессии</h3>${data.sessions.map(s=>`<article class="card"><h4>${esc(s.title)}${s.group_name?' · '+esc(s.group_name):''}</h4><p>${new Date(s.starts_at*1000).toLocaleString('ru')} — ${new Date(s.ends_at*1000).toLocaleString('ru')} · На работу: ${s.duration} мин.</p>${s.exam_id?`<button data-open-exam="${s.exam_id}">Открыть работу</button>`:s.available?`<p>Таймер начнётся при старте. Срок ограничен концом сессии.</p><button data-start-session="${s.id}">Приступить</button>`:`<p class="muted">${s.status==='closed'?'Сессия закрыта':s.unavailable_reason==='early'?'Сессия ещё не началась':s.unavailable_reason==='expired'?'Время доступа истекло':'Начало пока недоступно. Уточните у учителя.'}</p>`}</article>`).join('')}`:''}
${data.assignments?.length?`<h3>Назначенные подборки</h3>${data.assignments.map(assignment=>`<article class="card"><h4>${esc(assignment.title)}</h4><p>${assignment.duration?assignment.duration+' мин. Таймер начнётся при открытии.':'Без ограничения времени.'}</p><button data-start-assignment="${assignment.id}" ${active?'disabled':''}>Начать подборку</button>${active?'<p class="muted">Сначала завершите текущий экзамен.</p>':''}</article>`).join('')}`:''}
<div class="exam-choices"><div class="card"><h3>Фиксированный вариант по коду</h3><p>Введите шестизначный код, выданный учителем. Предварительное назначение не требуется.</p><form id="fixed-code-start"><label>Код варианта — 6 цифр<input name="variant_code" type="text" inputmode="numeric" pattern="[0-9]{6}" minlength="6" maxlength="6" required autocomplete="off"></label><button>Открыть вариант по коду</button></form><p class="muted">Это код варианта, а не ваш пятизначный код входа. Если для варианта задан лимит времени, таймер начинается при первом открытии. Повторный ввод открывает ту же работу.</p></div><div class="card"><h3>Случайный вариант</h3><p>По одному случайному заданию из каждого из 27 пулов. Отсчёт времени начнётся при запуске.</p>${data.exam_open&&!active?'<button id="start-new-exam">Начать случайный вариант</button>':`<p class="muted">${active?'Продолжите или завершите текущую работу.':'Начало случайных вариантов закрыто учителем.'}</p>`}</div></div>
<details><summary>Самостоятельная тренировка без таймера</summary><form id="start-training"><p>Выберите нужные номера. Можно проверять и исправлять ответы до завершения тренировки. Результаты учитываются отдельно от экзаменов.</p><div class="training-pools">${Array.from({length:27},(_,i)=>`<label><input name="pools" type="checkbox" value="${i+1}"> №${i+1}</label>`).join('')}</div><button>Начать тренировку</button></form></details>
<h3 id="student-history-title" tabindex="-1">История работ</h3><p class="muted">Начато работ: <strong>${history?.started??data.exams.length}</strong> · Завершено: <strong>${history?.completed??completed.length}</strong></p><button id="refresh-my-exams" class="secondary">Обновить список</button>
${history?.pages>1?`<nav aria-label="Страницы истории работ"><button type="button" class="secondary" data-history-page="${history.page-1}" ${history.page===1?'disabled':''}>← Назад</button> <span>Страница ${history.page} из ${history.pages}</span> <button type="button" class="secondary" data-history-page="${history.page+1}" ${history.page===history.pages?'disabled':''}>Далее →</button></nav>`:''}
${completed.length?completed.map(workCard).join(''):'<p class="muted">Завершённых работ пока нет.</p>'}</section>`;
document.querySelector('#start-training').onsubmit=run(async e=>{const result=await api('/training/start',{pools:new FormData(e.target).getAll('pools').map(Number)});current=1;await student(result.exam_id)});document.querySelector('#refresh-my-exams').onclick=run(studentHome);document.querySelector('#copy-own-code').onclick=run(async()=>{await copyDisplayedValue(document.querySelector('.student-account-code').textContent,document.querySelector('.student-account-code'));notice('Код скопирован')});document.querySelectorAll('[data-start-session]').forEach(button=>button.onclick=run(async()=>{const result=await api('/exam-sessions/'+button.dataset.startSession+'/start',{});current=1;await student(result.exam_id)}));
document.querySelectorAll('[data-start-assignment]').forEach(button=>button.onclick=run(async()=>{button.disabled=true;try{const result=await api('/assignments/'+button.dataset.startAssignment+'/start',{});current=1;await student(result.exam_id)}finally{button.disabled=false}}));
document.querySelectorAll('[data-open-exam]').forEach(button=>button.onclick=run(async()=>{current=Number(button.dataset.reviewPool)||1;const id=+button.dataset.openExam;if(data.exams.some(e=>e.id===id&&e.paused_remaining!=null))await api('/exams/'+id+'/continue',{});await student(id)}));
const start=document.querySelector('#start-new-exam');if(start)start.onclick=run(async()=>{start.disabled=true;try{const result=await api('/start?new=true',{});current=1;await student(result.exam_id)}finally{start.disabled=false}});
document.querySelector('#fixed-code-start').onsubmit=run(async event=>{const form=event.target,button=form.querySelector('button');button.disabled=true;try{const result=await api('/fixed-variants/start',Object.fromEntries(new FormData(form)));current=1;await student(result.exam_id)}finally{button.disabled=false}});
document.querySelectorAll('[data-history-page]').forEach(button=>button.onclick=run(()=>studentHome({page:Number(button.dataset.historyPage),focusHistory:true})));
if(focusHistory)document.querySelector('#student-history-title')?.focus();
const snapshot=studentHomeSnapshot(data),homeElement=document.querySelector('.student-account');
const canRefresh=()=>!studentViewPending&&me?.role==='student'&&document.querySelector('.student-account')===homeElement&&!document.activeElement?.closest('#fixed-code-start, #start-training');
startBackgroundJob('home',async()=>{
 const refreshGeneration=studentViewGeneration;
 const latest=await api(studentHomePath(studentHistoryPage));
 if(refreshGeneration===studentViewGeneration&&canRefresh()&&studentHomeSnapshot(latest)!==snapshot)await studentHome({loaded:latest});
},10000,canRefresh);

}
async function student(examId){
const generation=++studentViewGeneration;
studentViewPending=generation;
let next;
try{
 await pending.catch(()=>{});if(generation!==studentViewGeneration)return;
 const id=typeof examId==='number'?examId:examData?.exam?.id;
 next=await api('/exam'+(id?'?exam_id='+id:''));
}finally{if(studentViewPending===generation)studentViewPending=0}
if(generation!==studentViewGeneration)return;
stopBackgroundJob('home');stopBackgroundJob('heartbeat');clearInterval(timer);pending=Promise.resolve();
examData=next;
if(examData.exam&&typeof restoreLocalDrafts==='function'){
 const previous=new Map(dirty);
 dirty.clear();
 restoreLocalDrafts(previous);
}
if(!examData.exam){await studentHome();return}
renderExam();let ends=performance.now()+examData.exam.remaining*1000;
const heartbeatExam=examData.exam.id;
startBackgroundJob('heartbeat',async({resumed})=>{
 const status=await api('/exams/'+heartbeatExam+'/heartbeat',{});
 if(examData?.exam?.id!==heartbeatExam||!document.querySelector('#time'))return;
 ends=performance.now()+status.remaining*1000;
 examData.exam.remaining=status.remaining;
 if(status.closed!==examData.exam.closed||(resumed&&status.closed)){
  clearTimeout(saveTimer);stopPython();await student(heartbeatExam);
 }
},15000,()=>me?.role==='student'&&examData?.exam?.id===heartbeatExam&&!!document.querySelector('#time'));
if(examUntimed(examData.exam)||examData.exam.closed)return;
timer=setInterval(()=>{
 const exam=examData.exam;
 exam.remaining=Math.max(0,(ends-performance.now())/1000);
 if(typeof warnExamTime==='function')warnExamTime(exam);
 for(const selector of ['#time','#python-time']){
  const el=document.querySelector(selector);
  if(el)el.textContent=examTimeLabel(exam);
 }
 if(exam.remaining<=0&&!exam.closed){
  clearInterval(timer);
  clearTimeout(saveTimer);
  exam.closed=true;
  stopPython('Время экзамена истекло');
  notice('Время истекло. Ввод заблокирован. Итоговый статус определяет сервер.');
  renderExam();
 }
},1000)
}
function formatTime(n){n=Math.floor(n);return `${Math.floor(n/3600)}:${String(Math.floor(n/60)%60).padStart(2,'0')}:${String(n%60).padStart(2,'0')}`}
function hasAnswer(answer, kind=answer.kind){return !!(answer.text?.trim()||(kind==='code'&&answer.program_output?.trim()))}
function taskState(answer){
 const exam=examData.exam,entry=dirty.get(answer.pool);
 if(!entry&&answer.unresolvedDraft)return ['','↥','локальный черновик'];
 if(entry)return entry.blocked||entry.failed||(typeof toolsConnected!=='undefined'&&!toolsConnected)
  ?['','↥',entry.local_saved?'локальный черновик':'не отправлено, только в этой вкладке']
  :['','…','ответ изменён, отправляется'];
 if((exam.closed&&exam.review_available||exam.mode==='training')&&exam.review_show_errors!==false){
  if(answer.check_result==='correct')return ['correct','✓','верно'];
  if(answer.check_result==='incorrect')return ['incorrect','×','неверно'];
  if(answer.check_result==='no_reference'&&hasAnswer(answer))return ['answered','?','ожидает проверки'];
 }
 if(!hasAnswer(answer))return ['','–','нет ответа'];
 return ['answered','●','ответ сохранён'];
}
function labelTaskButton(button,answer){
 const [color,mark,status]=taskState(answer);
 button.classList.remove('answered','correct','incorrect');
 if(color)button.classList.add(color);
 button.setAttribute('data-mark',mark);
 button.title=status;
 button.setAttribute('aria-label',['Задание '+taskNumber(answer.pool),status,answer.flagged?'вернуться позже':null].filter(Boolean).join(', '));
}
function updateTaskColors(){
 for(const answer of examData.answers){
  const button=document.querySelector('[data-pool="'+answer.pool+'"]');
  if(button)labelTaskButton(button,answer);
 }
}
function bindTaskKeys(){
 const grid=document.querySelector('#exam-pools .grid');
 grid.onkeydown=event=>{
  if(event.altKey||event.ctrlKey||event.metaKey||!event.target.matches('[data-pool]'))return;
  const buttons=[...grid.children],i=buttons.indexOf(event.target);
  const columns=getComputedStyle(grid).gridTemplateColumns.split(' ').length;
  const next={ArrowLeft:i-1,ArrowRight:i+1,ArrowUp:i-columns,ArrowDown:i+columns,Home:0,End:buttons.length-1}[event.key];
  if(next===undefined)return;
  event.preventDefault();
  if(!buttons[next])return;
  grid.querySelector('[tabindex="0"]').tabIndex=-1;
  buttons[next].tabIndex=0;
  buttons[next].focus();
 };
 const skip=document.querySelector('#to-answer');
 if(skip)skip.onclick=()=>document.querySelector('#answer,[data-answer-cell]')?.focus();
}
async function openExamTask(pool){
 const previous=examData;
 stopPython();
 await flushForNavigation();
 if(previous!==examData||!document.querySelector('#exam-task-title'))return;
 current=pool;
 renderExam();
 const title=document.querySelector('#exam-task-title');
 title.focus({preventScroll:true});
 const nav=document.querySelector('.exam-navigation');
 const offset=getComputedStyle(nav).position==='sticky'&&nav.offsetWidth>title.offsetLeft?nav.offsetHeight:0;
 window.scrollBy(0,title.getBoundingClientRect().top-offset-12);
}
function renderExam(){
if(!examData.answers.some(x=>x.pool===current))current=examData.answers[0].pool;
const closed=examData.exam.closed,a=examData.answers.find(x=>x.pool===current);
root.innerHTML=`<div class="columns exam-layout"><section class="exam-navigation"><button id="back-my-exams" class="secondary">← Мои работы</button><p class="exam-work-meta">Работа №${examData.exam.id}</p><p class="exam-work-meta">${examData.exam.variant_title?esc(examData.exam.variant_title):'Случайный вариант'}</p><h2 class="exam-work-meta">${closed?'Работа завершена':examData.exam.mode==='training'?'Тренировка':'Ваш вариант'}</h2><div id="connection-status" role="status"></div><details class="exam-font-size"><summary>Размер шрифта</summary><label>Условие<input id="condition-font" type="range" min="14" max="32" value="18"></label><label>Код Python<input id="code-font" type="range" min="12" max="28" value="15"></label></details><button id="flag-task" class="secondary" aria-pressed="false">☆ Вернуться позже</button><button id="download-drafts" class="secondary" title="Скачать неотправленные черновики">↓ Черновики</button><div id="time" class="timer">${examTimeLabel(examData.exam)}</div><button type="button" class="secondary" id="emergency-draft-download" hidden>Скачать черновики</button><span id="compact-save-status" aria-hidden="true">${closed?'Работа завершена':'Автосохранение'}</span><button type="button" id="toggle-exam-pools" class="secondary" aria-expanded="false" aria-controls="exam-pools">Все задания · №${taskNumber(current)}</button><div class="exam-pools" id="exam-pools"><div class="grid">${examData.answers.map(x=>`<button data-pool="${x.pool}" ${x.pool===current?'aria-current="true"':''} tabindex="${x.pool===current?0:-1}" class="${x.pool===current?'current':''}">${taskNumber(x.pool)}</button>`).join('')}</div><p class="muted">Стрелки — выбор номера, Enter — открыть.<br>– нет ответа · … отправка · ↥ не отправлено · ● сохранено${closed||examData.exam.mode==='training'?' · ✓ верно · × неверно · ? ожидает проверки':''}</p></div>${closed?'<p>Ответы заблокированы. Если учитель разрешил продолжить, обновите статус работы.</p><button id="refresh-exam" class="secondary">Обновить статус работы</button><button id="check-all" class="secondary">Проверить всё</button><p id="check-all-summary" role="status"></p>':`<button id="finish">${examData.exam.mode==='training'?'Завершить тренировку':'Завершить экзамен'}</button>`}</section><section><h2 id="exam-task-title" tabindex="-1">№ ${taskNumber(a.pool)}. ${esc(a.title)}</h2>${closed||a.kind==='code'?'':'<button type="button" id="to-answer">К ответу</button>'}<div class="body">${formatCondition(a.body,true)}</div>${links(examData.files.filter(f=>f.task_id===a.task_id))}${a.solution_explanation?`<details class="task-explanation"><summary>Как решить задание</summary><div class="body">${esc(a.solution_explanation)}</div></details>`:examData.exam.mode==='training'||examData.exam.variant_title?'<p class="muted">Пояснение недоступно для этого задания.</p>':''}
<div class="answer-block"><div class="answer-heading"><h3>Ответ на задание</h3><button id="open-python" type="button" class="python-launch" aria-haspopup="dialog" aria-controls="python-window" aria-expanded="false"><svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="m8 5-6 7 6 7m8-14 6 7-6 7M14 3l-4 18"/></svg> Python</button><button id="open-notes" type="button" class="secondary" aria-haspopup="dialog">✎ Заметки</button></div>${a.kind==='code'?`<p>Ответом является программа Python. Откройте редактор кнопкой «Python».</p><p id="python-answer-summary" class="muted">${a.text?'Код программы введён: '+a.text.length+' символов.':'Код программы пока не введён.'}</p>`:`${a.answer_rows?answerTable(a):scalarAnswerField(a,a.text,closed)}`}</div>
${closed?'':examData.exam.mode==='training'?'<button id="training-check">Проверить задание</button><button id="training-check-all" class="secondary">Проверить всё</button>':'<p class="muted">После завершения работы разбор доступен, если его разрешил учитель.</p>'}<p id="check-result" role="status"></p><div id="teacher-feedback">${closed&&a.teacher_comment?'<h4>Комментарий учителя</h4><pre>'+esc(a.teacher_comment)+'</pre>':''}</div><div id="local-draft-actions" hidden><p id="local-draft-warning"></p><div id="draft-comparison"></div><button id="apply-local-draft" class="secondary">Использовать локальный черновик</button><button id="discard-local-draft" class="secondary">Оставить серверный ответ</button></div><div id="saved" class="status" role="status">${closed?'Редактирование закрыто':'Ответы сохраняются автоматически'}</div><h3>Файлы решения</h3>${links(examData.files.filter(f=>f.exam_id&&f.pool===a.pool))}${closed?'':'<input type="file" id="solution"><button id="upload">Загрузить файл (до 20 МБ)</button>'}</section></div><dialog id="python-window" class="python-window" aria-labelledby="python-window-title"><div class="python-window-header"><div><h2 id="python-window-title">Python · задание ${taskNumber(a.pool)}</h2><span id="python-time">${examTimeLabel(examData.exam)}</span></div><div class="python-window-controls"><button id="dock-python" type="button" class="secondary">⇥ Закрепить справа</button><button id="close-python" type="button" class="secondary" aria-label="Закрыть Python">✕</button></div></div><div class="python-workspace python-window-body">
<div id="python-notice" class="python-notice" role="alert" hidden></div>
<label class="python-code-field">Код Python<textarea id="python-code" class="code" ${closed?'disabled':''} maxlength="200000" spellcheck="false">${esc(a.kind==='code'?a.text:a.scratch_code)}</textarea></label>
<div class="python-run-controls">${closed?'':'<button id="run-python">Выполнить Python</button><button id="stop-python" class="secondary" disabled>Остановить</button>'}
<details class="python-extra"><summary>Ввод, файлы и подсказки</summary>
<label>Входные данные (для input() и sys.stdin)<textarea id="python-stdin" ${closed?'disabled':''} maxlength="200000" spellcheck="false">${esc(a.stdin)}</textarea></label>${closed?'':'<label>Файлы для программы (имена сохраняются, до 20 МБ суммарно)<input id="python-files" type="file" multiple></label>'}
<p class="muted">Ctrl+Enter — выполнить. Ctrl+/ — комментарий. Tab / Shift+Tab — отступ. Esc, затем Tab — выход из редактора. Enter добавляет автоотступ.</p>
<p class="muted">Доступны стандартные библиотеки, включая itertools, ipaddress, math и collections. После обновления страницы файлы нужно выбрать заново.</p>
<button id="download-code" type="button" class="secondary">Скачать код .py</button></details></div>
<div class="python-output"><h4>Вывод программы</h4><p id="runner-state" role="status">${closed?'Сохранённый вывод':'Лимит выполнения — 10 секунд.'}</p><div class="python-output-actions"><button id="expand-python-output" type="button" class="secondary" aria-expanded="false" aria-controls="program-output">Развернуть вывод</button><button id="jump-python-error" type="button" class="secondary" hidden></button>${!closed&&a.kind!=='code'?`<button id="copy-output" class="secondary" ${a.program_output?'':'disabled'} aria-label="Добавить вывод программы в ответ">В ответ</button>`:''}</div><pre id="program-output" tabindex="0" aria-label="Вывод программы">${esc(a.program_output)||'Вывода пока нет'}</pre></div></div>
<div id="python-save-status" class="python-window-footer" role="status">${closed?'Редактирование закрыто':'Ответы сохраняются автоматически'}</div></dialog>`;
for(const table of document.querySelectorAll('.exam-layout .body table')){
 const region=document.createElement('div');
 region.className='condition-table';
 table.replaceWith(region);
 region.append(table);
}
for(const region of document.querySelectorAll('.exam-layout .body :is(.condition-table,.katex-display,.condition-number)')){
 region.tabIndex=0;
 region.setAttribute('role','group');
 const type=region.matches('.condition-table')?'Таблица':region.matches('.condition-number')?'Последовательность':'Формула';
 region.setAttribute('aria-label',type+'. Для прокрутки используйте стрелки влево и вправо.');
}
bindTaskKeys();
const poolToggle=document.querySelector('#toggle-exam-pools');
if(poolToggle)poolToggle.onclick=()=>{
 const expanded=poolToggle.getAttribute('aria-expanded')!=='true';
 poolToggle.setAttribute('aria-expanded',String(expanded));
 document.querySelector('#exam-pools').classList.toggle('expanded',expanded);
};
bindPythonWindow();if(examData.exam.tools?.python===false){if(document.querySelector('#run-python'))document.querySelector('#run-python').disabled=true;if(a.kind!=='code')document.querySelector('#open-python').disabled=true}if(examData.exam.tools?.notes===false)document.querySelector('#open-notes').disabled=true;if(typeof bindPythonHighlight==='function')bindPythonHighlight(document.querySelector('#python-code'));if(typeof bindStudentTools==='function')bindStudentTools();document.querySelector('#open-notes').onclick=run(()=>openNotes(examData.exam.id));document.querySelector('#back-my-exams').onclick=run(studentHome);document.querySelectorAll('[data-pool]').forEach(b=>b.onclick=run(()=>openExamTask(+b.dataset.pool)));
function changed(){
 if(examData.exam.mode==='training'){
  delete a.check_result;
  delete a.review;
  const status=document.querySelector('#check-result');
  if(status)status.textContent='Ответ изменён. Проверьте его заново.';
  updateTaskColors();
 }
 rememberAnswerChange(a);
 const summary=document.querySelector('#python-answer-summary');
 if(summary)summary.textContent=a.text?'Код программы введён: '+a.text.length+' символов.':'Код программы пока не введён.';
 scheduleAnswerSave();
}
if(closed){document.querySelector('#refresh-exam').onclick=run(student);const showReview=()=>{document.querySelector('#teacher-feedback').innerHTML=a.teacher_comment?'<h4>Комментарий учителя</h4><pre>'+esc(a.teacher_comment)+'</pre>':'';const result=a.review;if(result)document.querySelector('#check-result').innerHTML='<b>'+checkLabel(result.check_result)+'</b>'+(result.expected?'<h4>Верный результат для разбора</h4>'+formatAnswerReferences(a,result.expected.split('\n---\n'),esc):'')};showReview();const button=document.querySelector('#check-all');if(examData.exam.review_available===false){button.disabled=true;document.querySelector('#check-all-summary').textContent='Разбор ещё не опубликован или скрыт учителем.'}button.onclick=run(async()=>{button.disabled=true;try{const result=await api('/exam/check-all?exam_id='+examData.exam.id);for(const verdict of result.answers){const answer=examData.answers.find(x=>x.pool===verdict.pool);if(answer){answer.check_result=verdict.check_result;answer.teacher_comment=verdict.teacher_comment||'';answer.review=verdict}}updateTaskColors();showReview();document.querySelector('#check-all-summary').textContent=examData.exam.review_show_errors===false?'Эталоны показаны; отметки верных и ошибочных ответов скрыты.':'Верно: '+result.answers.filter(x=>x.check_result==='correct').length+'. Ошибок или нет ответа: '+result.answers.filter(x=>['incorrect','empty'].includes(x.check_result)).length+'. Без эталона: '+result.answers.filter(x=>x.check_result==='no_reference').length+'.'}finally{button.disabled=false}});return}
if(examData.exam.mode==='training'){
const showTrainingReview=()=>{if(a.review)document.querySelector('#check-result').innerHTML='<b>'+checkLabel(a.review.check_result)+'</b>'+(a.review.expected?formatAnswerReferences(a,a.review.expected.split('\n---\n'),esc):'')};showTrainingReview();
for(const [selector,all] of [['#training-check',false],['#training-check-all',true]])document.querySelector(selector).onclick=run(async()=>{await flush();const result=await api((all?'/exam/check-all':'/exam/check/'+a.pool)+'?exam_id='+examData.exam.id);for(const verdict of all?result.answers:[{...result,pool:a.pool}]){const answer=examData.answers.find(x=>x.pool===verdict.pool);answer.check_result=verdict.check_result;answer.teacher_comment=verdict.teacher_comment||'';answer.review=verdict}updateTaskColors();showTrainingReview()});
}
function invalidateRun(){
    stopPython();showPythonErrorLocation();
    const state=document.querySelector('#runner-state');
    state.classList.remove('python-error');
    state.textContent='Лимит выполнения — 10 секунд.';
    a.program_output='';
    document.querySelector('#program-output').textContent='Код или входные данные изменены. Выполните программу заново.';
    const copy=document.querySelector('#copy-output');if(copy)copy.disabled=true;changed();
}
document.querySelectorAll('[data-answer-cell]').forEach(input=>input.oninput=()=>{a.text=Array.from({length:a.answer_rows},(_,r)=>Array.from({length:a.answer_cols},(_,c)=>document.querySelector('[data-answer-cell="'+r+'-'+c+'"]').value.trim()).join('\t')).join('\n');changed()});const answer=document.querySelector('#answer');if(answer)answer.oninput=e=>{a.text=e.target.value;changed()};
bindPythonIndentation(document.querySelector('#python-code'));document.querySelector('#python-code').oninput=e=>{if(a.kind==='code')a.text=e.target.value;else a.scratch_code=e.target.value;invalidateRun()};
document.querySelector('#python-stdin').oninput=e=>{a.stdin=e.target.value;invalidateRun()};
document.querySelector('#python-files').onchange=invalidateRun;
document.querySelector('#stop-python').onclick=()=>stopPython();
const copy=document.querySelector('#copy-output');if(copy)copy.onclick=()=>{if(a.answer_rows){const values=a.program_output.trim().split(/\s+/);if(values.length!==a.answer_rows*a.answer_cols){notice('Число значений в выводе должно быть '+a.answer_rows*a.answer_cols);return}document.querySelectorAll('[data-answer-cell]').forEach((input,i)=>input.value=values[i]);a.text=Array.from({length:a.answer_rows},(_,r)=>values.slice(r*a.answer_cols,(r+1)*a.answer_cols).join('\t')).join('\n')}else{a.text=a.kind==='number'?a.program_output.replace(/\r?\n/g,' '):a.program_output;answer.value=a.text}changed();notice('Результат программы перенесён в ответ')};
document.querySelector('#run-python').onclick=run(async()=>{
    const button=document.querySelector('#run-python'),stop=document.querySelector('#stop-python'),state=document.querySelector('#runner-state');
    const code=a.kind==='code'?a.text:a.scratch_code;
    if(examData.exam.tools?.python===false)throw Error('Встроенный запуск Python отключён для этой работы');if(!code?.trim())throw Error('Введите код Python');
    const selected=[...document.querySelector('#python-files').files];
    if(selected.reduce((total,f)=>total+f.size,0)>20*1024*1024)throw Error('Общий размер файлов — не более 20 МБ');
    if(new Set(selected.map(f=>f.name)).size!==selected.length)throw Error('Файлы должны иметь разные имена');
    const runVersion=version,pool=a.pool,examId=examData.exam.id;
    button.disabled=true;
    try{
        await flush();
        const fresh=await api('/exam?exam_id='+examId);
        if(examData.exam.id!==examId||current!==pool||version!==runVersion)return;
        if(!fresh.exam||fresh.exam.id!==examId||fresh.exam.closed)throw Error('Работа завершена или удалена. Обновите страницу');
        stop.disabled=false;
        if(copy)copy.disabled=true;
        showPythonErrorLocation();
        state.classList.remove('python-error');
        document.querySelector('#program-output').textContent='';
        const files=await Promise.all(selected.map(async f=>({name:f.name,bytes:await f.arrayBuffer()})));
        if(current!==pool||version!==runVersion||examData.exam.closed)return;
        const result=await executePython(code,a.stdin||'',files,text=>{state.textContent=text});
        if(current!==pool||version!==runVersion||examData.exam.closed)return;
        document.querySelector('#program-output').textContent=(result.stdout||'')+(result.stderr?'\nОшибки/предупреждения:\n'+result.stderr:'')+(result.error?'\n'+result.error:'')||'Программа ничего не вывела';
        const diagnostic=result.ok?null:pythonDiagnostic(result.error,code.split('\n').length);
        if(diagnostic)showPythonErrorLocation(diagnostic.line);
        a.program_output=result.ok?result.stdout:'';
        state.classList.toggle('python-error',!result.ok);
        state.textContent=diagnostic?.summary??'Выполнено';
        if(copy)copy.disabled=!result.ok||!result.stdout;
        changed();await flush();
    }catch(error){if(version===runVersion)state.textContent=error.message}
    finally{button.disabled=false;stop.disabled=true}
});
document.querySelector('#finish').onclick=run(async()=>{
 const examId=examData.exam.id;
 const decision=await confirmFinish();
 if(!decision||examData.exam.id!==examId||examData.exam.closed)return;
 if(decision!=='finish'){
  await openExamTask(Number(decision));
  return;
 }
 // The review closes only after the server accepts the submission.
 clearInterval(timer);
 await student(examId);
});
document.querySelector('#upload').onclick=run(async()=>{const file=document.querySelector('#solution').files[0];if(!file)throw Error('Выберите файл');stopPython();await flush();const fd=new FormData();fd.append('file',file);await api('/upload?pool='+current+'&exam_id='+examData.exam.id,fd);clearInterval(timer);await student()});
}
window.addEventListener('beforeunload',e=>{if(dirty.size||document.querySelector('#admin-panel-settings form[data-unsaved=true]')){e.preventDefault();e.returnValue=''}});
function gradingFields(task){let rules={};try{rules=JSON.parse(task.grading_rules||'{}')}catch{}return `<details><summary>Дополнительные правила проверки</summary><label>Другие допустимые ответы<textarea name="alternative_answers">${esc((rules.alternatives||[]).join('\n---\n'))}</textarea></label><p class="muted">Разделяйте разные полные эталоны отдельной строкой из трёх дефисов: ---. Внутри эталона можно использовать несколько строк.</p><label><input name="unordered" type="checkbox" ${rules.unordered?'checked':''}>Порядок значений не важен (до 200 значений)</label><label>Абсолютная числовая погрешность<input name="tolerance" type="number" min="0" max="1000000" step="any" value="${rules.tolerance||0}"></label><label>Частичные баллы ячеек таблицы<input name="cell_points" value="${esc((rules.cell_points||[]).join(', '))}" placeholder="Например: 1, 0, 1, 0"></label><p class="muted">По одному целому баллу 0–10 на ячейку, по строкам слева направо. Только для таблицы с важным порядком. За полностью верный ответ начисляется максимум задания, за частично верный — сумма баллов верных ячеек, не выше максимума. Для начисления включите автоматическую проверку соответствующего номера в настройках.</p></details>`}
function taskTopics(task){if(Array.isArray(task.topics))return task.topics;try{return JSON.parse(task.topics||'[]')}catch{return []}}
function difficultyTitle(value){return ({basic:'Базовая',medium:'Средняя',hard:'Высокая'})[value]||'Не указана'}
function taskMetadataFields(task){return `<fieldset><legend>Темы, сложность и время</legend><label>Темы через запятую<input name="topics" value="${esc(taskTopics(task).join(', '))}" maxlength="1250" placeholder="Например: IP-адреса, Сети"></label><p class="muted">До 20 тем по 60 символов. Метки используются для поиска и подбора; время здесь не меняет таймер экзамена.</p><label>Сложность<select name="difficulty">${[['','Не указана'],['basic','Базовая'],['medium','Средняя'],['hard','Высокая']].map(([value,title])=>`<option value="${value}" ${value===(task.difficulty||'')?'selected':''}>${title}</option>`).join('')}</select></label><label>Примерное время, минут<input name="estimated_minutes" type="number" min="1" max="1440" value="${task.estimated_minutes??''}" placeholder="Не указано"></label></fieldset>`}
function taskMetadataSummary(task){return `<p class="muted">Темы: ${esc(taskTopics(task).join(', '))||'не указаны'} · Сложность: ${difficultyTitle(task.difficulty)} · Примерно: ${task.estimated_minutes?esc(task.estimated_minutes)+' мин.':'не указано'}</p>`}
const answerTypes={text:'Текст',number:'Число',code:'Код Python'};
function answerTypeField(task={}){
 return `<label>Тип ответа<select name="kind">${Object.entries(answerTypes).map(([value,title])=>`<option value="${value}" ${task.kind===value?'selected':''}>${title}</option>`).join('')}</select></label>`;
}
function referenceSummary(task){
 const size=task.answer_rows&&task.answer_cols?` · Таблица ${task.answer_rows} × ${task.answer_cols}`:'';
 const type=answerTypes[task.kind]||task.kind;
 const reference=task.expected?.trim()?formatAnswerReferences(task,[task.expected],esc):'<span class="muted">Основной эталон не задан</span>';
 return `<p>Тип ответа: ${esc(type)}${size}</p><div class="task-reference"><strong>Эталон:</strong> <div class="scroll">${reference}</div></div>`;
}
function layoutFields(task){return `<fieldset><legend>Окно ответа</legend><p class="muted">Для обычного поля укажите 0 и 0. Для таблицы задайте строки и столбцы.</p><label>Строки<input name="answer_rows" type="number" min="0" max="50" step="1" value="${task.answer_rows||0}"></label><label>Столбцы<input name="answer_cols" type="number" min="0" max="20" step="1" value="${task.answer_cols||0}"></label></fieldset>`}
function scalarAnswerField(task,value,disabled=false,id='answer'){
 const attrs=`id="${id}" ${disabled?'disabled':''} maxlength="200000" spellcheck="false"`;
 if(task.kind==='number')return `<label>Ответ (число)<input type="text" inputmode="decimal" ${attrs} value="${esc(value.replace(/\r?\n/g,' '))}"></label>`;
 return `<label>${task.kind==='code'?'Код Python':'Ответ (текст)'}<textarea ${attrs} class="${task.kind==='code'?'code':''}">${esc(value)}</textarea></label>`;
}
function answerTable(a,disabled=examData?.exam?.closed,label='Ответ'){const rows=(a.text||'').split('\n').map(row=>row.split('\t'));return `<div class="scroll"><table class="answer-table"><tbody>${Array.from({length:a.answer_rows},(_,r)=>`<tr>${Array.from({length:a.answer_cols},(_,c)=>`<td><input data-answer-cell="${r}-${c}" aria-label="${label}: строка ${r+1}, столбец ${c+1}" value="${esc(rows[r]?.[c]||'')}" ${disabled?'disabled':''}></td>`).join('')}</tr>`).join('')}</tbody></table></div>`}
function referenceFields(expected=''){
 return `<label data-reference-text>Верный результат<textarea name="expected" maxlength="200000">${esc(expected)}</textarea>
  <span class="muted">Укажите ответ или вывод программы без пояснений. Пустое поле оставляет основной эталон незаданным.</span></label>
 <fieldset data-reference-grid hidden aria-label="Эталонный ответ">
  <legend>Верный результат</legend>
  <p class="muted">Введите по одному значению в каждую ячейку. Пустая таблица отключает основной эталон.</p>
  <p data-reference-size-warning role="status" hidden></p><div data-reference-cells></div>
 </fieldset>`;
}
function bindReferenceTable(form){
 const grid=form?.elements&&form.querySelector('[data-reference-grid]');
 if(!grid)return;
 const field=form.elements.expected,rows=form.elements.answer_rows,cols=form.elements.answer_cols;
 const cells=grid.querySelector('[data-reference-cells]');
 function render(){
  const height=rows.valueAsNumber,width=cols.valueAsNumber;
  const visible=form.elements.kind.value!=='code'&&
   Number.isInteger(height)&&height>=1&&height<=50&&
   Number.isInteger(width)&&width>=1&&width<=20;
  grid.hidden=!visible;
  field.closest('label').hidden=visible;
  if(!visible){cells.replaceChildren();return}
  const values=field.value.includes('\t')
   ?field.value.split('\n').flatMap(row=>row.split('\t'))
   :field.value.match(/\S+/g)||[];
  const notice=grid.querySelector('[data-reference-size-warning]');
  notice.hidden=!values.some(Boolean)||values.length===height*width;
  notice.textContent=`В эталоне ${values.length} значений для ${height*width} ячеек. Проверьте ячейки перед сохранением.`;
  const table=Array.from({length:height},(_,row)=>
   Array.from({length:width},(_,col)=>values[row*width+col]||'').join('\t')
  ).join('\n');
  cells.innerHTML=answerTable({text:table,answer_rows:height,answer_cols:width},false,'Эталон');
 }
 cells.oninput=()=>{
  grid.querySelector('[data-reference-size-warning]').hidden=true;
  const inputs=[...cells.querySelectorAll('[data-answer-cell]')];
  const values=inputs.map(input=>input.value.trim());
  const any=values.some(Boolean);
  for(const [index,input] of inputs.entries()){
   const value=values[index];
   input.setCustomValidity(!value&&any?'Заполните все ячейки или очистите таблицу.':
    /\s/.test(value)?'Введите одно значение без пробелов.':'');
  }
  const width=cols.valueAsNumber;
  field.value=any?Array.from({length:rows.valueAsNumber},(_,row)=>
   values.slice(row*width,(row+1)*width).join('\t')).join('\n'):'';
 };
 cells.onpaste=event=>{
  const text=event.clipboardData?.getData('text/plain').replace(/\r\n?/g,'\n').replace(/\n$/,'');
  if(!text||!/[\t\n]/.test(text))return;
  event.preventDefault();
  const pasted=text.split('\n').map(row=>row.split('\t'));
  const warning=grid.querySelector('[data-reference-size-warning]');
  if(pasted.length!==rows.valueAsNumber||pasted.some(row=>row.length!==cols.valueAsNumber)){
   warning.textContent='Размер вставленной таблицы не совпадает с заданным числом строк и столбцов.';
   warning.hidden=false;
   return;
  }
  const entries=pasted.flat();
  cells.querySelectorAll('[data-answer-cell]').forEach((input,index)=>{input.value=entries[index]});
  cells.oninput();
 };
 for(const dimension of [rows,cols])dimension.addEventListener('input',render);
 form.elements.kind.addEventListener('change',render);
 form.addEventListener('reset',()=>queueMicrotask(render));
 render();
}
function createTaskEditor(task){
const panel=document.createElement('div');panel.className='task-edit-panel';panel.hidden=true;
panel.innerHTML=`<form><h3>Редактирование задания №${task.id}</h3><p>Пул ${task.pool}. Эталон и правила проверки можно исправить во всех связанных работах. Новое условие или формат ответа создают отдельную версию для уже использованного задания. ${[19,20,21].includes(task.pool)?'При изменении правил игры проверьте остальные задания связанной тройки.':''}</p><label>Название<input name="title" value="${esc(task.title)}" maxlength="200" required></label><label>Условие<textarea name="body" maxlength="100000" required>${esc(task.body)}</textarea></label><div class="edit-condition-toolbar"><button type="button" class="secondary" data-script="sup">Надстрочный x²</button><button type="button" class="secondary" data-script="sub">Подстрочный x₂</button></div><div class="body condition-preview"></div>${answerTypeField(task)}${taskMetadataFields(task)}${layoutFields(task)}${referenceFields(task.expected)}${gradingFields(task)}<label hidden data-typo-label><input type="checkbox" name="typo_only"> Исправляю только опечатку в условии. Обновить прежние работы без новой версии</label><label class="inline"><input type="checkbox" name="sync_grading"> Перепроверить все работы по текущему эталону, даже если он уже исправлен</label><button>Сохранить изменения</button><button type="button" class="secondary" data-cancel-edit>Отмена</button></form>`;
const form=panel.querySelector('form'),field=form.querySelector('[name=body]');
bindReferenceTable(form);
bindConditionEditor(field,form.querySelector('.edit-condition-toolbar'),form.querySelector('.condition-preview'));
const button=document.createElement('button');button.className='secondary';button.textContent='Редактировать задание';button.onclick=()=>{panel.hidden=!panel.hidden;if(!panel.hidden)field.focus()};
form.querySelector('[data-cancel-edit]').onclick=()=>{form.reset();field.dispatchEvent(new Event('input',{bubbles:true}));panel.hidden=true};
const typo=form.querySelector('[name=typo_only]');
const originalBody=field.value;
field.addEventListener('input',()=>{
 const changed=field.value!==originalBody;
 form.querySelector('[data-typo-label]').hidden=!changed;
 if(!changed)typo.checked=false;
});
form.onsubmit=run(async()=>{
 const save=form.querySelector('button[type=submit]')||form.querySelector('button:not([type])');
 save.disabled=true;
 try{
  const values=Object.fromEntries(new FormData(form));
  const payload={...values,pool:task.pool,revision:task.revision,edit_mode:typo.checked?'typo':'correct',sync_previous:!!values.sync_grading};
  const submit=()=>api('/admin/tasks/'+task.id,payload,'PUT');
  let result=await submit();
  if(result.preview){
   const p=result.preview;
   const lines=['Исправить задание №'+task.id+' без создания копии?', 'Работ: '+p.works+' (включая сданные). Вариантов: '+p.variants+'. Связанных версий: '+p.versions+'.'];
   if(p.typo)lines.push('Текст изменится и в ранее выданных работах. Подтвердите, что смысл задания не изменился.');
   if(p.regrade)lines.push(p.automatic?'Ответы будут проверены автоматически. Ручных оценок будет заменено: '+p.manual+'. Итоги могут измениться даже после публикации.':'Эталона нет. Ручные баллы сохранятся, автоматические оценки могут перейти в ожидание проверки.');
   if(!confirm(lines.join('\n\n')))return;
   payload.confirmation=p.token;
   result=await submit();
  }
  await teacher();
  const row=document.querySelector(`[data-attach="${result.id}"]`)?.closest('.task-entry');
  if(row){row.open=true;if(row.parentElement?.tagName==='DETAILS')row.parentElement.open=true}
  const summary=result.corrected;
  notice(result.unchanged?'Изменений нет.':result.versioned?'Сохранена новая версия №'+result.id+'. В выданных работах и фиксированных вариантах осталось прежнее задание.':'Изменения задания сохранены.'+(summary?' Обновлено работ: '+summary.works+'.':''));
 }finally{save.disabled=false}
});
return {button,panel};
}
function showVariantSection(name){
if(!['bank','fixed','linked'].includes(name))name='bank';variantSection=name;
document.querySelectorAll('[data-variant-panel]').forEach(panel=>{panel.hidden=panel.dataset.variantPanel!==name});
document.querySelectorAll('[data-variant-tab]').forEach(button=>{const selected=button.dataset.variantTab===name;button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1});
}
function showTeacherSection(name){
if(!['settings','students','works','variants'].includes(name))name='works';teacherSection=name;
document.querySelectorAll('[data-admin-section]').forEach(panel=>{panel.hidden=panel.dataset.adminSection!==name});
document.querySelectorAll('[data-admin-tab]').forEach(button=>{const selected=button.dataset.adminTab===name;button.setAttribute('aria-selected',String(selected));button.tabIndex=selected?0:-1});
showVariantSection(variantSection);
}
function bindTeacherNavigation(){
function bind(selector,key,select){const buttons=[...document.querySelectorAll(selector)];buttons.forEach((button,index)=>{button.onclick=()=>select(button.dataset[key]);button.onkeydown=event=>{if(event.ctrlKey||event.altKey||event.metaKey)return;let next;if(event.key==='ArrowRight')next=(index+1)%buttons.length;else if(event.key==='ArrowLeft')next=(index+buttons.length-1)%buttons.length;else if(event.key==='Home')next=0;else if(event.key==='End')next=buttons.length-1;else return;event.preventDefault();select(buttons[next].dataset[key]);buttons[next].focus()}})}
bind('[data-admin-tab]','adminTab',name=>{showTeacherSection(name);if(teacherReady)run(teacherNavigate)()});bind('[data-variant-tab]','variantTab',name=>{showVariantSection(name);if(teacherReady)run(teacherNavigate)()});
showTeacherSection(teacherSection);
}
function validateTaskFiles(files){for(const file of files)if(file.size>20*1024*1024)throw Error('Файл «'+file.name+'» больше 20 МБ')}
async function uploadTaskFiles(taskId,files){const errors=[];for(const file of files){const data=new FormData();data.append('file',file);try{await api('/upload?task_id='+taskId,data)}catch(error){errors.push(file.name+': '+error.message)}}return errors}
async function teacher(navigate=false){stopBackgroundJob('monitor');++studentListGeneration;const retained=captureTeacherPanels(navigate),generation=++teacherGeneration;let d=await teacherPageData();if(generation!==teacherGeneration)return;root.innerHTML=`<section class="teacher-heading"><div class="teacher-heading-row"><h2>Панель учителя</h2><button id="classroom-connection" type="button" class="secondary">Подключение класса</button><button type="button" id="lesson-check" class="secondary">Проверить перед уроком</button></div><nav class="admin-tabs" role="tablist" aria-label="Разделы учителя">${[['settings','Настройки'],['students','Ученики'],['works','Работы'],['variants','Варианты']].map(([id,title])=>`<button id="admin-tab-${id}" role="tab" aria-controls="admin-panel-${id}" data-admin-tab="${id}">${title}</button>`).join('')}</nav></section><section id="admin-panel-settings" data-admin-section="settings" role="tabpanel" aria-labelledby="admin-tab-settings" hidden>${teacherSettings(d)}<div class="settings-section"><h3>Резервные копии</h3><p>Копия включает учеников, работы, банк, варианты, настройки и вложения. Храните скачанный ZIP в безопасном месте.</p><button id="backup-create">Создать резервную копию</button><button id="backup-list" class="secondary">Показать копии</button><div id="backup-files"></div><details><summary>Восстановить из копии</summary><p>После загрузки остановите и снова запустите сервер. Данные заменятся состоянием копии; перед заменой автоматически сохраняется текущее состояние. Используйте реквизиты учителя из восстанавливаемой копии. Не проводите экзамен во время восстановления.</p><form id="restore-backup"><input name="file" type="file" accept=".zip" required><button type="submit" value="preview">Проверить копию</button><button type="submit" value="restore" class="danger">Загрузить копию для восстановления</button><p id="restore-preview-result" role="status"></p></form></details></div></section><section id="admin-panel-students" data-admin-section="students" role="tabpanel" aria-labelledby="admin-tab-students" hidden><h2 id="students-summary">Зарегистрированные ученики</h2><div id="students-panel"></div></section><section id="admin-panel-works" data-admin-section="works" role="tabpanel" aria-labelledby="admin-tab-works" hidden><div class="works-heading"><h2>Работы учеников (${d.examPage?.total??0})</h2><button id="start-probnik" type="button">Провести пробник</button></div>${d.exams.length?'':'<p class="muted">Работ по этим фильтрам пока нет. Для нового пробника выберите участников и время.</p>'}<label>Сортировать работы<select id="exams-sort"><option value="date-desc">По дате: сначала новые</option><option value="date-asc">По дате: сначала старые</option><option value="surname-asc">По фамилии: А–Я</option><option value="surname-desc">По фамилии: Я–А</option></select></label><button id="refresh">Обновить</button><div class="scroll"><table class="works-table"><thead><tr><th>Ученик</th><th>Начало</th><th>Статус</th><th>Ответы</th><th>Первичные</th><th>Итоговые</th><th>Действия</th></tr></thead><tbody id="exam-rows">${d.exams.map(e=>`<tr data-exam-row="${e.id}"><td>${esc(e.name)}${e.archive_label?'<p class="muted">Архив: '+esc(e.archive_label)+'</p>':''}${e.variant_title?'<p class="muted">'+esc(e.variant_title)+'</p>':''}</td><td>${new Date(e.started*1000).toLocaleString('ru')}</td><td>${(e.closed??!!(e.finished||(e.deadline!==-1&&Date.now()/1000>=e.deadline)))?'Завершена':'В работе'}</td><td>${e.answered}/${e.total||27}</td><td>${e.closed&&e.scoring?`<strong>${e.scoring.primary}/${e.scoring.maximum}</strong>${e.scoring.pending?`<small class="muted">Ожидают проверки: ${e.scoring.pending}</small>`:''}`:'—'}</td><td>${e.closed&&e.scoring?(e.mode==='training'?'Не применяется':e.scoring.test??'Ожидает проверки'):'—'}</td><td><div class="work-row-actions"><button data-result="${e.id}">Открыть работу</button><details class="work-more"><summary aria-label="Другие действия с работой №${e.id}">Ещё</summary>${(e.closed??!!(e.finished||(e.deadline!==-1&&Date.now()/1000>=e.deadline)))?`<button class="secondary" data-add-work-time="${e.id}">Добавить время</button>`:''}<button class="danger" data-delete-exam="${e.id}">Удалить работу</button></details></div></td></tr>`).join('')}</tbody></table></div><div id="works-list-controls"></div><details id="analytics-section"><summary>Аналитика и выгрузка результатов</summary><div id="analytics-controls"></div><div id="analytics-result"></div></details><details id="exam-sessions-section"><summary>Экзаменационные сессии и монитор проведения</summary><div id="exam-sessions-panel"></div></details><div id="results"></div></section><div id="admin-panel-variants" data-admin-section="variants" role="tabpanel" aria-labelledby="admin-tab-variants" hidden><nav class="admin-tabs variant-tabs" role="tablist" aria-label="Работа с вариантами">${[['bank','Банк заданий'],['fixed','Фиксированные варианты'],['linked','Связанные 19–21']].map(([id,title])=>`<button id="variant-tab-${id}" role="tab" aria-controls="variant-panel-${id}" data-variant-tab="${id}">${title}</button>`).join('')}</nav><section id="variant-panel-linked" data-variant-panel="linked" role="tabpanel" aria-labelledby="variant-tab-linked" hidden><h2>Связанные задания 19–21</h2><div id="linked-groups-panel"></div></section><section id="variant-panel-fixed" data-variant-panel="fixed" role="tabpanel" aria-labelledby="variant-tab-fixed" hidden><h2>Фиксированные варианты — список и коды</h2><div id="fixed-variants-panel"></div></section><section id="variant-panel-bank" data-variant-panel="bank" role="tabpanel" aria-labelledby="variant-tab-bank" hidden><h2>Банк заданий — 27 пулов</h2><div id="bank-list-controls"></div><div class="content-tools"><button class="secondary" data-check-bank>Проверить готовность банка</button><a class="button-link" href="/api/admin/bank/export">Экспортировать банк с файлами</a></div><details><summary>Импорт банка с файлами из ZIP</summary><p>Добавляет задания, связки и фиксированные варианты к текущим. Ученики и работы не переносятся. При повторном импорте создаются новые копии заданий. При занятых кодах вариантов выдаются новые коды. Перед импортом автоматически создаётся резервная копия.</p><form id="import-bank-zip"><input name="file" type="file" accept=".zip" required><button>Добавить банк из ZIP</button></form></details><div id="bank-transfer-result" role="status"></div><p class="muted">Уже выданные задания сохраняются. Новые задания попадают в будущие варианты. Python выполняется в браузере ученика. Проверка по эталону доступна после сдачи.</p><details><summary>Выдать выбранные задания для подготовки</summary><form id="create-practice">${explanationPolicyField()}<label>Название подборки<input name="title" required maxlength="180"></label><label>Время, минут<input name="duration" type="number" min="1" max="1440" value="60" required></label><p class="muted">Выберите задание и нажмите «Добавить из пула». Можно добавить несколько разных заданий одного номера. Подборка выдаётся ученикам по шестизначному коду; при установленном лимите таймер начинается при открытии. Итоговая шкала ЕГЭ применяется только к полным работам.</p>${Array.from({length:27},(_,i)=>`<label>№${i+1}<select name="task_${i+1}"><option value="">Не включать</option>${d.tasks.filter(t=>t.pool===i+1&&t.enabled).map(t=>`<option value="${t.id}">№${t.id} · ${esc(t.title)}</option>`).join('')}</select></label>`).join('')}<button>Создать подборку и получить код</button></form></details><details><summary>Добавить задание</summary><form id="task"><label>Пул<input name="pool" type="number" min="1" max="27" required></label><label>Название<input name="title" maxlength="200" required></label><label>Условие<textarea id="task-body" name="body" required></textarea></label><div id="condition-toolbar"><button type="button" class="secondary" data-script="sup" title="Выделите показатель степени">Надстрочный x²</button><button type="button" class="secondary" data-script="sub" title="Выделите индекс">Подстрочный x₂</button></div><p class="muted">Выделите нужные символы и нажмите кнопку. Поддерживаются также 2^{10}, x_{2}, &lt;sup&gt;10&lt;/sup&gt; и &lt;sub&gt;2&lt;/sub&gt;. При вставке из Word сохраняется положение степеней и индексов, если оно есть в буфере обмена.</p><div id="condition-preview" class="body condition-preview"></div><label>Изображение к условию (необязательно)<input name="task_image" type="file" accept="image/png,image/jpeg,image/gif,image/webp"></label><p class="muted">PNG, JPEG, GIF или WebP, до 20 МБ. Изображение появится под условием. Дополнительные картинки можно прикрепить к созданному заданию.</p><label>Файлы с данными (необязательно)<input name="task_files" type="file" multiple></label><p class="muted">Можно прикрепить таблицу Excel (.xlsx, .xls), CSV, текстовый файл, архив или другие данные. Несколько файлов, до 20 МБ каждый. Ученик скачает их под условием задания.</p>${answerTypeField()}${taskMetadataFields({})}${layoutFields({})}${referenceFields()}<label>Пояснение к решению<textarea name="solution_explanation" maxlength="20000" rows="4"></textarea></label>${gradingFields({})}<button>Добавить</button></form></details><details><summary>Импорт JSON</summary><p>Массив объектов: pool, title, body, kind, expected. Пример: examples/import.json.</p><input id="importfile" type="file" accept=".json"><button id="import">Импортировать</button></details>${Array.from({length:27},(_,i)=>`<details data-bank-pool="${i+1}"><summary>Пул ${i+1} · ${d.pools?.[i+1]??0} заданий</summary>${d.tasks.filter(t=>t.pool===i+1).map(t=>`<details class="task-entry"><summary><span class="task-number">№${t.id}</span> ${esc(t.title)}${t.enabled?'':' <span class="muted">(отключено)</span>'}</summary><div class="card"><div class="content-tools"><button class="secondary" data-preview-task="${t.id}">Глазами ученика</button><button class="secondary" data-check-task="${t.id}">Проверить готовность</button></div>${taskSource(t)}${taskMetadataSummary(t)}<div class="body">${formatCondition(t.body)}</div>${links((d.files||[]).filter(f=>f.task_id===t.id))}${referenceSummary(t)}<label>Файлы к условию (данные и изображения)<input type="file" data-file="${t.id}" multiple></label><button data-attach="${t.id}">Загрузить файлы</button></div></details>`).join('')}</details>`).join('')}</section></div>`;
bindTeacherNavigation();const connection=document.querySelector('#classroom-connection');if(connection)connection.onclick=run(showClassroomConnection);document.querySelector('#lesson-check').onclick=run(showLessonCheck);document.querySelector('#backup-create').onclick=run(async()=>{const result=await api('/admin/backups',{});await showBackupFiles();notice('Копия создана: '+result.filename)});document.querySelector('#backup-list').onclick=run(showBackupFiles);document.querySelector('#restore-backup').onsubmit=run(async e=>{if(e.submitter?.value==='preview'){const status=document.querySelector('#restore-preview-result');status.textContent='Проверяем архив…';try{const result=await api('/admin/restore?preview=true',new FormData(e.target));status.textContent='Копия проверена. Учеников: '+result.students+' · Работ: '+result.exams+' · Вложений: '+result.files}catch(error){status.textContent=error.message}return}if(!confirm('После перезапуска сервера все данные будут заменены выбранной копией. Продолжить?'))return;await api('/admin/restore',new FormData(e.target));notice('Копия проверена. Остановите сервер и снова запустите start.bat для восстановления.')});const practiceForm=document.querySelector('#create-practice');if(practiceForm){bindUntimed(practiceForm);setupPracticePicker(practiceForm)};if(practiceForm)practiceForm.onsubmit=run(async()=>{const values=new FormData(practiceForm);const result=await api('/admin/practice',{title:values.get('title'),duration:variantDuration(practiceForm),task_ids:Array.from(practiceForm.practiceTasks.keys()),show_explanations:readExplanationPolicy(practiceForm)});teacherSection='variants';variantSection='fixed';await teacher();notice('Подборка создана. Код для учеников: '+result.variant_code)});bindScoringSettings(d);bindReferenceTable(document.querySelector('#task'));bindConditionEditor(document.querySelector('#task-body'),document.querySelector('#condition-toolbar'),document.querySelector('#condition-preview'));const sortSelect=document.querySelector('#exams-sort');sortSelect.value=examsSort;function sortRows(){const body=document.querySelector('#exam-rows');body.querySelectorAll('[data-day-heading]').forEach(row=>row.remove());for(const group of groupedExams(d.exams,examsSort)){const heading=document.createElement('tr');heading.dataset.dayHeading=group.day;heading.className='work-day-heading';const closed=group.exams.filter(e=>(e.closed??!!(e.finished||(e.deadline!==-1&&Date.now()/1000>=e.deadline)))).length;heading.innerHTML=`<th colspan="7"><div class="work-day-bar"><span>Работы за ${group.label} <small>На странице: ${group.exams.length} · Завершено: ${closed}</small></span><button class="secondary" data-recheck-day="${group.day}" ${closed?'':'disabled'}>Проверить работы</button></div></th>`;body.appendChild(heading);for(const exam of group.exams)body.appendChild(body.querySelector(`[data-exam-row="${exam.id}"]`))}}
sortSelect.onchange=run(async()=>{examsSort=sortSelect.value;teacherLists.works.page=1;await teacher(true)});sortRows();document.querySelectorAll('[data-add-work-time]').forEach(button=>button.onclick=()=>openWorkTimeDialog(d.exams.find(exam=>exam.id===Number(button.dataset.addWorkTime))));await loadActiveTeacherSection(d);if(generation!==teacherGeneration)return;bindContentTools(root);document.querySelector('#exam-rows').onclick=event=>{if(!event.target.closest('[data-recheck-day]'))return;return run(async event=>{const button=event.target.closest('[data-recheck-day]');if(!button||button.disabled)return;if(!confirm('Перепроверить все завершённые работы за этот день по текущим эталонам, включая другие страницы, архивные работы и результаты вне поиска?'))return;button.disabled=true;try{const result=await api('/admin/lists/recheck-day?day='+encodeURIComponent(button.dataset.recheckDay),{});await teacher();notice(`Перепроверено: ${result.checked}. Пропущено текущих: ${result.skipped}.${result.errors.length?' Ошибки: '+result.errors.join('; '):''}`)}finally{button.disabled=false}})(event)};document.querySelectorAll('[data-delete-exam]').forEach(b=>b.onclick=run(async()=>{const e=d.exams.find(x=>x.id===+b.dataset.deleteExam);if(!confirm(`Удалить работу №${e.id} ученика «${e.name}»?\nОтветы, оценки и файлы решений будут удалены без возможности восстановления. Учётная запись сохранится, ученик сможет начать заново. Если экзамен идёт, сначала предупредите ученика.`))return;b.disabled=true;try{const result=await api('/admin/exams/'+e.id,undefined,'DELETE');selectedWorks.delete(e.id);await teacher();notice(result.cleanup_failed?'Работа удалена. Некоторые файлы не удалось удалить с диска; их записи и доступ к ним удалены.':'Работа удалена. Ученик может начать новую попытку.')}finally{b.disabled=false}}));for(const t of d.tasks){const card=document.querySelector(`[data-attach="${t.id}"]`).closest('.card');card.insertAdjacentHTML('beforeend',explanationEditor(t));bindExplanationEditors(card);const editor=createTaskEditor(t);editor.button.dataset.bankEdit=t.id;const b=document.querySelector(`[data-attach="${t.id}"]`);const toggle=document.createElement('button');toggle.textContent=t.enabled?'Отключить задание':'Включить задание';toggle.className='secondary';toggle.onclick=run(async()=>{await api('/admin/tasks/'+t.id+'/toggle',{});await teacher()});const remove=document.createElement('button');remove.className='danger';remove.textContent='Удалить задание';remove.onclick=run(async()=>{const last=t.enabled&&!d.tasks.some(other=>other.id!==t.id&&other.pool===t.pool&&other.enabled);if(!confirm(`Удалить задание №${t.id} «${t.title}» из пула ${t.pool}? Оно исчезнет из банка и новых вариантов. В фиксированных вариантах и уже выданных работах условие и файлы сохранятся. Вернуть задание через интерфейс будет нельзя.${[19,20,21].includes(t.pool)?' Связки с этим заданием станут недоступны для случайной выдачи.':''}${last?'\nЭто последнее включённое задание пула: начало новых экзаменов будет заблокировано, пока вы не добавите замену.':''}`))return;remove.disabled=true;try{const result=await api('/admin/tasks/'+t.id,undefined,'DELETE');await teacher();notice(result.cleanup_failed?'Задание удалено из банка. Часть файлов не удалось удалить с диска.':(result.retained_in_exams||result.retained_in_variants)?'Задание удалено из банка и сохранено в фиксированных вариантах или выданных работах.':'Задание и его файлы удалены из банка.')}finally{remove.disabled=false}});const actions=document.createElement('div');actions.className='task-actions';actions.append(editor.button,toggle,remove);card.prepend(actions);actions.after(editor.panel);if(!t.enabled)b.closest('.card').classList.add('task-disabled')}document.querySelector('#settings').onsubmit=run(async e=>{let v=Object.fromEntries(new FormData(e.target));await saveSettings('/admin/settings',{duration:+v.duration,registration:!!v.registration,exam_open:!!v.exam_open})});document.querySelector('#password').onsubmit=run(async e=>{await saveSettings('/admin/profile',Object.fromEntries(new FormData(e.target)));me=await api('/me');if(e.target.dataset.unsaved==='false'){e.target.reset();e.target.elements.login.value=me.login}});document.querySelector('#task').onsubmit=run(async e=>{const values=new FormData(e.target),files=[values.get('task_image'),...values.getAll('task_files')].filter(file=>file&&file.name);values.delete('task_image');values.delete('task_files');validateTaskFiles(files);const button=e.target.querySelector('button');button.disabled=true;try{const task=await api('/admin/tasks',Object.fromEntries(values));const errors=await uploadTaskFiles(task.id,files);await teacher();notice(errors.length?'Задание №'+task.id+' добавлено. Не удалось загрузить: '+errors.join('; ')+'. Прикрепите эти файлы в карточке задания.':'Задание добавлено'+(files.length?' вместе с файлами: '+files.length:''))}finally{button.disabled=false}});document.querySelector('#import').onclick=run(async()=>{let f=document.querySelector('#importfile').files[0];if(!f)throw Error('Выберите JSON');let r=await api('/admin/import',JSON.parse(await f.text()));await teacher();notice('Импортировано: '+r.count)});document.querySelector('#refresh').onclick=run(teacher);document.querySelectorAll('[data-attach]').forEach(b=>b.onclick=run(async()=>{const files=[...document.querySelector(`[data-file="${b.dataset.attach}"]`).files];if(!files.length)throw Error('Выберите один или несколько файлов');validateTaskFiles(files);b.disabled=true;try{const errors=await uploadTaskFiles(b.dataset.attach,files);await teacher();notice(errors.length?'Не удалось загрузить: '+errors.join('; '):'Файлы задания загружены: '+files.length)}finally{b.disabled=false}}));document.querySelectorAll('[data-result]').forEach(b=>b.onclick=run(()=>openInlineWork(b)));if(generation!==teacherGeneration)return;finishTeacherPage(d,retained)}
async function showResults(id,target='#results'){let r=await api('/admin/results/'+id);if(target==='#results'&&document.querySelector(target)?.dataset?.examId&&Number(document.querySelector(target).dataset.examId)!==id)return;document.querySelector(target).innerHTML=`<h3>Работа №${id}</h3>${printLinks('exam',id)}${r.scoring?`<p>Первичные баллы: ${r.scoring.primary}/${r.scoring.maximum}. Итоговые баллы: ${r.scoring.test??(r.mode==='training'||r.answers.length<27?'не применяются к тренировке/подборке':'ожидают завершения и проверки')}. Ожидают проверки: ${r.scoring.pending}.</p>`:'<p class="muted">Сервер не передал расчёт баллов. Перезапустите сервер и обновите страницу. Ответы работы доступны ниже.</p>'}${r.answers.map(a=>`<details ${a.score_source==='pending'?'data-pending-grade':''}><summary>№${taskNumber(a.pool)} · ${esc(a.title)} · балл: ${a.awarded_score??a.score??'не проверено'}/${a.max_score??'—'} · ${a.score_source==='auto'?'автоматически':a.score_source==='manual'?'учитель':'ожидает проверки'}</summary><div class="body">${formatCondition(a.body)}</div>${links(r.files.filter(f=>f.task_id===a.task_id))}<h4>Ответ</h4><pre>${esc(a.text)||'Нет ответа'}</pre>${a.kind!=='code'&&a.scratch_code?`<h4>Код черновика</h4><pre>${esc(a.scratch_code)}</pre>`:''}<h4>Входные данные программы</h4><pre>${esc(a.stdin)}</pre><h4>Вывод программы</h4><pre>${esc(a.program_output)||'Нет вывода'}</pre><p><b>${checkLabel(a.check_result)}</b></p><h4>Верный результат</h4>${formatAnswerReferences(a,a.reference_answers?.length?a.reference_answers:[a.expected||''],esc)}${links(r.files.filter(f=>f.pool===a.pool))}<form data-grade="${a.pool}"><input name="score" type="number" min="0" max="${a.max_score??100}" step="1" value="${a.score??''}" aria-label="Первичный балл за задание ${taskNumber(a.pool)}" required><button>Сохранить ручной балл</button></form>${teacherCommentForm(a)}</details>`).join('')}`;if(r.publication){const control=document.createElement('div');control.className='result-publication';const status=!r.closed?'Работа ещё не завершена':r.publication.available?'Результаты доступны ученику':r.publication.policy==='session'?'Ожидается окончание сессии или публикация учителем':'Результаты ожидают публикации';control.innerHTML=`<p role="status">${status}</p>${r.closed&&!r.publication.available?'<button type="button" class="secondary">Опубликовать результаты ученику</button>':''}`;const publish=control.querySelector('button');if(publish)publish.onclick=run(async()=>{ensureSavedFeedback(document.querySelector(target));await api('/admin/exams/'+id+'/publication',{released:true});await showResults(id,target);notice('Публикация разрешена. Видимость баллов и эталонов определяется правилами этой работы.')});document.querySelector(target).prepend(control)}document.querySelector(target).querySelectorAll('[data-grade]').forEach(f=>f.onsubmit=run(async e=>{ensureSavedFeedback(document.querySelector(target));await api(`/admin/results/${id}/${f.dataset.grade}`,{score:+new FormData(f).get('score'),review_token:r.answers.find(a=>a.pool===Number(f.dataset.grade)).review_token});await showResults(id,target);notice('Балл сохранён')}));bindTeacherFeedback(id,target,r);if(target==='#results'&&typeof bindReviewQueue==='function')bindReviewQueue(document.querySelector(target),r)}
function groupedExams(exams,order){
const groups=new Map(),formatter=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Moscow',year:'numeric',month:'2-digit',day:'2-digit'});
for(const exam of exams){const day=formatter.format(new Date(exam.started*1000));if(!groups.has(day))groups.set(day,{day,label:day.split('-').reverse().join('.'),exams:[]});groups.get(day).exams.push(exam)}
return [...groups.values()].sort((a,b)=>order==='date-asc'?a.day.localeCompare(b.day):b.day.localeCompare(a.day)).map(g=>({...g,exams:sortedExams(g.exams,order)}));
}
function sortedExams(exams,order){
const compareNames=(a,b)=>(a.last_name||a.name).localeCompare(b.last_name||b.name,'ru',{sensitivity:'base'})||(a.first_name||a.name).localeCompare(b.first_name||b.name,'ru',{sensitivity:'base'});
return [...exams].sort((a,b)=>{if(order==='surname-asc')return compareNames(a,b)||b.started-a.started||b.id-a.id;if(order==='surname-desc')return compareNames(b,a)||b.started-a.started||b.id-a.id;if(order==='date-asc')return a.started-b.started||a.id-b.id;return b.started-a.started||b.id-a.id});
}
async function renderLinkedGroups(bank){
const data=await api('/admin/linked-groups'),panel=document.querySelector('#linked-groups-panel');

panel.innerHTML=`<p>Укажите задания 19, 20 и 21 с одной игровой ситуацией. В случайный вариант попадает целая тройка. Сохраните общее описание игры в условии каждого задания, чтобы ученик видел его при свободной навигации.</p><details><summary>Создать связанную тройку</summary><form id="create-linked-group"><label>Название игровой ситуации<input name="title" maxlength="200" required placeholder="Игра с одной кучей: +1 или ×2"></label>${[19,20,21].map(n=>`<label>Задание ${n}<select name="task${n}" required><option value="">Выберите задание из пула ${n}</option>${bank.tasks.filter(t=>t.pool===n&&t.enabled).map(t=>`<option value="${t.id}">№${t.id} · ${esc(t.title)}</option>`).join('')}</select></label>`).join('')}<button>Связать задания</button></form></details>${data.groups.map(g=>`<details class="task-entry"><summary>${esc(g.title)} · ${g.available?'Доступна для случайной выдачи':g.enabled?'Недоступна: задание удалено или отключено':'Исключена из случайной выдачи'}</summary><div class="card"><div class="task-actions"><button class="secondary" data-toggle-group="${g.id}">${g.enabled?'Исключить из случайных вариантов':'Включить в случайную выдачу'}</button><button class="danger" data-delete-group="${g.id}">Удалить связку</button></div>${g.tasks.map(t=>`<details class="task-entry"><summary>Задание ${taskNumber(t.pool)} · №${t.id} ${esc(t.title)}</summary><div class="body">${formatCondition(t.body)}</div></details>`).join('')}</div></details>`).join('')||'<p class="muted">Связок нет. Для начала случайного экзамена нужна хотя бы одна полная включённая тройка.</p>'}`;
document.querySelector('#create-linked-group').onsubmit=run(async event=>{const values=new FormData(event.target);await api('/admin/linked-groups',{title:values.get('title'),task_ids:[19,20,21].map(n=>Number(values.get('task'+n)))});teacherSection='variants';variantSection='linked';await teacher();notice('Задания 19–21 связаны. Теперь они выдаются вместе.')});
panel.querySelectorAll('[data-delete-group]').forEach(button=>button.onclick=run(async()=>{const g=data.groups.find(g=>g.id===+button.dataset.deleteGroup),last=g.available&&!data.groups.some(other=>other.id!==g.id&&other.available);if(!confirm(`Удалить связку «${g.title}»? Задания останутся в пулах, а состав уже выданных работ и фиксированных вариантов сохранится.${last?' Это последняя доступная связка: начало случайных экзаменов будет заблокировано до создания другой полной тройки.':''}`))return;button.disabled=true;try{await api('/admin/linked-groups/'+g.id,undefined,'DELETE');document.querySelector('#variant-panel-fixed').dataset.ready='false';await renderLinkedGroups(bank);notice('Связка удалена. Задания и существующие работы сохранены.')}finally{button.disabled=false}}));
panel.querySelectorAll('[data-toggle-group]').forEach(button=>button.onclick=run(async()=>{await api('/admin/linked-groups/'+button.dataset.toggleGroup+'/toggle',{});document.querySelector('#variant-panel-fixed').dataset.ready='false';await renderLinkedGroups(bank);notice('Доступность связки для случайных вариантов изменена')}));
bindTaskChoices(panel);
}
async function renderFixedVariants(bank){
const [data,linked]=await Promise.all([api('/admin/fixed-variants'),api('/admin/linked-groups')]),panel=document.querySelector('#fixed-variants-panel');

panel.innerHTML=`<p>Сохраните набор из 27 заданий и передайте ученикам его шестизначный код. Ученик вводит код после входа, без предварительного назначения. Если установлен лимит, таймер начнётся при первом открытии. Для использованного или назначенного варианта редактирование создаст новую редакцию с новым кодом. Удаление закрывает новую выдачу и сохраняет начатые работы.</p><details><summary>Создать фиксированный вариант из банка</summary><form id="create-fixed-variant"><label>Название<input name="title" required maxlength="200" placeholder="Пробный ЕГЭ — вариант 1"></label><label>Длительность, минут<input name="duration" type="number" min="1" max="1440" value="235" required></label><label>Связка заданий 19–21<select name="linked_group" id="fixed-linked-group" required><option value="">Выберите одну игровую ситуацию</option>${linked.groups.filter(g=>g.tasks.length===3&&g.tasks.every(t=>t.enabled&&!t.deleted)).map(g=>`<option value="${g.id}">${esc(g.title)}</option>`).join('')}</select></label>${Array.from({length:27},(_,i)=>`<label>Задание №${i+1}<select name="task_${i+1}" ${i>=18&&i<=20?'disabled':''} required><option value="">Выберите задание из пула ${i+1}</option>${bank.tasks.filter(t=>t.pool===i+1&&t.enabled).map(t=>`<option value="${t.id}">№${t.id} · ${esc(t.title)}</option>`).join('')}</select></label>`).join('')}<button>Сохранить фиксированный вариант</button></form></details><details><summary>Импорт фиксированного варианта из JSON</summary><p>Объект с title, duration и task_ids (27 номеров по порядку пулов) либо tasks (27 полных заданий с pool, title, body, kind, expected). Пример: examples/fixed-variant.json. Картинки и файлы данных прикрепляются к заданиям через банк.</p><input id="fixed-import-file" type="file" accept=".json"><button id="fixed-import">Импортировать вариант</button></details>${data.variants.map(v=>`<details class="task-entry"><summary>Код ${esc(v.variant_code)} · ${esc(v.title)} · ${v.duration?v.duration+' мин.':'Без ограничения времени'}</summary><div class="card"><label>Код для выдачи ученикам<input class="access-code" type="text" readonly value="${esc(v.variant_code)}"></label><p>Передайте этот код ученикам. Каждый получит свою работу с одинаковым составом заданий.</p>${printLinks('variant',v.id)}<div class="content-tools"><button class="secondary" data-edit-variant="${v.id}">Редактировать</button><button class="danger" data-delete-variant="${v.id}">Удалить вариант</button><button class="secondary" data-preview-variant="${v.id}">Глазами ученика</button><button class="secondary" data-check-variant="${v.id}">Проверить готовность</button></div>${v.linked_group_valid?'':'<p class="muted">Проверьте задания 19–21: для этой тройки ещё не зарегистрирована общая игровая ситуация. Свяжите нужные задания в разделе «Связанные задания 19–21».</p>'}<details><summary>Задания (${v.tasks.length})</summary>${v.tasks.map(t=>`<details class="task-entry"><summary>Задание ${taskNumber(t.pool)} · №${t.id} ${esc(t.title)}</summary><div class="body">${formatCondition(t.body)}</div>${links(v.files.filter(f=>f.task_id===t.id))}${referenceSummary(t)}${v.practice?explanationEditor(t):''}</details>`).join('')}</details>${v.assignments.length?`<details><summary>Участники и работы</summary><ul>${v.assignments.map(a=>`<li>${esc(a.name)} · ${a.exam_id?'Работа №'+a.exam_id:'Пока не начат'}</li>`).join('')}</ul></details>`:''}</div></details>`).join('')||'<p class="muted">Фиксированных вариантов пока нет.</p>'}`;
bindVariantProgress(document.querySelector('#create-fixed-variant'));
bindUntimed(document.querySelector('#create-fixed-variant'));document.querySelector('#fixed-linked-group').onchange=event=>{const group=linked.groups.find(g=>g.id===Number(event.target.value));for(const n of [19,20,21]){const select=document.querySelector('#create-fixed-variant select[name=task_'+n+']');const task=group?.tasks.find(t=>t.pool===n);if(task&&!select.querySelector('option[value="'+task.id+'"]'))select.add(new Option('№'+task.id+' · '+task.title,task.id));select.value=task?task.id:''}};document.querySelector('#create-fixed-variant').onsubmit=run(async event=>{const form=event.target,values=new FormData(form),button=form.querySelector('button:not([type])');button.disabled=true;try{const result=await api('/admin/fixed-variants',{title:values.get('title'),duration:variantDuration(form),task_ids:Array.from({length:27},(_,i)=>i>=18&&i<=20?linked.groups.find(g=>g.id===Number(values.get('linked_group')))['task'+(i+1)]:Number(values.get('task_'+(i+1))))});teacherSection='variants';variantSection='fixed';await teacher();notice('Вариант создан. Передайте ученикам код: '+result.variant_code)}finally{button.disabled=false}});
document.querySelector('#fixed-import').onclick=run(async()=>{const file=document.querySelector('#fixed-import-file').files[0];if(!file)throw Error('Выберите JSON-файл');const result=await api('/admin/fixed-variants',JSON.parse((await file.text()).replace(/^\uFEFF/,'')));teacherSection='variants';variantSection='fixed';await teacher();notice('Фиксированный вариант импортирован. Код: '+result.variant_code)});
bindExplanationEditors(panel);bindVariantActions(panel,data.variants,linked.groups);
bindTaskChoices(panel);
}
async function renderStudents(){
const generation=++studentListGeneration,data=await studentPageData();if(generation!==studentListGeneration)return;const panel=document.querySelector('#students-panel');
document.querySelector('#students-summary').textContent=selectedStudentId?'Кабинет ученика':`Зарегистрированные ученики (${data.total})`;

const selected=data.students.find(s=>s.id===selectedStudentId);
if(!selected)selectedStudentId=null;
panel.innerHTML=selected?`<button id="back-students" class="secondary">← К списку учеников</button><article class="student-profile"><div class="student-profile-overview"><div class="profile-tile profile-person"><span class="profile-label">Ученик</span><h2>${esc(selected.last_name)} ${esc(selected.first_name)}</h2><button id="edit-student-name" class="secondary" aria-expanded="false" aria-controls="student-name-editor">Изменить</button><form id="student-name-editor" data-student-name="${selected.id}" hidden><label>Фамилия<input name="last_name" value="${esc(selected.last_name)}" required maxlength="100"></label><label>Имя<input name="first_name" value="${esc(selected.first_name)}" required maxlength="100"></label><button>Сохранить</button><button id="cancel-student-name" type="button" class="secondary">Отмена</button></form></div><div class="profile-tile profile-placement"><span class="profile-label">Класс и подгруппа</span><strong>Класс: ${esc(selected.class_name)||'не назначен'}</strong><strong>Подгруппа: ${esc(selected.subgroup)||'не назначена'}</strong><details><summary>Назначить / изменить</summary><form data-student-placement="${selected.id}"><label>Класс<input name="class_name" value="${esc(selected.class_name)}" maxlength="40" placeholder="Например, 11А" list="student-class-options"></label><label>Подгруппа<input name="subgroup" value="${esc(selected.subgroup)}" maxlength="40" placeholder="Например, 1" list="student-subgroup-options"></label><datalist id="student-class-options">${(data.classes||[]).map(value=>`<option value="${esc(value)}"></option>`).join('')}</datalist><datalist id="student-subgroup-options">${(data.subgroups||[]).map(value=>`<option value="${esc(value)}"></option>`).join('')}</datalist><p class="muted">Можно ввести новые значения. Пустое поле снимает назначение.</p><button>Сохранить класс и подгруппу</button></form></details></div><div class="profile-tile profile-access"><span class="profile-label">Код входа</span><strong class="access-code">${esc(selected.access_code)}</strong><button class="secondary" data-replace-code="${selected.id}">Выдать новый код входа</button></div><div class="profile-tile profile-registration"><span class="profile-label">Дата регистрации</span><strong>${selected.created_at?new Date(selected.created_at*1000).toLocaleString('ru'):'не сохранена'}</strong></div><div class="profile-tile profile-started"><span class="profile-label">Начато работ</span><strong class="profile-count">${selected.started_count}</strong></div><div class="profile-tile profile-completed"><span class="profile-label">Завершено</span><strong class="profile-count">${selected.completed_count}</strong></div></div><button class="danger" data-delete-student="${selected.id}">Удалить ученика</button><h3>Работы ученика</h3><button id="students-refresh" class="secondary">Обновить</button>${selected.exams.map(e=>`<article class="card student-work-row"><div class="student-work-title"><h3>Работа №${e.id}${e.archive_label?' · Архив: '+esc(e.archive_label):''}${e.variant_title?' — '+esc(e.variant_title):' · Случайный вариант'}</h3></div><div class="student-work-dates"><p>Начало: ${new Date(e.started*1000).toLocaleString('ru')}</p><p>До: ${e.deadline!==-1?new Date(e.deadline*1000).toLocaleString('ru'):'Без ограничения времени'}</p></div><div class="student-work-status"><strong>${esc(e.status)}</strong><p>Ответы: ${e.answered}/${e.total||27}</p></div><div class="student-work-actions"><button data-student-result="${e.id}" data-student-id="${selected.id}">Просмотр работы</button><details><summary>${e.deadline===-1?'Разрешить продолжить':'Дополнительное время'}</summary><form data-student-time="${e.id}"><label ${e.deadline===-1?'hidden':''}>Добавить минут<input name="minutes" type="number" min="1" max="1440" value="30" required></label><p class="muted">${e.deadline===-1?'Работа продолжится без ограничения времени. Ответы сохранятся.':'Для текущей работы время добавляется к оставшемуся. Для завершённой отсчёт начнётся сейчас, ответы сохранятся.'}</p><button>Добавить время и разрешить продолжить</button></form></details></div></article>`).join('')||'<p class="muted">Работ пока нет.</p>'}<dialog id="student-work-dialog" class="student-work-dialog" aria-labelledby="student-work-dialog-title"><div class="student-work-dialog-header"><h2 id="student-work-dialog-title">Работа ученика · ${esc(selected.last_name)} ${esc(selected.first_name)}</h2><button id="close-student-work" class="secondary" type="button" aria-label="Закрыть просмотр работы">✕ Закрыть</button></div><div id="student-work-content" class="student-work-dialog-content"></div></dialog></article>`:`<label>Поиск по фамилии или имени<input id="student-search" type="search"></label><button id="students-refresh">Обновить список</button><div class="student-list">${data.students.map(s=>`<div class="student-entry" data-student-row="${s.id}"><button class="student-profile-link secondary" data-open-student="${s.id}"><span class="student-name">${esc(s.last_name)} ${esc(s.first_name)||esc(s.name)}${s.archive_label?' · Архив: '+esc(s.archive_label):''}</span><span class="student-login-code">Код входа: <strong>${esc(s.access_code)||'—'}</strong></span><span class="student-placement">Класс: ${esc(s.class_name)||'не назначен'} · Подгруппа: ${esc(s.subgroup)||'не назначена'}</span><span class="student-registration">Регистрация: ${s.created_at?new Date(s.created_at*1000).toLocaleString('ru'):'дата не сохранена'}</span></button></div>`).join('')}</div><p id="students-empty" ${data.students.length?'hidden':''}>Ученики не найдены.</p>`;
const back=panel.querySelector('#back-students');if(back)back.onclick=run(async()=>{selectedStudentId=null;await renderStudents()});
panel.querySelectorAll('[data-open-student]').forEach(button=>button.onclick=run(async()=>{selectedStudentId=+button.dataset.openStudent;teacherLists.history.page=1;await renderStudents()}));
panel.querySelectorAll('[data-student-time]').forEach(form=>form.onsubmit=run(async()=>{const minutes=Number(new FormData(form).get('minutes'));const button=form.querySelector('button');button.disabled=true;try{await api('/admin/exams/'+form.dataset.studentTime+'/resume',{minutes});await renderStudents();notice('Добавлено '+minutes+' мин. Кнопка «Продолжить» появится в кабинете ученика автоматически в течение 10 секунд.')}finally{button.disabled=false}}));
const workDialog=selected?panel.querySelector('#student-work-dialog'):null;
if(workDialog)panel.querySelector('#close-student-work').onclick=()=>workDialog.close();
panel.querySelectorAll('[data-student-result]').forEach(button=>button.onclick=run(async()=>{button.disabled=true;try{await showResults(+button.dataset.studentResult,'#student-work-content');workDialog.showModal()}finally{button.disabled=false}}));
document.querySelector('#students-refresh').onclick=run(renderStudents);
bindStudentPagination(data,panel);panel.querySelectorAll('[data-student-placement]').forEach(form=>form.onsubmit=run(async()=>{const button=form.querySelector('button');button.disabled=true;try{await api('/admin/lists/students/'+form.dataset.studentPlacement+'/placement',Object.fromEntries(new FormData(form)),'PUT');await renderStudents();notice('Класс и подгруппа сохранены')}finally{button.disabled=false}}));
const editName=panel.querySelector('#edit-student-name');if(selected&&editName){const form=panel.querySelector('#student-name-editor');editName.onclick=()=>{form.hidden=false;editName.hidden=true;editName.setAttribute('aria-expanded','true');form.elements.last_name.focus()};panel.querySelector('#cancel-student-name').onclick=()=>{form.reset();form.hidden=true;editName.hidden=false;editName.setAttribute('aria-expanded','false');editName.focus()}};
panel.querySelectorAll('[data-student-name]').forEach(f=>f.onsubmit=run(async()=>{await api('/admin/students/'+f.dataset.studentName,Object.fromEntries(new FormData(f)),'PUT');await teacher();notice('Имя и фамилия сохранены')}));
panel.querySelectorAll('[data-replace-code]').forEach(button=>button.onclick=run(async()=>{const s=data.students.find(s=>s.id===+button.dataset.replaceCode);if(!confirm(`Выдать новый код ученику «${s.name}»? Прежний код перестанет работать, ученику потребуется войти заново. Работы сохранятся.`))return;button.disabled=true;try{const result=await api('/admin/students/'+s.id+'/access-code',{});await renderStudents();notice('Новый код для '+s.name+': '+result.access_code)}finally{button.disabled=false}}));panel.querySelectorAll('[data-delete-student]').forEach(b=>b.onclick=run(async()=>{const s=data.students.find(s=>s.id===+b.dataset.deleteStudent);if(!confirm(`Удалить ученика «${s.name}»? Учётная запись, работа, ответы, оценки и файлы решений будут удалены без возможности восстановления.`))return;b.disabled=true;try{const result=await api('/admin/students/'+s.id,undefined,'DELETE');await teacher();notice(result.cleanup_failed?'Ученик удалён. Некоторые файлы не удалось удалить с диска; доступ к ним закрыт.':'Ученик и его работа удалены')}finally{b.disabled=false}}));
}
function checkLabel(status){return {correct:'Верно — результат совпадает с эталоном',incorrect:'Неверно — результат не совпадает с эталоном',empty:'Результат не введён',no_reference:'Учитель не указал верный результат',changed:'Результат изменён. Нажмите «Проверить результат»'}[status]||'Результат не проверен'}
let analyticsFilter={session_id:'',variant_id:'',day:'',include_running:false,mode:'exam',class_filter:'*',subgroup_filter:'*'};
async function renderAnalyticsControls(placement={}){const panel=document.querySelector('#analytics-controls');if(!panel)return;const [data,preparations]=await Promise.all([api('/admin/exam-sessions'),api('/admin/analytics/preparations')]);panel.innerHTML=`<form id="analytics-filter"><label>Режим<select name="mode"><option value="exam">Экзамены и подборки с таймером</option><option value="training">Самостоятельные тренировки</option><option value="practice">Подборки «Подготовка»</option></select></label><label data-analytics-preparation hidden>Подборка<select name="variant_id"><option value="">Все подборки</option>${preparations.map(v=>`<option value="${v.id}">${esc(v.title)} · №${v.id}</option>`).join('')}</select></label><label>Сессия<select name="session_id"><option value="">Все сессии и самостоятельные работы</option>${data.sessions.map(s=>`<option value="${s.id}">${esc(s.title)} · ${esc(s.group_name)}</option>`).join('')}</select></label><label>Дата начала (Москва)<input name="day" type="date"></label>${placementFilters(placement,analyticsFilter)}<label><input name="include_running" type="checkbox">Показать также незавершённые работы</label><button>Показать результаты</button></form>`;const form=panel.querySelector('form');form.elements.mode.value=analyticsFilter.mode||'exam';form.elements.session_id.value=analyticsFilter.session_id;form.elements.variant_id.value=analyticsFilter.variant_id;const updatePreparation=()=>{form.querySelector('[data-analytics-preparation]').hidden=form.elements.mode.value!=='practice'};form.elements.mode.onchange=updatePreparation;updatePreparation();form.elements.day.value=analyticsFilter.day;form.elements.include_running.checked=analyticsFilter.include_running;
const result=document.querySelector('#analytics-result');
const status=document.createElement('p');
status.setAttribute('role','status');
result.prepend(status);
let applied='',request=0,unavailable='';
function filters(){
 const e=form.elements;
 return {mode:e.mode.value,session_id:e.session_id.value,variant_id:e.variant_id.value,
  day:e.day.value,include_running:e.include_running.checked,
  class_filter:e.class_filter.value,subgroup_filter:e.subgroup_filter.value};
}
function syncExports(){
 const warning=unavailable||(applied&&analyticsQuery(filters())!==applied
  ?'Фильтры изменены. Ниже прежние результаты. Для CSV и печати нажмите «Показать результаты».':'');
 status.textContent=warning;
 status.hidden=!warning;
 for(const link of result.querySelectorAll('.content-tools a')){
  if(warning){
   if(link.hasAttribute('href'))link.dataset.url=link.getAttribute('href');
   link.removeAttribute('href');
  }else if(link.dataset.url)link.setAttribute('href',link.dataset.url);
  link.hidden=!!warning;
 }
}
form.oninput=form.onchange=syncExports;
syncExports();
form.onsubmit=run(async()=>{
 const id=++request,values=filters(),query=analyticsQuery(values);
 const labels=Array.from(form.querySelectorAll('select')).filter(s=>!s.closest('[hidden]'))
  .map(s=>s.selectedOptions[0]?.textContent).filter(Boolean);
 labels.push(values.day||'Все даты',values.include_running?'Включая незавершённые':'Только завершённые');
 unavailable='Обновляем результаты. CSV и печать временно недоступны.';
 syncExports();
 try{
  const data=await api('/admin/analytics?'+query);
  if(id!==request||!form.isConnected)return;
  showAnalytics(result,query,data,labels.join(' · '));
  result.prepend(status);
  applied=query;
  analyticsFilter=values;
  unavailable='';
 }catch(error){
  if(id!==request||!form.isConnected)return;
  unavailable=error.message+' CSV и печать недоступны. Нажмите «Показать результаты» ещё раз.';
 }
 syncExports();
});
}
function analyticsQuery(filter){const params=placementQuery({class_filter:filter.class_filter,subgroup_filter:filter.subgroup_filter});params.set('mode',filter.mode||'exam');if(filter.session_id)params.set('session_id',filter.session_id);if(filter.mode==='practice'&&filter.variant_id)params.set('variant_id',filter.variant_id);if(filter.day)params.set('day',filter.day);if(filter.include_running)params.set('include_running','true');return params.toString()}
function showAnalytics(panel,query,data,caption){
panel.innerHTML=`<p>Применено: ${esc(caption)}</p><p>Работ: ${data.attempts} · Учеников: ${data.students}. Строка — одна попытка; несколько работ одного ученика показываются отдельно. В колонке номера суммируются баллы за все задания этого пула.</p><div class="content-tools"><a class="button-link" href="/api/admin/print/report?${esc(query)}" target="_blank" rel="noopener">Печать ведомости</a>${[['matrix','Ведомость CSV'],['details','Ответы по заданиям CSV'],['xlsx','Эталон и ответ Excel (.xlsx)'],['statistics','Статистика CSV']].map(([kind,title])=>`<a class="button-link" href="/api/admin/analytics/export?kind=${kind}&${esc(query)}">${title}</a>`).join('')}</div><p class="muted">Зелёный — максимум, жёлтый — частичный балл, красный — 0, серый — ожидает проверки, прочерк — не назначено. Неполные подборки не переводятся по шкале полного ЕГЭ.</p><div class="scroll"><table class="analytics-matrix"><thead><tr><th>Ученик / работа</th>${Array.from({length:27},(_,i)=>`<th>№${i+1}</th>`).join('')}<th>Первичные</th><th>Итоговые</th></tr></thead><tbody>${data.rows.map(r=>`<tr><th><button class="secondary" data-analytics-exam="${r.exam_id}">${esc(r.name)} · №${r.exam_id}</button><small>${esc(r.variant_title||r.session_title||'Вне сессии')} · ${esc(r.status)}</small></th>${Array.from({length:27},(_,i)=>{const c=r.cells[i+1];return c?`<td class="analytics-${c.status}" title="${esc(c.score===null?'Ожидает проверки':c.score+'/'+c.maximum)}">${c.score??'?'}</td>`:'<td>—</td>'}).join('')}<td>${r.closed?r.scoring.primary+'/'+r.scoring.maximum:'—'}${r.scoring.pending?`<small>Не проверено: ${r.scoring.pending}</small>`:''}</td><td>${r.scoring.test??'—'}</td></tr>`).join('')||'<tr><td colspan="30">Работы по выбранным фильтрам не найдены.</td></tr>'}</tbody></table></div><h3>Статистика по заданиям</h3><p class="muted">Проценты рассчитываются только по проверенным ответам; неназначенные задания и ожидающие проверки исключены.</p><div class="scroll"><table><thead><tr><th>№</th>${data.practice?'<th>ID задания</th><th>Название задания</th>':''}<th>Назначено</th><th>Проверено</th><th>Максимум</th><th>Частично</th><th>Ноль</th><th>Ожидают</th><th>Полностью верно, %</th><th>Набрано баллов, %</th></tr></thead><tbody>${data.statistics.map(s=>`<tr><td>${s.pool}</td>${data.practice?`<td>${s.task_id}</td><td>${esc(s.task_title)}</td>`:''}<td>${s.assigned}</td><td>${s.checked}</td><td>${s.correct}</td><td>${s.partial}</td><td>${s.zero}</td><td>${s.pending}</td><td>${s.success_percent??'—'}</td><td>${s.points_percent??'—'}</td></tr>`).join('')}</tbody></table></div>`;
panel.querySelectorAll('[data-analytics-exam]').forEach(button=>button.onclick=run(async()=>{const dialog=contentDialog('Работа №'+button.dataset.analyticsExam);dialog.querySelector('#content-dialog-body').innerHTML='<div id="analytics-work-result"></div>';await showResults(+button.dataset.analyticsExam,'#analytics-work-result');dialog.showModal()}))}
function localDateValue(value){const date=new Date(value);return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16)}
async function renderExamSessions(){
const panel=document.querySelector('#exam-sessions-panel');if(!panel)return;const data=await api('/admin/exam-sessions');
const classes=[...new Set(data.students.map(s=>s.class_name).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ru',{numeric:true}));
panel.innerHTML=`<details id="create-session-section"><summary>Создать сессию</summary><form id="create-exam-session"><label>Название<input name="title" maxlength="200" required></label><label>Название класса / группы для сессии<input name="group_name" maxlength="100"></label><fieldset><legend>Участники</legend>
<label>Класс участников<select id="session-class"><option value="">Все ученики</option>${classes.map(value=>`<option>${esc(value)}</option>`).join('')}</select></label><button id="session-select-all" type="button" class="secondary">Выбрать всех</button><button id="session-replace" type="button" class="secondary">Заменить состав классом</button><button id="session-clear-selection" type="button" class="secondary">Снять выбор</button><div role="status"><strong id="session-selection-count"></strong> <span id="session-hidden-count"></span></div>
<details id="session-roster"><summary>Проверить весь состав</summary><ul></ul></details><div class="session-students">${data.students.map(s=>`<label data-student-class="${esc(s.class_name||'')}"><input type="checkbox" name="student_ids" value="${s.id}"> ${esc(s.name)}${s.class_name?' · '+esc(s.class_name):''}</label>`).join('')||'<p>Сначала зарегистрируйте учеников.</p>'}</div></fieldset><fieldset><legend>Вариант и время</legend><label>Вариант<select name="variant_id"><option value="">Индивидуальный случайный вариант</option>${data.variants.map(v=>`<option value="${v.id}">${esc(v.title)}</option>`).join('')}</select></label><label>Длительность работы, минут<input name="duration" type="number" min="1" max="1440" value="235" required></label><label>Открытие доступа<input name="starts_at" type="datetime-local" value="${localDateValue(Date.now())}" required></label><label>Общее окончание<input name="ends_at" type="datetime-local" value="${localDateValue(Date.now()+235*60000)}" required></label><p class="muted">Таймер начинается при входе в работу, но не выходит за общее окончание сессии. Время указано по часам этого компьютера.</p></fieldset><fieldset><legend>Проверка и запуск</legend><button type="button" id="check-session-readiness" class="secondary">Проверить готовность</button><span id="session-total"></span> <button type="submit">Сохранить черновик</button></fieldset></form></details><label>Сессия для наблюдения<select id="session-monitor-select"><option value="">Выберите сессию</option>${data.sessions.map(s=>`<option value="${s.id}">${esc(s.title)} · ${esc(s.group_name)} · ${s.participants} чел. · ${s.status==='draft'?'Черновик':s.status==='closed'?'Закрыта':'Открыта'}</option>`).join('')}</select></label><div id="session-monitor-actions"></div><div id="session-monitor"></div>`;
const form=panel.querySelector('#create-exam-session');
const classSelect=panel.querySelector('#session-class');
panel.querySelector('#check-session-readiness').onclick=run(()=>{
 const variant=form.elements.variant_id.value;
 return showReadiness(variant?'?variant_id='+encodeURIComponent(variant):'');
});
const participants=[...form.querySelectorAll('[name=student_ids]')];
const selectAll=panel.querySelector('#session-select-all');
const clearSelection=panel.querySelector('#session-clear-selection');
const replace=panel.querySelector('#session-replace');
const roster=panel.querySelector('#session-roster');
const nameOf=input=>input.closest('label').textContent.trim();
function renderRoster(){
 if(!roster.open)return;
 roster.querySelector('ul').innerHTML=participants.filter(input=>input.checked).map(input=>{
  const name=esc(nameOf(input));
  return `<li>${name}${input.closest('label').hidden?' (вне фильтра)':''} <button type="button" class="secondary" data-remove="${input.value}" aria-label="Убрать ${name}">Убрать</button></li>`;
 }).join('');
}
roster.ontoggle=renderRoster;
roster.onclick=event=>{
 const id=event.target.dataset.remove;
 if(!id)return;
 participants.find(input=>input.value===id).checked=false;
 updateParticipants();
 (roster.hidden?classSelect:roster.querySelector('summary')).focus();
};
function updateParticipants(){
 let selected=0,visible=0,hidden=0;
 for(const input of participants){
  const label=input.closest('label');
  label.hidden=!!classSelect.value&&label.dataset.studentClass!==classSelect.value;
  if(!label.hidden)visible++;
  if(input.checked){selected++;if(label.hidden)hidden++}
 }
 selectAll.disabled=!visible;
 selectAll.textContent=classSelect.value?'Выбрать класс и добавить':'Выбрать всех';
 replace.hidden=!classSelect.value;
 replace.disabled=!visible||!hidden;
 clearSelection.disabled=!selected;
 form.querySelector('[type=submit]').disabled=!selected;
 form.querySelector('#session-total').textContent='Участников: '+selected;
 form.querySelector('#session-hidden-count').textContent=hidden?'Вне фильтра: '+hidden:'';
 roster.hidden=!selected;
 renderRoster();
 form.querySelector('#session-selection-count').textContent='Выбрано: '+selected;
}
classSelect.onchange=updateParticipants;
replace.onclick=()=>{
 const excluded=participants.filter(input=>input.checked&&input.closest('label').hidden).map(nameOf);
 if(!confirm('Оставить только класс '+classSelect.value+'? Будут исключены ('+excluded.length+'):\n'+excluded.join('\n')))return;
 for(const input of participants)input.checked=!input.closest('label').hidden;
 updateParticipants();
};
participants.forEach(input=>input.onchange=updateParticipants);
selectAll.onclick=()=>{for(const input of participants)if(!input.closest('label').hidden)input.checked=true;updateParticipants()};
clearSelection.onclick=()=>{for(const input of participants)input.checked=false;updateParticipants()};
updateParticipants();
form.onsubmit=run(async()=>{const values=new FormData(form);if(!values.has('student_ids'))return;const result=await api('/admin/exam-sessions',{title:values.get('title'),group_name:values.get('group_name'),duration:Number(values.get('duration')),variant_id:values.get('variant_id')?Number(values.get('variant_id')):null,starts_at:new Date(values.get('starts_at')).getTime()/1000,ends_at:new Date(values.get('ends_at')).getTime()/1000,student_ids:values.getAll('student_ids').map(Number)});selectedExamSession=result.id;form.closest('dialog')?.close();await renderExamSessions();notice('Черновик сессии создан. Нажмите «Запустить» для открытия ученикам.')});
const select=panel.querySelector('#session-monitor-select');if(!data.sessions.some(s=>s.id===selectedExamSession))selectedExamSession=data.sessions[0]?.id||null;select.value=selectedExamSession||'';
async function selectSession(){selectedExamSession=Number(select.value)||null;const session=data.sessions.find(s=>s.id===selectedExamSession);panel.querySelector('#session-monitor-actions').innerHTML=session?`${session.status==='draft'?'<button id="launch-exam-session">Запустить сессию</button>':''}${session.status!=='closed'?'<button id="close-exam-session" class="danger">Завершить сессию</button>':''}<button id="refresh-session-monitor" class="secondary">Обновить монитор</button>`:'';if(!session){panel.querySelector('#session-monitor').innerHTML='';return}
const launch=panel.querySelector('#launch-exam-session');if(launch)launch.onclick=run(async()=>{launch.disabled=true;try{const result=await api('/admin/exam-sessions/'+session.id+'/launch',{});await renderExamSessions();notice('Сессия открыта. Резервная копия: '+result.backup+(result.warnings?' · Предупреждений готовности: '+result.warnings:''))}finally{launch.disabled=false}});
const close=panel.querySelector('#close-exam-session');if(close)close.onclick=run(async()=>{if(!confirm('Завершить сессию и заблокировать все её текущие работы?'))return;await api('/admin/exam-sessions/'+session.id+'/close',{});await renderExamSessions();notice('Сессия завершена')});panel.querySelector('#refresh-session-monitor').onclick=run(refreshSessionMonitor);await refreshSessionMonitor()}
select.onchange=run(selectSession);await selectSession();startSessionMonitor();
}
function contentDialog(title){let dialog=document.querySelector('#content-dialog');if(dialog)dialog.remove();dialog=document.createElement('dialog');dialog.id='content-dialog';dialog.className='student-work-dialog';dialog.setAttribute('aria-labelledby','content-dialog-title');dialog.innerHTML=`<div class="student-work-dialog-header"><h2 id="content-dialog-title">${esc(title)}</h2><button type="button" class="secondary" data-close-content>✕ Закрыть</button></div><div class="student-work-dialog-content" id="content-dialog-body"></div>`;document.body.append(dialog);dialog.querySelector('[data-close-content]').onclick=()=>dialog.close();return dialog}
function renderReadiness(target,result){
 target.innerHTML=`<p><strong>${result.ready?'Готово к выдаче':'Есть ошибки, требующие исправления'}</strong> · Заданий: ${result.task_count} · Ошибок: ${result.errors} · Предупреждений: ${result.warnings}</p>${result.issues.length?`<ul class="readiness-list">${result.issues.map(i=>`<li class="readiness-${i.level}">${esc(i.message)} ${i.task_id?`<button type="button" class="secondary" data-readiness-task="${i.task_id}" data-readiness-pool="${i.pool}">Открыть задание №${i.task_id}</button>`:''}</li>`).join('')}</ul>`:'<p>Проблем не обнаружено.</p>'}`;
 target.querySelectorAll('[data-readiness-task]').forEach(button=>button.onclick=run(async()=>{
  const {readinessTask,readinessPool}=button.dataset;
  target.closest('dialog').close();
  document.querySelector('.probnik-dialog[open]')?.close();
  await openBankTask(readinessTask,Number(readinessPool));
 }));
}
async function openBankTask(id,pool=0){
  Object.assign(teacherLists.bank,{page:1,q:'#'+id,pool,topic:'',difficulty:'',max_minutes:0});
  teacherSection='variants';variantSection='bank';await teacher(true);
  const editor=document.querySelector('[data-bank-edit="'+id+'"]');
  if(!editor){notice('Задание снято с выдачи и доступно в сохранённых работах или вариантах.');return}
  editor.closest('.task-entry').open=true;editor.closest('[data-bank-pool]').open=true;editor.click();
}
async function showReadiness(query){
 const result=await api('/admin/readiness'+query),dialog=contentDialog('Проверка готовности');
 renderReadiness(dialog.querySelector('#content-dialog-body'),result);dialog.showModal();
}
async function copyDisplayedValue(value,element){
 if(navigator.clipboard?.writeText){try{await navigator.clipboard.writeText(value);return}catch{}}
 if(element.select){element.focus();element.select()}else{const range=document.createRange();range.selectNodeContents(element);const selection=getSelection();selection.removeAllRanges();selection.addRange(range)}
 if(!document.execCommand?.('copy'))throw Error('Текст выделен. Нажмите Ctrl+C, чтобы скопировать.');
}
async function showLessonCheck(){
 const [connection,overview,backups,variants]=await Promise.all([
  api('/admin/connection'),api('/admin/lists/overview'),api('/admin/backups'),api('/admin/readiness/variants')]);
 const dialog=contentDialog('Проверить перед уроком'),body=dialog.querySelector('#content-dialog-body');
 const latest=backups.files.map(file=>file.name.replace(/^backup-(?:auto-)?/,'')).sort().at(-1);
 const timestamp=latest?.match(/^(....)(..)(..)-(..)(..)(..)-/);
 const backupDate=timestamp?`${timestamp[3]}.${timestamp[2]}.${timestamp[1]} ${timestamp[4]}:${timestamp[5]}:${timestamp[6]}`:'копий нет';
 body.innerHTML=`<p>Сервер ответил на запрос учителя. Откройте адрес с ученического ПК для проверки сети. Проверка материалов охватывает только задания и вложения.</p>${connection.addresses.length?`<label>Адрес для учеников<select data-lesson-address>${connection.addresses.map(address=>`<option>${esc('http://'+address+':'+connection.port)}</option>`).join('')}</select></label><label>Ссылка для учеников<input data-lesson-url readonly></label><button type="button" class="secondary" data-lesson-copy>Скопировать адрес</button><span data-lesson-copy-status role="status"></span>`:'<p>Сетевой адрес для учеников не найден.</p>'}<p>Регистрация ${overview.settings.registration?'открыта':'закрыта'} · Случайные варианты ${overview.settings.exam_open?'открыты':'закрыты'}</p><p>Последняя резервная копия: ${backupDate}</p><button type="button" class="secondary" data-lesson-settings>Открыть настройки</button><form><label>Что проверить<select name="variant"><option value="">Банк случайных заданий</option>${variants.map(variant=>`<option value="${variant.id}">${esc(variant.title)} · ${esc(variant.variant_code)}</option>`).join('')}</select></label><button>Проверить задания и вложения</button></form><div data-lesson-result role="status"></div>`;
 const copy=body.querySelector('[data-lesson-copy]');
 if(copy){
  const select=body.querySelector('[data-lesson-address]'),field=body.querySelector('[data-lesson-url]'),status=body.querySelector('[data-lesson-copy-status]');
  function updateAddress(){field.value=select.value;status.textContent=''}
  updateAddress();select.onchange=updateAddress;
  copy.onclick=async()=>{try{await copyDisplayedValue(field.value,field);status.textContent='Адрес скопирован.'}catch(error){status.textContent=error.message}};
 }
 body.querySelector('[data-lesson-settings]').onclick=run(async()=>{dialog.close();teacherSection='settings';await teacherNavigate()});
 const form=body.querySelector('form');
 form.onsubmit=run(async()=>{
  const button=form.querySelector('button');button.disabled=true;
  try{const id=form.elements.variant.value;renderReadiness(body.querySelector('[data-lesson-result]'),await api('/admin/readiness'+(id?'?variant_id='+id:'')))}finally{button.disabled=false}
 });
 dialog.showModal();
}
async function showStudentPreview(query){const data=await api('/admin/preview'+query),dialog=contentDialog('Глазами ученика · '+data.title),body=dialog.querySelector('#content-dialog-body');const drafts=new Map();
function show(index){const t=data.tasks[index];if(!t)return;body.innerHTML=`<p class="muted">Предпросмотр: введённые здесь ответы не сохраняются в работы учеников. Эталоны скрыты.</p><nav class="grid preview-grid" aria-label="Задания предпросмотра">${data.tasks.map((task,i)=>`<button type="button" data-preview-index="${i}" class="${i===index?'current':''}">${taskNumber(task.pool)}</button>`).join('')}</nav><section><h2>№ ${taskNumber(t.pool)}. ${esc(t.title)}</h2><div class="body">${formatCondition(t.body)}</div>${links(data.files.filter(f=>f.task_id===t.id))}<div class="answer-block"><h3>Ответ на задание</h3>${t.answer_rows?answerTable({...t,text:drafts.get(index)||''},false):scalarAnswerField(t,drafts.get(index)||'',false,'preview-answer')}</div></section>`;
body.querySelectorAll('[data-preview-index]').forEach(button=>button.onclick=()=>{const text=body.querySelector('#preview-answer');if(text)drafts.set(index,text.value);else drafts.set(index,Array.from({length:t.answer_rows},(_,r)=>Array.from({length:t.answer_cols},(_,c)=>body.querySelector('[data-answer-cell="'+r+'-'+c+'"]').value).join('\t')).join('\n'));show(+button.dataset.previewIndex)});
}show(0);dialog.showModal()}
function bindContentTools(){
for(const [selector,param,action] of [['[data-preview-task]','task_id',showStudentPreview],['[data-preview-variant]','variant_id',showStudentPreview],['[data-check-task]','task_id',showReadiness],['[data-check-variant]','variant_id',showReadiness]])document.querySelectorAll(selector).forEach(button=>button.onclick=run(()=>action('?'+param+'='+button.getAttribute(selector.slice(1,-1)))));
document.querySelectorAll('[data-check-bank]').forEach(button=>button.onclick=run(()=>showReadiness('')));
const form=document.querySelector('#import-bank-zip');if(form)form.onsubmit=run(async()=>{if(!confirm('Добавить содержимое архива к банку? Повторный импорт создаст копии заданий. Ученики и работы сохранятся.'))return;const button=form.querySelector('button');button.disabled=true;try{const result=await api('/admin/bank/import',new FormData(form));teacherSection='variants';variantSection='bank';await teacher();document.querySelector('#bank-transfer-result').innerHTML=`<p>Добавлено заданий: ${result.tasks}, связок: ${result.groups}, вариантов: ${result.variants}, файлов: ${result.files}. Создана резервная копия: ${esc(result.backup)}.</p>${result.codes.length?`<details><summary>Коды импортированных вариантов</summary><ul>${result.codes.map(v=>`<li>${esc(v.title)}: <strong>${esc(v.code)}</strong>${v.old_code!==v.code?' (прежний код '+esc(v.old_code)+' был занят)':''}</li>`).join('')}</ul></details>`:''}`;notice('Банк импортирован')}finally{button.disabled=false}});
}
async function showBackupFiles(){const data=await api('/admin/backups');document.querySelector('#backup-files').innerHTML=(data.pending?'<p>Восстановление запланировано. Перезапустите сервер.</p>':'')+(data.files.map(f=>`<p><a href="/api/admin/backups/${encodeURIComponent(f.name)}">Скачать ${esc(f.name)}</a> · ${Math.ceil(f.size/1024)} КБ</p>`).join('')||'<p>Копий пока нет.</p>')}
function teacherSettings(d){
const config=d.scoring||{tasks:Array.from({length:27},(_,i)=>({pool:i+1,points:i<25?1:2,mode:i<25?'auto':'manual'})),scale:[0,7,14,20,27,34,40,43,46,48,51,54,56,59,62,64,67,70,72,75,78,80,83,85,88,90,93,95,98,100]};
return `<h2>Настройки</h2><div class="settings-section"><h3>Профиль учителя</h3><form id="password"><label>Логин учителя<input name="login" value="${esc(me?.login||'teacher')}" maxlength="100" autocomplete="username" required></label><label>Текущий пароль<input name="old" type="password" autocomplete="current-password" required></label><label>Новый пароль<input name="new" type="password" minlength="8" maxlength="200" autocomplete="new-password"></label><p class="muted">Оставьте новый пароль пустым, чтобы изменить только логин.</p><button>Сохранить профиль</button></form></div><div class="settings-section"><h3>Экзамен</h3><form id="settings"><label>Продолжительность новых случайных экзаменов, минут<input name="duration" type="number" min="1" max="1440" value="${d.settings.duration}" required></label><p class="muted">Для фиксированного варианта время задаётся при его создании. Уже начатые работы сохраняют свой срок.</p><label><input name="registration" type="checkbox" ${d.settings.registration?'checked':''}>Регистрация открыта</label><label><input name="exam_open" type="checkbox" ${d.settings.exam_open?'checked':''}>Разрешить начало случайных вариантов</label><button>Сохранить время и доступ</button></form><hr><form id="scoring-settings"><h4>Первичные баллы и проверка заданий</h4><p class="muted">Автоматическая проверка после завершения учитывает эталоны и критерии частичных баллов задания. Без эталона требуется учитель. Ручной балл имеет приоритет. Изменения действуют только для новых работ. Для старых используйте пересчёт с предпросмотром ниже.</p><div class="scroll"><table class="scoring-tasks"><thead><tr><th>Задание</th><th>Максимум первичных баллов</th><th>Проверка</th></tr></thead><tbody>${config.tasks.map(t=>`<tr><td>№${t.pool}</td><td><input data-task-points="${t.pool}" type="number" min="0" max="10" step="1" value="${t.points}" required aria-label="Баллы задания ${t.pool}"></td><td><select data-task-mode="${t.pool}" aria-label="Проверка задания ${t.pool}"><option value="auto" ${t.mode==='auto'?'selected':''}>Автоматическая</option><option value="manual" ${t.mode==='manual'?'selected':''}>Ручная</option></select></td></tr>`).join('')}</tbody></table></div><h4>Перевод первичных баллов в итоговые</h4><p id="scoring-maximum">Максимум первичных баллов: ${config.tasks.reduce((sum,t)=>sum+t.points,0)}</p><p class="muted">Начальная шкала — информатика, ЕГЭ 2026, 29 первичных → 100 тестовых. При изменении максимума заполните соответствия для всех значений. Итог публикуется после завершения работы и проверки всех заданий.</p><button id="reset-ege-scoring" type="button" class="secondary">Восстановить баллы и шкалу ЕГЭ 2026</button><div class="scroll scoring-scale"><table><thead><tr><th>Первичные баллы</th><th>Итоговые баллы (0–100)</th></tr></thead><tbody id="score-scale-rows">${scoreScaleRows(config.scale)}</tbody></table></div><button>Сохранить баллы и проверку</button></form></div>`;
}
function scoreScaleRows(scale){return scale.map((value,i)=>`<tr><td>${i}</td><td><input data-scale-primary="${i}" type="number" min="0" max="100" step="1" value="${value??''}" required aria-label="Итоговый балл для ${i} первичных"></td></tr>`).join('')}
function bindScoringSettings(d){
const form=document.querySelector('#scoring-settings');if(!form)return;
const points=()=>[...form.querySelectorAll('[data-task-points]')];
function resizeScale(){const old=[...form.querySelectorAll('[data-scale-primary]')].map(input=>input.value===''?null:Number(input.value)),maximum=points().reduce((sum,input)=>sum+Number(input.value),0);if(!Number.isInteger(maximum)||maximum<0||maximum>270)return;document.querySelector('#scoring-maximum').textContent='Максимум первичных баллов: '+maximum;document.querySelector('#score-scale-rows').innerHTML=scoreScaleRows(Array.from({length:maximum+1},(_,i)=>old[i]??null))}
points().forEach(input=>input.onchange=resizeScale);
document.querySelector('#reset-ege-scoring').onclick=()=>{const defaults=[0,7,14,20,27,34,40,43,46,48,51,54,56,59,62,64,67,70,72,75,78,80,83,85,88,90,93,95,98,100];points().forEach((input,i)=>input.value=i<25?1:2);form.querySelectorAll('[data-task-mode]').forEach((input,i)=>input.value=i<25?'auto':'manual');document.querySelector('#score-scale-rows').innerHTML=scoreScaleRows(defaults);document.querySelector('#scoring-maximum').textContent='Максимум первичных баллов: 29'};
form.onsubmit=run(async()=>{const tasks=points().map(input=>({pool:+input.dataset.taskPoints,points:Number(input.value),mode:form.querySelector('[data-task-mode="'+input.dataset.taskPoints+'"]').value})),scale=[...form.querySelectorAll('[data-scale-primary]')].map(input=>Number(input.value));const button=form.querySelector('button:not([type=button])');button.disabled=true;try{await saveSettings('/admin/scoring',{tasks,scale})}finally{button.disabled=false}});
}
boot();
