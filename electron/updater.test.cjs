const test=require('node:test');const assert=require('node:assert/strict');
const fs=require('node:fs/promises');const os=require('node:os');const path=require('node:path');
const {createUpdater,RELEASE_PAGE}=require('./updater.cjs');
test('offers an update at most once a week',{skip:process.platform!=='darwin'},async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bioez-update-'));t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const sent=[];let now=Date.now();t.mock.method(Date,'now',()=>now);
 const app={isPackaged:true,getPath:()=>dir};
 const make=()=>createUpdater({app,shell:{},releaseInfo:{updates:async()=>({status:'available',version:'0.1.3',url:'https://github.com/x/y.dmg',size:1})},send:v=>sent.push(v)});
 // Each check runs on a fresh updater, as after a relaunch.
 const check=()=>make().check();
 await check();assert.deepEqual(sent,[{state:'available',version:'0.1.3'}]);
 now+=3*24*3600e3;await check();assert.equal(sent.length,1);
 now+=5*24*3600e3;await check();assert.equal(sent.length,2);
});
test('does not record the weekly prompt when the page is not ready to receive it',async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bioez-update-not-told-'));t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const sent=[];let ready=false;
 const app={isPackaged:true,getPath:()=>dir};
 const updater=createUpdater({app,shell:{},platform:'darwin',releaseInfo:{updates:async()=>({status:'available',version:'0.1.5',url:'https://github.com/x/BioEZ-0.1.5-mac-arm64.dmg',size:4})},send:v=>{if(!ready)return false;sent.push(v);return true;}});
 await updater.check();
 assert.equal(sent.length,0);
 await assert.rejects(()=>fs.access(path.join(dir,'update-prompt.json')));
 ready=true;
 await updater.check();
 assert.deepEqual(sent,[{state:'available',version:'0.1.5'}]);
 const mark=JSON.parse(await fs.readFile(path.join(dir,'update-prompt.json'),'utf8'));
 assert.equal(mark.version,'0.1.5');
});
test('Mac DMG download uses .part, renames on completion, and checks shell.openPath result',async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bioez-dmg-ok-'));t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const userData=path.join(dir,'userData'),downloads=path.join(dir,'downloads');
 await fs.mkdir(userData,{recursive:true});await fs.mkdir(downloads,{recursive:true});
 const sent=[];let openResult='';let openedPath=null;
 const payload=Buffer.from('dmg-data');
 const app={isPackaged:true,getPath:k=>k==='downloads'?downloads:userData};
 const updater=createUpdater({
  app,platform:'darwin',
  shell:{openPath:async p=>{openedPath=p;return openResult;}},
  releaseInfo:{updates:async()=>({status:'available',version:'0.1.5',url:'https://github.com/x/BioEZ-0.1.5-mac-arm64.dmg',size:payload.length})},
  fetchImpl:async()=>({ok:true,body:(async function*(){yield payload.subarray(0,4);yield payload.subarray(4);})()}),
  send:v=>{sent.push(v);return true;}
 });
 await updater.check();
 await updater.download();
 const target=path.join(downloads,'BioEZ-0.1.5-mac-arm64.dmg');
 assert.equal(openedPath,target);
 assert.equal((await fs.readFile(target)).toString(),'dmg-data');
 await assert.rejects(()=>fs.access(`${target}.part`));
 assert.equal(sent.at(-1).state,'opened');
 // Non-empty error from shell.openPath reports an error instead of opened.
 openResult='Could not open installer';
 await updater.download();
 assert.equal(sent.at(-1).state,'error');
});
test('Mac DMG download removes .part on size mismatch or inactivity timeout and allows retry',async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bioez-dmg-fail-'));t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const userData=path.join(dir,'userData'),downloads=path.join(dir,'downloads');
 await fs.mkdir(userData,{recursive:true});await fs.mkdir(downloads,{recursive:true});
 const sent=[];let mode='short';
 const app={isPackaged:true,getPath:k=>k==='downloads'?downloads:userData};
 const updater=createUpdater({
  app,platform:'darwin',idleTimeoutMs:50,
  shell:{openPath:async()=>''},
  releaseInfo:{updates:async()=>({status:'available',version:'0.1.5',url:'https://github.com/x/BioEZ-0.1.5-mac-arm64.dmg',size:6})},
  fetchImpl:async()=>{
   if(mode==='short')return {ok:true,body:(async function*(){yield Buffer.from('abc');})()};
   if(mode==='stall')return {ok:true,body:{[Symbol.asyncIterator](){let first=true;return {next(){if(first){first=false;return Promise.resolve({done:false,value:Buffer.from('ab')});}return new Promise(()=>{});}};}}};
   return {ok:true,body:(async function*(){yield Buffer.from('abcdef');})()};
  },
  send:v=>{sent.push(v);return true;}
 });
 await updater.check();
 const target=path.join(downloads,'BioEZ-0.1.5-mac-arm64.dmg');
 await updater.download();
 assert.equal(sent.at(-1).state,'error');
 await assert.rejects(()=>fs.access(target));
 await assert.rejects(()=>fs.access(`${target}.part`));
 mode='stall';
 await updater.download();
 assert.equal(sent.at(-1).state,'error');
 await assert.rejects(()=>fs.access(target));
 await assert.rejects(()=>fs.access(`${target}.part`));
 mode='ok';
 await updater.download();
 assert.equal(sent.at(-1).state,'opened');
 assert.equal((await fs.readFile(target)).toString(),'abcdef');
});

test('unpacked Linux opens the release page instead of falling into the macOS DMG download path',async t=>{
 const dir=await fs.mkdtemp(path.join(os.tmpdir(),'bioez-linux-unpacked-'));t.after(()=>fs.rm(dir,{recursive:true,force:true}));
 const sent=[];const externalUrls=[];let fetchCalled=false;let openPathCalled=false;
 const app={isPackaged:true,getPath:()=>dir};
 const updater=createUpdater({
  app,platform:'linux',env:{},
  shell:{
   openExternal:async url=>{externalUrls.push(url);},
   openPath:async()=>{openPathCalled=true;return '';},
  },
  releaseInfo:{updates:async()=>({status:'available',version:'0.1.5',url:'https://github.com/researchbyayan/BioEZ/releases/download/0.1.5/BioEZ-0.1.5-linux-x64.AppImage',size:1234})},
  fetchImpl:async()=>{fetchCalled=true;throw new Error('fetch should not run on unpacked Linux');},
  send:v=>{sent.push(v);return true;}
 });
 await updater.check();
 assert.deepEqual(sent,[{state:'available',version:'0.1.5'}]);
 await updater.download();
 assert.equal(fetchCalled,false);
 assert.equal(openPathCalled,false);
 assert.deepEqual(externalUrls,[RELEASE_PAGE]);
 assert.equal(sent.some(item=>item&&(item.state==='opened'||item.state==='downloading')),false);
 assert.equal(sent.at(-1),null);
});
