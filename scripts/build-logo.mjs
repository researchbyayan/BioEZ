// The BioEZ mark: a right-handed double helix behind a lightning bolt, with a clear gap between them.
// Run `npm run icons` to redraw every logo and icon file from here.
import {writeFile} from 'node:fs/promises';
import path from 'node:path';
import {root} from './python-path.mjs';

const BOLT='M269.085 26H421.811L324.8 172.171H404.769L191.083 397L253.353 232.475H183.217L269.085 26Z';
// Everything to the right of the bolt's left edge, so no strand shows on its far side.
const BEYOND='M301 -50H480V480H156L191 397L253 232.475H183.217Z';
// The mark without a tile, centred with a sliver of room on every side.
const VIEW='-11 -5.5 434 434';
const WIDTH=31,RUNG=12,GAP=18,TILE='#E5E5E5';
const HELIX={cx:148,cy:221,length:352,amp:104,tilt:8,from:-.18,to:1.11};
// Bonds: height where they cross x=142, and slope. They level out towards both ends.
const BONDS=[[40,0],[66,0],[92,.02],[118,.05],[145,.09],[172,.14],[290,.14],[320,.095],[350,.045],[380,0]];
const TOP=.045,BASE=.965;
const round=n=>Math.round(n*10)/10;

function helix({cx,cy,length,amp,tilt,from,to}){
  const a=tilt*Math.PI/180;
  const at=(t,side)=>{const y=((t-from)/(to-from)-.5)*length,x=side*amp*Math.cos(t*Math.PI);return `${round(cx+x*Math.cos(a)-y*Math.sin(a))} ${round(cy+x*Math.sin(a)+y*Math.cos(a))}`;};
  const line=(side,t0,t1)=>{const n=Math.ceil((t1-t0)*48);return 'M'+Array.from({length:n+1},(_,i)=>at(t0+(t1-t0)*i/n,side)).join('L');};
  // A strand end that flares outwards, leaving the strand along its own direction so the join is smooth.
  const flare=(side,t,way,left,right)=>{
    const [x0,y0]=at(t-.005,side).split(' ').map(Number),[x1,y1]=at(t+.005,side).split(' ').map(Number),d=Math.hypot(x1-x0,y1-y0)*way,ux=(x1-x0)/d,uy=(y1-y0)/d;
    const [x,y]=at(t,side).split(' ').map(Number),n=way*WIDTH/2,L=[x+uy*n,y-ux*n],R=[x-uy*n,y+ux*n],flip=L[0]>R[0],[l,r]=flip?[R,L]:[L,R],reach=30;
    const edge=(p,q,lean)=>`C${round(p[0]+ux*reach)} ${round(p[1]+uy*reach)} ${round(q[0]+lean)} ${round(q[1]-way*26)} ${q.join(' ')}`;
    const back=(q,p,lean)=>`C${round(q[0]+lean)} ${round(q[1]-way*26)} ${round(p[0]+ux*reach)} ${round(p[1]+uy*reach)} ${p.map(round).join(' ')}`;
    return `M${l.map(round).join(' ')}${edge(l,left,14)}L${right.join(' ')}${back(right,r,-5)}Z`;
  };
  // Right-handed: where they cross, the strand that rises to the right is in front.
  return {back:line(-1,TOP-.012,to),front:line(1,from,BASE+.012),ends:flare(-1,TOP,-1,[26,26],[85,26])+flare(1,BASE,1,[-10,397],[49,397]),crossing:line(1,.3,.7),rungs:BONDS.map(([y,s])=>{const x=y<220?62+Math.max(0,y-110)*.55:24+Math.max(0,345-y)*.85;return `M${round(x)} ${round(y+s*(x-142))}L290 ${round(y+s*148)}`;}).join('')};
}

const h=helix(HELIX),BOX='x="-40" y="-40" width="520" height="520"';
const mark=color=>`<defs><linearGradient id="bolt" x1="183.217" y1="26" x2="383.028" y2="331.953" gradientUnits="userSpaceOnUse"><stop stop-color="#D094FF"/><stop offset=".48" stop-color="#B765F5"/><stop offset="1" stop-color="#7913A7"/></linearGradient>`
  +`<mask id="gap" maskUnits="userSpaceOnUse" ${BOX}><rect ${BOX} fill="#fff"/><path d="${BOLT}" fill="#000" stroke="#000" stroke-width="${GAP*2}" stroke-miterlimit="9"/><path d="${BEYOND}" fill="#000"/></mask>`
  +`<mask id="under" maskUnits="userSpaceOnUse" ${BOX}><rect ${BOX} fill="#fff"/><path d="${h.crossing}" stroke="#000" stroke-width="${WIDTH+15}"/></mask></defs>`
  +`<g mask="url(#gap)" stroke="${color}"><path d="${h.rungs}" stroke-width="${RUNG}"/><path d="${h.back}" stroke-width="${WIDTH}" mask="url(#under)"/><path d="${h.front}" stroke-width="${WIDTH}"/><path d="${h.ends}" fill="${color}" stroke="none"/></g><path d="${BOLT}" fill="url(#bolt)"/>`;
const tile=open=>`${open}<rect width="430" height="430" rx="96" fill="${TILE}"/><g transform="translate(42 37.3) scale(.84)">${mark('#090909')}</g></svg>`;
const put=(file,text)=>writeFile(path.join(root,file),text),plain='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 430 430" fill="none">';

await put('assets/icon-source.svg',tile('<svg xmlns="http://www.w3.org/2000/svg" width="430" height="430" viewBox="-35 -35 500 500" fill="none">'));
await put('assets/logo.svg',`${plain.replace('0 0 430 430',VIEW)}${mark('#fff')}</svg>`);
await put('frontend/public/logo.svg',tile(plain));
await put('frontend/src/logoPaths.ts',`/** Drawn by scripts/build-logo.mjs. */\nexport const LOGO=${JSON.stringify({view:VIEW,bolt:BOLT,beyond:BEYOND,...h,width:WIDTH,rung:RUNG,gap:GAP})};\n`);
