import {spawn} from 'node:child_process';
import {randomBytes} from 'node:crypto';
import {createServer} from 'node:http';
import {mkdtemp,rm} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {root} from './python-path.mjs';
// A stand-in provider, so the packaged answer code really runs: starting up alone does not import all of it.
const answer={blocks:[
  {type:'markdown',text:'Glucose feeds glycolysis.'},
  {type:'molecule',name:'D-Glucose',label:'D-Glucose',formula:'C6H12O6'},
  {type:'gene_map',title:'Lac operon',length:5300,features:[{name:'lacZ',start:1,end:3075,strand:1,kind:'gene'}]}
]};
const provider=createServer((request,response)=>{request.resume();request.on('end',()=>{
  response.writeHead(200,{'Content-Type':'text/event-stream'});
  response.end('data: '+JSON.stringify({choices:[{delta:{content:JSON.stringify(answer)}}]})+'\n\ndata: [DONE]\n\n');
});});
await new Promise((resolve,reject)=>{provider.once('error',reject);provider.listen(0,'127.0.0.1',resolve);});
const directory=await mkdtemp(path.join(os.tmpdir(),'BioEZ smoke with spaces '));
const token=randomBytes(32).toString('hex');
const exe=process.env.BIOEZ_BACKEND_EXE||path.join(root,'backend-dist','bioez-backend',process.platform==='win32'?'bioez-backend.exe':'bioez-backend');
const child=spawn(exe,[],{env:{...process.env,BIOEZ_SESSION_ONLY:'1',BIOEZ_TOKEN:token,BIOEZ_DATA_DIR:directory},stdio:['ignore','pipe','pipe']});
const timer=setTimeout(()=>{child.kill();console.error('Backend smoke timed out');process.exitCode=1;},60000);
try{
  const port=await new Promise((resolve,reject)=>{
    let buffer='';child.stdout.on('data',chunk=>{buffer+=chunk;for(const line of buffer.split('\n')){try{const data=JSON.parse(line);if(data.ready)resolve(data.port);}catch{}}});
    child.on('error',reject);child.on('exit',code=>reject(new Error(`Backend exited: ${code}`)));
  });
  const base=`http://127.0.0.1:${port}`;
  let response;
  for(let i=0;i<100;i++){try{response=await fetch(base+'/health',{headers:{Authorization:`Bearer ${token}`}});if(response.ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  if(!response?.ok)throw new Error('Health check failed');
  if((await fetch(base+'/health')).status!==401)throw new Error('Unauthenticated access was accepted');
  const config=await (await fetch(base+'/config',{headers:{Authorization:`Bearer ${token}`}})).json();
  if(config.has_key)throw new Error('Fresh profile unexpectedly contains credentials');
  const send=(method,route,body)=>fetch(base+route,{method,headers:{Authorization:`Bearer ${token}`,'Content-Type':'application/json'},body:body&&JSON.stringify(body)});
  const saved=await send('PUT','/config',{provider:'compatible',model:'smoke-model',endpoint:`http://127.0.0.1:${provider.address().port}/v1`,auth_mode:'none'});
  if(!saved.ok)throw new Error('Saving a provider failed: '+await saved.text());
  const tested=await send('POST','/config/test');
  if(!tested.ok)throw new Error('Connection test failed: '+await tested.text());
  const chat=await send('POST','/chat',{text:'Show glucose and map the lac operon.'});
  const reply=await chat.text();
  if(!chat.ok||!reply.includes('<svg')||!reply.includes('D-Glucose')||!reply.includes('lacZ')||/could not be processed|"type": ?"error"/.test(reply))throw new Error('Packaged answer failed: '+reply.slice(0,1500));
  console.log('Frozen backend: startup, authenticated health, credential-free profile, paths with spaces, connection test, molecule picture and gene map passed.');
}finally{
  clearTimeout(timer);child.kill();provider.closeAllConnections();provider.close();
  await new Promise(resolve=>child.once('exit',resolve));
  await rm(directory,{recursive:true,force:true});
}
