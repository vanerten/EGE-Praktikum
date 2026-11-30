const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const messages=[];const context=vm.createContext({notice:value=>messages.push(value)});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/settings.js'),'utf8'),context);
vm.runInContext("var work={id:1,mode:'exam',closed:false,remaining:61,tools:{warning_minutes:[1]}};warnExamTime(work);work.remaining=60;warnExamTime(work);work.remaining=59;warnExamTime(work)",context);
assert.equal(messages.length,1);assert(messages[0].includes('1 мин.'));
vm.runInContext("warnExamTime({...work,id:2,mode:'training',remaining:61});warnExamTime({...work,id:2,mode:'training',remaining:60});warnExamTime({...work,id:3,closed:true,remaining:61});warnExamTime({...work,id:3,closed:true,remaining:60})",context);
assert.equal(messages.length,1);
console.log('Time warnings: threshold, single notification and training/closed exclusion passed');
