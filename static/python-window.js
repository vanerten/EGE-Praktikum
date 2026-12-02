let pythonWindowOpen=false,pythonWindowDocked=false;
function closePythonWorkspace(){
    pythonWindowOpen=false;
    const dialog=document.querySelector('#python-window');
    if(dialog?.open)dialog.close();
    document.body.classList.remove('python-docked');
    document.querySelector('#open-python')?.setAttribute('aria-expanded','false');
}
function bindPythonWindow(){
    const dialog=document.querySelector('#python-window'),opener=document.querySelector('#open-python');
    const pin=document.querySelector('#dock-python'),close=document.querySelector('#close-python');
    const code=document.querySelector('#python-code');
    const expandOutput=document.querySelector('#expand-python-output');
    const errorLocation=document.querySelector('#jump-python-error');
    if(expandOutput)expandOutput.onclick=()=>{
        const expanded=dialog.classList.toggle('output-expanded');
        expandOutput.setAttribute('aria-expanded',String(expanded));
        expandOutput.textContent=expanded?'Свернуть вывод':'Развернуть вывод';
    };
    if(errorLocation)errorLocation.onclick=()=>selectPythonLine(code,Number(errorLocation.dataset.line));
    function show(focus=true){
        pythonWindowOpen=true;
        // Reuse the same DOM: code selection, input files and running output survive docking.
        if(dialog.open)dialog.close();
        dialog.classList.toggle('docked',pythonWindowDocked);
        document.body.classList.toggle('python-docked',pythonWindowDocked);
        pin.textContent=pythonWindowDocked?'↗ Развернуть редактор':'⇥ Закрепить справа';
        pin.setAttribute('aria-pressed',String(pythonWindowDocked));
        dialog.setAttribute('aria-modal',String(!pythonWindowDocked));
        opener.setAttribute('aria-expanded','true');
        if(pythonWindowDocked)dialog.show();else dialog.showModal();
        if(focus)(code.disabled?close:code).focus({preventScroll:true});
    }
    opener.onclick=()=>show();
    close.onclick=closePythonWorkspace;
    pin.onclick=()=>{pythonWindowDocked=!pythonWindowDocked;show(false);pin.focus({preventScroll:true})};
    dialog.onclose=()=>{
        if(document.querySelector('#python-window')!==dialog||dialog.open)return;
        pythonWindowOpen=false;document.body.classList.remove('python-docked');opener.setAttribute('aria-expanded','false');
    };
    dialog.oncancel=event=>{
        // In the editor Escape+Tab still allows keyboard users to leave the textarea.
        if(document.activeElement===code)event.preventDefault();
    };
    document.body.classList.toggle('python-docked',pythonWindowOpen&&pythonWindowDocked);
    if(pythonWindowOpen)show(false);
}

function showPythonErrorLocation(line=null){
    const button=document.querySelector('#jump-python-error');
    if(!button)return;
    button.hidden=line===null;
    button.dataset.line=line??'';
    if(line!==null)button.textContent='К строке '+line;
}
