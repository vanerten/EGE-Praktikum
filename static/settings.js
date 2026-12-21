let settingsSection='profile';
const settingsFormPaths={'/admin/profile':'password','/admin/settings':'settings','/admin/scoring':'scoring-settings','/admin/preferences/conduct':'conduct-preferences','/admin/preferences/backups':'auto-backup-settings'};
function settingsStatus(form,unsaved,message){
 form.dataset.unsaved=String(unsaved);
 const badge=form.querySelector('.settings-unsaved'),saved=form.querySelector('.settings-saved');
 badge.hidden=!unsaved;saved.hidden=unsaved;
 (unsaved?badge:saved).textContent=message;
 const panel=form.closest('[role=tabpanel]');
 const count=panel.querySelectorAll('form[data-unsaved=true]').length;
 panel.closest('#admin-panel-settings').querySelector('[aria-controls="'+panel.id+'"] .settings-count').textContent=count?' · не сохранено: '+count:'';
}
async function saveSettings(url,data,method){
 const form=document.getElementById(settingsFormPaths[url]),revision=form.dataset.settingsRevision;
 const button=form.querySelector('button:not([type=button])');
 button.disabled=true;
 try{
  await api(url,data,method);
  const changed=form.dataset.settingsRevision!==revision;
  settingsStatus(form,changed,changed?'Предыдущая версия сохранена, новые изменения ещё не сохранены.':'Сохранено');
  return !changed;
 }catch(error){
  settingsStatus(form,true,'Не удалось сохранить. Проверьте значения и повторите попытку.');
  throw error;
 }finally{button.disabled=false}
}
function bindSettingsDirtyState(){
 for(const id of Object.values(settingsFormPaths)){
  const form=document.getElementById(id);
  if(!form||form.dataset.dirtyBound)continue;
  if(id==='scoring-settings'){
   const reset=document.getElementById('reset-ege-scoring'),previous=reset.onclick;
   reset.onclick=()=>{previous();form.dispatchEvent(new Event('input',{bubbles:true}))};
  }
  form.dataset.dirtyBound='true';form.dataset.settingsRevision='0';
  form.insertAdjacentHTML('afterbegin','<p class="settings-unsaved" role="status" hidden></p><p class="settings-saved" role="status" hidden></p>');
  const change=()=>{
   form.dataset.settingsRevision=String(Number(form.dataset.settingsRevision)+1);
   settingsStatus(form,true,'Есть несохранённые изменения');
  };
  form.addEventListener('input',change);form.addEventListener('change',change);
 }
}
function settingsDate(value){return value?new Date(value*1000).toLocaleString('ru'):'ещё не выполнялось'}
function sizeLabel(value){return (value/1024/1024).toFixed(1)+' МБ'}
function invalidateArchiveLists(){for(const id of ['admin-panel-students','admin-panel-works']){const panel=document.getElementById(id);if(panel)panel.dataset.ready='false'}}
async function enhanceSettingsPanel(){
 const host=document.querySelector('#admin-panel-settings'),data=await api('/admin/preferences'),config=data.config;
 const profile=host.querySelector('#password').closest('.settings-section'),exam=host.querySelector('#settings').closest('.settings-section'),scoring=host.querySelector('#scoring-settings'),backups=[...host.querySelectorAll('.settings-section')].find(node=>node.querySelector('#backup-create'));
 scoring.previousElementSibling?.remove();const scoreBox=document.createElement('div');scoreBox.className='settings-section';scoreBox.append(scoring);
 const navigation=document.createElement('nav');navigation.className='admin-tabs settings-tabs';navigation.setAttribute('aria-label','Разделы настроек');navigation.setAttribute('role','tablist');
 const panels=new Map();
 for(const [key,title] of [['profile','Профиль'],['conduct','Проведение'],['scoring','Оценивание'],['backups','Резервные копии'],['system','Система']]){
  const panel=document.createElement('div');panel.id='settings-panel-'+key;panel.setAttribute('role','tabpanel');panel.setAttribute('aria-labelledby','settings-tab-'+key);panels.set(key,panel);
  navigation.insertAdjacentHTML('beforeend',`<button type="button" id="settings-tab-${key}" role="tab" aria-controls="${panel.id}" data-settings-tab="${key}">${title}<span class="settings-count"></span></button>`);
 }
 panels.get('profile').append(profile);panels.get('conduct').append(exam);panels.get('scoring').append(scoreBox);panels.get('backups').append(backups);
 host.append(navigation,...panels.values());host.querySelector('h2').after(navigation);
 panels.get('conduct').insertAdjacentHTML('beforeend',`<div class="settings-section"><h3>Публикация и инструменты</h3><p class="muted">Только для новых работ. У начатых работ сохраняются прежние правила. В тренировке разбор доступен до завершения.</p><form id="conduct-preferences"><label>Когда публиковать результаты<select name="release"><option value="immediate">Сразу после сдачи</option><option value="session">После окончания общей сессии</option><option value="teacher">После разрешения учителя</option></select></label><p class="muted">Вне общей сессии режим «После окончания сессии» требует разрешения учителя. Разрешение можно дать в просмотре завершённой работы.</p>${[['show_score','Показывать баллы'],['show_errors','Показывать верные и ошибочные ответы'],['show_reference','Показывать эталоны для разбора'],['python','Встроенный запуск Python'],['notes','Текстовые заметки и рисование'],['show_explanations','Показывать пояснения к решению в тренировках'],['pause_on_logout','Останавливать таймер при нажатии учеником «Выйти» (индивидуальные экзамены)']].map(([key,title])=>`<label><input type="checkbox" name="${key}" ${config.conduct[key]?'checked':''}> ${title}</label>`).join('')}<label>Предупреждения за сколько минут до конца<input name="warnings" value="${config.conduct.warning_minutes.join(', ')}" placeholder="10, 5, 1"></label><p class="muted">Пауза действует только для новых индивидуальных экзаменов. Общие сессии, закрытие вкладки и обрыв сети не останавливают время. Продолжение — при открытии работы после входа. До 10 значений от 1 до 180 минут, через запятую. Пустое поле отключает предупреждения. Отключение запуска Python сохраняет редактор ответа-кода.</p><button>Сохранить правила новых работ</button></form></div><div class="settings-section"><h3>Профили проведения</h3><p class="muted">Профиль задаёт время случайного экзамена, публикацию, инструменты и оценивание новых работ. Время фиксированного варианта и сессии задаётся при их создании.</p><div id="conduct-profile-list"></div><form id="save-conduct-profile"><label>Сохранить текущие настройки как профиль<input name="title" required maxlength="80" placeholder="Контрольная — 11А"></label><p class="muted">Сначала сохраните изменения в формах выше и во вкладке «Оценивание».</p><button>Сохранить профиль</button></form></div>`);
 panels.get('backups').insertAdjacentHTML('afterbegin',`<div class="settings-section"><h3>Автоматическое копирование</h3><p>Расписание работает, пока сервер запущен. После простоя просроченная копия создаётся при запуске.</p><form id="auto-backup-settings"><label><input name="enabled" type="checkbox" ${config.backups.enabled?'checked':''}> Включить автоматические копии</label><label>Период, часов<input name="interval_hours" type="number" min="1" max="168" value="${config.backups.interval_hours}" required></label><label>Хранить последних автоматических копий<input name="keep" type="number" min="1" max="50" value="${config.backups.keep}" required></label><p class="muted">Ручные копии и копии перед операциями не удаляются. Автокопии хранятся рядом с рабочей базой: скачивайте важные копии на отдельный носитель.</p><button>Сохранить расписание</button></form><button type="button" id="auto-backup-run" class="secondary">Создать автоматическую копию сейчас</button><button type="button" id="auto-backup-refresh" class="secondary">Обновить состояние</button><div id="auto-backup-status" role="status"></div></div>`);
 panels.get('scoring').insertAdjacentHTML('beforeend',`<div class="settings-section"><h3>Пересчитать существующие работы</h3><p>Новые настройки баллов не меняют старые работы. Для пересчёта отметьте работы во вкладке «Работы», вернитесь сюда и откройте предпросмотр. Текущие работы пропускаются; ручные оценки сохраняются. Оценки выше нового максимума потребуют проверки.</p><button type="button" id="preview-scoring-change">Предпросмотр пересчёта выбранных работ</button></div>`);
 panels.get('system').innerHTML='<div class="settings-section"><h3>Состояние сервера</h3><button type="button" id="refresh-system" class="secondary">Обновить сведения</button><div id="system-status" role="status"></div></div><div class="settings-section"><h3>Архив учебного года</h3><p>Архив скрывает старые записи из текущих списков. Данные сохраняются, доступны через фильтр «Архивные» и могут быть возвращены.</p><form id="create-year-archive"><label>Название архива<input name="label" maxlength="80" required placeholder="2025–2026"></label><label>Завершённые работы, начатые раньше даты (Москва)<input type="date" name="before" required></label><label>Класс<input name="class_name" maxlength="40" placeholder="Пусто — работы всех классов"></label><label><input name="students" type="checkbox"> Архивировать также учеников этого класса без незавершённых работ</label><p class="muted">Коды входа сохраняются. Архивирование не блокирует вход ученика. Текущие работы не архивируются.</p><button>Переместить в архив</button></form><div id="year-archive-list"></div></div>';
 setupAuditJournal(panels.get('system'));
 const conduct=host.querySelector('#conduct-preferences');conduct.elements.release.value=config.conduct.release;
 conduct.onsubmit=run(async()=>{const value={release:conduct.elements.release.value};for(const key of ['show_score','show_errors','show_reference','python','notes','show_explanations','pause_on_logout'])value[key]=conduct.elements[key].checked;value.warning_minutes=conduct.elements.warnings.value.trim()?conduct.elements.warnings.value.split(',').map(text=>Number(text.trim())):[];await saveSettings('/admin/preferences/conduct',value,'PUT')});
 const auto=host.querySelector('#auto-backup-settings');auto.onsubmit=run(async()=>{await saveSettings('/admin/preferences/backups',{enabled:auto.elements.enabled.checked,interval_hours:Number(auto.elements.interval_hours.value),keep:Number(auto.elements.keep.value)},'PUT');await backupStatus()});
 function showBackupStatus(state){host.querySelector('#auto-backup-status').innerHTML=`<p>${state.running?'Копирование выполняется.':''} Последняя успешная копия: ${esc(settingsDate(state.last_success))}</p><p>Следующий запуск: ${state.next_due===null?'расписание выключено':state.next_due===0?'при ближайшей проверке расписания':esc(settingsDate(state.next_due))}</p>${state.last_file?`<p><a href="/api/admin/backups/${encodeURIComponent(state.last_file)}">Скачать последнюю автоматическую копию</a></p>`:''}${state.last_error?`<p class="error">Последняя ошибка: ${esc(state.last_error)}. Повторная попытка через 5 минут при включённом расписании.</p>`:''}`}
 async function backupStatus(){showBackupStatus((await api('/admin/preferences')).backup_status)}
 showBackupStatus(data.backup_status);host.querySelector('#auto-backup-refresh').onclick=run(backupStatus);
 host.querySelector('#auto-backup-run').onclick=run(async event=>{event.target.disabled=true;try{showBackupStatus(await api('/admin/auto-backup/run',{}));notice('Автоматическая копия создана')}finally{event.target.disabled=false;await backupStatus()}});
 async function profiles(){const result=await api('/admin/conduct-profiles');host.querySelector('#conduct-profile-list').innerHTML=result.profiles.map(p=>`<div class="settings-profile-row"><span>${esc(p.title)}</span><button type="button" class="secondary" data-apply-profile="${p.id}">Применить</button>${p.builtin?'':`<button type="button" class="danger" data-remove-profile="${p.id}">Удалить профиль</button>`}</div>`).join('');host.querySelectorAll('[data-apply-profile]').forEach(button=>button.onclick=run(async()=>{if(!confirm('Применить время, публикацию, инструменты и баллы профиля к новым работам? Несохранённые поля будут заменены. Уже выданные работы сохранят свои правила.'))return;await api('/admin/conduct-profiles/'+button.dataset.applyProfile+'/apply',{});await teacher();notice('Профиль применён к настройкам новых работ')}));host.querySelectorAll('[data-remove-profile]').forEach(button=>button.onclick=run(async()=>{await api('/admin/conduct-profiles/'+button.dataset.removeProfile,undefined,'DELETE');await profiles()}))}
 host.querySelector('#save-conduct-profile').onsubmit=run(async event=>{await api('/admin/conduct-profiles',Object.fromEntries(new FormData(event.target)));event.target.reset();await profiles();notice('Профиль сохранён')});
 host.querySelector('#preview-scoring-change').onclick=run(previewScoringChange);
 async function systemStatus(){const s=await api('/admin/system-status');host.querySelector('#system-status').innerHTML=`<p>Версия: ${esc(s.version)} · Порт: ${s.port}</p><p>${s.urls.map(url=>`<a href="${esc(url)}">${esc(url)}</a>`).join(' · ')}</p><p>Свободно на диске: ${sizeLabel(s.free_bytes)} · База с журналом: ${sizeLabel(s.database_bytes)}</p><p>Вложений: ${s.files_count} (${sizeLabel(s.files_bytes)}) · Резервных копий: ${s.backup_count} (${sizeLabel(s.backup_bytes)})</p><p>Ученики с действующим входом: ${s.student_sessions}. Это не проверка связи с их компьютерами.</p><p class="muted">Для смены порта и настройки брандмауэра на сервере используйте setup_network.bat. Проверка с ученического ПК — check_connection.bat.</p>`}
 async function archives(){const data=await api('/admin/archive');host.querySelector('#year-archive-list').innerHTML=data.archives.map(a=>`<div class="settings-profile-row"><span>${esc(a.label)} · Учеников: ${a.students} · Работ: ${a.exams}</span><button type="button" class="secondary" data-restore-year="${esc(a.label)}">Вернуть из архива</button></div>`).join('')||'<p class="muted">Архивов нет.</p>';host.querySelectorAll('[data-restore-year]').forEach(button=>button.onclick=run(async()=>{if(!confirm('Вернуть записи архива «'+button.dataset.restoreYear+'» в текущие списки?'))return;await api('/admin/archive/restore',{label:button.dataset.restoreYear});invalidateArchiveLists();await archives();notice('Записи возвращены в текущие списки')}))}
 host.querySelector('#refresh-system').onclick=run(systemStatus);
 host.querySelector('#create-year-archive').onsubmit=run(async event=>{const value=Object.fromEntries(new FormData(event.target));value.students=event.target.elements.students.checked;if(!confirm('Переместить соответствующие завершённые работы'+(value.students?' и учеников выбранного класса':'')+' в архив «'+value.label+'»? Архив можно восстановить.'))return;const result=await api('/admin/archive/create',value);invalidateArchiveLists();await archives();notice(`В архив перемещено работ: ${result.exams}, учеников: ${result.students}. Обновите нужный список.`)});
 async function select(name){settingsSection=name;for(const [key,panel] of panels){panel.hidden=key!==name;const button=navigation.querySelector(`[data-settings-tab="${key}"]`);button.setAttribute('aria-selected',String(key===name));button.tabIndex=key===name?0:-1}if(name==='conduct')await profiles();if(name==='backups')await backupStatus();if(name==='system'){await systemStatus();await archives()}}
 const buttons=[...navigation.querySelectorAll('button')];buttons.forEach((button,index)=>{button.onclick=run(()=>select(button.dataset.settingsTab));button.onkeydown=event=>{let i;if(event.key==='ArrowRight')i=(index+1)%buttons.length;else if(event.key==='ArrowLeft')i=(index+buttons.length-1)%buttons.length;else return;event.preventDefault();run(async()=>{await select(buttons[i].dataset.settingsTab);buttons[i].focus()})()}});
 await select(settingsSection);
}
async function previewScoringChange(){
 const ids=[...selectedWorks.keys()];if(!ids.length)throw Error('Сначала отметьте работы во вкладке «Работы»');
 const preview=await api('/admin/scoring/recalculate/preview',{exam_ids:ids}),dialog=contentDialog('Предпросмотр пересчёта');
 dialog.querySelector('#content-dialog-body').innerHTML=`<p>Новые правила будут применены только к перечисленным завершённым работам. Текущие работы пропускаются. Эталоны этим действием не меняются; для них используйте перепроверку работ.</p><div class="scroll"><table><thead><tr><th>Работа</th><th>До</th><th>После</th></tr></thead><tbody>${preview.rows.map(row=>`<tr><td>№${row.id}</td><td>${row.skipped?'В работе':row.before.primary+'/'+row.before.maximum+' · Итог: '+(row.before.test??'—')}</td><td>${row.skipped?'Пропускается':row.after.primary+'/'+row.after.maximum+' · Итог: '+(row.after.test??'—')+' · Ожидают: '+row.after.pending}</td></tr>`).join('')}</tbody></table></div><p>Уже отсутствуют: ${preview.missing.length}</p><button id="apply-scoring-preview">Подтвердить пересчёт</button><p id="scoring-preview-error" role="status"></p>`;
 dialog.querySelector('#apply-scoring-preview').onclick=async event=>{event.target.disabled=true;try{await api('/admin/scoring/recalculate/apply',{exam_ids:ids,digest:preview.digest});dialog.close();selectedWorks.clear();await teacher();notice('Правила оценивания выбранных завершённых работ обновлены')}catch(error){dialog.querySelector('#scoring-preview-error').textContent=error.message;event.target.disabled=false}};dialog.showModal();
}
const warnedTimes=new Map();
function warnExamTime(exam){
 if(exam.closed||exam.mode==='training'||exam.deadline===-1)return;const previous=warnedTimes.get(exam.id);warnedTimes.set(exam.id,exam.remaining);
 if(previous===undefined)return;for(const minutes of exam.tools?.warning_minutes||[])if(previous>minutes*60&&exam.remaining<=minutes*60){notice('До окончания работы осталось '+minutes+' мин. Ответы сохраняются автоматически.');break}
}

