// Browser extension → BioEZ: loads the real extension in Chromium, sends a screenshot to the running app over
// the loopback bridge, and checks that BioEZ opens it as a new question and answers it.
import {_electron as electron,chromium,expect} from '@playwright/test';
import {mkdir,mkdtemp,rm,writeFile} from 'node:fs/promises';
import {createServer} from 'node:http';
import os from 'node:os';
import path from 'node:path';
import {root} from './python-path.mjs';
process.env.BIOEZ_TEST_SKIP_PUBLIK='1'; // throwaway test profiles skip Sign in with publik
const packaged=process.argv.includes('--packaged');
const profile=await mkdtemp(path.join(os.tmpdir(),'BioEZ extension profile '));
const browserProfile=await mkdtemp(path.join(os.tmpdir(),'BioEZ extension browser '));
let sawImage=false;
const server=createServer((request,response)=>{
  let body='';request.on('data',chunk=>body+=chunk);request.on('end',()=>{
    if(request.headers.authorization!=='Bearer smoke-test-key'){response.writeHead(401);response.end();return;}
    if(request.url==='/v1/models'){response.writeHead(200,{'Content-Type':'application/json'});response.end(JSON.stringify({data:[{id:'smoke-model'}]}));return;}
    if(body.includes('image_url'))sawImage=true;
    response.writeHead(200,{'Content-Type':'text/event-stream'});
    const blocks=body.includes('Why the mitochondria')?[{type:'markdown',text:'Mitochondria run oxidative phosphorylation, which makes most of the cell’s ATP.'}]
      :[{type:'markdown',text:'The screenshot asks which organelle makes most ATP: the **mitochondrion**.'}];
    response.write('data: '+JSON.stringify({choices:[{delta:{content:'```json\n'+JSON.stringify({blocks})+'\n```'}}]})+'\n\n');
    response.end('data: [DONE]\n\n');
  });
});
await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve);});
const endpoint=`http://127.0.0.1:${server.address().port}/v1`;
const executablePath=packaged?(process.env.BIOEZ_ELECTRON_EXE||path.join(root,'release',process.platform==='darwin'?(process.arch==='arm64'?'mac-arm64':'mac')+'/BioEZ.app/Contents/MacOS/BioEZ':process.platform==='win32'?'win-unpacked/BioEZ.exe':'linux-unpacked/bioez')):undefined;
let app,browser;
await mkdir(path.join(root,'test-results'),{recursive:true});
try{
  // Load the extension first, so its ID can be allowed ahead of time (the real app asks once in a dialog).
  browser=await chromium.launchPersistentContext(browserProfile,{channel:process.env.BIOEZ_EXTENSION_BROWSER||'chromium',headless:!process.env.BIOEZ_EXTENSION_BROWSER,args:[`--disable-extensions-except=${path.join(root,'extension')}`,`--load-extension=${path.join(root,'extension')}`]});
  const worker=browser.serviceWorkers()[0]||await browser.waitForEvent('serviceworker');
  const origin=`chrome-extension://${new URL(worker.url()).host}`; // URL.origin is "null" for extension URLs
  await writeFile(path.join(profile,'extension-trust.json'),JSON.stringify({allowed:[origin],denied:[]}));
  app=await electron.launch({...(packaged?{executablePath,args:[]}:{args:[path.join(root,'electron','main.cjs')]}),env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1'},timeout:60000});
  const page=await app.firstWindow();
  await page.evaluate(()=>localStorage.setItem('bioez-level','undergraduate'));
  await page.evaluate(config=>window.bioez.request('saveConfig',config),{provider:'compatible',endpoint,model:'smoke-model',api_key:'smoke-test-key'});
  await page.reload();
  await expect(page.getByRole('heading',{name:/Biology, clearer/})).toBeVisible({timeout:30000});
  // A page that is not an extension is refused.
  const refused=await page.evaluate(()=>fetch('http://127.0.0.1:47824/ping').then(r=>r.status,()=>'blocked'));
  if(refused===200)throw new Error('The bridge answered a non-extension origin.');
  // The real extension's service worker reaches the bridge and sends a screenshot.
  const ping=await worker.evaluate(()=>fetch('http://127.0.0.1:47824/ping').then(r=>r.json()));
  if(ping.app!=='bioez')throw new Error('The extension could not reach BioEZ: '+JSON.stringify(ping));
  const tab=await browser.newPage();
  await tab.setContent('<h1 style="font:40px sans-serif">Which organelle makes most of a cell’s ATP?</h1>');
  const image='data:image/png;base64,'+(await tab.screenshot()).toString('base64');
  const sent=await worker.evaluate(async image=>{const r=await fetch('http://127.0.0.1:47824/capture',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({image,title:'Homework',url:'https://example.test/hw',instruction:''})});return {status:r.status,body:await r.json()};},image);
  if(sent.status!==200)throw new Error('Capture refused: '+JSON.stringify(sent.body));
  // The app window stays as it was: the answer is made in the background and saved to history.
  await expect.poll(()=>worker.evaluate(id=>fetch('http://127.0.0.1:47824/result?id='+id,{method:'POST'}).then(r=>r.json()).then(b=>b.status+(b.error?': '+b.error:'')),sent.body.id),{timeout:60000}).toBe('done');
  await expect(page.locator('.message.user')).toHaveCount(0);
  await expect.poll(()=>sawImage,{timeout:60000}).toBe(true); // the screenshot reached the model
  // The side panel shows the same answer, drawn with the app's renderer, and asks a follow-up in the same chat.
  const empty=await browser.newPage();await empty.setViewportSize({width:420,height:860});
  await empty.goto(`${origin}/panel/panel.html`);await expect(empty.getByText('What should I solve?')).toBeVisible();
  await empty.screenshot({path:path.join(root,'test-results','extension-panel-empty.png')});await empty.close();
  await worker.evaluate(({id,image})=>chrome.storage.session.set({thread:[{id,kind:'screenshot',title:'Question 25 of 47 - Chapter 20 - Selected Problems',image,at:Date.now()}]}),{id:sent.body.id,image});
  const panel=await browser.newPage();
  await panel.setViewportSize({width:420,height:860}); // the size of a browser side panel
  await panel.goto(`${origin}/panel/panel.html`);
  await expect(panel.getByText('Connected')).toBeVisible({timeout:15000});
  const result=await panel.evaluate(id=>fetch('http://127.0.0.1:47824/result?id='+id,{method:'POST'}).then(async r=>r.status+' '+(await r.text()).slice(0,300)),sent.body.id);
  if(process.env.BIOEZ_DEBUG)console.log('result:',result,'\npanel:',(await panel.locator('body').innerText()).slice(0,500));
  await expect(panel.getByText('mitochondrion')).toBeVisible({timeout:15000});
  await panel.getByLabel('Ask a follow-up').fill('Why the mitochondria?');
  await panel.getByRole('button',{name:'Send'}).click();
  await expect(panel.getByText('Mitochondria run oxidative')).toBeVisible({timeout:60000});
  if(process.env.BIOEZ_DEBUG)console.log('follow-up style:',await panel.getByText('Mitochondria run oxidative').evaluate(e=>{const out=[];for(let n=e;n&&n!==document.body;n=n.parentElement){const s=getComputedStyle(n);out.push(n.className+' color='+s.color+' opacity='+s.opacity);}return out.join('\n');}));
  await panel.screenshot({path:path.join(root,'test-results','extension-panel.png')});
  console.log('Extension smoke passed: extension-only bridge, screenshot capture, new question, answer, side panel, follow-up.');
}finally{
  await browser?.close().catch(()=>{});
  await app?.close().catch(()=>{});
  server.close();
  await rm(profile,{recursive:true,force:true});await rm(browserProfile,{recursive:true,force:true});
}
