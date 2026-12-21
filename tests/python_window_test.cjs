// Optional frontend checks: Node.js 18+, no npm dependencies.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
function classes(){const set=new Set();return {add:n=>set.add(n),remove:n=>set.delete(n),contains:n=>set.has(n),toggle(n,on){if(on===undefined)on=!set.has(n);if(on)set.add(n);else set.delete(n)}}}
const pending=[];const nodes={};
const document={body:{classList:classes()},activeElement:null,querySelector:selector=>nodes[selector]||null};
function node(){return {classList:classes(),attributes:{},setAttribute(n,v){this.attributes[n]=v},focus(){document.activeElement=this}}}
function makeWindow(value){
    const dialog=node();dialog.open=false;
    dialog.showModal=()=>{dialog.open=true;dialog.mode='modal'};
    dialog.show=()=>{dialog.open=true;dialog.mode='docked'};
    dialog.close=()=>{dialog.open=false;pending.push(()=>dialog.onclose?.())};
    nodes['#python-window']=dialog;
    for(const id of ['open-python','dock-python','close-python','python-code'])nodes['#'+id]=node();
    nodes['#python-code'].value=value;nodes['#python-code'].selectionStart=3;
    return dialog;
}
let dialog=makeWindow('print(2)');
const files=[{name:'input.txt'}],output={textContent:'2'};
nodes['#python-files']={files};nodes['#program-output']=output;
const context=vm.createContext({document});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/python-window.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/python-runner.js'),'utf8'),context);
const call=code=>vm.runInContext(code,context),flush=()=>{while(pending.length)pending.shift()()};
assert.equal(call(`pythonErrorLine('  File "ege-solution.py", line 2\\n  File "ege-solution.py", line 18\\n  File "/work/helper.py", line 8')`),18);
assert.equal(call(`pythonErrorLine('  File "/work/helper.py", line 8')`),null);
const trace='PythonError: Traceback (most recent call last):\n';
const frame='  File "ege-solution.py", line 2, in f\n';
const helper='  File "/work/helper.py", line 88, in g\n';
const diagnose=text=>call('pythonDiagnostic('+JSON.stringify(text)+', 45)');
assert.equal(diagnose(trace+helper+'ValueError: x').line,null);
assert.equal(diagnose(trace+frame+'ValueError: x\n  File "ege-solution.py", line 3').line,2);
assert.equal(diagnose(trace+frame.replace('2','50')+'ValueError: x').line,null);
assert.equal(diagnose(trace+frame+helper+'TypeError: x').summary,'В модуле · TypeError: x');
assert.equal(diagnose(trace+frame+'ValueError: x\n\nTraceback (most recent call last):\n'+helper+'KeyError: y').line,null);
assert.equal(diagnose(trace+frame+'    '+ 'z'.repeat(12000)).line,null);
const limited=diagnose((trace+frame+'ValueError: '+'z'.repeat(12000)).slice(0,12000));
assert.match(limited.summary,/^ValueError: z+…$/);
assert.equal(limited.line,null);
const embedded=diagnose(trace+frame+'ValueError: x\nTraceback (most recent call last):\n'+frame.replace('2','3')+'TypeError: y');
assert.equal(embedded.line,null);
assert.equal(embedded.summary,'ValueError: x');
assert.equal(diagnose(trace+frame+'ValueError: x\n\nDuring handling of the above exception, another exception occurred:\n\nTraceback (most recent call last):\n'+frame.replace('2','3')+'TypeError: y').line,3);
assert.equal(diagnose('Error: runtime unavailable').line,null);
assert.equal(diagnose(trace+frame+'ValueError: x\nmore info').summary,'ValueError: x');
call('bindPythonWindow()');assert(!dialog.open);
nodes['#open-python'].onclick();assert(dialog.open);assert.equal(dialog.mode,'modal');assert.equal(dialog.attributes['aria-modal'],'true');
assert.equal(document.activeElement,nodes['#python-code']);
nodes['#dock-python'].onclick();flush();assert(dialog.open);assert.equal(dialog.mode,'docked');assert(document.body.classList.contains('python-docked'));
assert.equal(dialog.attributes['aria-modal'],'false');assert.equal(nodes['#python-files'].files,files);assert.equal(output.textContent,'2');
assert.equal(nodes['#python-code'].value,'print(2)');assert.equal(nodes['#python-code'].selectionStart,3);
nodes['#close-python'].onclick();flush();assert(!dialog.open);assert(!document.body.classList.contains('python-docked'));
nodes['#open-python'].onclick();assert.equal(dialog.mode,'docked');assert.equal(nodes['#python-code'].value,'print(2)');
const old=dialog;dialog=makeWindow('print(3)');call('bindPythonWindow()');flush();assert(dialog.open);assert.equal(dialog.mode,'docked');
old.open=false;old.onclose();assert(dialog.open);assert(document.body.classList.contains('python-docked'));
nodes['#dock-python'].onclick();flush();assert.equal(dialog.mode,'modal');assert(!document.body.classList.contains('python-docked'));
document.activeElement=nodes['#python-code'];let prevented=false;dialog.oncancel({preventDefault(){prevented=true}});assert(prevented);
call('closePythonWorkspace()');flush();nodes['#python-code'].disabled=true;nodes['#open-python'].onclick();
assert.equal(document.activeElement,nodes['#close-python']);
call('closePythonWorkspace()');flush();assert(!dialog.open);assert(!document.body.classList.contains('python-docked'));
console.log('Python window: modal/dock/close, preserved code/files/output, navigation and readonly mode passed');

// Render a real exam template and verify there is one editor inside one dialog.
const elements=new Map();const element=id=>{if(!elements.has(id))elements.set(id,{innerHTML:'',textContent:'',style:{}});return elements.get(id)};
const appContext=vm.createContext({document:{querySelector:element,querySelectorAll:()=>[]},window:{addEventListener(){}},bindPythonWindow(){},formatCondition:text=>text});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/boot\(\);\s*$/,''),appContext);
const callApp=code=>vm.runInContext(code,appContext);
callApp("examData={exam:{id:1,remaining:0,closed:true},answers:[{pool:1,task_id:1,title:'Test',body:'Condition',kind:'code',text:'print(2)',stdin:'',program_output:'2'}],files:[]};current=1;renderExam()");
const html=element('#root').innerHTML;
assert.equal((html.match(/id="python-code"/g)||[]).length,1);assert.equal((html.match(/<dialog id="python-window"/g)||[]).length,1);
assert(html.includes('id="open-python"'));assert(html.includes('id="python-code" class="code" disabled'));
if(process.env.EGE_JS_TEST_HTML==='1'){
 const outputPath=path.join(__dirname,'../.pytest_cache/python-window.html');
 fs.mkdirSync(path.dirname(outputPath),{recursive:true});fs.writeFileSync(outputPath,html);
}
