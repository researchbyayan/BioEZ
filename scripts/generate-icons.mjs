import {chromium} from '@playwright/test';
import {readFile,writeFile} from 'node:fs/promises';
import path from 'node:path';
import {root} from './python-path.mjs';
const logo=await readFile(path.join(root,'assets/icon-source.svg'),'utf8');
// Keep the alpha channel: the reference mark has no enclosing tile or checkerboard.
const icon=logo.replace('width="430" height="430"','width="1024" height="1024"');
await writeFile(path.join(root,'assets/icon.svg'),icon);
const browser=await chromium.launch();
try{
  const page=await browser.newPage({viewport:{width:1024,height:1024},deviceScaleFactor:1});
  await page.setContent(`<style>*{margin:0;padding:0}body{background:transparent}svg{display:block}</style>${icon}`);
  await page.screenshot({path:path.join(root,'assets/icon.png'),omitBackground:true});
  // Edge-to-edge tile for the installers, the white mark for the website, and the browser extension's sizes.
  const full=icon.replace('viewBox="-35 -35 500 500"','viewBox="0 0 430 430"'),mark=await readFile(path.join(root,'assets/logo.svg'),'utf8');
  for(const [svg,size,file] of [[full,1024,'assets/icon-full.png'],[mark,1024,'website/assets/logo.png'],...[16,32,48,128].map(n=>[full,n,`extension/icons/icon-${n}.png`])]){
    await page.setViewportSize({width:size,height:size});
    await page.setContent(`<style>*{margin:0;padding:0}body{background:transparent}svg{display:block;width:${size}px;height:${size}px}</style>${svg}`);
    await page.screenshot({path:path.join(root,file),omitBackground:true});
  }
}finally{await browser.close();}
