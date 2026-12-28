// The web version of electron/preload.cjs: the same window.bioez the screens already use, answered by web/server.py.
import protocol from '../../../electron/protocol.cjs';
import manifest from '../../../shared/hf-assets-manifest.json';
import {MAX_IMAGE_BYTES,MAX_IMAGE_EDGE,imageDimensions} from '../../../shared/image-input.mjs';
import {closePublik,showPublik} from './publikFrame';
import type {Bridge,ChatEvent,ConfigState,ImageAttachment,ModelDownloadStatus,ModelLoadResult} from '../types';

const API=import.meta.env.BASE_URL+'api/';
const MAX_ANSWER=16_000_000;

async function call(method:string,path:string,body?:unknown,signal?:AbortSignal){
  let response:Response;
  try{
    response=await fetch(API+path,{method,signal,credentials:'same-origin',headers:{'x-bioez':'1',...(body===undefined?{}:{'content-type':'application/json'})},body:body===undefined?undefined:JSON.stringify(body)});
  }catch(error){
    if(error instanceof DOMException&&error.name==='AbortError')throw error;
    throw new Error('BioEZ could not be reached. Check your connection and try again.');
  }
  if(response.ok)return response;
  const detail=await response.json().then(value=>value?.detail,()=>null);
  if(response.status===401&&path!=='account')signedOut();
  throw new Error(typeof detail==='string'?detail:Array.isArray(detail)&&typeof detail[0]?.msg==='string'?detail[0].msg.replace(/^Value error, /,''):response.status>=500?'BioEZ is starting or busy. Try again in a moment.':'That request was not accepted.');
}
// The session ended while the page was open: reload once, so the sign-in window opens.
let leaving=false;
function signedOut(){if(leaving||!signedIn)return;leaving=true;location.reload();}
let signedIn=false;
let guest:{left:number;started:boolean}|null=null;  // free questions before signing in

const listeners=new Set<(event:ChatEvent)=>void>();
const send=(event:ChatEvent)=>listeners.forEach(listener=>listener(event));
let answer:AbortController|null=null;

/** Reads one JSON event per line as the answer arrives. */
export async function readEvents(body:ReadableStream<Uint8Array>,onEvent:(event:ChatEvent)=>void){
  const reader=body.getReader(),decoder=new TextDecoder();
  let buffer='';
  for(;;){
    const {done,value}=await reader.read();
    buffer+=done?decoder.decode():decoder.decode(value,{stream:true});
    if(buffer.length>MAX_ANSWER){void reader.cancel();throw new Error('The answer diagram exceeded the display limit. Ask for fewer structures.');}
    const lines=buffer.split('\n');
    buffer=lines.pop()!;
    for(const line of lines)if(line.trim())onEvent(JSON.parse(line));
    if(done)break;
  }
  if(buffer.trim())onEvent(JSON.parse(buffer));
}

function download(name:string,data:Blob){
  const link=document.createElement('a');
  link.href=URL.createObjectURL(data);link.download=name;link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),10_000);
}

async function toAttachment(file:File):Promise<ImageAttachment>{
  if(!['image/png','image/jpeg','image/webp'].includes(file.type))throw new Error('Use PNG, JPEG or WebP images.');
  if(file.size>MAX_IMAGE_BYTES)throw new Error('Choose an image smaller than 15 MB.');
  const size=imageDimensions(await file.arrayBuffer());
  const scale=Math.min(1,Math.min(1600,MAX_IMAGE_EDGE)/Math.max(size.width,size.height));
  const canvas=document.createElement('canvas');
  canvas.width=Math.max(1,Math.round(size.width*scale));canvas.height=Math.max(1,Math.round(size.height*scale));
  const bitmap=await createImageBitmap(file,{resizeWidth:canvas.width,resizeHeight:canvas.height,resizeQuality:'high'});
  canvas.getContext('2d')!.drawImage(bitmap,0,0,canvas.width,canvas.height);bitmap.close();
  const dataUrl=canvas.toDataURL('image/png'),data=dataUrl.split(',')[1];
  if(data.length>8_000_000)throw new Error('The processed image is too large. Try a smaller image.');
  return {name:file.name,mime:'image/png',data,dataUrl};
}

function pickImage(){
  return new Promise<ImageAttachment|null>((resolve,reject)=>{
    const input=document.createElement('input');
    input.type='file';input.accept='image/png,image/jpeg,image/webp';
    input.addEventListener('cancel',()=>resolve(null));
    input.addEventListener('change',()=>{const file=input.files?.[0];if(file)toAttachment(file).then(resolve,reject);else resolve(null);});
    input.click();
  });
}

