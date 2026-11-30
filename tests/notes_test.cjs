const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=(async()=>{
 let dialog,stored={text:'',drawing:''};const nodes=new Map(),cache=new Map();
 const el=s=>{if(!nodes.has(s))nodes.set(s,{value:'',hidden:false,textContent:'',attributes:{},setAttribute(k,v){this.attributes[k]=v},focus(){}});return nodes.get(s)};
 const ctx={drawImage(){},beginPath(){},moveTo(){},lineTo(){},stroke(){},clearRect(){}};
 const canvas=el('#notes-canvas');Object.assign(canvas,{width:1200,height:800,getContext:()=>ctx,getBoundingClientRect:()=>({left:0,top:0,width:600,height:400}),setPointerCapture(){},toDataURL:()=> 'data:image/png;base64,iVBORw0KGgo='});
 const context=vm.createContext({me:{id:3},document:{querySelector:()=>dialog,createElement:()=>({innerHTML:'',open:false,querySelector:el,classList:{toggle(){}},show(){this.open=true},showModal(){this.open=true},close(){this.open=false;this.onclose?.()}}),body:{append(d){dialog=d},classList:{toggle(){},remove(){}}}},localStorage:{getItem:k=>cache.get(k)||null,setItem:(k,v)=>cache.set(k,v),removeItem:k=>cache.delete(k)},api:async(url,data)=>{if(data)stored={...data};return stored},setTimeout:()=>1,clearTimeout(){},confirm:()=>true});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/notes.js'),'utf8'),context);
 const call=s=>vm.runInContext(s,context);
 await call('openNotes(7)');assert(dialog.open);
 el('#notes-text').value='План решения';el('#notes-text').oninput();await call('saveNotesNow()');assert.equal(stored.text,'План решения');
 el('#notes-draw-tab').onclick();assert(el('#notes-text-panel').hidden);assert(!el('#notes-draw-panel').hidden);
 el('#notes-color').value='#172b46';el('#notes-width').value='3';
 canvas.onpointerdown({preventDefault(){},pointerId:1,clientX:5,clientY:5});canvas.onpointermove({clientX:10,clientY:10});canvas.onpointerup();await call('saveNotesNow()');assert(stored.drawing.startsWith('data:image/png'));
 el('#dock-notes').onclick();assert(dialog.open);await call('closeNotes()');assert(!dialog.open);await call('openNotes(7)');assert.equal(el('#notes-text').value,'План решения');
 el('#notes-clear').onclick();await call('saveNotesNow()');assert.equal(stored.drawing,'');
 return true;
})();
