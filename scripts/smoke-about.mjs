import {_electron as electron,expect} from '@playwright/test';
import {mkdtemp,rm,mkdir} from 'node:fs/promises';import {createServer} from 'node:http';import path from 'node:path';import os from 'node:os';
import {root} from './python-path.mjs';
import {evidence} from './evidence.mjs';
import {calmWindow} from './slow-machines.mjs';
process.env.BIOEZ_TEST_SKIP_PUBLIK='1'; // throwaway test profiles skip Sign in with publik
const profile=await mkdtemp(path.join(os.tmpdir(),'BioEZ release QA ü '));const packaged=process.argv.includes('--packaged');
const captureReadme=process.argv.includes('--capture-readme');
const executable=process.env.BIOEZ_ELECTRON_EXE||(packaged?path.join(root,'release',process.platform==='darwin'?(process.arch==='arm64'?'mac-arm64':'mac')+'/BioEZ.app/Contents/MacOS/BioEZ':process.platform==='win32'?'win-unpacked/BioEZ.exe':'linux-unpacked/bioez'):undefined);
const answer={blocks:[
 {type:'molecule',name:'D-Glucose',label:'D-Glucose',formula:'C6H12O6'},
 {type:'gene_map',title:'Lac operon',length:5300,features:[{name:'lacZ',start:1,end:3075,strand:1,kind:'gene'},{name:'lacY',start:3127,end:4380,strand:1,kind:'gene'},{name:'lacA',start:4443,end:5054,strand:1,kind:'gene'}]}
]};
if(captureReadme){
 answer.blocks=[
  {type:'markdown',text:'**D-Glucose ($\\ce{C6H12O6}$) is the primary fuel for cellular respiration.** In bacteria, the lac operon coordinates lactose metabolism when glucose is scarce.'},
  ...answer.blocks
 ];
}
const server=createServer((req,res)=>{let body='';req.on('data',chunk=>body+=chunk);req.on('end',()=>{const content=body.includes('single most useful next message')?'How does glucose availability regulate the lac operon?':JSON.stringify(answer);res.writeHead(200,{'Content-Type':'text/event-stream'});res.end('data: '+JSON.stringify({choices:[{delta:{content}}]})+'\n\ndata: [DONE]\n\n');});});await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
let instance;
try{
 const captureArgs=captureReadme?['--force-device-scale-factor=2']:[];
 instance=await electron.launch({...(executable?{executablePath:executable,args:captureArgs}:{args:[...captureArgs,path.join(root,'electron/main.cjs')]}),env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1'},timeout:60000});
 const page=await instance.firstWindow();await calmWindow(page);const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.evaluate(()=>localStorage.setItem('bioez-level','undergraduate'));
 await page.evaluate(config=>window.bioez.request('saveConfig',config),{provider:'compatible',endpoint:`http://127.0.0.1:${server.address().port}/v1`,model:captureReadme?'BioEZ demo':'release-fixture',auth_mode:'none'});await page.reload();
 if(process.argv.includes('--preview-only')||process.argv.includes('--capture-readme')){
  if(captureReadme)await instance.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].setContentSize(1120,1060));
  await page.getByRole('textbox',{name:'Biology question'}).fill('Show D-glucose and map the lac operon.');await page.getByRole('button',{name:'Send question',exact:true}).click();await expect(page.locator('.bio-card')).toBeVisible({timeout:60000});await expect(page.locator('.molecule-card')).toBeVisible({timeout:60000});
  if(captureReadme){
   await mkdir(path.join(root,'docs/images'),{recursive:true});
   await expect(page.getByRole('button',{name:'Stop generation'})).toHaveCount(0,{timeout:60000});await expect(page.getByRole('textbox',{name:'Biology question'}).or(page.getByRole('button',{name:'Open message box'})).first()).toBeVisible({timeout:60000});
   await expect(page.locator('.message.user')).toContainText('lac operon');
   await expect(page.locator('.message.assistant')).toContainText('cellular respiration');
   await page.evaluate(()=>document.fonts.ready);
   await page.waitForFunction(()=>Array.from(document.querySelectorAll('.bio-card img, .molecule-card img')).every(image=>image.complete&&image.naturalWidth));
   await page.evaluate(()=>{document.querySelector('.conversation-scroll').scrollTop=0;});
   await page.mouse.move(5,5);
   await page.waitForTimeout(400);
   const scale=await page.evaluate(()=>devicePixelRatio);
   if(scale<2)throw new Error('README capture requires at least 2x display density.');
   const clip=await page.evaluate(()=>{
    const messages=document.querySelector('.messages').getBoundingClientRect();
    const prompt=document.querySelector('.message.user').getBoundingClientRect();
    const answer=document.querySelector('.message.assistant .answer-flow').getBoundingClientRect();
    const composer=document.querySelector('.composer-area').getBoundingClientRect();
    if(answer.bottom>composer.top)throw new Error('Demo answer must fit above the composer.');
    return {x:messages.x,y:prompt.y,width:messages.width,height:answer.bottom-prompt.y+12};
   });
   await page.screenshot({path:path.join(root,'docs/images/biology-chat-demo.png'),clip,scale:'device'});
   console.log(`README prompt and complete answer captured from BioEZ at ${scale}x density. Fixed demo response through the real backend, with no live provider calls.`);
  }else{
  await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'About',exact:true}).click();
  await expect(page.locator('.about-app-menu')).toBeVisible();await instance.evaluate(({BrowserWindow})=>{const win=BrowserWindow.getAllWindows()[0];win.setSize(1100,820);win.show();win.focus();});await page.bringToFront();
  await mkdir(path.join(root,'test-results/release'),{recursive:true});await page.screenshot({path:path.join(root,'test-results/release/about-curated.png')});
  console.log('CURATED PREVIEW OPEN: your profile, Application controls and Open source are separate; pill actions match. Close Settings to view the divider and biology cards.');
  await new Promise(resolve=>instance.on('close',resolve));
  }
 }else{
 await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'About',exact:true}).click();
 await expect(page.getByText('Application license: MIT.',{exact:false})).toBeVisible();
 await page.getByText(/Credits and Licenses \(/).click();await page.getByLabel('Search credits').fill('Vitrio');await page.locator('.credit-entry summary').filter({hasText:'Vitrio'}).click();await page.getByRole('button',{name:'Read License',exact:true}).click();await expect(page.locator('.license-reader pre')).toContainText('MIT');
 const result=await page.evaluate(()=>window.bioez.license('../../credentials').then(()=>false,()=>true));if(!result)throw new Error('License path traversal accepted.');
 await page.getByText('App Details',{exact:true}).click();await page.getByRole('button',{name:'Copy app information'}).click();await expect(page.getByRole('status')).toContainText('App information copied.');
 await mkdir(path.join(root,'test-results/release'),{recursive:true});await evidence(page,{path:path.join(root,'test-results/release/about.png')});
 await page.keyboard.press('Escape');
 await page.getByRole('textbox',{name:'Biology question'}).fill('Show D-glucose and map the lac operon');await page.getByRole('button',{name:'Send question',exact:true}).click();
 await expect(page.locator('.bio-card')).toBeVisible({timeout:60000});await expect(page.locator('.molecule-card')).toBeVisible({timeout:60000});await expect(page.getByRole('button',{name:'Stop generation'})).toHaveCount(0,{timeout:60000});await expect(page.getByRole('textbox',{name:'Biology question'}).or(page.getByRole('button',{name:'Open message box'})).first()).toBeVisible({timeout:60000});
 for(const width of [360,480,760]){
  await instance.evaluate(({BrowserWindow},width)=>BrowserWindow.getAllWindows()[0].setSize(width,900),width);
  // Measure the narrow-card case even when the desktop window has a larger minimum width.
  await page.locator('.bio-card').evaluate((el,width)=>{el.style.width=Math.min(width-32,340)+'px';el.style.maxWidth='100%';},width);
  const overlap=await page.locator('.bio-card figcaption').evaluate(el=>{
   const title=el.querySelector('strong')?.getBoundingClientRect();
   const other=(el.querySelector('.card-tools')||el.querySelector('.eyebrow'))?.getBoundingClientRect();
   if(!title||!other)return false;
   return title.left<other.right&&title.right>other.left&&title.top<other.bottom&&title.bottom>other.top;
  });if(overlap)throw new Error('Biology card header overlaps at '+width);
 }
 await evidence(page.locator('.bio-card'),{path:path.join(root,'test-results/release/bio-card-header.png')});
 const separator=await page.locator('.composer-area').evaluate(el=>{const s=getComputedStyle(el,'::before');return {height:s.height,image:s.backgroundImage,pointer:s.pointerEvents};});if(separator.height!=='1px'||!separator.image.includes('linear-gradient')||separator.pointer!=='none')throw new Error('Fading composer divider is missing.');
 if(process.argv.includes('--keep-open')){
  await instance.evaluate(({BrowserWindow})=>{const win=BrowserWindow.getAllWindows()[0];win.setSize(1100,820);win.show();win.focus();});
  await page.locator('.bio-card').evaluate(el=>{el.style.width='';el.style.maxWidth='';});
  await page.getByRole('button',{name:'Settings',exact:true}).click();await page.getByRole('button',{name:'About',exact:true}).click();
  await page.bringToFront();console.log('PREVIEW OPEN: About contains the new credits; close Settings to inspect the biology cards and fading separator. Isolated local fixture, not your API profile.');
  await new Promise(resolve=>instance.on('close',resolve));
 }
 if(errors.length)throw new Error(errors.join('\n'));console.log('About, offline credits/licenses, MIT, identifier safety, clipboard, header overlap and fading separator passed. Local fixture; no live model calls.');
}
}finally{await instance?.close().catch(()=>{});server.closeAllConnections();await new Promise(resolve=>server.close(resolve));await rm(profile,{recursive:true,force:true});}
