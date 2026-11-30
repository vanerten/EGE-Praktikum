// Served with CSP: only the bundled runtime may be loaded. /api and external
// network requests, nested workers, frames and forms are denied by the browser.
const runtimeURL=new URL('/vendor/pyodide/',self.location.href).href;
self.onmessage=async event=>{
    const {code,stdin,files}=event.data;
    let stdout='',stderr='',total=0;
    const send=self.postMessage.bind(self);
    try{
        const {loadPyodide}=await import(runtimeURL+'pyodide.mjs');
        const py=await loadPyodide({indexURL:runtimeURL,stdout:()=>{},stderr:()=>{}});
        const outDecoder=new TextDecoder(),errDecoder=new TextDecoder();
        function write(buffer,isError){
            total+=buffer.length;if(total>200000)throw Error('Вывод превышает 200 КБ');
            const text=(isError?errDecoder:outDecoder).decode(buffer,{stream:true});
            if(isError)stderr+=text;else stdout+=text;
            return buffer.length;
        }
        py.setStdout({write:buffer=>write(buffer,false)});
        py.setStderr({write:buffer=>write(buffer,true)});
        const lines=String(stdin).replace(/\r\n?/g,'\n').split('\n');
        if(lines[lines.length-1]==='')lines.pop();let line=0;
        py.setStdin({stdin:()=>line<lines.length?lines[line++]:null});
        py.FS.mkdirTree('/work');py.FS.chdir('/work');
        for(const file of files){
            if(!file.name||file.name.includes('/')||file.name.includes('\\')||file.name==='.'||file.name==='..')throw Error('Недопустимое имя файла');
            py.FS.writeFile('/work/'+file.name,new Uint8Array(file.bytes));
        }
        send({type:'running'});
        await py.runPythonAsync(code,{filename:'ege-solution.py'});
        py.runPython('import sys; sys.stdout.flush(); sys.stderr.flush()');
        stdout+=outDecoder.decode();stderr+=errDecoder.decode();
        send({type:'done',ok:true,stdout,stderr});
    }catch(error){send({type:'done',ok:false,stdout,stderr,error:String(error).slice(0,12000)})}
};
