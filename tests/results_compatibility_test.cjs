const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=(async()=>{
 const target={innerHTML:'',querySelectorAll:()=>[],prepend(){}};
 const context=vm.createContext({document:{querySelector:()=>target,createElement:()=>({dataset:{}})},window:{addEventListener(){}},formatCondition:text=>text});
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/teacher-lists.js'),'utf8'),context);
 vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8').replace(/boot\(\);\s*$/,''),context);
 const answer={pool:1,title:'Test',body:'Condition',text:'2',score:1,expected:'2',check_result:'correct'};
 let response={answers:[answer],files:[]};context.getResponse=()=>response;
 vm.runInContext('api=async()=>getResponse()',context);
 await vm.runInContext('showResults(15)',context);
 assert(target.innerHTML.includes('Сервер не передал расчёт баллов'));
 assert(target.innerHTML.includes('<pre>2</pre>'));
 assert(!target.innerHTML.includes('undefined'));
 response={...response,scoring:{primary:1,maximum:29,test:7,pending:0},answers:[{...answer,awarded_score:1,max_score:1,score_source:'auto'}]};
 await vm.runInContext('showResults(15)',context);
 assert(target.innerHTML.includes('Первичные баллы: 1/29'));
 assert(target.innerHTML.includes('Итоговые баллы: 7'));
 return true;
})();
