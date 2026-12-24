import {useId} from 'react';
import {LOGO} from './logoPaths';

const BOX={x:-40,y:-40,width:520,height:520};

/** The BioEZ mark for dark surfaces: a white double helix behind the bolt, with a clear gap between them. */
export function Logo({mini=false}:{mini?:boolean}){
  // Each copy needs its own ids: a gradient or mask shared with a hidden copy would not be drawn.
  const id='logo'+useId().replace(/\W/g,'');
  return <svg viewBox={LOGO.view} fill="none" aria-hidden="true" className={'logo-symbol '+(mini?'logo-symbol--mini':'logo-symbol--hero')}>
    <defs>
      <linearGradient id={id+'bolt'} x1="183.217" y1="26" x2="383.028" y2="331.953" gradientUnits="userSpaceOnUse"><stop stopColor="#D094FF"/><stop offset=".48" stopColor="#B765F5"/><stop offset="1" stopColor="#7913A7"/></linearGradient>
      <mask id={id+'gap'} maskUnits="userSpaceOnUse" {...BOX}><rect {...BOX} fill="#fff"/><path d={LOGO.bolt} fill="#000" stroke="#000" strokeWidth={LOGO.gap*2} strokeMiterlimit="9"/><path d={LOGO.beyond} fill="#000"/></mask>
      <mask id={id+'under'} maskUnits="userSpaceOnUse" {...BOX}><rect {...BOX} fill="#fff"/><path d={LOGO.crossing} stroke="#000" strokeWidth={LOGO.width+15}/></mask>
    </defs>
    <g mask={`url(#${id}gap)`} stroke="#fff"><path d={LOGO.rungs} strokeWidth={LOGO.rung}/><path d={LOGO.back} strokeWidth={LOGO.width} mask={`url(#${id}under)`}/><path d={LOGO.front} strokeWidth={LOGO.width}/><path d={LOGO.ends} fill="#fff" stroke="none"/></g>
    <path d={LOGO.bolt} fill={`url(#${id}bolt)`}/>
  </svg>;
}
