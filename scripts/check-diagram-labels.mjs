// Measures every 2D drawing: labels must stay inside the frame, never overlap, and no leader line may run through another label.
import {chromium} from '@playwright/test';
import {readFileSync,readdirSync} from 'node:fs';
const folder=new URL('../frontend/src/diagrams/sections/',import.meta.url);
const browser=await chromium.launch(),page=await browser.newPage({viewport:{width:900,height:640}});
let problems=0;
for(const file of readdirSync(folder).filter(f=>f.endsWith('.svg'))){
  await page.setContent(`<style>body{margin:0}svg{width:900px;height:640px;display:block}</style>${readFileSync(new URL(file,folder),'utf8')}`);
  const found=await page.evaluate(()=>{
    const texts=[...document.querySelectorAll('text')].map(t=>{const b=t.getBBox();return {name:t.textContent,l:b.x,r:b.x+b.width,t:b.y+3,b:b.y+b.height-3};}),out=[];
    for(const [i,a] of texts.entries()){
      if(a.l<2||a.r>898||a.t<0||a.b>640)out.push(`"${a.name}" leaves the frame`);
      for(const b of texts.slice(i+1))if(a.l<b.r&&b.l<a.r&&a.t<b.b&&b.t<a.b)out.push(`"${a.name}" overlaps "${b.name}"`);
      for(const line of document.querySelectorAll('.labels line')){
        const [x,y,X,Y]=['x1','y1','x2','y2'].map(k=>line[k].baseVal.value);
        for(let s=0;s<=1;s+=.01){const px=x+(X-x)*s,py=y+(Y-y)*s;if(px>a.l+1&&px<a.r-1&&py>a.t+1&&py<a.b-1){out.push(`a line runs through "${a.name}"`);break;}}
      }
    }
    const lines=[...document.querySelectorAll('.labels line')].map(l=>['x1','y1','x2','y2'].map(k=>l[k].baseVal.value));
    const side=(p,q,r)=>Math.sign((q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]));
    lines.forEach((a,i)=>lines.slice(i+1).forEach(b=>{const [p,q,r,s]=[a.slice(0,2),a.slice(2),b.slice(0,2),b.slice(2)];if(side(p,q,r)*side(p,q,s)<0&&side(r,s,p)*side(r,s,q)<0)out.push(`two lines cross near ${a.map(Math.round)} and ${b.map(Math.round)}`);}));
    return out;
  });
  for(const line of found)console.log(`${file}: ${line}`);
  problems+=found.length;
}
await browser.close();
console.log(problems?`${problems} label problems`:'Every label is clear.');
process.exitCode=problems?1:0;
