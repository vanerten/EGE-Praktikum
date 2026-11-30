// Each run has its own worker, virtual filesystem, and restricted response CSP.
let pythonRun=null;
function pythonErrorLine(error){
    let line=null;
    for(const frame of error.matchAll(/^\s*File "ege-solution\.py", line ([1-9]\d*)\b/gm)){
        line=Number(frame[1]);
    }
    return line;
}
function stopPython(message='Выполнение остановлено'){
    if(!pythonRun)return;
    const run=pythonRun;pythonRun=null;clearTimeout(run.timeout);run.worker.terminate();
    run.reject(Error(message));
}
function executePython(code,stdin,files,onStatus){
    stopPython();
    return new Promise((resolve,reject)=>{
        const worker=new Worker('/sandbox/python-worker.mjs',{type:'module'});
        const run={worker,resolve,reject,timeout:null};pythonRun=run;
        run.timeout=setTimeout(()=>stopPython('Python не загрузился за 60 секунд'),60000);
        onStatus('Загрузка локального Python…');
        worker.onmessage=event=>{
            if(pythonRun!==run)return;
            const data=event.data;
            if(data.type==='running'&&!run.started){
                run.started=true;
                clearTimeout(run.timeout);run.timeout=setTimeout(()=>stopPython('Превышено время выполнения: 10 секунд'),10000);
                onStatus('Программа выполняется…');
            }
            if(data.type==='done'){
                pythonRun=null;clearTimeout(run.timeout);worker.terminate();
                resolve({ok:data.ok===true,stdout:String(data.stdout||'').slice(0,200000),stderr:String(data.stderr||'').slice(0,200000),error:String(data.error||'').slice(0,12000)});
            }
        };
        worker.onerror=event=>{event.preventDefault();if(pythonRun===run)stopPython(event.message||'Ошибка загрузки Python')};
        worker.postMessage({code,stdin,files});
    });
}
