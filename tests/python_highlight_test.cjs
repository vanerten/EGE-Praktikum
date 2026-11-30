const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
const context=vm.createContext({});vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/python-editor.js'),'utf8'),context);
const highlight=text=>{context.source=text;return vm.runInContext('pythonHighlight(source)',context)};
function plain(html){return html.replace(/<span class="py-[a-z]+">|<\/span>/g,'').replace(/&quot;/g,'"').replace(/&#39;/g,"'").replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&amp;/g,'&')}
for(const source of ['from itertools import product\nprint(42) # comment','s = "<script>alert(1)</script>"',"s = '''multi\nline'''\n# tail",'s="unfinished','\tprint("& < >")\n'])assert.equal(plain(highlight(source)),source);
const html=highlight('if x == 42:\n    print("text") # note');
for(const cls of ['py-keyword','py-number','py-builtin','py-string','py-comment'])assert(html.includes(cls));
assert(!highlight('"<script>"').includes('<script>'));
console.log('Python highlighting: text preserved, token classes and escaped HTML OK');
