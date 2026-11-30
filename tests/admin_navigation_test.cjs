// Optional frontend checks: Node.js 18+, no npm dependencies.
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),assert=require('node:assert/strict');
function element(dataset={}){return {querySelectorAll:()=>[],querySelector:()=>element(),dataset,hidden:true,attributes:{},tabIndex:0,setAttribute(name,value){this.attributes[name]=value},focus(){this.focused=true}}}
const tabs=['settings','students','works','variants'].map(adminTab=>element({adminTab}));
const panels=['settings','students','works','variants'].map(adminSection=>element({adminSection}));
const variants=['bank','fixed','linked'].map(variantTab=>element({variantTab}));
const variantPanels=['bank','fixed','linked'].map(variantPanel=>element({variantPanel}));
const root={innerHTML:'existing forms'},draft={value:'Несохранённое условие'};
const selectors={'[data-admin-tab]':tabs,'[data-admin-section]':panels,'[data-variant-tab]':variants,'[data-variant-panel]':variantPanels};
const context=vm.createContext({setInterval:()=>1,clearInterval(){},document:{querySelector:selector=>selector==='#root'?root:element(),querySelectorAll:selector=>selectors[selector]||[]},window:{addEventListener(){}}});
const source=fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8');
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/background.js'),'utf8'),context);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/teacher-lists.js'),'utf8'),context);
vm.runInContext(source.replace(/boot\(\);\s*$/,''),context);
vm.runInContext('bindTeacherNavigation()',context);
function active(names,nodes){return nodes.filter(node=>!node.hidden).map(node=>node.dataset[names])}
assert.deepEqual(active('adminSection',panels),['works']);
assert.equal(tabs[2].attributes['aria-selected'],'true');
tabs[3].onclick();assert.deepEqual(active('adminSection',panels),['variants']);
assert.deepEqual(active('variantPanel',variantPanels),['bank']);
variants[1].onclick();assert.deepEqual(active('variantPanel',variantPanels),['fixed']);
tabs[0].onclick();assert.deepEqual(active('adminSection',panels),['settings']);
tabs[3].onclick();assert.deepEqual(active('variantPanel',variantPanels),['fixed']);
assert.equal(root.innerHTML,'existing forms');assert.equal(draft.value,'Несохранённое условие');
let prevented=false;
tabs[3].onkeydown({key:'ArrowRight',preventDefault(){prevented=true}});
assert(prevented);assert.deepEqual(active('adminSection',panels),['settings']);assert(tabs[0].focused);
tabs[0].onkeydown({key:'End',preventDefault(){}});assert.deepEqual(active('adminSection',panels),['variants']);
variants[1].onkeydown({key:'ArrowRight',preventDefault(){}});assert.deepEqual(active('variantPanel',variantPanels),['linked']);
variants[2].onkeydown({key:'Home',preventDefault(){}});assert.deepEqual(active('variantPanel',variantPanels),['bank']);
for(const nodes of [tabs,variants])assert.equal(nodes.filter(n=>n.tabIndex===0).length,1);
tabs[3].onkeydown({key:'ArrowLeft',altKey:true,preventDefault(){throw Error('Browser shortcut should remain available')}});
assert.deepEqual(active('adminSection',panels),['variants']);
vm.runInContext('bindTeacherNavigation()',context);assert.deepEqual(active('adminSection',panels),['variants']);
console.log('Admin navigation: sections, nested variant tabs, selection, keyboard and form retention passed');
module.exports=(async()=>{
    context.fetch=async()=>({ok:true,json:async()=>({settings:{duration:235,registration:1,exam_open:1},tasks:[],files:[],exams:[]})});
    await vm.runInContext('captureTeacherPanels=()=>[];teacherPageData=async()=>({settings:{duration:235,registration:1,exam_open:1},tasks:[],files:[],exams:[]});finishTeacherPage=()=>{};loadActiveTeacherSection=async()=>{};renderAnalyticsControls=async()=>{};renderExamSessions=async()=>{};renderStudents=async()=>{};renderLinkedGroups=async()=>{};renderFixedVariants=async()=>{};bindConditionEditor=()=>{};setupPracticePicker=()=>{};bindUntimed=()=>{};teacher()',context);
    assert.equal((root.innerHTML.match(/data-admin-section="/g)||[]).length,4);
    assert.equal((root.innerHTML.match(/data-variant-panel="/g)||[]).length,3);
    for(const name of ['settings','students','works','variants'])assert(root.innerHTML.includes('id="admin-panel-'+name+'"'));
    const variantMarkup=root.innerHTML.slice(root.innerHTML.indexOf('id="admin-panel-variants"'));
    for(const name of ['bank','fixed','linked'])assert(variantMarkup.includes('id="variant-panel-'+name+'"'));
    if(process.env.EGE_JS_TEST_HTML==='1'){
        const output=path.join(__dirname,'../.pytest_cache/admin-navigation.html');
        fs.mkdirSync(path.dirname(output),{recursive:true});fs.writeFileSync(output,root.innerHTML);
    }
    console.log('Teacher template: four sections and three variant panels rendered');
})();
