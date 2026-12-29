import {memo} from 'react';

export type GlassMode='on'|'off';

// On unless switched off in Preferences (an earlier "follow system" choice counts as on).
export function storedGlassMode():GlassMode{
  try{return localStorage.getItem('bioez-glass-effects')==='off'?'off':'on';}
  catch{return 'on';}
}

// Static ambient violet gradients behind the opaque app shell. Specular rim borders are pure CSS
// so idle CPU/GPU stays at zero (no 60fps requestAnimationFrame loop or SVG feDisplacementMap).
export const GlassEdges=memo(function GlassEdges({mode}:{mode:GlassMode}){
  if(mode==='off')return null;
  return <div className="glass-scene" aria-hidden="true">
    <span className="glass-light one"/>
    <span className="glass-light two"/>
    <span className="glass-light three"/>
  </div>;
});
