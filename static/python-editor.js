function pythonIndent(value,start,end,unindent=false){
    const width=4;
    if(!unindent&&start===end){
        return {value:value.slice(0,start)+' '.repeat(width)+value.slice(end),start:start+width,end:start+width};
    }
    const first=start===0?0:value.lastIndexOf('\n',start-1)+1;
    const lastPosition=end>start?end-1:end;
    let last=value.indexOf('\n',lastPosition);if(last<0)last=value.length;
    const lines=value.slice(first,last).split('\n'),edits=[];let at=first;
    for(const line of lines){
        if(unindent){const prefix=line.match(/^(?: {1,4}|\t)/)?.[0]||'';if(prefix)edits.push({at,remove:prefix.length,insert:''})}
        else edits.push({at,remove:0,insert:' '.repeat(width)});
        at+=line.length+1;
    }
    function move(position){let delta=0;for(const edit of edits){if(position<edit.at)break;if(position<edit.at+edit.remove)return edit.at+delta+edit.insert.length;delta+=edit.insert.length-edit.remove}return position+delta}
    let result=value;
    for(const edit of [...edits].reverse())result=result.slice(0,edit.at)+edit.insert+result.slice(edit.at+edit.remove);
    return {value:result,start:move(start),end:move(end)};
}
// Только лексический контекст: не добавлять пары и блочный отступ в строках/комментариях.
function pythonContext(source){
    let quote='',triple=false,comment=false,last='';
    for(let i=0;i<source.length;i++){
        const c=source[i];
        if(c==='\n'){comment=false;last=''}
        if(comment)continue;
        if(quote){
            if(c==='\\'){i++;continue}
            if(triple&&source.slice(i,i+3)===quote.repeat(3)){quote='';triple=false;i+=2}
            else if(!triple&&c===quote)quote='';
            continue;
        }
        if(c==='#'){comment=true;continue}
        if(c==='"'||c==="'"){quote=c;triple=source.slice(i,i+3)===c.repeat(3);if(triple)i+=2}
        if(!/\s/.test(c))last=c;
    }
    return {literal:!!quote,comment,last};
}
function pythonComment(value,start,end){
    const first=start===0?0:value.lastIndexOf('\n',start-1)+1;
    let last=value.indexOf('\n',end>start?end-1:end);if(last<0)last=value.length;
    const lines=value.slice(first,last).split('\n');
    const uncomment=lines.filter(line=>line.trim()).every(line=>/^\s*#/.test(line));
    const block=lines.map(line=>!line.trim()?line:uncomment?line.replace(/^(\s*)# ?/,'$1'):line.replace(/^(\s*)/,'$1# ')).join('\n');
    return {value:value.slice(0,first)+block+value.slice(last),start:first,end:first+block.length};
}
const pythonPairs={'(':')','[':']','{':'}','"':'"',"'":"'"};
function bindPythonIndentation(field){
    let leaveWithTab=false;
    field.addEventListener('keydown',event=>{
        if(event.key==='Escape'){leaveWithTab=true;return}
        const leaving=leaveWithTab&&event.key==='Tab';leaveWithTab=false;
        if(leaving||field.disabled||field.readOnly||event.altKey||event.isComposing)return;
        const shortcut=event.ctrlKey||event.metaKey;
        if(shortcut&&event.key==='Enter'){
            event.preventDefault();const button=document.querySelector('#run-python');if(button&&!button.disabled)button.click();return;
        }
        const value=field.value,start=field.selectionStart,end=field.selectionEnd;
        let result;
        if(shortcut&&(event.key==='/'||event.code==='Slash'))result=pythonComment(value,start,end);
        else if(shortcut)return;
        else if(event.key==='Tab')result=pythonIndent(value,start,end,event.shiftKey);
        else {
            if(!['Enter','Backspace','(',')','[',']','{','}','"',"'"].includes(event.key))return;
            const before=value.slice(0,start),after=value.slice(end),line=before.slice(before.lastIndexOf('\n')+1);
            const context=pythonContext(before);
            function replace(text,selectionStart=start+text.length,selectionEnd=selectionStart){return {value:before+text+after,start:selectionStart,end:selectionEnd}}
            if(event.key==='Enter'){
                const indent=line.match(/^[ \t]*/)[0]+(!context.literal&&context.last===':'?'    ':'');
                result=replace('\n'+indent);
            }else if(event.key==='Backspace'&&start===end){
                if(/^[ ]+$/.test(line)){
                    const remove=(line.length-1)%4+1;result={value:value.slice(0,start-remove)+after,start:start-remove,end:start-remove};
                }else if(!context.comment&&pythonPairs[value[start-1]]&&pythonPairs[value[start-1]]===after[0]){
                    result={value:value.slice(0,start-1)+after.slice(1),start:start-1,end:start-1};
                }
            }else {
                const key=event.key;
                const escaped=/\\+$/.exec(before)?.[0].length%2===1;
                if(!context.comment&&!escaped&&start===end&&after[0]===key&&(')]}'.includes(key)&&!context.literal||'"\''.includes(key))){
                    result={value,start:start+1,end:start+1};
                }else if(!context.comment&&!context.literal&&pythonPairs[key]){
                    const selected=value.slice(start,end),isQuote=key==='"'||key==="'";
                    if(!isQuote||!escaped&&!before.endsWith(key.repeat(2))){
                        result=replace(key+selected+pythonPairs[key],start+1,start+1+selected.length);
                    }
                }
            }
        }
        if(!result)return;
        event.preventDefault();
        if(field.maxLength>0&&result.value.length>field.maxLength)return;
        const top=field.scrollTop,left=field.scrollLeft,changed=result.value!==field.value;
        if(changed)field.setRangeText(result.value,0,field.value.length,'end');
        field.setSelectionRange(result.start,result.end);field.scrollTop=top;field.scrollLeft=left;
        if(changed)field.dispatchEvent(new Event('input',{bubbles:true}));
    });
}

function pythonHighlight(source){
 const escape=s=>s.replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const keywords=new Set('False None True and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield match case type'.split(' '));
 const builtins=new Set('print input int str float bool list tuple dict set range len sum min max sorted reversed enumerate zip map filter abs all any open next iter round pow bin oct hex ord chr isinstance super'.split(' '));
 const pattern=/#.*|(?:[rRuUbBfF]{0,2})(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)|"(?:\\.|[^"\\\n])*(?:"|$)|'(?:\\.|[^'\\\n])*(?:'|$))|\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.[\d_]*)?(?:[eE][+-]?[\d_]+)?j?)\b|[A-Za-z_]\w*/g;
 let result='',last=0;
 for(const match of source.matchAll(pattern)){const token=match[0];result+=escape(source.slice(last,match.index));let cls=token[0]==='#'?'py-comment':/^[rRuUbBfF]{0,2}["']/.test(token)?'py-string':/^\d/.test(token)?'py-number':keywords.has(token)?'py-keyword':builtins.has(token)?'py-builtin':'';result+=cls?'<span class="'+cls+'">'+escape(token)+'</span>':escape(token);last=match.index+token.length}
 return result+escape(source.slice(last));
}
function bindPythonHighlight(field){
 if(!field||field.parentElement?.classList.contains('python-highlight'))return;
 const editor=document.createElement('div');
 editor.className='python-editor-layout';
 const gutter=document.createElement('div');
 gutter.className='python-line-numbers';
 gutter.setAttribute('aria-hidden','true');
 const numbers=document.createElement('pre');
 gutter.append(numbers);
 const wrapper=document.createElement('div');
 wrapper.className='python-highlight';
 const preview=document.createElement('pre');
 preview.setAttribute('aria-hidden','true');
 field.before(editor);
 editor.append(gutter,wrapper);
 wrapper.append(preview,field);
 field.setAttribute('wrap','off');
 field.setAttribute('spellcheck','false');
 let lineCount=0;
 function syncScroll(){
  preview.scrollTop=field.scrollTop;
  preview.scrollLeft=field.scrollLeft;
  gutter.scrollTop=field.scrollTop;
 }
 function resize(){
  preview.style.width=(field.clientWidth+2)+'px';
  preview.style.height=(field.clientHeight+2)+'px';
  // Запас прокрутки до последней строки при горизонтальной полосе у поля.
  numbers.style.marginBottom=(field.offsetHeight-field.clientHeight)+'px';
  syncScroll();
 }
 function paint(){
  const count=field.value.split('\n').length;
  if(count!==lineCount){
   lineCount=count;
   numbers.textContent=Array.from({length:count},(_,i)=>i+1).join('\n');
  }
  preview.innerHTML=pythonHighlight(field.value)+'\n';
  resize();
 }
 field.addEventListener('input',paint);
 field.addEventListener('scroll',syncScroll);
 if(typeof ResizeObserver==='function'){
  const observer=new ResizeObserver(()=>{if(!field.isConnected)observer.disconnect();else resize()});
  observer.observe(field);
 }
 paint();
}

function selectPythonLine(field,line){
 if(!Number.isSafeInteger(line)||line<1||field.disabled)return;
 const text=field.value;
 let start=0;
 for(let i=1;i<line;i++){
  const newline=text.indexOf('\n',start);
  if(newline===-1)return;
  start=newline+1;
 }
 const end=text.indexOf('\n',start);
 field.focus({preventScroll:true});
 field.setSelectionRange(start,end===-1?text.length:end);
 const lineHeight=parseFloat(getComputedStyle(field).lineHeight);
 field.scrollTop=Math.max(0,(line-1)*lineHeight-(field.clientHeight-lineHeight)/2);
 field.scrollLeft=0;
 field.scrollIntoView({block:'nearest'});
}
