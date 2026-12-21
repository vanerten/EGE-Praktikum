// Optional reads pause in hidden pages; pending writes remain eligible.
const backgroundJobs=new Map();
let backgroundFailures=0,backgroundRetryAt=0,backgroundResuming=null;
function backgroundOnline(){return typeof navigator==='undefined'||navigator.onLine!==false}
function backgroundAllowsAttempt(){return backgroundOnline()&&Date.now()>=backgroundRetryAt}
function backgroundRetrySeconds(){return Math.max(0,Math.ceil((backgroundRetryAt-Date.now())/1000))}
function backgroundNetworkFailure(){backgroundFailures=Math.min(backgroundFailures+1,5);backgroundRetryAt=Date.now()+Math.min(60000,5000*2**(backgroundFailures-1))}
function backgroundNetworkSuccess(){backgroundFailures=0;backgroundRetryAt=0}
function backgroundShowStatus(){
 const target=document.querySelector?.('#session-monitor-connection');if(!target)return;
 const updated=document.querySelector('#session-monitor')?.dataset.updatedAt;
 const stamp=updated?' Последнее обновление: '+new Date(Number(updated)).toLocaleTimeString('ru')+'.':'';
 let text;
 if(document.hidden||typeof teacherSection==='undefined'||teacherSection!=='works'||!document.querySelector('#exam-sessions-section')?.open)text='Автоматическое обновление приостановлено.';
 else if(backgroundJobs.get('monitor')?.paused)text='Обновление остановлено. Проверьте вход и обновите страницу.';
 else if(!backgroundOnline())text='Нет сети. Показаны последние полученные данные.';
 else if(backgroundRetrySeconds())text='Нет ответа сервера. Повторная попытка через '+backgroundRetrySeconds()+' с.';
 else if(document.querySelector('#session-monitor')?.dataset.stale)text='Не удалось обновить монитор. Данные могут устареть.';
 else if(typeof toolsConnected==='boolean'&&!toolsConnected)text='Связь проверяется. Показаны последние полученные данные.';
 else text='Автоматическое обновление включено.';
 if(target.textContent!==text+stamp)target.textContent=text+stamp;
}
function startBackgroundJob(name,callback,interval,active,options={}){
 backgroundJobs.set(name,{callback,interval,active,visibleOnly:options.visibleOnly!==false,nextAt:Date.now()+interval,busy:false,paused:false,promise:null});
}
function stopBackgroundJob(name){backgroundJobs.delete(name)}
function runBackgroundJob(name,options={}){
 const job=backgroundJobs.get(name);
 if(!job||!job.active()||!backgroundOnline()||(job.visibleOnly&&document.hidden))return Promise.resolve();
 if(job.busy)return job.promise;
 if(!options.force&&(job.paused||Date.now()<job.nextAt||!backgroundAllowsAttempt()))return Promise.resolve();
 job.busy=true;job.paused=false;
 job.promise=Promise.resolve().then(()=>job.callback({resumed:!!options.resumed})).catch(error=>{
  if([401,403,404,405].includes(error?.status))job.paused=true;
 }).finally(()=>{job.busy=false;job.nextAt=Date.now()+job.interval;job.promise=null;if(typeof toolsStatus==='function')toolsStatus()});
 return job.promise;
}
function resumeBackgroundJobs(){
 if(backgroundResuming||document.hidden||!backgroundOnline())return backgroundResuming||Promise.resolve();
 // Read the current deadline/closed state before flushing any delayed answers.
 backgroundRetryAt=0;
 backgroundResuming=(async()=>{
  for(const name of ['heartbeat','home','monitor'])await runBackgroundJob(name,{force:true,resumed:true});
  if(backgroundAllowsAttempt())await runBackgroundJob('drafts',{force:true,resumed:true});
 })().finally(()=>{backgroundResuming=null});
 return backgroundResuming;
}
setInterval(()=>{
 if(backgroundResuming)return;
 for(const name of backgroundJobs.keys())runBackgroundJob(name);
 backgroundShowStatus();
 if(typeof toolsStatus==='function'&&typeof toolsConnected==='boolean'&&!toolsConnected)toolsStatus();
},1000);
document.addEventListener?.('visibilitychange',()=>{if(!document.hidden)resumeBackgroundJobs()});
window.addEventListener('online',()=>resumeBackgroundJobs());
window.addEventListener('offline',()=>{if(typeof toolsConnection==='function')toolsConnection(false)});
