// Each run has its own worker, virtual filesystem, and restricted response CSP.
let pythonRun=null;
function pythonErrorLine(error){
    let line=null;
    for(const frame of error.matchAll(/^  File "ege-solution\.py", line ([1-9]\d*)\b/gm)){
        line=Number(frame[1]);
    }
    return line;
}
function pythonDiagnostic(error,lineCount){
    // Only the final traceback belongs to the active exception. Its message can span lines.
    const parts=error.split(/^(?:PythonError: )?Traceback \(most recent call last\):\r?\n/m);
    // A second header without Python's chain separator can be quoted in the message.
    let index=parts.length>1?1:0;
    const chain=/(?:^|\n)(?:During handling of the above exception, another exception occurred|The above exception was the direct cause of the following exception):\s*$/;
    while(index+1<parts.length&&chain.test(parts[index]))index++;
    const trace=parts[index];
    const reason=/^[\p{L}_][\p{L}\d_.]*(?::[^\n]*)?$/mu.exec(trace);
    if(!reason)return {line:null,summary:'Ошибка выполнения. Разверните вывод.'};
    const frames=trace.slice(0,reason.index);
    // At the Worker limit or with ambiguous headers, keep the reason but omit the jump.
    const line=index>0&&index===parts.length-1&&error.length<12000?pythonErrorLine(frames):null;
    const last=Array.from(frames.matchAll(/^  File "([^"]+)", line \d+/gm)).pop();
    const prefix=line&&last?.[1]!=='ege-solution.py'?'В модуле · ':'';
    const text=reason[0].trim();
    return {line:line<=lineCount?line:null,summary:prefix+(text.length>140?text.slice(0,139)+'…':text)};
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