function setupAuditJournal(panel){
 const details=document.createElement('details');details.id='teacher-audit';details.innerHTML='<summary>Журнал действий учителя</summary><p class="muted">История изменений после обновления. Время — Москва. Пароли, коды входа, тексты ответов и эталоны не записываются.</p><div data-audit-content><button type="button" data-audit-retry>Обновить журнал</button></div>';panel.append(details);
 const host=details.querySelector('[data-audit-content]'),state={page:1,page_size:20,category:'',date_from:'',date_to:''};let loaded=false,generation=0;
 async function load(){
  const current=++generation,data=await api('/admin/audit?'+new URLSearchParams(state));if(current!==generation)return;loaded=true;state.page=data.page;
  host.innerHTML=`<form class="list-filters"><label>Раздел<select name="category"><option value="">Все разделы</option>${Object.entries(data.categories).map(([key,title])=>`<option value="${key}" ${key===state.category?'selected':''}>${esc(title)}</option>`).join('')}</select></label><label>С даты<input name="date_from" type="date" value="${esc(state.date_from)}"></label><label>По дату<input name="date_to" type="date" value="${esc(state.date_to)}"></label><button>Обновить журнал</button><button type="button" class="secondary" data-audit-reset>Сбросить</button></form><div class="scroll"><table><thead><tr><th>Дата и время (Москва)</th><th>Учитель</th><th>Раздел</th><th>Действие</th><th>Объект</th></tr></thead><tbody>${data.events.map(event=>`<tr><td>${new Date(event.created*1000).toLocaleString('ru',{timeZone:'Europe/Moscow'})}</td><td>${esc(event.teacher_name)}</td><td>${esc(data.categories[event.category])}</td><td>${esc(event.action)}</td><td class="audit-target">${esc(event.target)}</td></tr>`).join('')||'<tr><td colspan="5">Записей по фильтру нет.</td></tr>'}</tbody></table></div>`;
  const form=host.querySelector('form');form.onsubmit=run(async()=>{for(const key of ['category','date_from','date_to'])state[key]=form.elements[key].value;state.page=1;await load()});form.querySelector('[data-audit-reset]').onclick=run(async()=>{Object.assign(state,{page:1,category:'',date_from:'',date_to:''});await load()});pager(host,data,state,load);
 }
 details.querySelector('[data-audit-retry]').onclick=run(load);details.ontoggle=run(async()=>{if(details.open&&!loaded)await load()});
}
