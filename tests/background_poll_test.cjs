const fs=require('node:fs'),vm=require('node:vm'),path=require('node:path'),assert=require('node:assert/strict');
module.exports=(async()=>{
 let now=0,hidden=false,online=true;const listeners={};
 const context=vm.createContext({Date:{now:()=>now},navigator:{get onLine(){return online}},document:{get hidden(){return hidden},addEventListener:(name,fn)=>listeners[name]=fn},window:{addEventListener:(name,fn)=>listeners[name]=fn},setInterval(){return 1},clearInterval(){}});
 const source=path.join(__dirname,'../static/background.js');
 assert(fs.existsSync(source),'Background scheduler is missing');
 vm.runInContext(fs.readFileSync(source,'utf8'),context);
 const call=code=>vm.runInContext(code,context);
 let reads=0,writes=0;context.read=async()=>{reads++};context.write=async()=>{writes++};
 call("startBackgroundJob('heartbeat',read,15000,()=>true);startBackgroundJob('drafts',write,5000,()=>true,{visibleOnly:false})");
 hidden=true;now=15000;await call("runBackgroundJob('heartbeat')");await call("runBackgroundJob('drafts')");assert.equal(reads,0);assert.equal(writes,1);
 online=false;now=30000;await call("runBackgroundJob('drafts')");assert.equal(writes,1);
 online=true;hidden=false;call('backgroundNetworkFailure()');assert.equal(call('backgroundRetrySeconds()'),5);
 now+=5000;call('backgroundNetworkFailure()');assert.equal(call('backgroundRetrySeconds()'),10);
 now+=10000;call('backgroundNetworkFailure()');assert.equal(call('backgroundRetrySeconds()'),20);
 for(let i=0;i<8;i++){now+=60000;call('backgroundNetworkFailure()')};assert.equal(call('backgroundRetrySeconds()'),60);
 call('backgroundNetworkSuccess()');assert.equal(call('backgroundRetrySeconds()'),0);
 // A slow monitor request cannot overlap another request for the same panel.
 let finish,slowCalls=0;context.slow=()=>{slowCalls++;return new Promise(resolve=>finish=resolve)};call("startBackgroundJob('monitor',slow,5000,()=>true)");
 const pending=call("runBackgroundJob('monitor',{force:true})");await Promise.resolve();await Promise.resolve();
 const second=call("runBackgroundJob('monitor',{force:true})");finish();await Promise.all([pending,second]);assert.equal(slowCalls,1);
 call("stopBackgroundJob('monitor')");
 // Returning to a tab must synchronize state before attempting queued writes.
 const order=[];context.sync=async()=>{order.push('state');call('backgroundNetworkSuccess()')};context.send=async()=>{order.push('draft')};
 call("startBackgroundJob('heartbeat',sync,15000,()=>true);startBackgroundJob('drafts',send,5000,()=>true,{visibleOnly:false})");
 await call('resumeBackgroundJobs()');assert.deepEqual(order,['state','draft']);
 const failedOrder=[];context.failedSync=async()=>{failedOrder.push('state');call('backgroundNetworkFailure()');throw Error('offline')};context.failedSend=async()=>failedOrder.push('draft');call("startBackgroundJob('heartbeat',failedSync,15000,()=>true);startBackgroundJob('drafts',failedSend,5000,()=>true,{visibleOnly:false})");await call('resumeBackgroundJobs()');assert.deepEqual(failedOrder,['state']);
 let errors=0;context.denied=async()=>{errors++;const error=Error('expired');error.status=401;throw error};call("startBackgroundJob('home',denied,10000,()=>true)");
 await call("runBackgroundJob('home',{force:true})");now+=60000;await call("runBackgroundJob('home')");assert.equal(errors,1);
 console.log('Background polling: hidden reads, critical writes, backoff, single-flight, state-first resume and auth pause passed');
})();
