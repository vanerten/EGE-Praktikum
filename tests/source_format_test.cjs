const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const context=vm.createContext({katex:require('../static/vendor/katex/katex.min.js')});
vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/condition-format.js'),'utf8'),context);
function render(value){context.source=value;return vm.runInContext('formatCondition(source)',context)}
const math=render('Индекс \\(a_{0}+2^{10}\\)');
assert(math.includes('katex')&&math.includes('<msub>')&&math.includes('<msup>'));
const table=render('<table><tr><td colspan="2">42</td></tr></table>');
assert.equal(table,'<table><tr><td colspan="2">42</td></tr></table>');
const hostile=render('<img src="https://evil.test/x" onerror="alert(1)"><table onclick="alert(1)"><tr><td style="color:red">X</td></tr></table>');
assert(!hostile.includes('<img')&&!hostile.includes('<table onclick')&&!hostile.includes('<td style'));
assert(!render('\\(\\includegraphics{https://evil.test/x}\\)').includes('<img'));
assert(!render('\\(\\href{javascript:alert(1)}{X}\\)').includes('<a '));
console.log('Imported conditions: local math, tables and blocked active content passed');
