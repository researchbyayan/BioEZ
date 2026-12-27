import {_electron as electron,expect} from '@playwright/test';
import {createServer} from 'node:http';
import {mkdtemp,readFile,rm,mkdir} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import {root} from './python-path.mjs';
import {evidence} from './evidence.mjs';
import {calmWindow} from './slow-machines.mjs';
process.env.BIOEZ_TEST_SKIP_PUBLIK='1'; // throwaway test profiles skip Sign in with publik
const calls=[];
const server=createServer((request,response)=>{
 let text='';request.on('data',c=>text+=c);request.on('end',()=>{
  if(request.url==='/v1/models'){response.writeHead(200,{'Content-Type':'application/json'});response.end(JSON.stringify({data:[{id:'chat-model'},{id:'vision-model'}]}));return;}
  const body=JSON.parse(text);calls.push(body);
  const vision=body.model==='vision-model';
  const images=body.messages.flatMap(m=>Array.isArray(m.content)?m.content:[]).filter(p=>p.type==='image_url');
  if(vision&&!images.length)throw new Error('Vision request lost the image');
  if(!vision&&images.length)throw new Error('Text model received raw images');
  const content=vision?'Visible structure: ethanol with a terminal OH. No stereochemistry indicated.':JSON.stringify({blocks:[{type:'markdown',text:'The image shows ethanol ($\\ce{C2H5OH}$).'},{type:'molecule',name:'Ethanol',label:'Ethanol',formula:'C2H6O'}]});
  response.writeHead(200,{'Content-Type':'text/event-stream'});response.end('data: '+JSON.stringify({choices:[{delta:{content}}]})+'\n\ndata: [DONE]\n\n');
 });
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
const profile=await mkdtemp(path.join(os.tmpdir(),'BioEZ dual API '));
let app;
try{
 const packaged=process.argv.includes('--packaged');
 const executable=process.env.BIOEZ_ELECTRON_EXE||path.join(root,'release',process.platform==='darwin'?(process.arch==='arm64'?'mac-arm64':'mac')+'/BioEZ.app/Contents/MacOS/BioEZ':process.platform==='win32'?'win-unpacked/BioEZ.exe':'linux-unpacked/bioez');
 const args=packaged?[]:[path.join(root,'electron/main.cjs')];
 if(process.argv.includes('--no-sandbox'))args.push('--no-sandbox');
 app=await electron.launch({...(packaged?{executablePath:executable}:{}),args,env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1'},timeout:60000});
 const page=await app.firstWindow();await calmWindow(page);const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await expect(page.getByRole('textbox',{name:'Biology question'})).toBeVisible({timeout:60000});
 const welcome=page.getByRole('dialog',{name:'Welcome to BioEZ'});
 if(await welcome.isVisible().catch(()=>false)||await welcome.waitFor({timeout:5000}).then(()=>true,()=>false))await welcome.getByRole('radio',{name:/University/}).click();
 const endpoint=`http://127.0.0.1:${server.address().port}/v1`;
 await page.evaluate(config=>window.bioez.request('saveConfig',config),{provider:'compatible',endpoint,model:'chat-model',api_key:'synthetic-chat-key'});
 await page.reload();
 await page.getByRole('button',{name:'Model settings'}).click();
 await page.getByRole('tab',{name:/Image Reader/}).click();
 await expect(page.getByText(/not an image generator/)).toBeVisible();
 await page.getByRole('radio',{name:/Custom/}).click();
 await page.getByLabel('API base URL').fill(endpoint);
 await page.getByLabel('API key',{exact:true}).fill('synthetic-vision-key');
 await expect(page.getByLabel('Model',{exact:true})).toBeVisible({timeout:30000});
 await page.getByLabel('Model',{exact:true}).selectOption('vision-model');
 await page.getByRole('button',{name:'Save and Connect'}).click();
 await expect(page.getByText(/Image reader connected/)).toBeVisible({timeout:30000});
 await mkdir(path.join(root,'test-results'),{recursive:true});
 await page.locator('dialog').evaluate(el=>{el.scrollTop=0;});
 await evidence(page,{path:path.join(root,'test-results/dual-api-settings.png')});
 await page.getByRole('button',{name:'Start Chatting'}).click();
 const data=(await readFile(path.join(root,'evaluation/fixtures/ethanol.png'))).toString('base64');
 await page.evaluate(data=>{const transfer=new DataTransfer();transfer.items.add(new File([Uint8Array.from(atob(data),c=>c.charCodeAt(0))],'ethanol.png',{type:'image/png'}));document.querySelector('.composer').dispatchEvent(new DragEvent('drop',{dataTransfer:transfer,bubbles:true,cancelable:true}));},data);
 await page.getByRole('textbox',{name:'Biology question'}).fill('Identify the molecule in this image.');
 await expect(page.locator('.attachment')).toHaveCount(1);
 await page.getByRole('button',{name:'Send question',exact:true}).click();
 await expect(page.locator('.molecule-card img')).toBeVisible({timeout:30000});
 await expect(page.locator('.molecule-card')).toContainText('Ethanol');
 await evidence(page,{path:path.join(root,'test-results/dual-api-answer.png')});
 const state=await page.evaluate(()=>window.bioez.request('getConfig'));
 if(state.config.model!=='chat-model'||state.vision_config.model!=='vision-model')throw new Error('Model roles overwrote one another');
 if(calls.filter(c=>c.model==='vision-model').length<2||calls.filter(c=>c.model==='chat-model').length<1)throw new Error('Expected both model roles to receive their requests.');
 if(!calls.some(call=>call.model==='chat-model'&&JSON.stringify(call.messages).includes('Visible structure: ethanol')))throw new Error('Observations never reached biology model');
 await page.getByRole('button',{name:'Model settings'}).click();
 await page.getByRole('tab',{name:/Image Reader/}).click();
 await page.getByRole('button',{name:'Disable image reader and remove its key'}).click();
 await expect.poll(()=>page.evaluate(async()=>!(await window.bioez.request('getConfig')).vision_config)).toBe(true);
 if(errors.length)throw new Error(errors.join('\n'));
 // Force an App initializer failure, before answer-level boundaries can help.
 await page.addInitScript(()=>{const original=Storage.prototype.getItem;Storage.prototype.getItem=function(key){if(key==='bioez-draft')throw new Error('Synthetic app-shell failure');return original.call(this,key);};});
 await page.reload();
 await expect(page.getByRole('heading',{name:'BioEZ could not display this view'})).toBeVisible();
 await expect(page.getByRole('button',{name:'Reload BioEZ'})).toBeVisible();
 await evidence(page,{path:path.join(root,'test-results/app-shell-recovery.png')});
 console.log('Dual API smoke passed: settings, independent keys/models, real image transport, observation handoff, rendering, disable, and app-shell render-failure containment.');
}finally{
 if(app)await app.close();server.closeAllConnections();await new Promise(resolve=>server.close(resolve));await rm(profile,{recursive:true,force:true});
}
