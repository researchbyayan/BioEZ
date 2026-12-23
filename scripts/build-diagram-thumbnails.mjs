// Takes the library picture of every 3D model from the real viewer. Run after adding a model, with the app built:
//   npm run build && node scripts/build-diagram-thumbnails.mjs
// Models that already have a picture are skipped: delete a picture to take it again.
import {_electron as electron} from '@playwright/test';
import {mkdtemp,readFile,writeFile} from 'node:fs/promises';
import {existsSync} from 'node:fs';
import os from 'node:os';import path from 'node:path';
import {root} from './python-path.mjs';import {electronBinary} from './electron-target.mjs';

const thumbs=path.join(root,'frontend/src/diagrams/thumbs');
const models=JSON.parse(await readFile(path.join(root,'shared/diagrams.json'),'utf8')).filter(d=>d.kind==='model'&&!d.hidden).filter(d=>!existsSync(path.join(thumbs,d.id+'.webp')));
const profile=await mkdtemp(path.join(os.tmpdir(),'bioez-thumbs '));
const app=await electron.launch({executablePath:electronBinary,args:['--use-mock-keychain',path.join(root,'electron/main.cjs')],env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1',BIOEZ_TEST_SKIP_PUBLIK:'1'}});
try{
  const page=await app.firstWindow();page.setDefaultTimeout(20000);
  const welcome=page.getByRole('dialog',{name:'Welcome to BioEZ'});
  if(await welcome.waitFor({timeout:12000}).then(()=>true,()=>false))await welcome.getByRole('radio',{name:/University/}).click();
  await page.addStyleTag({content:'.explorer-stage>*:not(canvas){visibility:hidden!important}'});
  await page.getByRole('button',{name:'Diagram Library'}).click();
  for(const {id,title} of models){
    await page.getByLabel('Search diagrams').fill(title);
    await page.locator(`.library-card[title="${title}"]`).filter({hasText:'3D Model'}).click();
    const canvas=page.locator('canvas.model-canvas.shown').last();await canvas.waitFor();await page.waitForTimeout(700);
    const shot=(await canvas.screenshot()).toString('base64');
    // Trim to the middle, 3:2, and shrink.
    const webp=await page.evaluate(async data=>{const image=new Image();image.src='data:image/png;base64,'+data;await image.decode();const w=Math.min(image.width,image.height*1.5),h=w/1.5,c=document.createElement('canvas');c.width=420;c.height=280;c.getContext('2d').drawImage(image,(image.width-w)/2,(image.height-h)/2,w,h,0,0,420,280);return c.toDataURL('image/webp',.82).split(',')[1];},shot);
    await writeFile(path.join(thumbs,id+'.webp'),Buffer.from(webp,'base64'));
    await page.keyboard.press('Escape');await canvas.waitFor({state:'detached'});
  }
  console.log(models.length,'pictures taken');
}finally{app.process().kill();}
