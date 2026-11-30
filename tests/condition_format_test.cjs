// Optional frontend checks: Node.js 18+, no npm dependencies.
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const assert=require('node:assert/strict');
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/condition-format.js'),'utf8'),context);
const cases=[
    ['A={a_{0},a_{1},…,a_{n–1}}','A={a<sub>0</sub>,a<sub>1</sub>,…,a<sub>n–1</sub>}'],
    ['2<sup>10</sup> + x<sub>2</sub>','2<sup>10</sup> + x<sub>2</sub>'],
    ['2^{10} + x_{i+1}','2<sup>10</sup> + x<sub>i+1</sub>'],
    ['2² + a₃','2² + a₃'],
    ['2&lt;sup&gt;10&lt;/sup&gt;','2<sup>10</sup>'],
    ['x ^ 2; file_2.txt','x ^ 2; file_2.txt'],
    ['<img src=x onerror=alert(1)>','&lt;img src=x onerror=alert(1)&gt;'],
    ['<sup onclick="evil()">2</sup>','&lt;sup onclick=&quot;evil()&quot;&gt;2&lt;/sup&gt;'],
    ['<sup>10','<sup>10</sup>'],
    ['2&sup2; + x&#8322;','2² + x₂'],
    ['2<sup>n<sub>2</sub></sup>','2<sup>n<sub>2</sub></sup>'],
    ['&lt;script&gt;alert(1)&lt;/script&gt;','&lt;script&gt;alert(1)&lt;/script&gt;'],
    ['A < B & B > C','A &lt; B &amp; B &gt; C']
];
for(const [value,expected] of cases){context.value=value;assert.equal(vm.runInContext('formatCondition(value)',context),expected)}
// Exercise conversion of inert clipboard nodes, including Word span styles.
const text=value=>({nodeType:3,nodeValue:value});
const element=(tag,children,style='')=>({nodeType:1,nodeName:tag,childNodes:children,getAttribute:name=>name==='style'?style:''});
let fragment={nodeType:11,nodeName:'#document-fragment',childNodes:[text('2'),element('SUP',[text('10')]),text(' + x'),element('SPAN',[text('i')],'vertical-align: sub'),element('SCRIPT',[text('evil()')])]};
context.document={createElement:()=>({content:fragment,set innerHTML(value){}})};
assert.equal(vm.runInContext('conditionClipboardText("clipboard")',context),'2<sup>10</sup> + x<sub>i</sub>');
fragment={nodeType:11,nodeName:'#document-fragment',childNodes:[element('SPAN',[text('n')],'mso-text-raise: 4pt'),element('SPAN',[text('2')],'mso-text-raise: -3pt')]};
assert.equal(vm.runInContext('conditionClipboardText("clipboard")',context),'<sup>n</sup><sub>2</sub>');
fragment={nodeType:11,nodeName:'#document-fragment',childNodes:[text('x ^ 2')]};
assert.equal(vm.runInContext('conditionClipboardText("clipboard")',context),null);
// A teacher can select a digit and format it with the toolbar; preview follows.
const handlers={};
const field={value:'2 + 1',selectionStart:0,selectionEnd:1,addEventListener:(name,fn)=>handlers[name]=fn,focus(){},
    setRangeText(value,start,end){this.value=this.value.slice(0,start)+value+this.value.slice(end)},
    setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end},dispatchEvent(event){handlers[event.type]?.(event)}};
const button={dataset:{script:'sup'}};
context.field=field;context.toolbar={querySelectorAll:()=>[button]};context.preview={innerHTML:''};
context.Event=class Event{constructor(type){this.type=type}};
vm.runInContext('bindConditionEditor(field,toolbar,preview)',context);
button.onclick();assert.equal(field.value,'<sup>2</sup> + 1');assert.equal(context.preview.innerHTML,'<sup>2</sup> + 1');
console.log('Condition formatting: '+cases.length+' render cases, clipboard conversion and toolbar passed');