/* 3D models come straight from Hugging Face, from the same pinned copy the desktop app uses. */
const models=manifest.models as Record<string,{path:string;size:number;sha256:string}>;
const modelListeners=new Set<(status:ModelDownloadStatus)=>void>();
const downloads=new Map<string,AbortController>();
const loaded=new Map<string,Uint8Array>();
async function loadModel(id:string):Promise<ModelLoadResult>{
  const entry=Object.hasOwn(models,id)?models[id]:undefined;
  if(!entry)return {ok:false,message:'This 3D model is not available.'};
  const report=(state:ModelDownloadStatus['state'],received=0)=>modelListeners.forEach(listener=>listener({id,state,received,total:entry.size,percent:received/entry.size*100}));
  const kept=loaded.get(id);
  if(kept)return {ok:true,data:kept.slice()};
  const controller=new AbortController();
  downloads.get(id)?.abort();downloads.set(id,controller);
  try{
    const response=await fetch(`https://huggingface.co/${manifest.repo}/resolve/${manifest.revision}/${entry.path}`,{signal:controller.signal,credentials:'omit',referrerPolicy:'no-referrer'});
    if(!response.ok||!response.body)throw new Error();
    const data=new Uint8Array(entry.size),reader=response.body.getReader();
    let received=0;
    for(;;){
      const {done,value}=await reader.read();
      if(done)break;
      if(received+value.length>entry.size)throw new Error();
      data.set(value,received);received+=value.length;report('downloading',received);
    }
    const digest=[...new Uint8Array(await crypto.subtle.digest('SHA-256',data))].map(byte=>byte.toString(16).padStart(2,'0')).join('');
    if(received!==entry.size||digest!==entry.sha256)throw new Error();
    // Two are kept, so going back to the last model is instant without filling the browser's memory.
    loaded.set(id,data);if(loaded.size>2)loaded.delete(loaded.keys().next().value!);
    report('ready',received);
    return {ok:true,data:data.slice()};
  }catch{
    if(controller.signal.aborted){report('cancelled');return {ok:false,cancelled:true,message:'3D model download cancelled.'};}
    report('error');
    return {ok:false,message:'Could not download this 3D model. Check your connection and try again.'};
  }finally{if(downloads.get(id)===controller)downloads.delete(id);}
}

const publicLink=(value:string)=>{
  try{const url=new URL(value);return (url.protocol==='https:'&&!url.username&&!url.password&&url.hostname.includes('.'))||url.protocol==='mailto:'?url.href:null;}catch{return null;}
};
async function openLink(value:string){
  const href=publicLink(value);
  if(!href)return false;
  if(href.startsWith('mailto:'))location.href=href;else window.open(href,'_blank','noopener,noreferrer');
  return true;
}

type Credits={entries:(import('../About').Credit)[]};
const post=async(path:string,body:unknown={})=>(await call('POST',path,body)).json();
const request=async(command:string,payload?:unknown)=>{
  // Before anyone signs in there is nothing to show, and the sign-in window is about to open.
  if(!signedIn&&!guest&&!(await account()).method&&!guest){
    if(command==='getConfig')return {config:null,has_key:false,warning:''} satisfies ConfigState;
    if(command==='listConversations')return [];
  }
  if(!signedIn&&guest){
    if(command==='getConfig')return {config:{provider:'openai',model:'Free Trial',endpoint:''},has_key:true,ready:true,warning:''} satisfies ConfigState;
    if(command==='suggestQuestion')return {question:''};
    // Looking around costs the server nothing until the first question.
    if(command==='listConversations'&&!guest.started)return [];
  }
  const [method,route]=protocol.resolveRoute(command,payload as never);
  return (await call(method,'backend'+route,protocol.requestBody(command,payload as never))).json();
};
type Account=Awaited<ReturnType<NonNullable<Bridge['account']>>>;
// Several screens ask at once while the app opens; one question to the server is enough.
let asking:Promise<Account>|null=null;
function account():Promise<Account>{
  return asking??=call('GET','account').then(response=>response.json() as Promise<Account>).then(value=>{signedIn=!!value.method;guest=value.trial??null;return value;}).finally(()=>{asking=null;});
}

