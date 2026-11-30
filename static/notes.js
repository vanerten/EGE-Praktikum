let notesState=null,notesDocked=false,notesTimer;
function notesKey(eid){return 'ege-notes:'+me.id+':'+eid}
function notesCache(state){try{localStorage.setItem(state.key,JSON.stringify({text:state.text,drawing:state.drawing,pending:true}))}catch{}}
function saveNotesNow(state=notesState){
 if(!state||!state.dirty)return state?.queue||Promise.resolve();
 clearTimeout(notesTimer);const payload={text:state.text,drawing:state.drawing},revision=state.revision;
 state.dirty=false;
 state.queue=(state.queue||Promise.resolve()).catch(()=>{}).then(async()=>{
  try{await api('/notes/'+state.eid,payload,'PUT');if(state.revision===revision){try{localStorage.removeItem(state.key)}catch{};if(notesState===state)document.querySelector('#notes-status').textContent='Сохранено'}}
  catch(error){state.dirty=true;if(notesState===state)document.querySelector('#notes-status').textContent='Не сохранено на сервере: '+error.message;throw error}
 });return state.queue;
}
function closeNotes(){const dialog=document.querySelector('#notes-window');if(dialog?.open)dialog.close();document.body.classList.remove('notes-docked');return saveNotesNow().catch(()=>{})}
async function openNotes(eid){
 let dialog=document.querySelector('#notes-window');
 if(!dialog){dialog=document.createElement('dialog');dialog.id='notes-window';dialog.className='notes-window';document.body.append(dialog)}
 if(notesState?.eid===eid&&dialog.innerHTML){if(!dialog.open){document.body.classList.toggle('notes-docked',notesDocked);notesDocked?dialog.show():dialog.showModal()}return}
 await closeNotes();
 let data;try{data=await api('/notes/'+eid)}catch(error){let cached;try{cached=JSON.parse(localStorage.getItem(notesKey(eid)))}catch{};if(!cached)throw error;data=cached}
 try{const cached=JSON.parse(localStorage.getItem(notesKey(eid)));if(cached?.pending)data=cached}catch{}
 const state={eid,key:notesKey(eid),text:data.text||'',drawing:data.drawing||'',revision:0,dirty:!!data.pending,queue:Promise.resolve()};notesState=state;
 dialog.innerHTML=`<div class="python-window-header"><h2>Заметки · работа №${eid}</h2><div><button id="dock-notes" class="secondary">Закрепить справа</button><button id="close-notes" class="secondary" aria-label="Закрыть заметки">✕</button></div></div><nav class="notes-tabs" role="tablist"><button id="notes-text-tab" role="tab" aria-selected="true" aria-controls="notes-text-panel">Текстовые заметки</button><button id="notes-draw-tab" role="tab" aria-selected="false" aria-controls="notes-draw-panel" tabindex="-1">Рисование</button></nav><div class="notes-downloads"><button id="download-notes-text" class="secondary">Скачать текст .txt</button><button id="download-notes-drawing" class="secondary">Скачать рисунок .png</button></div><div class="notes-content"><div id="notes-text-panel" role="tabpanel" aria-labelledby="notes-text-tab"><label>Текстовые заметки<textarea id="notes-text" maxlength="200000" spellcheck="false"></textarea></label></div><div id="notes-draw-panel" role="tabpanel" aria-labelledby="notes-draw-tab" hidden><div class="notes-tools"><label>Цвет<input id="notes-color" type="color" value="#172b46"></label><label>Толщина<input id="notes-width" type="range" min="1" max="20" value="3"></label><button id="notes-eraser" class="secondary" aria-pressed="false">Ластик</button><button id="notes-clear" class="secondary">Очистить рисунок</button></div><canvas id="notes-canvas" width="1200" height="800" aria-label="Поле рисования мышью или пером"></canvas></div></div><div id="notes-status" class="python-window-footer" role="status">Заметки сохраняются автоматически</div>`;
 const q=s=>dialog.querySelector(s),text=q('#notes-text'),canvas=q('#notes-canvas'),ctx=canvas.getContext('2d');text.value=state.text;
 if(state.drawing){const img=new Image();img.onload=()=>{if(notesState===state)ctx.drawImage(img,0,0,canvas.width,canvas.height)};img.src=state.drawing;await img.decode().catch(()=>{})}
 function changed(){state.dirty=true;state.revision++;notesCache(state);q('#notes-status').textContent='Сохранение…';clearTimeout(notesTimer);notesTimer=setTimeout(()=>saveNotesNow(state).catch(()=>{}),600)}
 q('#download-notes-text').onclick=()=>toolsDownload('ege-'+eid+'-notes.txt',state.text);
 q('#download-notes-drawing').onclick=()=>{const link=document.createElement('a');link.href=state.drawing||canvas.toDataURL('image/png');link.download='ege-'+eid+'-drawing.png';document.body.append(link);link.click();link.remove()};
 text.oninput=()=>{state.text=text.value;changed()};
 function tab(draw){q('#notes-text-panel').hidden=draw;q('#notes-draw-panel').hidden=!draw;for(const [id,active] of [['#notes-text-tab',!draw],['#notes-draw-tab',draw]]){q(id).setAttribute('aria-selected',String(active));q(id).tabIndex=active?0:-1}}
 q('#notes-text-tab').onclick=()=>tab(false);q('#notes-draw-tab').onclick=()=>tab(true);
 for(const id of ['#notes-text-tab','#notes-draw-tab'])q(id).onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();const draw=e.key==='End'||(e.key!=='Home'&&id==='#notes-text-tab');tab(draw);q(draw?'#notes-draw-tab':'#notes-text-tab').focus()}};
 let eraser=false,drawing=false;
 q('#notes-eraser').onclick=()=>{eraser=!eraser;q('#notes-eraser').setAttribute('aria-pressed',String(eraser))};
 const storeDrawing=()=>{state.drawing=canvas.toDataURL('image/png');changed()};
 const point=e=>{const rect=canvas.getBoundingClientRect();return [(e.clientX-rect.left)*canvas.width/rect.width,(e.clientY-rect.top)*canvas.height/rect.height]};
 canvas.onpointerdown=e=>{e.preventDefault();drawing=true;canvas.setPointerCapture(e.pointerId);ctx.globalCompositeOperation=eraser?'destination-out':'source-over';ctx.strokeStyle=q('#notes-color').value;ctx.lineWidth=Number(q('#notes-width').value);ctx.lineCap='round';ctx.lineJoin='round';ctx.beginPath();const [x,y]=point(e);ctx.moveTo(x,y);ctx.lineTo(x+.1,y+.1);ctx.stroke()};
 canvas.onpointermove=e=>{if(!drawing)return;ctx.lineTo(...point(e));ctx.stroke()};
 canvas.onpointerup=canvas.onpointercancel=canvas.onlostpointercapture=()=>{if(drawing){drawing=false;storeDrawing()}};
 q('#notes-clear').onclick=()=>{if(confirm('Очистить рисунок?')){ctx.clearRect(0,0,canvas.width,canvas.height);state.drawing='';changed()}};
 q('#close-notes').onclick=closeNotes;
 function display(){if(dialog.open)dialog.close();dialog.classList.toggle('docked',notesDocked);document.body.classList.toggle('notes-docked',notesDocked);q('#dock-notes').textContent=notesDocked?'Открепить':'Закрепить справа';notesDocked?dialog.show():dialog.showModal()}
 q('#dock-notes').onclick=()=>{notesDocked=!notesDocked;display()};
 dialog.onclose=()=>{if(dialog.open)return;document.body.classList.remove('notes-docked');saveNotesNow(state).catch(()=>{})};
 display();if(state.dirty)saveNotesNow(state).catch(()=>{});
}
