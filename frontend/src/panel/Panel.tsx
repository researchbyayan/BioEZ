import {useEffect,useRef,useState} from 'react';
import {AnswerBlocks,Markdown} from '../Blocks';
import {Wordmark} from '../Wordmark';
import {Logo} from '../Logo';
import type {Block} from '../types';

const BRIDGE='http://127.0.0.1:47824';
// eslint-disable-next-line @typescript-eslint/no-explicit-any
declare const chrome:any;

interface ThreadItem {id:string;kind:'screenshot'|'followup'|'error';title:string;image?:string;question?:string;error?:string;at:number}
interface Result {status:'waiting'|'thinking'|'done'|'error';blocks:Block[];question?:string;error?:string;message?:string;draft?:string;follow_ups?:string[]}

export function Panel(){
  const [thread,setThread]=useState<ThreadItem[]>([]);
  const [results,setResults]=useState<Record<string,Result>>({});
  const [online,setOnline]=useState<boolean|null>(null);
  const [notice,setNotice]=useState('');
  const [text,setText]=useState('');
  const [settings,setSettings]=useState(false);
  const [instruction,setInstruction]=useState('');
  const [saved,setSaved]=useState('');
  useEffect(()=>{void chrome.storage.sync.get('instruction').then((r:{instruction?:unknown})=>setInstruction(String(r.instruction||'')));},[]);
  const [working,setWorking]=useState(false);
  const end=useRef<HTMLDivElement>(null);
  const box=useRef<HTMLTextAreaElement>(null);
  const [composerOpen,setComposerOpen]=useState(false);

  // The thread lives in the extension's session storage, so the toolbar button and the panel share it.
  useEffect(()=>{
    void chrome.storage.session.get('thread').then(({thread=[]}:{thread?:ThreadItem[]})=>setThread(thread));
    const changed=(changes:Record<string,{newValue?:unknown}>,area:string)=>{if(area==='session'&&changes.thread)setThread((changes.thread.newValue as ThreadItem[])||[]);};
    chrome.storage.onChanged.addListener(changed);
    return ()=>chrome.storage.onChanged.removeListener(changed);
  },[]);

  // Is the BioEZ app open?
  useEffect(()=>{
    const check=()=>fetch(`${BRIDGE}/ping`).then(r=>r.json()).then(b=>setOnline(b.app==='bioez'),()=>setOnline(false));
    void check();const timer=setInterval(check,5000);return ()=>clearInterval(timer);
  },[]);

  // Read each unfinished answer until it is done.
  const pending=thread.filter(item=>item.kind!=='error'&&!['done','error'].includes(results[item.id]?.status??'')).map(item=>item.id).join(',');
  useEffect(()=>{
    if(!pending)return;
    let stop=false;
    const read=async()=>{
      for(const id of pending.split(',')){
        try{
          const res=await fetch(`${BRIDGE}/result?id=${encodeURIComponent(id)}`,{method:'POST'});
          if(res.status===404){setResults(r=>({...r,[id]:{status:'error',blocks:[],error:'BioEZ was closed before it answered. Ask again.'}}));continue;}
          if(res.ok){const body=await res.json() as Result;if(!stop)setResults(r=>({...r,[id]:body}));}
        }catch{/* the app is closed; keep trying */}
      }
    };
    void read();const timer=setInterval(read,700);
    return ()=>{stop=true;clearInterval(timer);};
  },[pending]);

  useEffect(()=>{end.current?.scrollIntoView({block:'end'});},[thread.length,results]);

  // Panel buttons capture the active tab. Outside the toolbar click, that needs the "all sites" permission, asked once.
  async function solve(area:boolean,instruction=''){
    setNotice('');
    const granted=await chrome.permissions.request({origins:['<all_urls>']}).catch(()=>false);
    if(!granted){setNotice('To send a page from here, allow BioEZ to read the page you are on. Or click the BioEZ button in the toolbar.');return;}
    setWorking(true);
    const reply=await chrome.runtime.sendMessage({type:'solve',area,instruction}).catch((e:Error)=>({error:e.message}));
    setWorking(false);
    if(reply?.error){setNotice(reply.error);if(instruction)setText(instruction);}
  }

  const lastDone=[...thread].reverse().find(item=>results[item.id]?.status==='done');
  async function ask(question:string){
    const q=question.trim();if(!q)return;
    setNotice('');setText('');
    if(!lastDone){await solve(false,q);return;} // the first question goes with a screenshot of the page
    try{
      const res=await fetch(`${BRIDGE}/ask`,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({text:q,after:lastDone.id})});
      const body=await res.json();
      if(!res.ok)throw new Error(body.error||`BioEZ answered ${res.status}.`);
      const {thread:current=[]}=await chrome.storage.session.get('thread');
      await chrome.storage.session.set({thread:[...current,{id:body.id,kind:'followup',title:'',question:q,at:Date.now()}].slice(-20)});
    }catch(e){setText(q);setNotice(e instanceof TypeError?'Open the BioEZ app first.':(e as Error).message);}
  }
  const stop=()=>{for(const item of thread)if(item.kind!=='error'&&!['done','error'].includes(results[item.id]?.status??'waiting'))void fetch(`${BRIDGE}/cancel?id=${encodeURIComponent(item.id)}`,{method:'POST'}).catch(()=>{});};
  const busy=thread.some(item=>item.kind!=='error'&&!['done','error'].includes(results[item.id]?.status??'waiting'));

  // Like the app's chatbox: it folds into a slim bar while an answer is on screen and you are not typing.
  const compact=thread.length>0&&!composerOpen&&!text.trim();
  return <div className="panel app-shell">
    <div className="ambient panel-ambient" aria-hidden="true"/>
    <header className="panel-head">
      <div className="brand panel-brand"><Logo mini/><Wordmark/></div>
      <span className={'panel-status '+(online?'on':online===false?'off':'')} title={online?'BioEZ is open':'BioEZ is not open'}><i/>{online?'Connected':online===false?'Open BioEZ':'…'}</span>
      {thread.length>0&&<button type="button" className="panel-icon" aria-label="New conversation" title="New conversation" onClick={()=>{void chrome.storage.session.set({thread:[]});setResults({});}}><i className="fas fa-plus" aria-hidden="true"/></button>}
      <button type="button" className="panel-icon" aria-label="Settings" title="Settings" onClick={()=>setSettings(v=>!v)}><i className="fas fa-cog" aria-hidden="true"/></button>
    </header>
    {settings?<section className="panel-settings">
      <h1>Settings</h1>
      <label htmlFor="panel-instruction">What BioEZ should do with a screenshot</label>
      <textarea id="panel-instruction" rows={4} value={instruction} placeholder="Explain the biology questions in this screenshot. Answer each one, say why the answer is right, and point out the key idea." onChange={e=>{setInstruction(e.target.value);setSaved('');}}/>
      <p className="panel-hint">Leave empty for the default.</p>
      <div className="panel-settings-actions">
        <button type="button" className="panel-tool" onClick={async()=>{await chrome.storage.sync.set({instruction:instruction.trim()});setSaved('Saved.');}}>Save</button>
        <button type="button" className="panel-tool" onClick={()=>setSettings(false)}>Done</button>
        {saved&&<span className="panel-hint">{saved}</span>}
      </div>
      <h2>Shortcuts</h2>
      <ul className="panel-hint">
        <li>Solve the page: the toolbar button or Alt+Shift+B</li>
        <li>Select an area: Alt+Shift+X, or right-click on the page</li>
      </ul>
      <p className="panel-hint">{online?'Connected to the BioEZ app.':'The BioEZ app must be open on this computer.'}</p>
    </section>:<>
    <main className="panel-thread">
      {thread.length===0&&<div className="panel-empty">
        <h1>What should I solve?</h1>
        <p>BioEZ reads the page you're on and explains the biology, with clear reasoning, diagrams and the key ideas behind each answer.</p>
        {online===false&&<p className="panel-warn">Open the BioEZ app on this computer first.</p>}
        <div className="suggestions panel-chips">
          <button type="button" disabled={working} onClick={()=>void solve(false)}><i className="fas fa-camera" aria-hidden="true"/> Solve the questions on this page</button>
          <button type="button" disabled={working} onClick={()=>void solve(true)}><i className="fas fa-crop-alt" aria-hidden="true"/> Select one question to solve</button>
        </div>
      </div>}
      {thread.map(item=>{
        const result=results[item.id];
        return <section key={item.id} className="panel-item">
          <div className="message user">
            {item.kind==='followup'?<div className="user-text">{item.question}</div>
              :item.question?<div className="user-text">{item.question}</div>:null}
            {item.kind==='screenshot'&&item.image&&<img className="panel-shot" src={item.image} alt={`Screenshot of ${item.title}`} title={item.title}/>}
            {item.kind==='error'&&<div className="user-text">{item.title}</div>}
          </div>
          <div className="message assistant">
            {item.kind==='error'?<p role="alert" className="notice error">{item.error}</p>
              :result?.status==='error'?<p role="alert" className="notice error">{result.error||'BioEZ could not answer. Open the app to see why.'}</p>
              :result&&result.blocks.length>0?<>
                <AnswerBlocks blocks={result.blocks} onChoice={choice=>void ask(choice)}/>
                {result.status==='done'&&(result.follow_ups?.length??0)>0&&item.id===lastDone?.id&&<div className="suggestions panel-followups">{result.follow_ups!.map(q=><button type="button" key={q} onClick={()=>void ask(q)}>{q}</button>)}</div>}
              </>
              :result?.draft?<Markdown text={result.draft}/>
              :<p className="panel-thinking"><span className="panel-dot"/>{result?.message||'Reading the page…'}</p>}
          </div>
        </section>;
      })}
      <div ref={end}/>
    </main>
    <div className={'composer-area panel-composer-area'+(compact?' composer-compact':'')} onPointerEnter={()=>setComposerOpen(true)} onPointerLeave={()=>{if(document.activeElement!==box.current)setComposerOpen(false);}}>
      {notice&&<p className="notice error" role="status">{notice}</p>}
      <form className="composer" onClick={event=>{if(!(event.target as HTMLElement).closest('button'))box.current?.focus();}} onSubmit={event=>{event.preventDefault();void ask(text);}}>
        <textarea ref={box} aria-label="Ask a follow-up" rows={1} placeholder={lastDone?'Ask about this answer':'Ask about this page'} value={text} onChange={event=>setText(event.target.value)}
          onFocus={()=>setComposerOpen(true)} onBlur={()=>setComposerOpen(false)}
          onKeyDown={event=>{if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();void ask(text);}}} disabled={busy}/>
        <div className="composer-footer">
          <div className="composer-tools">
            <button type="button" className="panel-tool" aria-label="Solve this page" title="Solve this page (Alt+Shift+B)" disabled={working} onClick={()=>void solve(false)}><i className="fas fa-camera" aria-hidden="true"/><span>Solve page</span></button>
            <button type="button" className="panel-tool" aria-label="Select area" title="Select one question (Alt+Shift+X)" disabled={working} onClick={()=>void solve(true)}><i className="fas fa-crop-alt" aria-hidden="true"/><span>Select area</span></button>
          </div>
          {busy?<button type="button" className="send-button panel-stop" aria-label="Stop" title="Stop" onClick={stop}><i className="fas fa-stop" aria-hidden="true"/></button>
            :<button type="submit" className="send-button" aria-label="Send" disabled={!text.trim()}><i className="fas fa-arrow-up" aria-hidden="true"/></button>}
        </div>
      </form>
    </div>
    </>}
  </div>;
}
