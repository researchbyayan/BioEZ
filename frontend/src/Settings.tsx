import {useEffect,useRef,useState} from 'react';
import type {Level} from './levels';
import type {Config,ConfigState,ProviderName} from './types';
import {errorMessage} from './errors';
import {modelFacts,visionWarning,type ModelFacts} from './modelFacts';
type Choice={id:string;label:string;free_tier?:boolean}&ModelFacts;
type Service='publik'|'openrouter'|'gemini'|'github'|'openai'|'anthropic'|'nvidia'|'ollama'|'compatible';
type PublikStatus={base_url:string;choice:'publik'|'own_key'|null;signed_in:boolean;used_percent:number|null;plan:string|null};
const geminiModel='gemini-3.5-flash-lite';
const githubURL='https://models.github.ai/inference';
const nvidiaURL='https://integrate.api.nvidia.com/v1';
const openrouterURL='https://openrouter.ai/api/v1';
const publikURL='https://publikhq.com/api/v1';
const publikModels:Choice[]=[{id:'publik-balanced',label:'Balanced'},{id:'publik-fast',label:'Fast'},{id:'publik-smart',label:'Smart'}];
// Fixed-endpoint services that run on the OpenAI-compatible protocol.
const hosted:Partial<Record<Service,string>>={github:githubURL,nvidia:nvidiaURL,openrouter:openrouterURL};
// A web server cannot reach an AI service on the visitor's own computer.
const onWeb=window.bioez?.platform==='web';
const onMac=(window.bioez?.platform||navigator.platform||'').toLowerCase().startsWith('darwin')||/mac/i.test(navigator.platform||'');
const computer=onMac?'this Mac':'this computer';
// A pasted key's prefix suggests which service issued it. Plain `sk-` is weak evidence: many gateways use it too.
const keyService=(value:string):Service|null=>/^(?:github_pat_|ghp_)/.test(value)?'github':/^nvapi-/.test(value)?'nvidia':/^sk-ant-/.test(value)?'anthropic':/^sk-or-/.test(value)?'openrouter':/^AIza/.test(value)?'gemini':/^sk-(?:proj-)?[A-Za-z0-9_-]{20,}$/.test(value)?'openai':null;
// A key is worth checking once it looks complete for its service.
const keyLooksComplete=(service:Service,value:string)=>{const v=value.trim();const want:Partial<Record<Service,RegExp>>={github:/^(?:github_pat_|ghp_)[A-Za-z0-9_]{20,}$/,nvidia:/^nvapi-.{30,}$/,anthropic:/^sk-ant-.{30,}$/,openrouter:/^sk-or-.{30,}$/,gemini:/^AIza.{30,}$/,openai:/^sk-.{30,}$/};return want[service]?.test(v)??v.length>=8;};
const services:Record<Service,{name:string;icon:string;blurb:string;keyHint?:string;keySource?:string;note:string}>={
  publik:{name:'Publik',icon:'fas fa-eye',blurb:'Your Publik account, no key',note:'Answers use your Publik plan. Usage is shown as a percentage of your plan.'},
  openrouter:{name:'OpenRouter',icon:'fas fa-route',blurb:'Sign in, no key to copy',keyHint:'Or paste an OpenRouter key (sk-or-…)',keySource:'openrouter.ai',note:'Sign in with your OpenRouter account and BioEZ receives a key automatically. Free models are available; paid models use your OpenRouter credits.'},
  gemini:{name:'Google Gemini',icon:'fab fa-google',blurb:'Free tier available',keyHint:'Paste your Google AI Studio key',keySource:'aistudio.google.com',note:'Flash-Lite has a free tier on eligible Free-tier projects; paid projects are billed.'},
  github:{name:'GitHub Models',icon:'fab fa-github',blurb:'Free tier with your token',keyHint:'Paste a GitHub token (github_pat_… or ghp_…)',keySource:'github.com',note:'Uses free-tier access with your own GitHub personal access token (models:read scope). Rate limits depend on your GitHub account.'},
  openai:{name:'OpenAI',icon:'fas fa-bolt',blurb:'GPT models',keyHint:'Paste your OpenAI API key (sk-…)',keySource:'platform.openai.com',note:'API usage is billed separately from a ChatGPT subscription.'},
  anthropic:{name:'Anthropic',icon:'fas fa-feather-alt',blurb:'Claude models',keyHint:'Paste your Anthropic API key (sk-ant-…)',keySource:'console.anthropic.com',note:'API usage is billed separately from a Claude subscription.'},
  nvidia:{name:'NVIDIA',icon:'fas fa-microchip',blurb:'Hosted open models',keyHint:'Paste your NVIDIA API key (nvapi-…)',keySource:'build.nvidia.com',note:'Free hosted prototyping is available through the NVIDIA Developer Program. Your account’s model access and rate limits apply.'},
  ollama:{name:'Ollama',icon:'fas fa-laptop',blurb:`Runs on ${computer}, no key`,note:'Start Ollama and download a text model first. Larger models need more memory.'},
  compatible:{name:'Custom',icon:'fas fa-plug',blurb:'OpenAI-compatible URL',keyHint:'Gateway or provider key',note:onWeb?'Any OpenAI-compatible service with a public HTTPS address. Its own billing applies.':'Any OpenAI-compatible endpoint or local gateway (LiteLLM, Routerly). Its own billing applies.'},
};
const isPublikURL=(url?:string)=>{try{return !!url&&new URL(url).hostname.endsWith('publikhq.com');}catch{return false;}};
const serviceOf=(config:Config|null):Service=>!config?'openrouter':config.provider==='compatible'?(config.endpoint===githubURL?'github':config.endpoint===nvidiaURL?'nvidia':config.endpoint===openrouterURL?'openrouter':isPublikURL(config.endpoint)?'publik':'compatible'):config.provider;
const isLoopback=(url:string)=>{try{return ['localhost','127.0.0.1','[::1]'].includes(new URL(url).hostname);}catch{return false;}};
// The model field sits at the bottom of a scrolling window, so a warning under it would open out of sight.
const showWarning=(element:HTMLElement|null)=>element?.scrollIntoView({block:'nearest'});
// Plain sentences, each with a next step, instead of raw provider text.
function friendly(error:unknown){
  const text=errorMessage(error);
  if(/\b401\b|unauthori[sz]ed/i.test(text))return 'The service didn’t accept this key (401). Check that you copied the whole key, or create a new one.';
  if(/\b403\b|forbidden|permission/i.test(text))return 'This key isn’t allowed to use that model (403). Pick another model, or check your account’s access.';
  if(/\b404\b|not found/i.test(text))return 'The service couldn’t find that model or URL (404). Refresh the list, or check the API base URL.';
  if(/\b429\b|rate.?limit|quota/i.test(text))return 'The service says you’ve hit a limit (429). Wait a minute, or pick a model with a higher limit.';
  if(/timed? ?out|timeout|aborted/i.test(text))return 'The service took too long to answer. Check your connection and try again.';
  return text;
}
const slotState=(result:ConfigState,vision:boolean):ConfigState=>vision?{...result,config:result.vision_config||null,has_key:!!result.vision_has_key,ready:!!result.vision_has_key,saved_keys:result.vision_saved_keys||{}}:result;
const modelCache=new Map<string,Choice[]>();
const modelCacheKey=(vision:boolean,service:Service,endpoint:string,authMode:'api_key'|'none')=>`${vision?'vision':'chat'}:${service}:${hosted[service]||endpoint}:${authMode}`;

