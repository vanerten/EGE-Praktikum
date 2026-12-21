function taskSource(task){
    if(!task.source_url)return '';
    const title='Источник: 100points.ru · ID '+task.source_id;
    return /^https:\/\/100points\.ru\/bank\/ege\/informatics\/task-\d+\/$/.test(task.source_url)?`<p class="muted"><a href="${esc(task.source_url)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a></p>`:'';
}
function bindSourceImport(panel){
    if(panel.id!=='variant-panel-bank'||panel.querySelector('[data-import-source]'))return;
    const button=document.createElement('button');button.className='secondary';button.dataset.importSource='true';button.textContent='Импорт с сайта';button.onclick=()=>showSourceImport();panel.querySelector('.content-tools').append(button);
}
function showSourceImport(){
    const dialog=contentDialog('Импорт задания с 100points.ru'),body=dialog.querySelector('#content-dialog-body');let token=null;
    body.innerHTML=`<p>Вставьте ссылку отдельного задания или его цифровой ID. Например: 10401. Интернет нужен только на сервере во время получения; после сохранения условие и файлы доступны локально.</p><form id="source-fetch"><label>Ссылка или ID задания<input name="url" required maxlength="2000" placeholder="https://100points.ru/bank/ege/informatics/task-10401/"></label><button>Получить предпросмотр</button></form><p id="source-status" role="status"></p><div id="source-draft"></div>`;
    const status=body.querySelector('#source-status');
    dialog.addEventListener('close',()=>{if(token){const abandoned=token;token=null;api('/admin/source-import/'+abandoned,undefined,'DELETE').catch(()=>{})}dialog.remove()},{once:true});
    body.querySelector('#source-fetch').onsubmit=async event=>{
        event.preventDefault();const button=event.target.querySelector('button');button.disabled=true;status.textContent='Получаем условие и вложения…';
        try{
            if(token){await api('/admin/source-import/'+token,undefined,'DELETE');token=null}
            body.querySelector('#source-draft').replaceChildren();
            const draft=await api('/admin/source-import/preview',{url:event.target.elements.url.value});token=draft.token;
            if(!dialog.open){await api('/admin/source-import/'+token,undefined,'DELETE');token=null;return}
            status.textContent='Предпросмотр готов. В банк пока ничего не добавлено. Срок сохранения — 1 час.';
            renderSourceDraft(body.querySelector('#source-draft'),draft,async values=>{
                const saved=await api('/admin/source-import/'+token+'/commit',values);token=null;dialog.close();
                Object.assign(teacherLists.bank,{q:String(saved.id),pool:Number(values.pool),page:1,topic:'',difficulty:'',max_minutes:0});teacherSection='variants';variantSection='bank';await teacher();notice('Добавлено задание №'+saved.id+'; вложений: '+saved.files);
            });
        }catch(error){status.textContent=error.message}
        finally{button.disabled=false}
    };
    dialog.showModal();body.querySelector('input').focus();
}
function renderSourceDraft(panel,draft,save){
    panel.innerHTML=`${taskSource(draft)}<ul class="source-warnings">${draft.warnings.map(text=>`<li>${esc(text)}</li>`).join('')}</ul>${draft.duplicates.length?`<p class="error">Уже в банке: ${draft.duplicates.map(t=>'№'+t.id+' '+esc(t.title)).join(', ')}. Отредактируйте существующее задание или удалите его перед повторным импортом.</p>`:''}<form id="source-save"><label>Пул<input name="pool" type="number" min="1" max="27" value="${draft.pool}" required></label><label>Название<input name="title" maxlength="200" value="${esc(draft.title)}" required></label><label>Условие<textarea id="source-body" name="body" maxlength="100000" required>${esc(draft.body)}</textarea></label><p class="muted">Формулы записываются между \\( и \\), таблицы — безопасными тегами table/tr/td/th. Изображения будут под условием.</p><label>Тип ответа<select name="kind"><option value="text">Текст</option><option value="number">Число</option><option value="code">Код</option></select></label>${taskMetadataFields(draft)}${layoutFields(draft)}${referenceFields(draft.expected)}<h3>Так ученик увидит условие</h3><div id="source-condition" class="body condition-preview"></div><div class="source-assets">${draft.assets.map(asset=>`${asset.image_type?`<figure class="task-image"><img src="${esc(asset.preview_url)}?inline=true" alt="${esc(asset.name)}"><figcaption>${esc(asset.name)}</figcaption></figure>`:''}<p><a href="${esc(asset.preview_url)}">${esc(asset.name)}</a> · ${Math.ceil(asset.size/1024)} КБ</p>`).join('')||'<p class="muted">Вложений нет.</p>'}</div><label><input name="reviewed" type="checkbox" required> Условие, вложения, пул и эталон проверены</label><button ${draft.duplicates.length?'disabled':''}>Сохранить в банк</button><p id="source-save-status" role="status"></p></form>`;
    const field=panel.querySelector('#source-body'),preview=panel.querySelector('#source-condition');field.oninput=()=>{preview.innerHTML=formatCondition(field.value)};field.oninput();
    const form=panel.querySelector('#source-save');
    bindReferenceTable(form);
    const status=form.querySelector('#source-save-status');
    if(draft.duplicates.length){
        form.onsubmit=event=>event.preventDefault();
        form.querySelectorAll('input,textarea,select').forEach(field=>field.disabled=true);
        form.elements.reviewed.closest('label').replaceWith(status);
        status.textContent='Задание с этой ссылкой уже есть в банке. Для изменений откройте сохранённое задание.';
        for(const task of draft.duplicates){
            const open=document.createElement('button');
            open.type='button';
            open.textContent='Открыть задание №'+task.id+' для редактирования';
            open.onclick=run(async()=>{
                panel.closest('dialog').close();
                await openBankTask(task.id);
            });
            status.append(document.createElement('br'),open);
        }
        return;
    }
    form.onsubmit=async event=>{
        event.preventDefault();const form=event.target,button=form.querySelector('button');button.disabled=true;
        status.textContent='Сохраняем задание…';
        try{await save(Object.fromEntries(new FormData(form)))}catch(error){status.textContent=error.message;button.disabled=false}
    };
}
