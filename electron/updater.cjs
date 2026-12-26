// Weekly update prompt. Windows and Linux (AppImage) download in the background and install on
// restart through electron-updater. An unsigned Mac app cannot replace itself, so there the new
// DMG downloads in the background and opens for the learner to drag into Applications.
const fs=require('node:fs/promises');
const path=require('node:path');
const {writeAtomic}=require('./atomic-write.cjs');
const WEEK=7*24*3600e3;
const IDLE_TIMEOUT_MS=30000;
const RELEASE_PAGE='https://github.com/researchbyayan/BioEZ/releases/latest';
function nextChunkWithAbort(iterator,signal){
 if(signal.aborted)return Promise.reject(signal.reason||new Error('Update download timed out.'));
 return new Promise((resolve,reject)=>{
  const onAbort=()=>reject(signal.reason||new Error('Update download timed out.'));
  signal.addEventListener('abort',onAbort,{once:true});
  iterator.next().then(
   value=>{signal.removeEventListener('abort',onAbort);resolve(value);},
   error=>{signal.removeEventListener('abort',onAbort);reject(error);}
  );
 });
}
function createUpdater({app,shell,releaseInfo,send,fetchImpl=fetch,idleTimeoutMs=IDLE_TIMEOUT_MS,platform=process.platform,env=process.env}){
 const file=path.join(app.getPath('userData'),'update-prompt.json');
 const native=platform==='win32'||(platform==='linux'&&!!env.APPIMAGE);
 let pending=null,busy=false,auto=null,started=false;
 if(native&&app.isPackaged){
  auto=require('electron-updater').autoUpdater;
  auto.autoDownload=false;auto.autoInstallOnAppQuit=true;
  auto.on('download-progress',p=>send({state:'downloading',version:pending?.version,percent:Math.round(p.percent)}));
  auto.on('update-downloaded',info=>{busy=false;send({state:'ready',version:info.version});});
  auto.on('error',()=>{if(busy){busy=false;send({state:'error',version:pending?.version});}});
 }
 async function lastShown(){try{return JSON.parse(await fs.readFile(file,'utf8')).at||0;}catch{return 0;}}
 async function check(){
  if(!app.isPackaged||pending||Date.now()-await lastShown()<WEEK)return;
  try{
   let candidate;
   if(auto){const result=await auto.checkForUpdates();if(!result?.isUpdateAvailable)return;candidate={version:result.updateInfo.version};}
   else{const result=await releaseInfo.updates();if(result.status!=='available')return;candidate=result;}
   const delivered=send({state:'available',version:candidate.version});
   if(delivered===false)return;
   pending=candidate;
   await writeAtomic(file,JSON.stringify({at:Date.now(),version:pending.version}));
  }catch{}
 }
 async function downloadDmg(){
  if(platform!=='darwin')throw new Error('DMG download is only supported on macOS.');
  const target=path.join(app.getPath('downloads'),path.basename(new URL(pending.url).pathname));
  const part=`${target}.part`;
  const controller=new AbortController();
  let idleTimer=null;
  const resetIdle=()=>{
   clearTimeout(idleTimer);
   idleTimer=setTimeout(()=>controller.abort(new Error('Update download timed out.')),idleTimeoutMs);
   idleTimer.unref?.();
  };
  let handle=null,iterator=null,renamed=false;
  try{
   resetIdle();
   const response=await fetchImpl(pending.url,{signal:controller.signal});
   if(!response.ok||!response.body)throw new Error('Download failed.');
   handle=await fs.open(part,'w');
   iterator=response.body[Symbol.asyncIterator]();
   let got=0,last=-1;
   for(;;){
    resetIdle();
    const {done,value:chunk}=await nextChunkWithAbort(iterator,controller.signal);
    if(done)break;
    resetIdle();
    await handle.write(chunk);
    got+=chunk.length;
    if(got>pending.size)throw new Error('Download exceeded expected size.');
    const percent=Math.floor(got*100/pending.size);
    if(percent!==last){last=percent;send({state:'downloading',version:pending.version,percent});}
   }
   await handle.close();
   handle=null;
   if(got!==pending.size)throw new Error('Incomplete download.');
   await fs.rename(part,target);
   renamed=true;
   const openError=await shell.openPath(target);
   if(openError)throw new Error(openError);
   send({state:'opened',version:pending.version});
  }catch(error){
   if(iterator?.return)Promise.resolve().then(()=>iterator.return()).catch(()=>{});
   if(handle){await handle.close().catch(()=>{});handle=null;}
   if(!renamed)await fs.unlink(part).catch(()=>{});
   throw error;
  }finally{
   clearTimeout(idleTimer);
   if(handle){await handle.close().catch(()=>{});}
  }
 }
 return {
  check,
  start(){if(started)return;started=true;setTimeout(check,10000).unref?.();setInterval(check,6*3600e3).unref?.();},
  async download(){
   if(!pending||busy)return;
   if(!auto&&platform!=='darwin'){
    busy=true;
    try{await shell.openExternal(RELEASE_PAGE);send(null);}catch{send({state:'error',version:pending.version});}finally{busy=false;}
    return;
   }
   busy=true;send({state:'downloading',version:pending.version,percent:0});
   if(auto){auto.downloadUpdate().catch(()=>{});return;}
   try{await downloadDmg();}catch{send({state:'error',version:pending.version});}finally{busy=false;}
  },
  install(){auto?.quitAndInstall();}
 };
}
module.exports={createUpdater,WEEK,IDLE_TIMEOUT_MS,RELEASE_PAGE};