function ConnectionSettings({initial,onClose,onSave,vision=false,onSwitch,publikOnly}:{publikOnly:boolean;initial:ConfigState;onClose:()=>void;onSave:(state:ConfigState)=>void;vision?:boolean;onSwitch:(vision:boolean)=>void}){
  const dialog=useRef<HTMLDialogElement>(null);
  const rootState=initial;
  initial=slotState(initial,vision);
  const active=initial.config?serviceOf(initial.config):null;
  // Publik accounts use Publik; every other account brings its own service.
  const order:Service[]=publikOnly?['publik']:['openrouter','gemini','github','nvidia','openai','anthropic',...(onWeb?[]:['ollama'] as Service[]),'compatible'];
  const [state,setState]=useState(initial);
  const [service,setService]=useState<Service>(()=>[active,vision&&rootState.config?serviceOf(rootState.config):null].find((id):id is Service=>!!id&&order.includes(id))||order[0]);
  const [key,setKey]=useState('');
  const [showKey,setShowKey]=useState(false);
  const [endpoint,setEndpoint]=useState(active==='compatible'?initial.config!.endpoint:'');
  const [authMode,setAuthMode]=useState<'api_key'|'none'>(active==='compatible'?initial.config!.auth_mode||'api_key':'api_key');
  const [model,setModel]=useState(active&&order.includes(active)?initial.config!.model:publikOnly?'publik-balanced':'auto');
  const [models,setModels]=useState<Choice[]>(()=>{const initService=[active,vision&&rootState.config?serviceOf(rootState.config):null].find((id):id is Service=>!!id&&order.includes(id))||order[0];return modelCache.get(modelCacheKey(vision,initService,active==='compatible'?initial.config!.endpoint:'',active==='compatible'?initial.config!.auth_mode||'api_key':'api_key'))||[];});
  const [freeOnly,setFreeOnly]=useState(true);
  const [manual,setManual]=useState(false);
  const [loading,setLoading]=useState(false);
  const [busy,setBusy]=useState(false);
  const [suggest,setSuggest]=useState<Service|null>(null);
  const [publik,setPublik]=useState<PublikStatus|null>(null);
  const [status,setStatus]=useState<{kind:'info'|'ok'|'error';text:string}|null>(null);
  // Every model-list request and every save gets a number; replies to older ones are ignored.
  const discoverRun=useRef(0);
  const connectRun=useRef(0);
  // The key and URL last checked for models, so one key is not checked twice.
  const checked=useRef('');
  // While a save is running, a model list may arrive but must not change the choice or the message.
  const connecting=useRef(false);
  const keyless=service==='ollama'||service==='publik'||(service==='compatible'&&authMode==='none');
  const savedKey=!keyless&&(!!state.saved_keys?.[service]||(service===active&&state.has_key));
  const canDiscover=service!=='publik'&&(keyless||savedKey||keyLooksComplete(service,key));
  const choices=service==='publik'?publikModels:service==='gemini'&&freeOnly?models.filter(m=>m.free_tier):models;
  const chosen=choices.find(m=>m.id===model),facts=modelFacts(chosen),pictureWarning=visionWarning(chosen,vision);
  useEffect(()=>{dialog.current?.showModal();return()=>dialog.current?.close();},[]);
  useEffect(()=>{if(publikOnly)void window.bioez.publikStatus?.().then(setPublik,()=>setPublik(null));},[]);
  // Any change after a successful check needs a new Save and Connect.
  useEffect(()=>{setStatus(current=>current?.kind==='ok'?null:current);},[service,endpoint,authMode,model]);

  async function discover(apiKey=key.trim(),keepStatus=false){
    if(service==='publik')return;
    if(service==='compatible'&&!endpoint)return;
    if(service==='compatible'&&authMode==='none'&&!isLoopback(endpoint)){setStatus({kind:'error',text:'No-key access is only allowed for a gateway on this computer (localhost). Add a key for remote endpoints.'});return;}
    const run=++discoverRun.current;const asked=service;checked.current=[asked,endpoint,apiKey].join(' ');
    // A model list that arrives after a successful save must not undo "Connected".
    setLoading(true);if(!connecting.current)setStatus(current=>keepStatus||current?.kind==='ok'?current:null);
    try{
      const provider=hosted[asked]?'compatible':asked;
      const result=await window.bioez.request('loadModels',{credential_slot:vision?'vision':'chat',provider:provider as 'gemini'|'ollama'|'compatible'|'openai'|'anthropic',...(hosted[asked]?{endpoint:hosted[asked]}:asked==='compatible'?{endpoint,auth_mode:authMode}:{}),...(!keyless&&apiKey?{api_key:apiKey}:{})});
      if(run!==discoverRun.current)return;
      const found=asked==='nvidia'?result.models.filter(m=>!/(embed|rerank|guard|reward|safety|qwen-image|stable-diffusion|\/flux)/i.test(m.id)):result.models;
      const cacheKey=modelCacheKey(vision,asked,endpoint,authMode);
      if(found.length)modelCache.set(cacheKey,found);
      setModels(found);
      if(connecting.current)return;
      if(!found.length){setManual(true);setStatus({kind:'info',text:'No models were listed. Type the model ID instead.'});return;}
      setManual(false);
      const pool=asked==='gemini'&&freeOnly&&found.some(m=>m.free_tier)?found.filter(m=>m.free_tier):found;
      if(model!=='auto'&&!pool.some(m=>m.id===model))setModel((vision?pool.find(m=>/vision|(?:^|[-/])vl(?:[-/]|$)|qwen3\.5/i.test(m.id))?.id:undefined)||pool.find(m=>m.id===geminiModel)?.id||(!vision?pool.find(m=>m.id==='meta/llama-3.1-8b-instruct')?.id:undefined)||pool[0].id);
    }catch(e){if(run!==discoverRun.current||connecting.current)return;const cached=modelCache.get(modelCacheKey(vision,asked,endpoint,authMode));if(!cached?.length)setManual(true);setStatus({kind:'error',text:friendly(e)});}finally{if(run===discoverRun.current)setLoading(false);}
  }
  // Load models as soon as the service can be asked: saved key or keyless mode. Also after a key is saved.
  useEffect(()=>{if(keyless||savedKey)void discover(undefined,true);},[service,authMode,savedKey]);
  // A typed URL is checked once typing pauses, not on every keystroke.
  useEffect(()=>{if(service!=='compatible'||!endpoint||!(keyless||savedKey))return;const timer=setTimeout(()=>void discover(),700);return()=>clearTimeout(timer);},[endpoint]);
  // A typed key is checked once it looks complete for its service; one that arrives in one go is checked straight away (onKey).
  useEffect(()=>{if(!key.trim()||keyless||!keyLooksComplete(service,key))return;const timer=setTimeout(()=>{if(!connecting.current&&checked.current!==[service,endpoint,key.trim()].join(' '))void discover(key.trim());},700);return()=>clearTimeout(timer);},[key,service]);

  function choose(value:Service){
    if(value===service)return;
    discoverRun.current++;
    const nextEndpoint=value==='compatible'&&active==='compatible'?initial.config!.endpoint:'';
    const nextAuthMode=value==='compatible'&&active==='compatible'?initial.config!.auth_mode||'api_key':'api_key';
    setService(value);setKey('');setShowKey(false);setModels(modelCache.get(modelCacheKey(vision,value,nextEndpoint,nextAuthMode))||[]);setManual(false);setStatus(null);setSuggest(null);setLoading(false);
    setModel(value===active?initial.config!.model:value==='ollama'?'':value==='publik'?'publik-balanced':'auto');
    setEndpoint(nextEndpoint);
    setAuthMode(nextAuthMode);
  }
  function onKey(value:string){
    // A key that arrives in one go (paste, autofill) is complete; one typed letter by letter is checked once it matches its format, or on blur.
    if(value.trim().length>=8&&value.length-key.length>1)setTimeout(()=>void discover(value.trim()),0);
    setKey(value);if(status?.kind==='ok')setStatus(null);
    // Only suggest a switch, never on Custom.
    const detected=keyService(value.trim());
    setSuggest(detected&&detected!==service&&service!=='compatible'&&!vision?detected:null);
  }
  function cancelConnect(){connectRun.current++;connecting.current=false;setBusy(false);setStatus({kind:'info',text:'Stopped waiting. If the settings were already saved they stay saved, but they weren’t checked.'});}
  async function connect(){
    if(service==='publik'){await usePublik();return;}
    if(!keyless&&!key.trim()&&!savedKey){setStatus({kind:'error',text:'Paste your API key first.'});return;}
    if(service==='compatible'&&!endpoint){setStatus({kind:'error',text:'Enter the API base URL.'});return;}
    if(service==='compatible'&&authMode==='none'&&!isLoopback(endpoint)){setStatus({kind:'error',text:'No-key access is only allowed for a gateway on this computer (localhost). Add a key for remote endpoints.'});return;}
    if(!model.trim()){setStatus({kind:'error',text:'Choose a model first.'});return;}
    const run=++connectRun.current;connecting.current=true;
    setBusy(true);setStatus({kind:'info',text:model==='auto'?'Finding the best model that answers this key… (up to 30 seconds)':'Saving and checking with a short test answer…'});
    try{
      const config:Config={provider:(hosted[service]?'compatible':service) as ProviderName,endpoint:hosted[service]||(service==='compatible'?endpoint:service==='ollama'?'http://127.0.0.1:11434/v1':''),model:model.trim(),...(service==='compatible'?{auth_mode:authMode}:{}),...(!keyless&&key.trim()?{api_key:key.trim()}:{})};
      const result=await window.bioez.request(vision?'saveVisionConfig':'saveConfig',config);
      if(run!==connectRun.current)return;
      setState(slotState(result,vision));onSave(result);
      await window.bioez.request(vision?'testVisionConnection':'testConnection');
      if(run!==connectRun.current)return;
      const saved=vision?result.vision_config:result.config;const chosen=saved?.model;
      setModel(chosen||model);setKey('');
      setStatus({kind:'ok',text:(model==='auto'&&chosen?`Picked ${chosen.split('/').pop()}${saved?.fallbacks?.length?`, with ${saved.fallbacks.length} working backups if it stalls`:''}. `:'')+(vision?'Image reader connected. Image input was accepted; accuracy still depends on the model.':'Connected. You’re ready to chat.')});
    }catch(e){if(run===connectRun.current)setStatus({kind:'error',text:friendly(e)});}finally{if(run===connectRun.current){connecting.current=false;setBusy(false);}}
  }
  async function signIn(){
    const run=++connectRun.current;
    setBusy(true);setStatus({kind:'info',text:'Approve BioEZ in your browser. Then it picks the best free model that answers…'});
    try{const result=await window.bioez.signInOpenRouter!();if(run!==connectRun.current)return;setState(result);onSave(result);setModel(result.config?.model||'auto');setStatus({kind:'ok',text:`Signed in. Using ${result.config?.model.split('/').pop()}${result.config?.fallbacks?.length?`, with ${result.config.fallbacks.length} working backups`:''}.`});}
    catch(e){
      if(run!==connectRun.current)return;
      // The key can be saved even when no model answered; show that, so a model can be picked by hand.
      const saved=await window.bioez.request('getConfig').catch(()=>null);
      if(run!==connectRun.current)return;
      if(saved){setState(saved);onSave(saved);}
      setStatus({kind:'error',text:friendly(e)});
    }finally{if(run===connectRun.current)setBusy(false);}
  }
  async function usePublik(){
    setBusy(true);setStatus({kind:'info',text:'Connecting your Publik account…'});
    try{
      const result=await window.bioez.publikUse!(true);setState(slotState(result,vision));onSave(result);
      setPublik(await window.bioez.publikStatus!().catch(()=>null));
      if(model!=='publik-balanced'&&publikModels.some(m=>m.id===model)){const saved=await window.bioez.request('saveConfig',{...result.config!,model});setState(saved);onSave(saved);}await window.bioez.request('testConnection');setStatus({kind:'ok',text:'Connected to Publik. You’re ready to chat.'});
    }catch(e){setStatus({kind:'error',text:friendly(e)});}finally{setBusy(false);}
  }
  async function getPlan(){
    setBusy(true);
    try{await window.bioez.publikPlan!();setPublik(await window.bioez.publikStatus!().catch(()=>null));}catch(e){setStatus({kind:'error',text:friendly(e)});}finally{setBusy(false);}
  }
  async function removeKey(){
    setBusy(true);
    try{const result=await window.bioez.request(vision?'deleteVisionConfig':'deleteKey');modelCache.delete(modelCacheKey(vision,service,endpoint,authMode));setState(slotState(result,vision));onSave(result);setModels([]);setStatus({kind:'info',text:'Saved key removed.'});}
    catch(e){setStatus({kind:'error',text:friendly(e)});}finally{setBusy(false);}
  }
  // Arrow keys move between service cards (one tab stop for the group).
  function cardKeys(e:React.KeyboardEvent){
    const step={ArrowRight:1,ArrowDown:1,ArrowLeft:-1,ArrowUp:-1}[e.key as 'ArrowRight'];if(!step||busy)return;
    e.preventDefault();const next=order[(order.indexOf(service)+step+order.length)%order.length];choose(next);
    requestAnimationFrame(()=>dialog.current?.querySelector<HTMLButtonElement>(`[data-service="${next}"]`)?.focus());
  }
  const info=services[service];
  const live=state.config&&(state.ready??state.has_key);
  // A service is in use only once it can answer. The default service has no key yet, so it is not.
  const isLive=(id:Service)=>!!live&&id===serviceOf(state.config);
  // Until something is connected, point to the service that needs no key copied and has free models.
  const suggested:Service|null=!live&&!vision?'openrouter':null;
  const publikActive=active==='publik';
  return <dialog ref={dialog} className="settings api-settings" aria-labelledby="connect-title" onCancel={e=>{if(busy){e.preventDefault();return;}onClose();}}>
    <div className="settings-header"><h2 id="connect-title">Model &amp; API</h2><button aria-label="Close settings" disabled={busy} onClick={onClose}><i className="fas fa-times" aria-hidden="true"/></button></div>
    <p className={'connection-summary'+(live?' live':'')}>{live?<><span className="dot" aria-hidden="true"/>{vision?'Reading images with':'Using'} {services[serviceOf(state.config)].name} · <strong>{state.config!.model}</strong></>:vision?'Image reader not set up. It’s optional: your chat model reads images it supports.':publikOnly?'Not connected yet.':'Not connected yet. Pick a service to start.'}</p>
    {!publikOnly&&<div className="connection-tabs" role="tablist" aria-label="Model role"><button type="button" role="tab" aria-selected={!vision} disabled={busy} onClick={()=>onSwitch(false)}>Chat Model</button><button type="button" role="tab" aria-selected={vision} disabled={busy} onClick={()=>onSwitch(true)}>Image Reader <span>Optional</span></button></div>}
    {!publikOnly&&<p className="storage-note">{vision?'Choose an image-understanding chat model, not an image generator such as qwen-image. Images go to this service; extracted observations go to your chat model. Each service’s usage limits apply.':rootState.vision_config?'Images → image reader → chat model. Text questions use only this chat model.':'Your chat model handles text and images it supports. Add an optional Image reader to use a separate vision API.'}</p>}
    {vision&&rootState.vision_config&&<button type="button" className="text-action" disabled={busy} onClick={()=>void removeKey()}>Disable image reader and remove its key</button>}
    <form onSubmit={e=>{e.preventDefault();void connect();}}>
      <div className="service-grid" role="radiogroup" aria-label="Service" onKeyDown={cardKeys}>{order.map(id=><button key={id} type="button" role="radio" data-service={id} aria-checked={service===id} tabIndex={service===id?0:-1} disabled={busy} className="service-card" onClick={()=>choose(id)}>
        <i className={services[id].icon} aria-hidden="true"/><span className="service-name">{services[id].name}</span><span className="service-blurb">{services[id].blurb}</span>
        {(isLive(id)||state.saved_keys?.[id]||id===suggested)&&<span className="service-badge">{isLive(id)?'Active':state.saved_keys?.[id]?'Key saved':'Suggested'}</span>}
      </button>)}</div>
      <p className="storage-note">{info.note}</p>
      {service==='publik'&&<div className="field-help">
        {publik?.used_percent!=null?<>You’ve used {Math.round(publik.used_percent)}% of {publik.plan?`your ${publik.plan} plan`:'your Publik use'}. </>:publik?.signed_in?'Signed in to Publik. ':'Not signed in to Publik yet. '}
        <button type="button" className="text-action" disabled={busy} onClick={()=>void getPlan()}>Get a Plan</button>
      </div>}
      {service==='compatible'&&<div className="field-row">
        {!onWeb&&<label>Preset<select aria-label="Gateway preset" value={endpoint==='http://127.0.0.1:4000/v1'?'litellm':endpoint==='http://127.0.0.1:3000/v1'?'routerly':'custom'} disabled={busy} onChange={e=>{const value=e.target.value==='litellm'?'http://127.0.0.1:4000/v1':e.target.value==='routerly'?'http://127.0.0.1:3000/v1':'';setEndpoint(value);setModels([]);setModel('auto');}}><option value="custom">Custom URL</option><option value="litellm">Local LiteLLM</option><option value="routerly">Local Routerly</option></select></label>}
        <label className="grow">API base URL<input aria-label="API base URL" type="url" required value={endpoint} disabled={busy} onChange={e=>setEndpoint(e.target.value)} placeholder="https://your-provider.example/v1"/></label>
        {!onWeb&&<label>Authentication<select aria-label="Authentication" value={authMode} disabled={busy} onChange={e=>setAuthMode(e.target.value as 'api_key'|'none')}><option value="api_key">API key</option><option value="none">No key (localhost only)</option></select></label>}
      </div>}
      {service==='openrouter'&&!vision&&window.bioez.signInOpenRouter&&<button type="button" className="signin-button" disabled={busy} onClick={()=>void signIn()}><i className="fas fa-sign-in-alt" aria-hidden="true"/> Sign in with OpenRouter</button>}
      {!keyless&&<label>API key<span className="key-field"><input aria-label="API key" type={showKey?'text':'password'} autoComplete="off" spellCheck={false} disabled={busy} value={key} onChange={e=>onKey(e.target.value)} onBlur={()=>{if(key.trim().length>=8&&!models.length&&!loading)void discover();}} placeholder={savedKey?'Saved key will be used. Paste a new one to replace it.':info.keyHint}/><button type="button" className="key-visibility" aria-label={showKey?'Hide API key':'Show API key'} onClick={()=>setShowKey(!showKey)}><i className={showKey?'far fa-eye-slash':'far fa-eye'} aria-hidden="true"/></button></span>
        {suggest&&<span className="field-help">That looks like {/^[AEIOU]/.test(services[suggest].name)?'an':'a'} {services[suggest].name} key. <button type="button" className="text-action" onClick={()=>{const value=key;choose(suggest);setKey(value);}}>Switch to {services[suggest].name}</button></span>}
        <span className="field-help">{info.keySource&&<>Get a key at {info.keySource}. </>}{state.warning?'This key is kept only until you close the app.':onWeb?'Encrypted and saved with your BioEZ account. Never in chats.':`Saved in BioEZ’s private data folder on ${computer}, readable only by your user account. Never in chats.`}{savedKey&&service===active&&<> <button type="button" className="text-action" disabled={busy} onClick={()=>void removeKey()}>Remove Saved Key</button></>}</span></label>}
      <div className="model-field">
        <div className="model-label"><span id="model-label">Model</span>{loading?<span className="model-loading"><i className="fas fa-circle-notch fa-spin" aria-hidden="true"/> Loading models…</span>:canDiscover&&<button type="button" className="text-action" disabled={busy} onClick={()=>void discover()}><i className="fas fa-sync-alt" aria-hidden="true"/> Refresh List</button>}</div>
        {service!=='ollama'&&service!=='publik'&&!manual&&models.length===0&&<p className="field-help">Automatic: BioEZ picks the best model that answers. {canDiscover?'':'Add your key to choose one yourself.'}</p>}
        {(models.length>0||service==='publik')&&!manual?<select aria-label="Model" aria-labelledby="model-label" value={model==='auto'||choices.some(m=>m.id===model)?model:''} disabled={busy} onChange={e=>setModel(e.target.value)}>{service!=='ollama'&&service!=='publik'&&<option value="auto">Automatic: best model that answers</option>}{model!=='auto'&&!choices.some(m=>m.id===model)&&<option value="" disabled>Choose a model</option>}{choices.map(m=><option key={m.id} value={m.id}>{m.label===m.id?m.id:`${m.label} (${m.id})`}</option>)}</select>
          :(manual||service==='ollama')&&<input aria-label="Model ID" value={model} disabled={busy} maxLength={150} onChange={e=>setModel(e.target.value)} placeholder={canDiscover?'Type the exact model ID':'Add your key to list available models'}/>}
        {!manual&&facts.length>0&&<p className="field-help" data-testid="model-facts">{facts.join(' · ')}</p>}
        {!manual&&pictureWarning&&<p className="notice error" role="alert" ref={showWarning}>{pictureWarning}</p>}
        <span className="field-help">
          {service==='gemini'&&models.length>0&&!manual&&<label className="inline-check"><input type="checkbox" checked={freeOnly} onChange={e=>{const on=e.target.checked;setFreeOnly(on);if(on&&model!=='auto'&&!models.some(m=>m.id===model&&m.free_tier)){const first=models.find(m=>m.free_tier);setModel(first?first.id:'auto');if(model)setStatus({kind:'info',text:`${model} isn’t free-tier, so ${first?first.id:'Automatic'} is selected instead.`});}}}/>Free-tier Models Only</label>}
          {models.length>0&&<button type="button" className="text-action" onClick={()=>setManual(!manual)}>{manual?'Pick from the list':'Type a model ID instead'}</button>}
        </span>
      </div>
      <p className={status?'notice '+(status.kind==='ok'?'connected':status.kind==='error'?'error':''):'sr-only'} role="status" aria-live="polite">{status?.text||''}</p>
      <div className="settings-buttons">{busy?<button type="button" onClick={cancelConnect}>Cancel</button>:<button type="button" onClick={onClose}>Cancel</button>}<span/>{status?.kind==='ok'?<button type="button" className="primary" onClick={onClose}>Start Chatting <i className="fas fa-arrow-right" aria-hidden="true"/></button>:<button type="submit" className="primary" disabled={busy}>{busy?'Connecting…':<>{service==='publik'&&!publikActive?'Use Publik':'Save and Connect'} <i className="fas fa-plug" aria-hidden="true"/></>}</button>}</div>
    </form>
  </dialog>;
}

export function Settings(props:{publikOnly:boolean;level:Level;onLevel:(level:Level)=>void;initial:ConfigState;onClose:()=>void;onSave:(state:ConfigState)=>void}){
  const [vision,setVision]=useState(false);
  const [state,setState]=useState(props.initial);
  return <ConnectionSettings key={vision?'vision':'chat'} publikOnly={props.publikOnly} initial={state} vision={vision} onSwitch={setVision} onClose={props.onClose} onSave={value=>{setState(value);props.onSave(value);}}/>;
}
