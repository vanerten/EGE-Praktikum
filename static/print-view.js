// Local browser printing reuses the application condition formatter.
const printData=JSON.parse(document.querySelector('#print-data').textContent);
const printEscape=value=>String(value??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll(String.fromCharCode(34),'&quot;').replaceAll(String.fromCharCode(39),'&#39;');
const labels={tasks:'Задания',answers:'Лист ответов',reference:'Эталон для учителя',report:'Ведомость'};
document.title=labels[printData.kind]+' — '+printData.title;
let content=`<h1>${printEscape(printData.title)}</h1><h2>${labels[printData.kind]}</h2><p>${printEscape(printData.subtitle)}</p>`;
if(printData.kind==='report'){
 content+='<table class="grade-report"><thead><tr><th>Ученик</th><th>Работа</th><th>Сессия</th><th>Статус</th><th>Первичные</th><th>Итоговые</th><th>Не проверено</th></tr></thead><tbody>'+printData.rows.map(row=>`<tr><td>${printEscape(row.name)}</td><td>№${row.exam_id}</td><td>${printEscape(row.session_title||'—')}</td><td>${printEscape(row.status)}</td><td>${row.closed?row.scoring.primary+'/'+row.scoring.maximum:'—'}</td><td>${row.scoring.test??'—'}</td><td>${row.scoring.pending}</td></tr>`).join('')+'</tbody></table>';
 if(!printData.rows.length)content+='<p>Работ по выбранным фильтрам нет.</p>';
}else{
 content+='<p class="student-fields">Фамилия, имя: ____________________________________ Класс: __________ Дата: __________</p>';
 for(const task of printData.tasks){
  content+=`<section class="print-task"><h3>№${(task.pool-1)%27+1}${task.pool>27?" · "+(Math.floor((task.pool-1)/27)+1):""}. ${printEscape(task.title)}</h3>`;
  if(printData.kind==='tasks'){
   content+='<div class="condition">'+formatCondition(task.body)+'</div>';
   for(const file of task.files||[])content+=file.image_type?`<figure><img src="/api/files/${encodeURIComponent(file.id)}?inline=true" alt="${printEscape(file.name)}"><figcaption>${printEscape(file.name)}</figcaption></figure>`:`<p class="data-file">Файл данных: <a href="/api/files/${encodeURIComponent(file.id)}">${printEscape(file.name)}</a></p>`;
  }else if(printData.kind==='reference'){
   content+='<pre class="reference">'+printEscape(task.reference.length?task.reference.join('\n---\n'):'Эталон не задан — ручная проверка')+'</pre>';
  }else if(task.answer_rows&&task.answer_cols){
   content+='<table class="answer-grid" aria-label="Таблица ответа">'+Array.from({length:task.answer_rows},()=>'<tr>'+Array.from({length:task.answer_cols},()=>'<td>&nbsp;</td>').join('')+'</tr>').join('')+'</table>';
  }else content+=task.kind==='code'?'<div class="code-space" aria-label="Место для программы"></div>':'<div class="answer-line">Ответ: __________________________________________________</div>';
  content+='</section>';
 }
}
document.querySelector('#print-content').innerHTML=content;
document.querySelector('#print-document').onclick=()=>window.print();
