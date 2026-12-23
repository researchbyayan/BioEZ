// The BioEZ mark: a right-handed double helix behind a lightning bolt, with a clear gap between them.
// Run `npm run icons` to redraw every logo and icon file from here.
import {writeFile} from 'node:fs/promises';
import path from 'node:path';
import {root} from './python-path.mjs';

const BOLT='M269.085 26H421.811L324.8 172.171H404.769L191.083 397L253.353 232.475H183.217L269.085 26Z';
// Everything to the right of the bolt's left edge, so no strand shows on its far side.
const BEYOND='M301 -50H480V480H156L191 397L253 232.475H183.217Z';
const WIDTH=31,RUNG=12,GAP=15,TILE='#E5E5E5';
const HELIX={cx:156,cy:221,length:352,amp:104,tilt:8,from:-.18,to:1.11,rungs:[-.05,.065,.175,.285,.72,.82,.92,1.015]};
const round=n=>Math.round(n*10)/10;

function helix({cx,cy,length,amp,tilt,from,to,rungs}){
  const a=tilt*Math.PI/180;
  const at=(t,side)=>{const y=((t-from)/(to-from)-.5)*length,x=side*amp*Math.cos(t*Math.PI);return `${round(cx+x*Math.cos(a)-y*Math.sin(a))} ${round(cy+x*Math.sin(a)+y*Math.cos(a))}`;};
  const line=(side,t0,t1)=>{const n=Math.ceil((t1-t0)*48);return 'M'+Array.from({length:n+1},(_,i)=>at(t0+(t1-t0)*i/n,side)).join('L');};
  // Right-handed: where they cross, the strand that rises to the right is in front.
  return {back:line(-1,from,to),front:line(1,from,to),crossing:line(1,.3,.7),rungs:rungs.map(t=>`M${at(t,1)}L${at(t,-1)}`).join('')};
}

const h=helix(HELIX),BOX='x="-40" y="-40" width="520" height="520"';
const mark=color=>`<defs><linearGradient id="bolt" x1="183.217" y1="26" x2="383.028" y2="331.953" gradientUnits="userSpaceOnUse"><stop stop-color="#D094FF"/><stop offset=".48" stop-color="#B765F5"/><stop offset="1" stop-color="#7913A7"/></linearGradient>`
  +`<mask id="gap" maskUnits="userSpaceOnUse" ${BOX}><rect ${BOX} fill="#fff"/><path d="${BOLT}" fill="#000" stroke="#000" stroke-width="${GAP*2}" stroke-miterlimit="9"/><path d="${BEYOND}" fill="#000"/></mask>`
  +`<mask id="under" maskUnits="userSpaceOnUse" ${BOX}><rect ${BOX} fill="#fff"/><path d="${h.crossing}" stroke="#000" stroke-width="${WIDTH+15}"/></mask></defs>`
  +`<g mask="url(#gap)" stroke="${color}"><path d="${h.rungs}" stroke-width="${RUNG}"/><path d="${h.back}" stroke-width="${WIDTH}" mask="url(#under)"/><path d="${h.front}" stroke-width="${WIDTH}"/></g><path d="${BOLT}" fill="url(#bolt)"/>`;
const tile=open=>`${open}<rect width="430" height="430" rx="96" fill="${TILE}"/><g transform="translate(27 33.5) scale(.86)">${mark('#090909')}</g></svg>`;
const put=(file,text)=>writeFile(path.join(root,file),text),plain='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 430" fill="none">';

await put('assets/icon-source.svg',tile('<svg xmlns="http://www.w3.org/2000/svg" width="430" height="430" viewBox="-35 -35 500 500" fill="none">'));
await put('assets/logo.svg',`${plain}${mark('#fff')}</svg>`);
await put('frontend/public/logo.svg',tile(plain));
await put('frontend/src/logoPaths.ts',`/** Drawn by scripts/build-logo.mjs. */\nexport const LOGO=${JSON.stringify({bolt:BOLT,beyond:BEYOND,...h,width:WIDTH,rung:RUNG,gap:GAP})};\n`);
