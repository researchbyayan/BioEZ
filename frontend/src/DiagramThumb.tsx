import {useEffect,useRef,useState} from 'react';
import {loadSection,type DiagramEntry} from './diagramCatalog';

// 3D models are pictured ahead of time (scripts/build-diagram-thumbnails.mjs): drawing thirty at once would stall the window.
const pictures=import.meta.glob<string>('./diagrams/thumbs/*.webp',{query:'?url',import:'default',eager:true});

/** Labels leave wide empty margins, so frame the drawing itself. */
function crop(root:Element){
  const holder=document.createElement('div');holder.style.cssText='position:absolute;visibility:hidden;pointer-events:none;width:900px;height:640px;left:-2000px;top:0';
  const copy=document.importNode(root,true) as unknown as SVGSVGElement;holder.append(copy);document.body.append(holder);
  try{
    const box=copy.getBBox(),x=Math.max(0,box.x),y=Math.max(0,box.y),w=Math.min(900,box.x+box.width)-x,h=Math.min(640,box.y+box.height)-y;
    if(w>0&&h>0){const pad=Math.max(w,h)*.07;root.setAttribute('viewBox',[x-pad,y-pad,w+pad*2,h+pad*2].join(' '));}
  }catch{/* keep the full frame */}
  holder.remove();
}

/** A small picture of a diagram, without its labels. Drawings load only as they scroll into view. */
export function DiagramThumb({entry}:{entry:Pick<DiagramEntry,'id'|'kind'>}){
  const box=useRef<HTMLSpanElement>(null),[src,setSrc]=useState(pictures[`./diagrams/thumbs/${entry.id}.webp`]||'');
  useEffect(()=>{
    if(src||entry.kind!=='section'||!box.current)return;
    let live=true;
    const load=()=>void loadSection(entry.id).then(text=>{
      const svg=new DOMParser().parseFromString(text,'image/svg+xml');
      svg.querySelectorAll('.labels,.region-bracket,.quiz-hit').forEach(g=>g.remove());
      crop(svg.documentElement);
      if(live)setSrc('data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg)));
    }).catch(()=>{});
    if(typeof IntersectionObserver==='undefined'){load();return()=>{live=false;};}
    const seen=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){seen.disconnect();load();}},{rootMargin:'200px'});
    seen.observe(box.current);
    return()=>{live=false;seen.disconnect();};
  },[entry.id,entry.kind,src]);
  return <span className="diagram-thumb" ref={box} aria-hidden="true">{src&&<img src={src} alt="" draggable={false}/>}</span>;
}