export function createWebBridge():Bridge{
  // A sign-in that left the page comes back with its outcome in the address.
  const back=new URLSearchParams(location.search);
  let problem=back.get('signin')?.slice(0,200)||'';
  if(back.size)history.replaceState(null,'',location.pathname);
  let attempt=0;
  return {
    platform:'web',
    account:async()=>{const value=await account();return value;},
    signIn:async(method,credentials)=>{
      if(method==='google'){location.assign(API+'google');return new Promise(()=>{});}
      const mine=++attempt;
      if(method==='publik'){
        const started=await post('publik/start');
        if(!started.ok)return started;
        if(mine!==attempt)return {ok:false,code:'CANCELLED',message:'Sign-in was cancelled.'};
        if(started.url)await showPublik(started.url);
      }
      const result=await post(method==='publik'?'publik/finish':'sign-in',credentials);
      if(!result.ok)return result;
      signedIn=true;loaded.clear();
      return {ok:true,config:await request('getConfig')};
    },
    cancelSignIn:async()=>{attempt++;closePublik();},
    publikStatus:async()=>(await call('GET','publik/status')).json(),
    publikUse:()=>post('publik/use'),
    publikPlan:async()=>{await showPublik((await post('publik/plan')).url);return {choice:'publik'};},
    resetPassword:email=>post('reset-password',{email}),
    sendVerificationEmail:email=>post('verify-email',{email}),
    signOut:async()=>{const result=await post('sign-out');signedIn=false;return result;},
    getProfile:async()=>signedIn||(await account()).method?(await call('GET','profile')).json():null,
    saveProfile:async profile=>(await call('PUT','profile',profile)).json(),
    exportData:async()=>{
      const [profile,study]=await Promise.all([call('GET','profile').then(r=>r.json()),call('GET','backend/study/export').then(r=>r.json())]);
      download('bioez-profile.json',new Blob([JSON.stringify({exported_at:new Date().toISOString(),profile,study_data:study},null,2)],{type:'application/json'}));
      return {ok:true};
    },
    deleteAllChats:()=>post('delete-chats'),
    deleteAccount:async confirm=>{const result=await post('delete-account',{confirm});if(result.ok)signedIn=false;return result;},
    request:request as Bridge['request'],
    chat:async payload=>{
      if(answer)throw new Error('An answer is already in progress.');
      const controller=answer=new AbortController();
      try{
        const response=await call('POST','backend/chat',payload,controller.signal);
        if(guest)guest.started=true;
        await readEvents(response.body!,send);
      }catch(error){
        if(!controller.signal.aborted)send({type:'error',message:error instanceof Error&&error.name!=='TypeError'?error.message:'The connection was lost before the answer finished. Try again.'});
      }finally{answer=null;send({type:'finished'});}
    },
    cancel:async()=>{answer?.abort();},
    onEvent:listener=>{listeners.add(listener);return ()=>{listeners.delete(listener);};},
    pickImage,
    saveImage:async({format,data})=>{
      download('bioez-diagram.'+format,format==='svg'?new Blob([data],{type:'image/svg+xml'}):await (await fetch('data:image/png;base64,'+data)).blob());
      return true;
    },
    saveText:async text=>{download('bioez-conversation.md',new Blob([text],{type:'text/markdown'}));return true;},
    openLink,openReference:openLink,
    signInOpenRouter:()=>{location.assign(API+'openrouter');return new Promise(()=>{});},
    appearance:async()=>({reducedTransparency:matchMedia('(prefers-reduced-transparency:reduce)').matches}),
    windowAction:async()=>true,
    loadModel,
    cancelModel:async id=>{downloads.get(id)?.abort();return {ok:true};},
    onModelStatus:listener=>{modelListeners.add(listener);return ()=>{modelListeners.delete(listener);};},
    appInfo:async()=>({version:__APP_VERSION__,platform:'web',arch:navigator.language,nativeArch:'web',build:__BUILD__,dirty:false,source:'https://github.com/researchbyayan/BioEZ'}),
    credits:async()=>(await fetch(import.meta.env.BASE_URL+'release/credits.json')).json() as Promise<Credits>,
    license:async id=>{
      const response=await fetch(import.meta.env.BASE_URL+'release/licenses/'+encodeURIComponent(id)+'.txt');
      if(!response.ok)throw new Error('License is not available.');
      return response.text();
    },
    openCreditSource:async id=>{
      const {entries}=await (await fetch(import.meta.env.BASE_URL+'release/credits.json')).json() as Credits;
      return openLink(entries.find(entry=>entry.id===id)?.url||'');
    },
    takeSignInProblem:()=>{const value=problem;problem='';return value;},
  };
}
