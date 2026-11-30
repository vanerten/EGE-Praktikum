// Selection spans pages; only explicitly selected IDs are submitted.
const selectedStudents=new Map();
function rosterDownload(students){
 const cell=value=>'"'+String(value??'').replace(/^[=+@-]/,"'$&").replaceAll('"','""')+'"';
 const rows=[['Фамилия','Имя','Класс','Подгруппа','Код входа'],...students.map(s=>[s.last_name,s.first_name,s.class_name,s.subgroup,s.access_code])];
 const url=URL.createObjectURL(new Blob(['\ufeff'+rows.map(row=>row.map(cell).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'}));
 const link=document.createElement('a');link.href=url;link.download='Коды учеников.csv';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function bindRoster(data,panel){
 if(selectedStudentId)return;
 const bar=document.createElement('div');bar.className='content-tools';
 bar.innerHTML='<button type="button" class="secondary" data-roster-page>Выбрать страницу</button><button type="button" class="secondary" data-roster-clear>Снять выбор</button><span data-roster-count role="status"></span><button type="button" data-roster-bulk>Действия с выбранными</button><button type="button" class="secondary" data-roster-import>Импорт CSV</button>';
 panel.querySelector('.student-list').before(bar);
 function update(){bar.querySelector('[data-roster-count]').textContent='Выбрано: '+selectedStudents.size;bar.querySelector('[data-roster-bulk]').disabled=!selectedStudents.size;for(const box of panel.querySelectorAll('[data-roster-select]'))box.checked=selectedStudents.has(Number(box.value))}
 for(const student of data.students){
  const row=panel.querySelector(`[data-student-row="${student.id}"]`),box=document.createElement('input');box.type='checkbox';box.value=student.id;box.dataset.rosterSelect='';box.setAttribute('aria-label','Выбрать ученика '+student.last_name+' '+student.first_name);row.prepend(box);
  box.onchange=()=>{if(box.checked)selectedStudents.set(student.id,student);else selectedStudents.delete(student.id);update()};
 }
 bar.querySelector('[data-roster-page]').onclick=()=>{for(const student of data.students)selectedStudents.set(student.id,student);update()};
 bar.querySelector('[data-roster-clear]').onclick=()=>{selectedStudents.clear();update()};
 bar.querySelector('[data-roster-bulk]').onclick=run(async()=>{
  const students=[...selectedStudents.values()],dialog=contentDialog('Действия с учениками');
  dialog.querySelector('#content-dialog-body').innerHTML=`<p>Выбрано учеников: ${students.length}. Выбор может включать другие страницы.</p><details><summary>Список выбранных</summary><ul>${students.map(s=>`<li>${esc(s.last_name)} ${esc(s.first_name)} · ${esc(s.class_name)||'без класса'} · ${esc(s.subgroup)||'без подгруппы'}</li>`).join('')}</ul></details><form id="roster-bulk-form"><label>Действие<select name="action"><option value="placement">Назначить / изменить класс и подгруппу</option><option value="archive">Переместить в архив</option><option value="restore">Вернуть из архива</option></select></label><div data-placement-fields><label>Класс<input name="class_name" maxlength="40"></label><label>Подгруппа<input name="subgroup" maxlength="40"></label><p>Пустые поля снимают назначение. При переводе укажите новый класс и подгруппу.</p></div><label data-archive-field hidden>Название архива<input name="label" maxlength="80" placeholder="Выпуск 2026"></label><p>Архив сохраняет работы и коды входа. Ученики с незавершёнными работами будут пропущены. Возврат восстанавливает ученика и его работы в текущие списки.</p><button>Применить к выбранным</button><p data-roster-error role="status"></p></form>`;
  const form=dialog.querySelector('form');form.elements.action.onchange=()=>{form.querySelector('[data-placement-fields]').hidden=form.elements.action.value!=='placement';form.querySelector('[data-archive-field]').hidden=form.elements.action.value!=='archive';form.elements.label.required=form.elements.action.value==='archive'};
  form.onsubmit=async event=>{event.preventDefault();const button=form.querySelector('button');button.disabled=true;try{const result=await api('/admin/roster/bulk',{...Object.fromEntries(new FormData(form)),student_ids:students.map(s=>s.id)});selectedStudents.clear();invalidateArchiveLists();dialog.close();await renderStudents();notice(`Изменено: ${result.changed}. Пропущены с незавершённой работой: ${result.skipped.length}.`)}catch(error){form.querySelector('[data-roster-error]').textContent=error.message;button.disabled=false}};
  dialog.showModal();
 });
 bar.querySelector('[data-roster-import]').onclick=()=>openRosterImport();update();
}
function openRosterImport(){
 const dialog=contentDialog('Импорт учеников CSV'),body=dialog.querySelector('#content-dialog-body');
 body.innerHTML='<p>До 500 учеников, файл до 1 МБ, UTF-8 или Windows-1251. Разделитель — точка с запятой или запятая. Заголовок: Фамилия;Имя;Класс;Подгруппа. Пустой класс или подгруппа допустимы.</p><label>Файл CSV<input id="roster-file" type="file" accept=".csv,text/csv"></label><form id="roster-csv-form"><label>Данные CSV<textarea name="csv" rows="8" required placeholder="Фамилия;Имя;Класс;Подгруппа"></textarea></label><button>Предпросмотр импорта</button></form><div id="roster-preview"></div><p id="roster-import-error" role="status"></p>';
 const form=body.querySelector('form'),error=body.querySelector('#roster-import-error');let busy=false;
 body.querySelector('#roster-file').onchange=run(async event=>{const file=event.target.files[0];if(!file)return;if(file.size>1000000)throw Error('CSV: не более 1 МБ');const bytes=await file.arrayBuffer();let text;try{text=new TextDecoder('utf-8',{fatal:true}).decode(bytes)}catch{text=new TextDecoder('windows-1251').decode(bytes)}form.elements.csv.value=text;body.querySelector('#roster-preview').replaceChildren()});
 form.elements.csv.oninput=()=>body.querySelector('#roster-preview').replaceChildren();
 form.onsubmit=async event=>{event.preventDefault();if(busy)return;busy=true;error.textContent='';const button=form.querySelector('button');button.disabled=true;try{
  const csv=form.elements.csv.value,preview=await api('/admin/roster/preview',{csv}),target=body.querySelector('#roster-preview');
  target.innerHTML=`<p>Будут добавлены: ${preview.rows.filter(r=>r.status==='new').length}. Совпадения не объединяются и не изменяются. Повторы в CSV пропускаются; ученики с одинаковыми ФИО в другом классе/подгруппе считаются разными.</p><div class="scroll"><table><thead><tr><th>Строка</th><th>Ученик</th><th>Класс</th><th>Подгруппа</th><th>Действие</th></tr></thead><tbody>${preview.rows.map(r=>`<tr><td>${r.line}</td><td>${esc(r.last_name)} ${esc(r.first_name)}</td><td>${esc(r.class_name)}</td><td>${esc(r.subgroup)}</td><td>${r.status==='new'?'Добавить':r.status==='existing'?'Уже существует (включая архив), пропустить':'Повтор в CSV, пропустить'}</td></tr>`).join('')}</tbody></table></div><button id="roster-confirm" ${preview.rows.some(r=>r.status==='new')?'':'disabled'}>Подтвердить добавление новых учеников</button>`;
  target.querySelector('button').onclick=async event=>{if(busy)return;busy=true;event.target.disabled=true;try{const result=await api('/admin/roster/import',{csv,digest:preview.digest});form.hidden=true;body.querySelector('#roster-file').disabled=true;target.innerHTML=`<p>Добавлено: ${result.students.length}. Скачайте коды входа перед закрытием окна. Коды также доступны в кабинетах учеников у учителя.</p><button id="roster-download">Скачать список с кодами CSV</button>`;target.querySelector('button').onclick=()=>rosterDownload(result.students);await renderStudents()}catch(problem){error.textContent=problem.message;event.target.disabled=false}finally{busy=false}};
 }catch(problem){error.textContent=problem.message}finally{busy=false;button.disabled=false}};
 dialog.showModal();
}
