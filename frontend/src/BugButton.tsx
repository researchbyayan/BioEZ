import {useEffect,useRef} from 'react';
import './publik-report.js';

// Fixed names only: never a chat title or anything the learner typed.
const visited:string[]=[];
export const visitedPage=(name:string)=>{if(visited[visited.length-1]!==name)visited.push(name);if(visited.length>8)visited.shift();};
export const openBugReport=()=>{globalThis.PublikReport?.openReport();};

/** Publik's Report a Bug button. The desktop app sends through its main process; the web version sends from the page. */
export function BugButton({className=''}:{className?:string}){
  const place=useRef<HTMLSpanElement>(null);
  useEffect(()=>PublikReport.mount({
    app:'BioEZ',version:__APP_VERSION__,target:place.current,pages:()=>visited,
    ...(window.bioez?.platform==='web'?{platform:'web' as const}:{}),
    colors:{bg:'#17121d',surface:'#ffffff0f',text:'#eeeeee',muted:'#a19aa8',line:'#ffffff24',font:'Inter,-apple-system,"Segoe UI",sans-serif'},
  }),[]);
  return <span ref={place} className={'bug-button '+className}/>;
}
