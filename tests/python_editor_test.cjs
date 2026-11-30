// Optional frontend checks: Node.js 18+, no npm dependencies.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
const context=vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/python-editor.js'),'utf8'),context);
function indent(value,start,end,shift=false){context.args=[value,start,end,shift];return JSON.parse(JSON.stringify(vm.runInContext('pythonIndent(...args)',context)))}
assert.deepEqual(indent('',0,0),{value:'    ',start:4,end:4});
assert.deepEqual(indent('print(1)',0,0),{value:'    print(1)',start:4,end:4});
assert.deepEqual(indent('a\nb',0,3),{value:'    a\n    b',start:4,end:11});
assert.deepEqual(indent('a\nb',0,2),{value:'    a\nb',start:4,end:6});
assert.deepEqual(indent('    a\n    b',0,11,true),{value:'a\nb',start:0,end:3});
assert.deepEqual(indent('  a',3,3,true),{value:'a',start:1,end:1});
assert.deepEqual(indent('\ta',2,2,true),{value:'a',start:1,end:1});
assert.deepEqual(indent('a',1,1,true),{value:'a',start:1,end:1});
assert.deepEqual(indent('\na',0,0),{value:'    \na',start:4,end:4});
const handlers={};let inputs=0;
const field={value:'print(1)',selectionStart:0,selectionEnd:0,scrollTop:30,scrollLeft:2,maxLength:200000,disabled:false,readOnly:false,
    addEventListener:(name,fn)=>handlers[name]=fn,
    setRangeText(value,start,end){this.value=this.value.slice(0,start)+value+this.value.slice(end)},
    setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end},dispatchEvent(event){if(event.type==='input')inputs++}};
context.field=field;context.Event=class Event{constructor(type){this.type=type}};
vm.runInContext('bindPythonIndentation(field)',context);
function key(key,extra={}){let prevented=false;handlers.keydown({key,...extra,preventDefault(){prevented=true}});return prevented}
assert.equal(key('Tab'),true);assert.equal(field.value,'    print(1)');assert.equal(inputs,1);
assert.equal(key('Tab',{shiftKey:true}),true);assert.equal(field.value,'print(1)');assert.equal(inputs,2);
assert.equal(field.scrollTop,30);assert.equal(field.scrollLeft,2);
key('Escape');assert.equal(key('Tab'),false);assert.equal(inputs,2);
field.disabled=true;assert.equal(key('Tab'),false);assert.equal(inputs,2);
field.disabled=false;assert.equal(key('Tab',{ctrlKey:true}),false);
console.log('Python editor: indentation, selection, unindent, input/save event and focus escape passed');
function edit(value,start,keyName,extra={},end=start){field.value=value;field.selectionStart=start;field.selectionEnd=end;field.disabled=false;field.readOnly=false;field.maxLength=200000;return {handled:key(keyName,extra),value:field.value,start:field.selectionStart,end:field.selectionEnd}}
assert.equal(edit('if True:',8,'Enter').value,'if True:\n    ');
assert.equal(edit('    print(1)',12,'Enter').value,'    print(1)\n    ');
assert.equal(edit('if True: # test',15,'Enter').value,'if True: # test\n    ');
assert.equal(edit('print("a:")',11,'Enter').value,'print("a:")\n');
assert.equal(edit('# comment:',10,'Enter').value,'# comment:\n');
assert.equal(edit('"""text:',8,'Enter').value,'"""text:\n');
assert.equal(edit('    # note',10,'Enter').value,'    # note\n    ');
assert.equal(edit('a\nb',0,'/',{ctrlKey:true},2).value,'# a\nb');
assert.deepEqual(edit('',0,'('),{handled:true,value:'()',start:1,end:1});
assert.equal(edit('()',1,')').value,'()');assert.equal(field.selectionStart,2);
assert.equal(edit('word',0,'[',{},4).value,'[word]');
assert.equal(edit('',0,'"').value,'""');
assert.equal(edit('# hi',4,'"').handled,false);
assert.equal(edit('"abc',4,"'").handled,false);
assert.equal(edit('        x',8,'Backspace').value,'    x');
assert.equal(edit('()',1,'Backspace').value,'');
assert.equal(edit('a\n  b',0,'/',{ctrlKey:true},5).value,'# a\n  # b');
assert.equal(edit('# a\n  # b',0,'/',{ctrlKey:true},9).value,'a\n  b');
field.disabled=true;assert.equal(key('Enter'),false);
field.disabled=false;field.readOnly=true;assert.equal(key('('),false);
field.readOnly=false;assert.equal(edit('',0,'(',{isComposing:true}).handled,false);
field.value='';field.selectionStart=field.selectionEnd=0;field.maxLength=1;key('(');assert.equal(field.value,'');
let runs=0;context.document={querySelector:()=>({disabled:false,click(){runs++}})};
edit('',0,'Enter',{ctrlKey:true});assert.equal(runs,1);assert.equal(field.value,'');
context.document={querySelector:()=>({disabled:true,click(){runs++}})};
edit('',0,'Enter',{ctrlKey:true});assert.equal(runs,1);
console.log('Python editing: newline, pairs, comments, backspace, readonly, limits and run shortcut passed');
