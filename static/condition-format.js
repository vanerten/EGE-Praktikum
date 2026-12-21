// Whitelisted table/script-position markup and local KaTeX; source HTML is never inserted.
// All other HTML stays escaped; conditions cannot run scripts or load resources.
function conditionEntities(value){
    const names={lt:'<',gt:'>',amp:'&',quot:'"',apos:"'",nbsp:'\u00a0',sup1:'¹',sup2:'²',sup3:'³',times:'×',middot:'·',minus:'−',le:'≤',ge:'≥',ne:'≠'};
    return String(value??'').replace(/&(#x[\da-f]+|#\d+|[a-z][\da-z]*);/gi,(match,key)=>{
        if(key[0]!=='#')return names[key.toLowerCase()]??match;
        const n=key[1].toLowerCase()==='x'?parseInt(key.slice(2),16):parseInt(key.slice(1),10);
        return n>0&&n<=0x10ffff&&!(n>=0xd800&&n<=0xdfff)?String.fromCodePoint(n):match;
    });
}
function formatCondition(value,student=false){
    const escape=text=>String(text).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    function textMarkup(text){
        const source=conditionEntities(text).replace(/([\^_])\{([^{}\r\n]+)\}/g,(_,sign,text)=>sign==='^'?'<sup>'+text+'</sup>':'<sub>'+text+'</sub>');
        const stack=[];let result='';
        for(const part of source.split(/(<\/?(?:sup|sub|table|thead|tbody|tr|td|th)(?:\s+(?:colspan|rowspan)="(?:100|[1-9]\d?)"){0,2}\s*>)/gi)){
            const tag=part.match(/^<(\/?)(sup|sub|table|thead|tbody|tr|td|th)((?:\s+(?:colspan|rowspan)="(?:100|[1-9]\d?)"){0,2})\s*>$/i);
            if(!tag){
                const text=escape(part);
                result+=student&&!stack.length?text.replace(/\d{16,}/g,'<span class="condition-number">$&</span>'):text;
                continue;
            }
            const name=tag[2].toLowerCase(),attrs=['td','th'].includes(name)?tag[3].toLowerCase():'';
            if(!tag[1]){stack.push(name);result+='<'+name+attrs+'>'}
            else if(stack[stack.length-1]===name){stack.pop();result+='</'+name+'>'}
            else result+=escape(part);
        }
        while(stack.length)result+='</'+stack.pop()+'>';
        return result;
    }
    return String(value??'').split(/(\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\])/g).map(part=>{
        if((part.startsWith('\\(')||part.startsWith('\\['))&&typeof katex!=='undefined'&&part.length<=10004){
            try{return katex.renderToString(conditionEntities(part.slice(2,-2)),{displayMode:part.startsWith('\\['),throwOnError:false,trust:false,strict:'ignore',maxExpand:1000,maxSize:10})}
            catch{return escape(part)}
        }
        return textMarkup(part);
    }).join('');
}
function conditionClipboardText(html){
    // Template content is inert: pasted images, scripts and styles are never inserted.
    const template=document.createElement('template');template.innerHTML=html;
    let formatted=false;
    function walk(node){
        if(node.nodeType===3)return node.nodeValue;
        if(node.nodeType!==1&&node.nodeType!==11)return '';
        const tag=node.nodeName.toLowerCase();
        if(['script','style','head','meta','link','img','iframe','object','embed','svg'].includes(tag))return '';
        if(tag==='br')return '\n';
        let position=tag==='sup'?'sup':tag==='sub'?'sub':null;
        const style=node.getAttribute?.('style')||'';
        if(!position&&/vertical-align\s*:\s*(super|sup)\b/i.test(style))position='sup';
        if(!position&&/vertical-align\s*:\s*sub\b/i.test(style))position='sub';
        const raised=style.match(/mso-text-raise\s*:\s*(-?[\d.]+)pt/i);
        if(!position&&raised&&Number(raised[1]))position=Number(raised[1])>0?'sup':'sub';
        let text=Array.from(node.childNodes,walk).join('');
        if(position){formatted=true;text='<'+position+'>'+text+'</'+position+'>'}
        if(['p','div','li','tr'].includes(tag))text+='\n';
        if(['td','th'].includes(tag))text+='\t';
        return text;
    }
    const text=walk(template.content).replace(/\n{3,}/g,'\n\n').replace(/^\n+|\n+$/g,'');
    return formatted?text:null;
}
function bindConditionEditor(field,toolbar,preview){
    if(!field)return;
    const refresh=()=>{preview.innerHTML=formatCondition(field.value)||'<span class="muted">Предпросмотр условия</span>'};
    field.addEventListener('input',refresh);
    field.addEventListener('paste',event=>{
        const html=event.clipboardData?.getData('text/html');if(!html)return;
        const text=conditionClipboardText(html);if(text===null)return;
        event.preventDefault();field.setRangeText(text,field.selectionStart,field.selectionEnd,'end');
        field.dispatchEvent(new Event('input',{bubbles:true}));
    });
    toolbar.querySelectorAll('[data-script]').forEach(button=>button.onclick=()=>{
        const tag=button.dataset.script,start=field.selectionStart,end=field.selectionEnd,text=field.value.slice(start,end);
        field.setRangeText('<'+tag+'>'+text+'</'+tag+'>',start,end,'end');field.focus();
        field.setSelectionRange(start+5,start+5+text.length);field.dispatchEvent(new Event('input',{bubbles:true}));
    });
    refresh();
}
// Used by the web review and print views. Preserve legacy malformed references as text.
function formatAnswerReferences(task,references,escape){
 return references.map(reference=>{
  const rows=task.answer_rows,cols=task.answer_cols;
  const values=reference.match(/\S+/g)||[];
  if(!rows||!cols||values.length!==rows*cols)return '<pre class="reference">'+escape(reference)+'</pre>';
  return '<table class="answer-grid reference" aria-label="Табличный эталон"><tbody>'+
   Array.from({length:rows},(_,row)=>'<tr>'+values.slice(row*cols,(row+1)*cols)
    .map(value=>'<td>'+escape(value)+'</td>').join('')+'</tr>').join('')+
   '</tbody></table>';
 }).join('');
}
