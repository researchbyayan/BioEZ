// Records the moving pictures on the home cards from the real 3D viewer. Run with the app built:
//   npm run build && node scripts/build-home-previews.mjs
import {_electron as electron} from '@playwright/test';
import {mkdtemp,rm,writeFile} from 'node:fs/promises';
import {execFileSync} from 'node:child_process';
import os from 'node:os';import path from 'node:path';
import {root,python} from './python-path.mjs';import {electronBinary} from './electron-target.mjs';

const FRAMES=48;
const clips=[
  // The whole body turns once while its systems lift apart and close again.
  {name:'explore',title:'Human Body',whole:true,expand:t=>.42*Math.sin(Math.PI*t)**2},
  {name:'quiz',title:'Human Brain',crop:.8},
];
const work=await mkdtemp(path.join(os.tmpdir(),'bioez-previews ')),profile=await mkdtemp(path.join(os.tmpdir(),'bioez-previews-profile '));
const app=await electron.launch({executablePath:electronBinary,args:['--use-mock-keychain',path.join(root,'electron/main.cjs')],env:{...process.env,BIOEZ_PROFILE:profile,BIOEZ_SESSION_ONLY:'1',BIOEZ_TEST_SKIP_PUBLIK:'1'}});
try{
  const page=await app.firstWindow();page.setDefaultTimeout(30000);
  const welcome=page.getByRole('dialog',{name:'Welcome to BioEZ'});
  if(await welcome.waitFor({timeout:12000}).then(()=>true,()=>false))await welcome.getByRole('radio',{name:/University/}).click();
  await page.addStyleTag({content:'.explorer-stage>*:not(canvas){opacity:0!important}.explorer-stage{background:#1d1826!important}'});
  await page.getByRole('button',{name:'Diagram Library',exact:true}).click();
  for(const clip of clips.filter(c=>!process.argv[2]||c.name===process.argv[2])){
    await page.getByLabel('Search diagrams').fill(clip.title);
    await page.locator('.library-card').filter({hasText:'3D Model'}).first().click();
    const canvas=page.locator('canvas.model-canvas.shown').last();await canvas.waitFor();
    const slider=page.getByLabel('Expand the model'),box=await canvas.boundingBox();
    if(clip.expand){await slider.fill('0.3');await page.waitForTimeout(6000);await slider.fill('0');await page.waitForTimeout(1500);}
    // One full turn is a drag as long as the canvas is tall.
    const step=box.height/FRAMES,y=box.y+box.height*.12,left=box.x+box.width*.2;let x=left;
    await page.mouse.move(x,y);await page.mouse.down();const began=Date.now();
    for(let i=0;i<FRAMES;i++){
      if(clip.expand)await slider.evaluate((el,v)=>{Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(el,String(v));el.dispatchEvent(new Event('input',{bubbles:true}));},clip.expand(i/FRAMES));
      x+=step;await page.mouse.move(x,y);
      // Copied right after the viewer draws, while the picture is still in the canvas; its background stays clear.
      const png=await canvas.evaluate(async(el,{crop=1,whole})=>{
        for(let k=0;k<2;k++)await new Promise(done=>requestAnimationFrame(done));
        let h=el.height*crop,w=Math.min(el.width,h*1.5);h=w/1.5;
        const c=document.createElement('canvas');c.width=420;c.height=280;const ctx=c.getContext('2d');ctx.imageSmoothingQuality='high';
        if(whole){const scale=Math.min(420/el.width,280/el.height)*1.04;ctx.drawImage(el,210-el.width*scale/2,140-el.height*scale/2,el.width*scale,el.height*scale);return c.toDataURL('image/png').split(',')[1];}
        ctx.drawImage(el,(el.width-w)/2,(el.height-h)/2,w,h,0,0,420,280);return c.toDataURL('image/png').split(',')[1];
      },{crop:clip.crop,whole:clip.whole});
      await writeFile(path.join(work,`${clip.name}-${String(i).padStart(3,'0')}.png`),Buffer.from(png,'base64'));
    }
    console.log(clip.name,'recorded in',Math.round((Date.now()-began)/1000)+'s');await page.mouse.up();await page.keyboard.press('Escape');await canvas.waitFor({state:'detached'});
    execFileSync(python,['-c',`
import glob,sys
from PIL import Image
work,name,out=sys.argv[1:]
frames=[Image.open(f).convert('RGBA') for f in sorted(glob.glob(glob.escape(work)+'/'+name+'-*.png'))]
frames[0].save(out+'.webp',save_all=True,append_images=frames[1:],duration=100,loop=0,quality=64,method=4)
frames[0].save(out+'-still.webp',quality=84,method=6)
print(name,len(frames),'frames')
`,work,clip.name,path.join(root,'frontend/src/home',clip.name)],{stdio:'inherit'});
  }
}finally{
  app.process().kill();
  // The app may still be writing its profile as it closes, so a few tries are normal.
  for(const dir of [work,profile])await rm(dir,{recursive:true,force:true,maxRetries:5,retryDelay:300}).catch(()=>{});
}
