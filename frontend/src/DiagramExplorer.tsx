import {useEffect,useMemo,useRef,useState,type PointerEvent as ReactPointerEvent} from 'react';
import {createPortal} from 'react-dom';
import {Dialog} from './Dialog';
import {createExploder} from './explodeModel';
import {DiagramThumb} from './DiagramThumb';
import {DIAGRAMS,DIAGRAM_BY_ID,GROUP_ORDER,ORGANISMS,ModelLoadError,shortTitle,viewName,loadModel,loadSection,type DiagramEntry,type Part} from './diagramCatalog';
import type {ModelDownloadStatus} from './types';

let webglOk:boolean|null=null;
export const webgl=()=>{if(webglOk!==null)return webglOk;try{const c=document.createElement('canvas');const gl=c.getContext('webgl2')||c.getContext('webgl');gl?.getExtension('WEBGL_lose_context')?.loseContext();return webglOk=!!gl;}catch{return webglOk=false;}};

/** Starts work only once the element is on screen, so a long chat doesn't open many WebGL contexts. */
function useVisible(ref:React.RefObject<HTMLElement|null>,always:boolean){
  const [visible,setVisible]=useState(always);
  useEffect(()=>{if(always||visible||!ref.current)return;const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect();}},{rootMargin:'200px'});observer.observe(ref.current);return()=>observer.disconnect();},[always,visible,ref]);
  return visible;
}

function PartList({parts,active,hidden,onHover,onSelect,onToggle,onSetHidden}:{parts:Part[];active:string|null;hidden?:Set<string>;onHover:(id:string|null)=>void;onSelect:(id:string)=>void;onToggle?:(id:string)=>void;onSetHidden?:(ids:Set<string>)=>void}){
  const [filter,setFilter]=useState('');
  const shown=useMemo(()=>filter?parts.filter(p=>p.label.toLowerCase().includes(filter.toLowerCase())):parts,[parts,filter]);
  const visible=parts.length-(hidden?.size||0);
  const {systems,bySystem}=useMemo(()=>{
    const map=new Map<string,string[]>();
    for(const p of parts){if(p.system){const list=map.get(p.system);if(list)list.push(p.id);else map.set(p.system,[p.id]);}}
    return {systems:[...map.keys()],bySystem:map};
  },[parts]);
  const ids=(list:Part[])=>new Set(list.map(p=>p.id));
  return <div className="explorer-parts-panel">
    {(parts.length>8||onSetHidden)&&<div className="parts-toolbar">
      {parts.length>8&&<input className="parts-filter" type="search" placeholder={`Filter ${parts.length} parts`} value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Filter parts"/>}
      {onSetHidden&&hidden&&systems.length>1&&<div className="parts-bulk" role="group" aria-label="Show or hide systems">{systems.map(system=>{
        const own=bySystem.get(system)!,on=own.some(partId=>!hidden.has(partId));
        return <button type="button" key={system} aria-pressed={on} onClick={()=>onSetHidden(on?new Set([...hidden,...own]):new Set([...hidden].filter(partId=>!own.includes(partId))))}>{system}</button>;})}</div>}
      {onSetHidden&&hidden&&<div className="parts-bulk" role="group" aria-label="Show or hide parts">
        <span className="parts-count">{visible}/{parts.length} shown</span>
        <button type="button" onClick={()=>onSetHidden(new Set([...hidden].filter(id=>!shown.some(p=>p.id===id))))} disabled={!shown.some(p=>hidden.has(p.id))}>Show All</button>
        <button type="button" onClick={()=>onSetHidden(new Set([...hidden,...ids(shown)]))} disabled={shown.every(p=>hidden.has(p.id))}>Hide All</button>
        <button type="button" onClick={()=>onSetHidden(new Set(parts.filter(p=>p.id!==active).map(p=>p.id)))} disabled={!active} title="Hide everything except the selected part">Only Selected</button>
      </div>}
    </div>}
    <ul className="explorer-parts" aria-label="Parts">{shown.map(p=><li key={p.id} className={hidden?.has(p.id)?'is-hidden':''}>
      <button type="button" className="explorer-part" aria-pressed={active===p.id} onMouseEnter={()=>onHover(p.id)} onMouseLeave={()=>onHover(null)} onFocus={()=>onHover(p.id)} onBlur={()=>onHover(null)} onClick={()=>onSelect(p.id)} title="Click to zoom to this part">
        {p.colour&&<span className="explorer-swatch" style={{background:p.colour}}/>}<span className="explorer-part-label">{p.label}</span>
      </button>
      {onToggle&&<button type="button" className="explorer-eye" aria-label={`${hidden?.has(p.id)?'Show':'Hide'} ${p.label}`} aria-pressed={!hidden?.has(p.id)} onClick={()=>onToggle(p.id)}><i className={hidden?.has(p.id)?'fas fa-eye-slash':'fas fa-eye'} aria-hidden="true"/></button>}
    </li>)}{!shown.length&&<li className="parts-empty">No part matches “{filter}”.</li>}</ul>
  </div>;
}

function Info({part,onDetail}:{part:Part|undefined;onDetail?:(id:string)=>void}){
  const detail=part?.detail?DIAGRAMS.find(d=>d.id===part.detail):undefined;
  return <div className="explorer-info" aria-live="polite">{part?<><strong>{part.label}</strong>{part.info&&<p>{part.info}</p>}
    {detail&&onDetail&&<button type="button" className="detail-link" onClick={()=>onDetail(detail.id)}>Explore the {part.label.toLowerCase()} in detail <i className="fas fa-arrow-right" aria-hidden="true"/></button>}</>
    :<p className="muted">Point at a part to see its name. Click it to zoom in.</p>}</div>;
}

export type Cut={mode:'off'|'ts'|'ls';t:number};
export interface QuizFeedback{partId:string;status:'correct'|'wrong'|'reveal';partIds?:string[]}
interface ViewerProps {expand?:number;setExpand?:(value:number)=>void;cut?:Cut;toolsTarget?:HTMLElement|null;entry:DiagramEntry;focus?:string;compact?:boolean;hologram:boolean;onParts?:(parts:Part[])=>void;active:string|null;setActive:(id:string|null)=>void;zoomTo:{id:string;n:number}|null;hidden?:Set<string>;quizMode?:boolean;onPartClick?:(partId:string,hitPartIds?:string[])=>void;quizFeedback?:QuizFeedback|null;onFallbackChange?:(fallback:boolean)=>void}

/* ---------- 2D sections (T.S. / L.S. / V.S.) ---------- */
function SectionViewer({entry,focus,compact,hologram,onParts,active,setActive,zoomTo,toolsTarget,quizMode=false,onPartClick,quizFeedback}:ViewerProps){
  const host=useRef<HTMLDivElement>(null),stage=useRef<HTMLDivElement>(null);
  const [labels,setLabels]=useState(!quizMode),[error,setError]=useState(''),[ready,setReady]=useState(false);
  const [view,setView]=useState({x:0,y:0,k:1,animate:false});
  const drag=useRef<{x:number;y:number;vx:number;vy:number;moved:boolean}|null>(null);
  useEffect(()=>{let live=true;loadSection(entry.id).then(svg=>{
    if(!live||!host.current)return;
    // Bundled, first-party SVG (never model output), so it is safe to place inline for hover highlighting.
    host.current.innerHTML=svg;
    const root=host.current.querySelector('svg');root?.removeAttribute('width');root?.removeAttribute('height');
    onParts?.(Array.from(host.current.querySelectorAll<SVGGElement>('g.part')).map(g=>({id:g.id,label:g.dataset.label||g.id,info:g.dataset.info||''})));
    setReady(true);
  }).catch(()=>live&&setError('This diagram could not be loaded.'));return()=>{live=false;};},[entry.id]);
  useEffect(()=>{const root=host.current;if(!root)return;
    if(quizMode){
      root.querySelectorAll('g.part').forEach(g=>g.classList.remove('is-active'));
      root.querySelector('svg')?.classList.remove('has-active');
      return;
    }
    root.querySelectorAll('g.part').forEach(g=>g.classList.toggle('is-active',g.id===active));
    root.querySelector('svg')?.classList.toggle('has-active',!!active);
  },[active,ready,quizMode]);
  useEffect(()=>{const root=host.current;if(!root)return;
    const ids=new Set(quizMode?(quizFeedback?.partIds?.length?quizFeedback.partIds:quizFeedback?.partId?[quizFeedback.partId]:[]):[]);
    const status=quizMode?quizFeedback?.status:undefined;
    root.querySelectorAll('g.part').forEach(g=>{
      const hit=ids.has(g.id);
      g.classList.toggle('is-quiz-correct',hit&&status==='correct');
      g.classList.toggle('is-quiz-wrong',hit&&status==='wrong');
      g.classList.toggle('is-quiz-reveal',hit&&status==='reveal');
    });
    root.querySelector('svg')?.classList.toggle('has-quiz-reveal',status==='reveal'&&ids.size>0);
  },[quizFeedback,quizMode,ready]);
  useEffect(()=>{host.current?.querySelector('svg')?.classList.toggle('labels-hidden',quizMode||!labels);},[labels,ready,quizMode]);
  // Zoom so the part fills about half the stage, centred.
  const frame=(id:string)=>{
    const part=host.current?.querySelector<SVGGElement>(`g.part#${CSS.escape(id)}`),box=stage.current?.getBoundingClientRect(),svgBox=host.current?.getBoundingClientRect();
    if(!part||!box||!svgBox)return;
    const r=part.getBoundingClientRect(),k0=view.k;
    const bx=(r.left-svgBox.left)/k0,by=(r.top-svgBox.top)/k0,bw=r.width/k0,bh=r.height/k0;
    const k=Math.max(1,Math.min(5,Math.min(box.width*0.5/bw,box.height*0.5/bh)));
    setView({k,x:box.width/2-(bx+bw/2)*k,y:box.height/2-(by+bh/2)*k,animate:true});setActive(id);
  };
  useEffect(()=>{if(ready&&focus&&!quizMode)requestAnimationFrame(()=>frame(focus));},[ready,focus,quizMode]);
  useEffect(()=>{if(ready&&zoomTo&&!quizMode)frame(zoomTo.id);},[zoomTo,quizMode]);
  const zoom=(factor:number,cx?:number,cy?:number)=>setView(v=>{const k=Math.max(.6,Math.min(8,v.k*factor));const r=stage.current?.getBoundingClientRect();const px=cx??(r?r.width/2:0),py=cy??(r?r.height/2:0);return {k,x:px-(px-v.x)*k/v.k,y:py-(py-v.y)*k/v.k,animate:false};});
  const tools=<div className="explorer-tools"><button type="button" aria-label="Zoom in" title="Zoom in" onClick={()=>zoom(1.25)}><i className="fas fa-plus"/></button><button type="button" aria-label="Zoom out" title="Zoom out" onClick={()=>zoom(1/1.25)}><i className="fas fa-minus"/></button><button type="button" aria-label="Reset view" title="Reset view" onClick={()=>{setView({x:0,y:0,k:1,animate:true});setActive(null);}}><i className="fas fa-compress"/></button>{!quizMode&&<button type="button" className="text-tool" aria-pressed={labels} onClick={()=>setLabels(!labels)}>{labels?'Hide Labels':'Show Labels'}</button>}</div>;
  const pointerDown=(e:ReactPointerEvent)=>{drag.current={x:e.clientX,y:e.clientY,vx:view.x,vy:view.y,moved:false};};
  const pointerMove=(e:ReactPointerEvent)=>{
    if(drag.current&&(e.buttons&1)){const dx=e.clientX-drag.current.x,dy=e.clientY-drag.current.y;if(Math.abs(dx)+Math.abs(dy)>3)drag.current.moved=true;setView(v=>({...v,x:drag.current!.vx+dx,y:drag.current!.vy+dy,animate:false}));return;}
    if(quizMode)return;
    const part=(e.target as Element).closest?.('g.part');setActive(part?part.id:null);
  };
  const pointerUp=(e:ReactPointerEvent)=>{const wasDrag=drag.current?.moved;drag.current=null;if(wasDrag)return;
    if(quizMode){
      const hits:string[]=[];
      const direct=(e.target as Element).closest?.('g.part');
      if(direct&&host.current?.contains(direct)&&direct.id)hits.push(direct.id);
      if(typeof document.elementsFromPoint==='function'){
        // Many parts are thin lines or dots, so a click just beside one counts too.
        for(const [dx,dy] of [[0,0],[8,0],[-8,0],[0,8],[0,-8],[5,5],[-5,5],[5,-5],[-5,-5]])for(const el of document.elementsFromPoint(e.clientX+dx,e.clientY+dy)){
          const g=el.closest?.('g.part');
          if(g&&host.current?.contains(g)&&g.id&&!hits.includes(g.id))hits.push(g.id);
        }
      }
      if(hits.length)onPartClick?.(hits[0],hits);
      return;
    }
    const part=(e.target as Element).closest?.('g.part');if(part)frame(part.id);};
  return <div className={'explorer-stage section'+(hologram?' hologram':'')+(compact?' compact':'')+(quizMode?' quiz-mode':'')} ref={stage}
    onWheel={e=>{if(compact&&!quizMode&&!e.ctrlKey&&!e.metaKey)return;const r=stage.current!.getBoundingClientRect();zoom(e.deltaY<0?1.15:1/1.15,e.clientX-r.left,e.clientY-r.top);}}
    onPointerDown={pointerDown} onPointerMove={pointerMove} onPointerUp={pointerUp} onPointerLeave={()=>{drag.current=null;if(!quizMode)setActive(null);}}>
    {error?<p className="notice error" role="alert">{error}</p>:<div className={'explorer-svg'+(view.animate?' animate':'')} ref={host} style={{transform:`translate(${view.x}px,${view.y}px) scale(${view.k})`}}/>}
    {!compact&&tools}
    {compact&&toolsTarget&&createPortal(tools,toolsTarget)}
  </div>;
}

/* ---------- 3D models (cells, human body) ---------- */
const HOLO_VERTEX='varying vec3 vN;varying vec3 vV;void main(){vec4 mv=modelViewMatrix*vec4(position,1.0);vN=normalize(normalMatrix*normal);vV=normalize(-mv.xyz);gl_Position=projectionMatrix*mv;}';
const HOLO_FRAGMENT='uniform vec3 tint;uniform float strength;varying vec3 vN;varying vec3 vV;void main(){float f=pow(1.0-abs(dot(vN,vV)),2.4);gl_FragColor=vec4(tint*f*strength,f*strength);}';


/** X-ray look: shells (skin, membranes) become see-through, solid parts stay nearly solid, colours unchanged. */
const xray=(base:number,on:boolean)=>on?(base<1?base*0.6:0.88):base;

type ModelApi={expand:(amount:number,hidden?:ReadonlySet<string>)=>void;cut:(cut:Cut)=>void;highlight:(id:string|null)=>void;highlightQuiz:(feedback:QuizFeedback|null)=>void;visible:(id:string,on:boolean)=>void;focus:(id:string|null)=>void;hologram:(on:boolean)=>void};

/** The whole body is drawn as a few large parts; expanding it swaps two of them for every single muscle and bone. */
const BODY_DETAIL:Record<string,{model:string;system:string}>={muscles:{model:'human-muscles',system:'Muscles'},skeleton:{model:'human-skeleton',system:'Skeleton'}};
const BODY_SYSTEMS:Record<string,string>={skin:'Skin',muscles:'Muscles',skeleton:'Skeleton',heart:'Heart and Vessels','blood-vessels':'Heart and Vessels',pelvis:'Skeleton'};
const systemOf=(entry:string,part:string)=>entry==='human-body'||entry==='human-body-female'?BODY_SYSTEMS[part]||'Organs':'';
const stillMotion=()=>window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

/* Shared 3D caches: keep up to 4 parsed model templates (LRU) and 1 idle WebGLRenderer (with its
   studio environment and compiled shader anchors) so reopening or switching models avoids
   re-decoding, re-parsing, recreating WebGL contexts, baking PMREM, and relinking shaders. */
type ThreeMod=typeof import('three');
type GltfLoaderCtor=(typeof import('three/examples/jsm/loaders/GLTFLoader.js'))['GLTFLoader'];

interface CachedModel{
  id:string;
  parts:Part[];
  template:import('three').Group;
  box:import('three').Box3;
  geometries:Set<import('three').BufferGeometry>;
  attributes:Set<unknown>;
  materials:Set<import('three').Material>;
  refs:number;
  evicted:boolean;
}

interface PooledRenderer{
  renderer:import('three').WebGLRenderer;
  holoMaterial:import('three').ShaderMaterial;
  anchors:Map<string,import('three').Material>;
  disposeEnv:(renderer:import('three').WebGLRenderer)=>void;
  lost:boolean;
  width:number;
  height:number;
  dpr:number;
  onContextLost:()=>void;
}

const MAX_CACHED_MODELS=4;
const MAX_IDLE_RENDERERS=1;
const MAX_PROGRAM_ANCHORS=12;
const modelCache=new Map<string,CachedModel>();
const inFlightModels=new Map<string,Promise<CachedModel>>();
const inFlightRaw=new Map<string,Promise<{glb:ArrayBuffer;parts:Part[]}>>();
const idleRenderers:PooledRenderer[]=[];

function loadModelOnce(id:string){
  let p=inFlightRaw.get(id);
  if(!p){
    p=loadModel(id).catch(err=>{
      if(inFlightRaw.get(id)===p)inFlightRaw.delete(id);
      throw err;
    });
    inFlightRaw.set(id,p);
    p.finally(()=>{if(inFlightRaw.get(id)===p)inFlightRaw.delete(id);}).catch(()=>{});
  }
  return p;
}

function disposeCachedModel(entry:CachedModel){
  entry.geometries.forEach(g=>g.dispose());
  entry.materials.forEach(m=>m.dispose());
  entry.geometries.clear();
  entry.attributes.clear();
  entry.materials.clear();
}

function evictModelCache(){
  while(modelCache.size>MAX_CACHED_MODELS){
    const oldestKey=modelCache.keys().next().value;
    if(oldestKey===undefined)break;
    const oldest=modelCache.get(oldestKey)!;
    modelCache.delete(oldestKey);
    oldest.evicted=true;
    if(oldest.refs<=0)disposeCachedModel(oldest);
  }
}

function releaseParsedModel(entry:CachedModel){
  entry.refs=Math.max(0,entry.refs-1);
  if(entry.evicted&&entry.refs===0)disposeCachedModel(entry);
}

async function acquireParsedModel(THREE:ThreeMod,GLTFLoader:GltfLoaderCtor,id:string,raw?:{glb:ArrayBuffer;parts:Part[]}):Promise<CachedModel>{
  const hit=modelCache.get(id);
  if(hit){modelCache.delete(id);modelCache.set(id,hit);hit.refs++;return hit;}
  let pending=inFlightModels.get(id);
  if(!pending){
    pending=(async()=>{
      const data=raw??await loadModelOnce(id);
      const gltf=await new GLTFLoader().parseAsync(data.glb,'');
      const template=gltf.scene;
      template.updateMatrixWorld(true);
      const geometries=new Set<import('three').BufferGeometry>(),attributes=new Set<unknown>(),materials=new Set<import('three').Material>();
      template.traverse(o=>{
        const m=o as import('three').Mesh;
        if(!m.isMesh)return;
        if(!m.geometry.getAttribute('normal'))m.geometry.computeVertexNormals();
        if(!m.geometry.boundingBox)m.geometry.computeBoundingBox();
        geometries.add(m.geometry);
        for(const attr of Object.values(m.geometry.attributes))attributes.add(attr);
        if(Array.isArray(m.material))m.material.forEach(mat=>materials.add(mat));
        else if(m.material)materials.add(m.material);
      });
      const box=new THREE.Box3().setFromObject(template);
      return {id,parts:data.parts,template,box,geometries,attributes,materials,refs:0,evicted:false};
    })().catch(err=>{
      if(inFlightModels.get(id)===pending)inFlightModels.delete(id);
      throw err;
    });
    inFlightModels.set(id,pending);
    pending.finally(()=>{if(inFlightModels.get(id)===pending)inFlightModels.delete(id);}).catch(()=>{});
  }
  const entry=await pending;
  if(entry.evicted&&entry.refs===0)return acquireParsedModel(THREE,GLTFLoader,id);
  entry.refs++;
  if(!entry.evicted){modelCache.delete(id);modelCache.set(id,entry);evictModelCache();}
  return entry;
}

function disposeDetachedGeometry(geometry:import('three').BufferGeometry|undefined,cachedModels:CachedModel[]){
  if(!geometry||cachedModels.some(cm=>cm.geometries.has(geometry)))return;
  // Geometries created by bilateral splitting share vertex attributes with the cached template;
  // detach those shared attributes before disposing so cached GPU vertex buffers stay intact.
  for(const attrName of Object.keys(geometry.attributes)){
    const attr=geometry.attributes[attrName];
    if(cachedModels.some(cm=>cm.attributes.has(attr)))geometry.deleteAttribute(attrName);
  }
  geometry.dispose();
}

function resizeRenderer(pooled:PooledRenderer,width:number,height:number){
  const w=Math.max(1,width),h=Math.max(1,height),dpr=Math.min(2,window.devicePixelRatio||1);
  if(pooled.width===w&&pooled.height===h&&pooled.dpr===dpr)return;
  if(pooled.dpr!==dpr){pooled.renderer.setPixelRatio(dpr);pooled.dpr=dpr;}
  pooled.renderer.setSize(w,h,false);
  pooled.width=w;pooled.height=h;
}

function destroyRenderer(pooled:PooledRenderer){
  pooled.renderer.domElement.removeEventListener('webglcontextlost',pooled.onContextLost);
  pooled.anchors.forEach(mat=>mat.dispose());
  pooled.anchors.clear();
  pooled.holoMaterial.dispose();
  pooled.disposeEnv(pooled.renderer);
  pooled.renderer.dispose();
}

function acquireRenderer(THREE:ThreeMod,disposeEnv:(r:import('three').WebGLRenderer)=>void,width:number,height:number):PooledRenderer{
  let pooled:PooledRenderer|undefined;
  while(idleRenderers.length){
    const candidate=idleRenderers.pop()!;
    if(!candidate.lost&&!candidate.renderer.getContext().isContextLost()){pooled=candidate;break;}
    destroyRenderer(candidate);
  }
  if(!pooled){
    const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});
    if(import.meta.env.PROD)renderer.debug.checkShaderErrors=false;
    renderer.setClearColor(0x000000,0);
    renderer.localClippingEnabled=true;
    renderer.domElement.classList.add('model-canvas');
    const holoMaterial=new THREE.ShaderMaterial({vertexShader:HOLO_VERTEX,fragmentShader:HOLO_FRAGMENT,uniforms:{tint:{value:new THREE.Color(0xb47cff)},strength:{value:0.42}},transparent:true,blending:THREE.AdditiveBlending,depthWrite:false});
    const entry:PooledRenderer={
      renderer,holoMaterial,anchors:new Map(),disposeEnv,lost:false,width:0,height:0,dpr:renderer.getPixelRatio(),
      onContextLost:()=>{
        entry.lost=true;
        entry.disposeEnv(renderer);
        const idx=idleRenderers.indexOf(entry);
        if(idx>=0){idleRenderers.splice(idx,1);destroyRenderer(entry);}
      },
    };
    renderer.domElement.addEventListener('webglcontextlost',entry.onContextLost);
    pooled=entry;
  }
  resizeRenderer(pooled,width,height);
  pooled.renderer.clippingPlanes=[];
  pooled.holoMaterial.clippingPlanes=[];
  pooled.holoMaterial.uniforms.strength.value=0.42;
  pooled.holoMaterial.visible=true;
  pooled.renderer.domElement.classList.remove('shown');
  return pooled;
}

function releaseRenderer(pooled:PooledRenderer,materials:Set<import('three').Material>,canAnchor:boolean){
  pooled.renderer.domElement.classList.remove('shown');
  pooled.renderer.domElement.remove();
  pooled.renderer.clippingPlanes=[];
  pooled.holoMaterial.clippingPlanes=[];
  const keep=!pooled.lost&&!pooled.renderer.getContext().isContextLost()&&idleRenderers.length<MAX_IDLE_RENDERERS;
  materials.forEach(mat=>{
    if(keep&&canAnchor&&pooled.anchors.size<MAX_PROGRAM_ANCHORS){
      const std=mat as import('three').MeshStandardMaterial;
      const key=`${std.side}:${std.transparent?1:0}:${std.vertexColors?1:0}:${std.alphaTest>0?1:0}:${std.clippingPlanes?.length?1:0}`;
      if(!pooled.anchors.has(key)){std.clippingPlanes=null;pooled.anchors.set(key,std);return;}
    }
    mat.dispose();
  });
  materials.clear();
  if(keep){pooled.renderer.clear();idleRenderers.push(pooled);}
  else destroyRenderer(pooled);
}

function flush3dCaches(){
  while(idleRenderers.length)destroyRenderer(idleRenderers.pop()!);
  modelCache.forEach(entry=>{entry.evicted=true;if(entry.refs<=0)disposeCachedModel(entry);});
  modelCache.clear();
}

if(typeof window!=='undefined'){window.addEventListener('pagehide',flush3dCaches);}
import.meta.hot?.dispose(()=>{if(typeof window!=='undefined')window.removeEventListener('pagehide',flush3dCaches);flush3dCaches();});

function ModelViewer({expand=0,setExpand,entry,focus,compact,hologram,onParts,active,setActive,zoomTo,hidden,toolsTarget,cut,quizMode=false,onPartClick,quizFeedback,onFallbackChange}:ViewerProps){
  const host=useRef<HTMLDivElement>(null);
  const visible=useVisible(host,!compact);
  const [state,setState]=useState<'idle'|'loading'|'ready'|'nowebgl'|'error'>('idle');
  const [downloadStatus,setDownloadStatus]=useState<ModelDownloadStatus|null>(null);
  const [errorMsg,setErrorMsg]=useState('');
  const [retryCount,setRetryCount]=useState(0);
  const api=useRef<ModelApi|null>(null);
  const quizModeRef=useRef(quizMode);quizModeRef.current=quizMode;
  const onPartClickRef=useRef(onPartClick);onPartClickRef.current=onPartClick;
  const tip=useRef<HTMLDivElement>(null);
  const [detail,setDetail]=useState<''|'loading'|'error'>('');
  useEffect(()=>{
    setDownloadStatus(null);
    return window.bioez?.onModelStatus?.(next=>{
      if(next.id===entry.id)setDownloadStatus(next);
    });
  },[entry.id]);
  const retry=()=>{
    inFlightRaw.delete(entry.id);
    inFlightModels.delete(entry.id);
    setErrorMsg('');
    setDownloadStatus(null);
    setState('loading');
    setRetryCount(c=>c+1);
  };
  useEffect(()=>{
    if(!visible)return;
    if(!webgl()){setState('nowebgl');return;}
    setErrorMsg('');
    setState('loading');
    let live=true,dispose=()=>{};
    (async()=>{try{
      const [THREE,{GLTFLoader},{OrbitControls},look,raw]=await Promise.all([
        import('three'),
        import('three/examples/jsm/loaders/GLTFLoader.js'),
        import('three/examples/jsm/controls/OrbitControls.js'),
        import('./modelLook'),
        modelCache.has(entry.id)||inFlightModels.has(entry.id)?Promise.resolve(undefined):loadModelOnce(entry.id),
      ]);
      if(!live||!host.current)return;
      const cached=await acquireParsedModel(THREE,GLTFLoader,entry.id,raw);
      if(!live||!host.current){releaseParsedModel(cached);return;}
      type Mesh=import('three').Mesh;type Std=import('three').MeshStandardMaterial;
      const el=host.current,width=el.clientWidth,height=el.clientHeight;
      let stageW=width,stageH=height;
      const acquiredModels:CachedModel[]=[cached];
      const ownedMaterials=new Set<import('three').Material>();
      const holoSet=new Set<Mesh>();
      const pooled=acquireRenderer(THREE,look.disposeEnvironment,width,height);
      const {renderer,holoMaterial}=pooled;
      const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(40,Math.max(1,width)/Math.max(1,height),0.01,5000);
      let frame=0,showFrame=0,observer:ResizeObserver|null=null,controls:InstanceType<typeof OrbitControls>|null=null;
      let detachListeners=()=>{},released=false,compiled=false;
      dispose=()=>{
        if(released)return;
        released=true;
        cancelAnimationFrame(frame);cancelAnimationFrame(showFrame);
        observer?.disconnect();
        detachListeners();
        controls?.dispose();
        scene.environment=null;
        scene.traverse(o=>{const m=o as Mesh;if(m.isMesh&&!holoSet.has(m))disposeDetachedGeometry(m.geometry,acquiredModels);});
        holoSet.clear();
        releaseRenderer(pooled,ownedMaterials,compiled);
        acquiredModels.forEach(releaseParsedModel);
      };
      el.querySelectorAll('canvas.model-canvas').forEach(c=>{if(c!==renderer.domElement)c.remove();});
      el.prepend(renderer.domElement);
      look.light(THREE,renderer,scene);
      const root=cached.template.clone(true);scene.add(root);
      const size=cached.box.getSize(new THREE.Vector3()).length(),center=cached.box.getCenter(new THREE.Vector3());
      root.position.sub(center);root.updateMatrixWorld(true);
      const modelBox=cached.box.clone().translate(center.clone().negate());
      const fit=(target:import('three').Box3,margin:number)=>{const dims=target.getSize(new THREE.Vector3()),fov=camera.fov*Math.PI/180;return Math.max(dims.y/2/Math.tan(fov/2),Math.max(dims.x,dims.z)/2/Math.tan(fov/2)/camera.aspect)*margin+Math.max(dims.x,dims.z)/2;};
      const direction=new THREE.Vector3(0.55,0.25,0.8).normalize();
      camera.position.copy(direction.clone().multiplyScalar(fit(modelBox,1.25)));camera.near=size/500;camera.far=size*20;camera.updateProjectionMatrix();
      controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.autoRotate=!focus&&!quizModeRef.current;controls.autoRotateSpeed=0.8;controls.enableZoom=!compact||quizModeRef.current;controls.addEventListener('start',()=>{controls!.autoRotate=false;});
      const byPart=new Map<string,Mesh[]>();
      let holoOn=hologram;
      const meshes:Mesh[]=[];root.traverse(o=>{if((o as Mesh).isMesh)meshes.push(o as Mesh);});
      const register=(key:string,m:Mesh)=>{(byPart.get(key)||byPart.set(key,[]).get(key)!).push(m);const glow=new THREE.Mesh(m.geometry,holoMaterial);glow.raycast=()=>{};glow.visible=holoOn;m.add(glow);holoSet.add(glow);};
      const prepare=(m:Mesh,partList:Part[],partIds:Set<string>,modelName:string,modelSize:number)=>{
        if(!m.geometry.getAttribute('normal'))m.geometry.computeVertexNormals();
        const id=m.name.replace(/_\d+$/,'');
        const key=partIds.has(id)?id:(partList.find(p=>id.startsWith(p.id+'_'))?.id||id);
        const mat=look.material(THREE,{model:modelName,part:key,base:m.material as Std,size:modelSize});
        mat.userData.opacity=mat.opacity;
        mat.opacity=xray(mat.userData.opacity,holoOn);
        mat.transparent=mat.opacity<1;
        ownedMaterials.add(mat);
        m.material=mat;
        register(key,m);
      };
      let parts=cached.parts;
      const partById=new Map<string,Part>(parts.map(p=>[p.id,p]));
      const initialPartIds=new Set(parts.map(p=>p.id));
      meshes.forEach(m=>prepare(m,parts,initialPartIds,entry.id,size));
      const swatch=(id:string)=>{const m=byPart.get(id)?.[0]?.material as Std|undefined;return m?.color?'#'+m.color.getHexString():undefined;};
      const announce=()=>onParts?.(parts.filter(p=>byPart.has(p.id)).map(p=>({...p,colour:swatch(p.id),system:p.system??systemOf(entry.id,p.id)})));
      announce();
      // Smoothly move the camera to frame one part (or the whole model).
      let tween:{from:import('three').Vector3;to:import('three').Vector3;tFrom:import('three').Vector3;tTo:import('three').Vector3;t:number}|null=null;let lastCut:Cut['mode']='off';
      const plane=new THREE.Plane();
      const focusOn=(id:string|null)=>{
        // Reset while expanded: frame all the pieces again.
        if(!id&&exploder?.amount){tween=null;follow=true;return;}
        const partMeshes=id?byPart.get(id):null,target=new THREE.Box3();
        if(partMeshes?.length)partMeshes.forEach(m=>target.expandByObject(m));else target.setFromObject(root);
        follow=false;
        const c=target.getCenter(new THREE.Vector3()),distance=fit(target,partMeshes?.length?3.2:1.25);
        const dir=camera.position.clone().sub(controls!.target).normalize();
        tween={from:camera.position.clone(),to:c.clone().add(dir.multiplyScalar(distance)),tFrom:controls!.target.clone(),tTo:c,t:performance.now()};controls!.autoRotate=false;
      };
      // Expanding: pieces and camera glide to their places; touching the view hands the camera to the learner.
      let exploder:ReturnType<typeof createExploder>|null=null,follow=false,detailed=entry.id!=='human-body',detailFailed=false,selected:string|null=null;
      const home=direction.clone();
      controls.addEventListener('start',()=>{follow=false;});
      const startExpanding=()=>{
        exploder=createExploder(THREE,{unit:modelBox.getSize(new THREE.Vector3()).length()*.94,sided:entry.id.startsWith('human-'),onMesh:(key,mesh)=>register(key,mesh)});
        byPart.forEach((list,key)=>exploder!.add(key,systemOf(entry.id,key),[...list]));
        exploder.set({aspect:camera.aspect});
      };
      const addDetail=async()=>{
        detailed=true;setDetail('loading');
        try{
          const entries=Object.entries(BODY_DETAIL);
          const settled=await Promise.allSettled(entries.map(async([lump,{model:name,system}])=>({lump,name,system,cm:await acquireParsedModel(THREE,GLTFLoader,name)})));
          const loaded:{lump:string;name:string;system:string;cm:CachedModel}[]=[];
          let failed:unknown=null;
          for(const res of settled){
            if(res.status==='fulfilled')loaded.push(res.value);
            else if(failed===null)failed=res.reason;
          }
          if(failed!==null||!live){
            loaded.forEach(item=>releaseParsedModel(item.cm));
            if(failed!==null)throw failed;
            return;
          }
          loaded.forEach(item=>acquiredModels.push(item.cm));
          const prepared:{lump:string;system:string;wanted:Part[];extra:import('three').Group}[]=[];
          const tmpBox=new THREE.Box3(),extraBox=new THREE.Box3();
          for(const {lump,name,system,cm} of loaded){
            const extra=cm.template.clone(true);
            // The muscle model carries a plain skeleton for context; the real bones come from their own model.
            const wanted=cm.parts.filter(p=>p.id!=='skeleton');
            const wantedIds=new Set(wanted.map(p=>p.id));
            const found:Mesh[]=[],context:Mesh[]=[];
            extra.traverse(o=>{if((o as Mesh).isMesh){if(/^skeleton(_\d+)?$/.test(o.name))context.push(o as Mesh);else found.push(o as Mesh);}});
            context.forEach(m=>m.removeFromParent());
            extra.updateMatrixWorld(true);
            extraBox.makeEmpty();
            for(const m of found){
              if(!m.geometry.boundingBox)m.geometry.computeBoundingBox();
              extraBox.union(tmpBox.copy(m.geometry.boundingBox!).applyMatrix4(m.matrixWorld));
            }
            const extent=extraBox.getSize(new THREE.Vector3()).length();
            found.forEach(m=>prepare(m,wanted,wantedIds,name,extent));
            prepared.push({lump,system,wanted,extra});
          }
          if(selected)api.current?.highlight(selected);
          if(typeof renderer.compileAsync==='function'){
            await Promise.all(prepared.map(p=>renderer.compileAsync(p.extra,camera,scene)));
            if(!live)return;
          }
          for(const {lump,system,wanted,extra} of prepared){
            // Same source and coordinates as the body, so they drop straight into place.
            root.add(extra);extra.updateMatrixWorld(true);
            const at=exploder!.remove(lump);
            byPart.get(lump)?.forEach(m=>{
              m.children.forEach(c=>{if(holoSet.has(c as Mesh))holoSet.delete(c as Mesh);});
              m.removeFromParent();
              disposeDetachedGeometry(m.geometry,acquiredModels);
              const mat=m.material as import('three').Material|undefined;
              if(mat&&ownedMaterials.delete(mat))mat.dispose();
            });
            byPart.delete(lump);
            wanted.forEach(p=>{const list=byPart.get(p.id);if(list)exploder!.add(p.id,system,[...list],at);});
            parts=[...parts.filter(p=>p.id!==lump),...wanted.map(p=>({...p,system}))];
          }
          partById.clear();
          parts.forEach(p=>partById.set(p.id,p));
          exploder!.set({});exploder!.step(0);
          // The layout just grew, so frame it again even if the camera had already settled on the first pieces.
          if(exploder!.amount)follow=true;
          announce();setDetail('');
        }catch(error){
          detailFailed=true;
          if(!(error instanceof ModelLoadError))console.error('Detailed body failed',error);
          if(live)setDetail('error');
        }
      };
      const steer=()=>{
        const amount=exploder!.amount,box=exploder!.bounds(),fov=camera.fov*Math.PI/180;
        if(box.isEmpty())return null;
        const {width:w,height:h}=exploder!.flat,front=Math.max(0,Math.min(1,(amount-.45)/.45)),turn=front*front*(3-2*front);
        // Keep the bottom rows clear of the slider and the hint.
        const tall=stageH||600,clear=Math.min(.3,92/tall);
        const flatDistance=Math.max(h/2/Math.tan(fov/2)/(1-clear),w/2/Math.tan(fov/2)/camera.aspect)*1.06;
        const way=home.clone().lerp(new THREE.Vector3(0,0,1),turn).normalize(),target=box.getCenter(new THREE.Vector3()).lerp(new THREE.Vector3(0,-clear*flatDistance*Math.tan(fov/2),0),turn);
        return {target,position:target.clone().add(way.multiplyScalar(THREE.MathUtils.lerp(fit(box,1.15),flatDistance,turn)))};
      };
      api.current={
        expand:(amount,hiddenNow)=>{
          if(amount===0&&detailFailed){detailed=false;detailFailed=false;setDetail('');}
          if(!exploder){if(!amount)return;startExpanding();}
          const changed=amount!==exploder!.amount;
          if(changed&&!exploder!.amount)home.copy(camera.position).sub(controls!.target).normalize();
          exploder!.set({amount,...(hiddenNow?{hidden:hiddenNow}:{})});
          if(changed||amount>0){follow=true;tween=null;controls!.autoRotate=false;}
          const flatView=amount>.8;controls!.enableRotate=!flatView;controls!.mouseButtons.LEFT=flatView?THREE.MOUSE.PAN:THREE.MOUSE.ROTATE;controls!.touches.ONE=flatView?THREE.TOUCH.PAN:THREE.TOUCH.ROTATE;
          if(amount>0&&!detailed)void addDetail();
        },
        highlight:id=>{selected=id;byPart.forEach((partMeshes,key)=>partMeshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);const on=key===id;
          const wasTransparent=mat.transparent;
          mat.emissive?.setHex(on?0x9333ea:0x000000);mat.emissiveIntensity=on?1.1:0;
          const faded=!!id&&!on;mat.opacity=faded?Math.min(base,0.2):xray(base,holoOn);mat.transparent=mat.opacity<1;mat.depthWrite=!faded;
          if(mat.transparent!==wasTransparent)mat.needsUpdate=true;}));},
        highlightQuiz:feedback=>{
          const ids=new Set(feedback?.partIds?.length?feedback.partIds:feedback?.partId?[feedback.partId]:[]);
          const status=feedback?.status;
          const colour=status==='correct'?0x22c55e:status==='wrong'?0xef4444:0xf59e0b;
          const intensity=status==='reveal'?1.35:1.15;
          byPart.forEach((partMeshes,key)=>partMeshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);const on=ids.has(key);
            const wasTransparent=mat.transparent;
            mat.emissive?.setHex(on?colour:0x000000);mat.emissiveIntensity=on?intensity:0;
            const faded=status==='reveal'&&ids.size>0&&!on;mat.opacity=faded?Math.min(base,0.16):xray(base,holoOn);mat.transparent=mat.opacity<1;mat.depthWrite=!faded;
            if(mat.transparent!==wasTransparent)mat.needsUpdate=true;}));
        },
        visible:(id,on)=>byPart.get(id)?.forEach(m=>{m.visible=on;}),
        focus:focusOn,
        cut:({mode,t})=>{
          const planes=mode==='off'?[]:[plane];
          if(mode!=='off'){
            const dims=modelBox.getSize(new THREE.Vector3()),axes=[new THREE.Vector3(1,0,0),new THREE.Vector3(0,1,0),new THREE.Vector3(0,0,1)];
            const lengths=[dims.x,dims.y,dims.z],long=lengths.indexOf(Math.max(...lengths));
            // T.S.: across the organ's long axis. L.S.: lengthwise, viewed from the front (or the side for front-to-back organs).
            const normal=mode==='ts'?axes[long].clone():(long===2?axes[0].clone():axes[2].clone());
            const lo=modelBox.min.dot(normal),hi=modelBox.max.dot(normal);
            plane.set(normal,-(lo+(hi-lo)*t));
            if(lastCut!==mode){
              // Three.js keeps the side the normal points to, so look from the removed side straight at the cut face,
              // framing it by the organ's size across the cut rather than along it.
              const centre=modelBox.getCenter(new THREE.Vector3()),onPlane=centre.clone().add(normal.clone().multiplyScalar(lo+(hi-lo)*t-centre.dot(normal)));
              const across=[dims.x,dims.y,dims.z].filter((_,i)=>i!==axes.findIndex(a=>Math.abs(a.dot(normal))>0.5)),fov=camera.fov*Math.PI/180;
              const distance=Math.max(across[0]/2/Math.tan(fov/2)/camera.aspect,across[1]/2/Math.tan(fov/2),across[0]/2/Math.tan(fov/2))*1.45;
              tween={from:camera.position.clone(),to:onPlane.clone().add(normal.clone().multiplyScalar(-distance)).add(Math.abs(normal.y)>0.9?new THREE.Vector3(0,0,distance*0.06):new THREE.Vector3(0,0,0)),tFrom:controls!.target.clone(),tTo:onPlane,t:performance.now()};controls!.autoRotate=false;}
          }else if(lastCut!=='off'){focusOn(null);}
          lastCut=mode;
          const hasClip=planes.length>0;
          byPart.forEach(partMeshes=>partMeshes.forEach(m=>{const mat=m.material as Std;const hadClip=!!mat.clippingPlanes?.length;mat.clippingPlanes=planes;mat.clipShadows=true;if(hadClip!==hasClip)mat.needsUpdate=true;}));
          const hadHoloClip=!!holoMaterial.clippingPlanes?.length;
          holoMaterial.clippingPlanes=planes;if(hadHoloClip!==hasClip)holoMaterial.needsUpdate=true;
        },
        hologram:on=>{holoOn=on;holoSet.forEach(g=>{g.visible=on;});byPart.forEach(partMeshes=>partMeshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);const wasTransparent=mat.transparent;mat.opacity=xray(base,on);mat.transparent=mat.opacity<1;if(mat.transparent!==wasTransparent)mat.needsUpdate=true;}));},
      };
      hidden?.forEach(id=>api.current?.visible(id,false));
      if(cut&&cut.mode!=='off')api.current.cut(cut);
      if(focus&&!quizModeRef.current){api.current.highlight(focus);if(!cut||cut.mode==='off')focusOn(focus);setActive(focus);}
      if(typeof renderer.compileAsync==='function'){await renderer.compileAsync(scene,camera);if(!live)return;}
      compiled=true;
      const ray=new THREE.Raycaster(),pointer=new THREE.Vector2(),flatPlane=new THREE.Plane(new THREE.Vector3(0,0,1),0),flatAt=new THREE.Vector3();
      let down={x:0,y:0},pendingMove:{x:number;y:number}|null=null,lastTipKey:string|null=null;
      const press=(e:PointerEvent)=>{down={x:e.clientX,y:e.clientY};};
      // Laid out flat, each piece owns its rectangle, so thin nerves and tiny bones are easy to point at.
      const flatKey=(clientX:number,clientY:number,r:DOMRect)=>{
        if(!exploder||exploder.amount<.95)return null;
        pointer.set(((clientX-r.left)/r.width)*2-1,-((clientY-r.top)/r.height)*2+1);ray.setFromCamera(pointer,camera);
        return ray.ray.intersectPlane(flatPlane,flatAt)?exploder.at(flatAt.x,flatAt.y):null;
      };
      const name=(event:PointerEvent)=>{
        if(event.buttons||!exploder||exploder.amount<.95){
          pendingMove=null;
          if(lastTipKey!==null){lastTipKey=null;if(tip.current&&!tip.current.hidden)tip.current.hidden=true;}
          return;
        }
        pendingMove={x:event.clientX,y:event.clientY};
      };
      const leave=()=>{pendingMove=null;lastTipKey=null;if(tip.current&&!tip.current.hidden)tip.current.hidden=true;};
      const pick=(event:PointerEvent)=>{if(Math.abs(event.clientX-down.x)+Math.abs(event.clientY-down.y)>4)return;const r=renderer.domElement.getBoundingClientRect();pointer.set(((event.clientX-r.left)/r.width)*2-1,-((event.clientY-r.top)/r.height)*2+1);ray.setFromCamera(pointer,camera);
        const hits=ray.intersectObjects(root.children,true).filter(h=>h.object.visible&&(h.object as Mesh).isMesh&&h.object.raycast!==undefined&&!holoSet.has(h.object as Mesh));
        if(quizModeRef.current){
          const hitIds:string[]=[];
          for(const h of hits){
            for(const [key,partMeshes] of byPart){
              if(partMeshes.includes(h.object as Mesh)){if(!hitIds.includes(key))hitIds.push(key);break;}
            }
          }
          if(hitIds.length)onPartClickRef.current?.(hitIds[0],hitIds);
          return;
        }
        const hit=hits[0];
        if(!hit){const near=flatKey(event.clientX,event.clientY,r);setActive(near);if(near&&!compact)focusOn(near);return;}
        for(const [key,partMeshes] of byPart)if(partMeshes.includes(hit.object as Mesh)){setActive(key);if(!compact)focusOn(key);return;}};
      renderer.domElement.addEventListener('pointerdown',press);renderer.domElement.addEventListener('pointerup',pick);renderer.domElement.addEventListener('pointermove',name);renderer.domElement.addEventListener('pointerleave',leave);
      detachListeners=()=>{renderer.domElement.removeEventListener('pointerdown',press);renderer.domElement.removeEventListener('pointerup',pick);renderer.domElement.removeEventListener('pointermove',name);renderer.domElement.removeEventListener('pointerleave',leave);};
      const resize=()=>{
        const w=el.clientWidth,h=el.clientHeight;
        if(!w||!h)return;
        const changed=w!==stageW||h!==stageH;
        stageW=w;stageH=h;
        resizeRenderer(pooled,w,h);
        if(!changed)return;
        camera.aspect=w/h;camera.updateProjectionMatrix();
        if(exploder){exploder.set({aspect:w/h});if(exploder.amount)follow=true;}
      };
      observer=new ResizeObserver(resize);observer.observe(el);
      let last=performance.now();const tick=()=>{frame=requestAnimationFrame(tick);
        const time=performance.now(),share=stillMotion()?1:1-Math.exp(-7*Math.min(.1,(time-last)/1000));last=time;
        if(pendingMove){
          const mv=pendingMove;pendingMove=null;
          const label=tip.current;
          if(label){
            const r=el.getBoundingClientRect();
            const key=flatKey(mv.x,mv.y,r),part=key?partById.get(key):undefined;
            if(!part){if(lastTipKey!==null||!label.hidden){lastTipKey=null;label.hidden=true;}}
            else{
              if(lastTipKey!==part.id){lastTipKey=part.id;label.textContent=part.label;}
              if(label.hidden)label.hidden=false;
              const x=mv.x-r.left;
              label.style.top=`${mv.y-r.top+16}px`;
              label.style.left=x>r.width/2?'auto':`${x+12}px`;label.style.right=x>r.width/2?`${r.width-x+12}px`:'auto';
            }
          }
        }
        if(exploder){
          const moving=exploder.step(share);
          if(follow){const view=steer();if(view){camera.position.lerp(view.position,share);controls!.target.lerp(view.target,share);if(!moving&&camera.position.distanceTo(view.position)<size*1e-4)follow=false;}}
        }
        if(tween){const p=Math.min(1,(time-tween.t)/700),e=1-Math.pow(1-p,3);camera.position.lerpVectors(tween.from,tween.to,e);controls!.target.lerpVectors(tween.tFrom,tween.tTo,e);if(p>=1)tween=null;}
        
        holoMaterial.uniforms.strength.value=0.42+Math.sin(time/700)*0.08;controls!.update();renderer.render(scene,camera);};tick();
      setState('ready');showFrame=requestAnimationFrame(()=>{if(live)renderer.domElement.classList.add('shown');});
    }catch(error){
      dispose();
      if(!(error instanceof ModelLoadError))console.error('3D model failed',error);
      if(live){
        const msg=error instanceof ModelLoadError&&error.message?error.message:'Could not download this 3D model.';
        setErrorMsg(msg);
        setState('error');
      }
    }})();
    return()=>{live=false;dispose();api.current=null;};
  },[entry.id,visible,retryCount]);
  useEffect(()=>{if(!quizMode)api.current?.highlight(active);},[active,quizMode]);
  useEffect(()=>{if(quizMode)api.current?.highlightQuiz(quizFeedback??null);},[quizFeedback,quizMode,state]);
  useEffect(()=>{api.current?.hologram(hologram);},[hologram]);
  useEffect(()=>{if(cut)api.current?.cut(cut);},[cut?.mode,cut?.t]);
  useEffect(()=>{if(zoomTo&&!quizMode)api.current?.focus(zoomTo.id);},[zoomTo,quizMode]);
  useEffect(()=>{if(state==='ready'&&!quizMode)api.current?.expand(expand,hidden);},[expand,hidden,state,quizMode]);
  const shown=useRef<Set<string>>(new Set());
  useEffect(()=>{if(!api.current||!hidden)return;
    hidden.forEach(id=>{if(!shown.current.has(id))api.current?.visible(id,false);});
    shown.current.forEach(id=>{if(!hidden.has(id))api.current?.visible(id,true);});
    shown.current=new Set(hidden);},[hidden]);
  useEffect(()=>{onFallbackChange?.(state==='error');return()=>onFallbackChange?.(false);},[state,onFallbackChange]);
  const twinEntry=entry.twin?DIAGRAM_BY_ID[entry.twin]:undefined;
  const sectionFallback=twinEntry?.kind==='section'?twinEntry:undefined;
  if(state==='error'){
    if(sectionFallback){
      const fallbackFocus=focus&&!focus.startsWith('part-')?`part-${focus}`:focus;
      const notice=errorMsg?`${errorMsg.replace(/\.?$/,'.')} Showing the built-in 2D diagram.`:'Could not download this 3D model. Showing the built-in 2D diagram.';
      return <div className={'explorer-fallback-wrap'+(compact?' compact':'')}>
        <div className="explorer-fallback-bar" role="status">
          <span>{notice}</span>
          <button type="button" className="compact-action" onClick={retry}>Retry 3D</button>
        </div>
        <SectionViewer
          entry={sectionFallback}
          focus={fallbackFocus}
          compact={compact}
          hologram={hologram}
          onParts={onParts}
          active={active}
          setActive={setActive}
          zoomTo={zoomTo}
          toolsTarget={toolsTarget}
          quizMode={quizMode}
          onPartClick={onPartClick}
          quizFeedback={quizFeedback}
        />
      </div>;
    }
    const previewNotice=errorMsg&&errorMsg!=='Could not load this 3D model.'?errorMsg:'Could not download this 3D model. Check your connection and try again.';
    return <div className={'explorer-stage model fallback-preview'+(hologram?' hologram':'')+(compact?' compact':'')}>
      <div className="explorer-fallback-bar" role="status">
        <span>{previewNotice}</span>
        <button type="button" className="compact-action" onClick={retry}>Try again</button>
      </div>
      <div className="explorer-fallback-media">
        <DiagramThumb entry={entry}/>
      </div>
    </div>;
  }
  const isDownloading=downloadStatus?.state==='downloading';
  const isChecking=downloadStatus?.state==='checking';
  const hasPercent=isDownloading&&typeof downloadStatus?.percent==='number'&&Number.isFinite(downloadStatus.percent);
  const loadingText=hasPercent
    ?`Downloading 3D model... ${Math.round(downloadStatus!.percent!)}%`
    :isDownloading
      ?'Downloading 3D model...'
      :'Loading 3D model...';
  const canCancel=(isDownloading||isChecking)&&typeof window!=='undefined'&&typeof window.bioez?.cancelModel==='function';
  return <div className={'explorer-stage model'+(hologram?' hologram':'')+(compact?' compact':'')+(quizMode?' quiz-mode':'')} ref={host}>
    {(state==='loading'||state==='idle')&&<div className="explorer-download-overlay explorer-overlay" role="status">
      <p className="smiles-explorer-status">{loadingText}</p>
      {hasPercent&&<div className="explorer-download-bar" aria-hidden="true"><span style={{width:`${Math.max(0,Math.min(100,downloadStatus!.percent!))}%`}}/></div>}
      {canCancel&&<button type="button" className="compact-action" onClick={()=>void window.bioez?.cancelModel?.(entry.id)}>Cancel</button>}
    </div>}
    {state==='nowebgl'&&<p className="notice explorer-overlay">The 3D view needs graphics acceleration (WebGL), which is turned off or unavailable on this computer.</p>}
    {state==='ready'&&quizMode&&<p className="explorer-hint">Drag to rotate · scroll to zoom · right-drag to pan · click the requested structure</p>}
    {state==='ready'&&!quizMode&&!compact&&<p className="explorer-hint">{detail==='loading'?'Loading every bone and muscle...':detail==='error'?'Detailed muscle and bone models could not be downloaded. Showing the simplified body.':expand>.8?'Drag to move · scroll to zoom · point at a piece for its name':'Drag to rotate · scroll to zoom · right-drag to pan · click a part to zoom to it'}</p>}
    <div className="piece-tip" ref={tip} hidden/>
    {state==='ready'&&!quizMode&&!compact&&setExpand&&<div className="expand-control">
      <button type="button" onClick={()=>setExpand(expand?0:1)} aria-pressed={expand>0}>{expand?'Put Together':'Expand'}</button>
      <input type="range" min={0} max={1} step={0.01} value={expand} aria-label="Expand the model" aria-valuetext={`${Math.round(expand*100)}% expanded`} onChange={e=>setExpand(Number(e.target.value))}/>
    </div>}
    {state==='ready'&&!quizMode&&compact&&<p className="explorer-hint">Drag to rotate · Full view to zoom</p>}
  </div>;
}

function CutControl({cut,setCut}:{cut:Cut;setCut:(cut:Cut)=>void}){
  return <div className="cut-control" role="group" aria-label="Section cut">
    {(['off','ts','ls'] as const).map(mode=><button type="button" key={mode} className="cut-mode" aria-pressed={cut.mode===mode} onClick={()=>setCut({mode,t:0.5})} title={mode==='ts'?'Transverse section: cut across':mode==='ls'?'Longitudinal section: cut lengthwise':'Whole organ'}>{mode==='off'?'Whole':mode==='ts'?'T.S.':'L.S.'}</button>)}
    {cut.mode!=='off'&&<input type="range" min={0.05} max={0.95} step={0.01} value={cut.t} aria-label="Move the cut" onChange={e=>setCut({...cut,t:Number(e.target.value)})}/>}
  </div>;
}

/** Live viewer used inline in answers and inside the explorer dialog. */
/** Switches a diagram between its 3D model and its linked 2D section drawing, when it has one. */
/** The diagram to open first: the 3D model when there is one, otherwise the 2D drawing. */
export function preferredView(id:string){
  const base=DIAGRAMS.find(d=>d.id===id),twin=base?.twin?DIAGRAMS.find(d=>d.id===base.twin):undefined;
  return base?.kind==='section'&&twin?.kind==='model'?twin.id:id;
}

export function DiagramViewer({id,focus,cut,compact=false,onExpand,view,onView,onDetail,quizMode=false,onPartClick,quizFeedback,onParts}:{id:string;focus?:string;cut?:'ts'|'ls'|'';compact?:boolean;onExpand?:()=>void;view?:string;onView?:(id:string)=>void;onDetail?:(id:string)=>void;quizMode?:boolean;onPartClick?:(partId:string,hitPartIds?:string[])=>void;quizFeedback?:QuizFeedback|null;onParts?:(parts:Part[])=>void}){
  const [own,setOwn]=useState(()=>preferredView(id));
  useEffect(()=>setOwn(preferredView(id)),[id]);
  // Shared with the full view when the answer card passes view/onView, so the choice survives closing it.
  // In quiz mode, keep the exact diagram requested so its parts always match the active quiz prompts.
  const current=quizMode?id:(view??own),setCurrent=(next:string)=>{setOwn(next);onView?.(next);};
  const base=DIAGRAMS.find(d=>d.id===id),twin=base?.twin?DIAGRAMS.find(d=>d.id===base.twin):undefined;
  const switcher=!quizMode&&twin&&base?<div className="dimension-switch" role="group" aria-label="View">
    {[base,twin].sort((a,b)=>a.kind==='model'?-1:b.kind==='model'?1:0).map(d=><button type="button" key={d.id} className="cut-mode" aria-pressed={current===d.id} onClick={()=>setCurrent(d.id)} title={d.title}>{d.kind==='model'?'3D':'2D'}</button>)}
  </div>:null;
  // A part named for one view usually exists in the other too (part-lens in the drawing, lens in the model).
  const focusHere=quizMode?undefined:(current===id?focus:focus?.replace(/^part-/,''));
  return <ViewerBody key={current} id={current} focus={focusHere} cut={current===id||DIAGRAMS.find(d=>d.id===current)?.sectionable?cut:''} compact={compact} onExpand={onExpand} switcher={switcher} onDetail={onDetail} quizMode={quizMode} onPartClick={onPartClick} quizFeedback={quizFeedback} onParts={onParts}/>;
}

function ViewerBody({id,focus,cut:initialCut,compact=false,onExpand,switcher,onDetail,quizMode=false,onPartClick,quizFeedback,onParts}:{id:string;focus?:string;cut?:'ts'|'ls'|'';compact?:boolean;onExpand?:()=>void;switcher?:React.ReactNode;onDetail?:(id:string)=>void;quizMode?:boolean;onPartClick?:(partId:string,hitPartIds?:string[])=>void;quizFeedback?:QuizFeedback|null;onParts?:(parts:Part[])=>void}){
  const [cut,setCutState]=useState<Cut>({mode:initialCut||'off',t:0.5}),[expand,setExpandState]=useState(0);
  // A cut slices the whole organ, so it and the expanded view take turns.
  const setCut=(next:Cut)=>{setCutState(next);if(next.mode!=='off')setExpandState(0);};
  const setExpand=(next:number)=>{setExpandState(next);if(next)setCutState(c=>c.mode==='off'?c:{...c,mode:'off'});};
  const entry=useMemo(()=>DIAGRAMS.find(d=>d.id===id),[id]);
  const [parts,setParts]=useState<Part[]>([]),[active,setActive]=useState<string|null>(focus||null),[hidden,setHidden]=useState<Set<string>>(new Set());
  const hologram=true; // the X-ray look (rim glow, see-through shells, fade) is always on
  const [zoomTo,setZoomTo]=useState<{id:string;n:number}|null>(null);
  const [toolsTarget,setToolsTarget]=useState<HTMLDivElement|null>(null);
  const [hover,setHover]=useState<string|null>(null);
  const [modelFallback,setModelFallback]=useState(false);
  if(!entry)return null;
  const select=(partId:string)=>{setActive(partId);setZoomTo(z=>({id:partId,n:(z?.n||0)+1}));};
  const toggle=(partId:string)=>setHidden(previous=>{const next=new Set(previous);next.has(partId)?next.delete(partId):next.add(partId);return next;});
  const handleParts=(loaded:Part[])=>{
    setParts(loaded);onParts?.(loaded);
    // Muscles or skeleton hidden as one part stay hidden when they become single pieces.
    const now=new Set(loaded.map(p=>p.id));
    setHidden(previous=>{const gone=[...previous].filter(partId=>!now.has(partId));if(!gone.length)return previous;
      const systems=new Set(gone.map(partId=>systemOf(id,partId)));return new Set([...[...previous].filter(partId=>now.has(partId)),...loaded.filter(p=>p.system&&systems.has(p.system)).map(p=>p.id)]);});
    setActive(current=>current&&!now.has(current)?null:current);
  };
  // Hovering a name previews it; clicking selects it, and the selection stays after the pointer leaves.
  const shownActive=quizMode?null:(hover??active);
  const props={expand,setExpand,entry,focus:quizMode?undefined:focus,compact,hologram,onParts:handleParts,active:shownActive,setActive,zoomTo:quizMode?null:zoomTo,hidden,toolsTarget,cut,quizMode,onPartClick,quizFeedback,onFallbackChange:setModelFallback};
  const modelControlsActive=entry.kind==='model'&&!modelFallback;
  const cutControl=entry.sectionable&&modelControlsActive?<CutControl cut={cut} setCut={setCut}/>:null;
  const viewer=entry.kind==='model'?<ModelViewer {...props}/>:<SectionViewer {...props}/>;
  if(quizMode)return <div className="explorer-layout quiz-mode">
    {viewer}
    {cutControl&&<div className="quiz-cut-bar">{cutControl}</div>}
  </div>;
  const focusLabel=focus?parts.find(p=>p.id===focus)?.label:'';
  if(compact)return <div className="diagram-inline">
    {viewer}
    <div className="diagram-inline-bar">
      {cutControl}
      <div className="diagram-inline-tools" ref={setToolsTarget}/>
      <span className="diagram-inline-status">{focusLabel&&<span className="diagram-focus-chip"><i className="fas fa-crosshairs" aria-hidden="true"/> {focusLabel}</span>}{active&&active!==focus&&<span className="diagram-focus-chip muted-chip">{parts.find(p=>p.id===active)?.label}</span>}</span>
      {onExpand&&<button type="button" className="holo-toggle expand" onClick={onExpand}><i className="fas fa-expand" aria-hidden="true"/> Full View</button>}
    </div>
  </div>;
  return <><div className="explorer-layout">
    {viewer}
    <aside className="explorer-side">
      {(switcher||cutControl)&&<div className="explorer-cut">{switcher}{cutControl}</div>}
      <Info part={parts.find(p=>p.id===active)} onDetail={onDetail}/>
      <PartList parts={parts} active={shownActive} hidden={modelControlsActive?hidden:undefined} onHover={setHover} onSelect={select} onToggle={modelControlsActive?toggle:undefined} onSetHidden={modelControlsActive?setHidden:undefined}/>
    </aside>
  </div><p className="explorer-credit">{entry.credit}</p></>;
}

export function DiagramExplorer({id,focus,cut,onClose,view,onView,quizMode=false,onPartClick,quizFeedback,onParts}:{id:string;focus?:string;cut?:'ts'|'ls'|'';onClose:()=>void;view?:string;onView?:(id:string)=>void;quizMode?:boolean;onPartClick?:(partId:string,hitPartIds?:string[])=>void;quizFeedback?:QuizFeedback|null;onParts?:(parts:Part[])=>void}){
  // A trail of diagrams: the whole body, then an organ opened from it, and so on.
  const [trail,setTrail]=useState<string[]>([]);
  const [shown,setShown]=useState(()=>quizMode?id:(view??preferredView(id)));
  const top=trail.length?trail[trail.length-1]:null;
  const entry=useMemo(()=>DIAGRAMS.find(d=>d.id===(top??shown)),[top,shown]);
  if(!entry)return null;
  const change=(next:string)=>{setShown(next);onView?.(next);};
  const root=DIAGRAMS.find(d=>d.id===shown);
  return <Dialog title={entry.title} onClose={onClose} className="diagram-explorer">
    {!quizMode&&trail.length>0&&<nav className="explorer-trail" aria-label="Where you are">
      <button type="button" onClick={()=>setTrail([])}>{root?.title}</button>
      {trail.map((t,i)=><span key={t+i}><i className="fas fa-chevron-right" aria-hidden="true"/>{i<trail.length-1?<button type="button" onClick={()=>setTrail(trail.slice(0,i+1))}>{DIAGRAMS.find(d=>d.id===t)?.title}</button>:<b>{DIAGRAMS.find(d=>d.id===t)?.title}</b>}</span>)}
    </nav>}
    {top&&!quizMode?<DiagramViewer key={top} id={top} onDetail={next=>setTrail([...trail,next])}/>
      :<DiagramViewer id={id} focus={focus} cut={cut} view={shown} onView={change} onDetail={quizMode?undefined:next=>setTrail([next])} quizMode={quizMode} onPartClick={onPartClick} quizFeedback={quizFeedback} onParts={onParts}/>}
  </Dialog>;
}

/* ---------- Any generated figure (gene map, RNA fold): zoom and pan ---------- */
export function FigureExplorer({svg,title,onClose}:{svg:string;title:string;onClose:()=>void}){
  const stage=useRef<HTMLDivElement>(null);
  const [view,setView]=useState({x:0,y:0,k:1});
  const drag=useRef<{x:number;y:number;vx:number;vy:number}|null>(null);
  const zoom=(factor:number,cx?:number,cy?:number)=>setView(v=>{const k=Math.max(.5,Math.min(10,v.k*factor));const r=stage.current?.getBoundingClientRect();const px=cx??(r?r.width/2:0),py=cy??(r?r.height/2:0);return {k,x:px-(px-v.x)*k/v.k,y:py-(py-v.y)*k/v.k};});
  return <Dialog title={title} onClose={onClose} className="diagram-explorer">
    <div className="explorer-stage figure hologram" ref={stage} onWheel={e=>{const r=stage.current!.getBoundingClientRect();zoom(e.deltaY<0?1.15:1/1.15,e.clientX-r.left,e.clientY-r.top);}}
      onPointerDown={e=>{drag.current={x:e.clientX,y:e.clientY,vx:view.x,vy:view.y};}} onPointerMove={e=>{if(drag.current)setView(v=>({...v,x:drag.current!.vx+e.clientX-drag.current!.x,y:drag.current!.vy+e.clientY-drag.current!.y}));}} onPointerUp={()=>{drag.current=null;}} onPointerLeave={()=>{drag.current=null;}}>
      <img draggable={false} src={'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg)} alt={title} style={{transform:`translate(${view.x}px,${view.y}px) scale(${view.k})`}}/>
      <div className="explorer-tools"><button type="button" aria-label="Zoom in" onClick={()=>zoom(1.25)}><i className="fas fa-plus"/></button><button type="button" aria-label="Zoom out" onClick={()=>zoom(1/1.25)}><i className="fas fa-minus"/></button><button type="button" aria-label="Reset view" onClick={()=>setView({x:0,y:0,k:1})}><i className="fas fa-compress"/></button></div>
    </div>
  </Dialog>;
}

/* ---------- Browse every built-in diagram ---------- */
export function DiagramLibrary({onClose}:{onClose:()=>void}){
  const [open,setOpen]=useState<string|null>(null),[query,setQuery]=useState(''),[organism,setOrganism]=useState<string>('Human');
  const listed=DIAGRAMS.filter(d=>!d.hidden);
  const shown=listed.filter(d=>query?(d.title+' '+d.keywords+' '+(d.organism||'')+' '+viewName(d)).toLowerCase().includes(query.trim().toLowerCase()):(d.organism||'Human')===organism);
  const rank=(group:string)=>{const i=GROUP_ORDER.indexOf(group);return i<0?GROUP_ORDER.length:i;};
  shown.sort((a,b)=>rank(a.group)-rank(b.group)||(a.kind==='model'?0:1)-(b.kind==='model'?0:1));
  // A short list needs no headings, only the pictures.
  const groups=shown.length>10?[...new Set(shown.map(d=>d.group))]:shown.length?['']:[];
  const card=(d:DiagramEntry)=><button type="button" key={d.id} className={'library-card'} onClick={()=>setOpen(d.id)} title={d.title}>
    <DiagramThumb entry={d}/>
    <span className="library-name">{shortTitle(d.title)}</span><span className="library-kind">{viewName(d)}</span></button>;
  return <Dialog title="Diagram Library" onClose={onClose} className="diagram-library">
    <input className="library-search" type="search" placeholder={`Search ${listed.length} diagrams, such as kidney, virus or flower`} value={query} onChange={e=>setQuery(e.target.value)} aria-label="Search diagrams"/>
    {!query&&<div className="organism-tabs" role="tablist" aria-label="Category">{ORGANISMS.map(o=><button type="button" role="tab" key={o} aria-selected={organism===o} onClick={()=>setOrganism(o)}>{o}<span>{listed.filter(d=>(d.organism||'Human')===o).length}</span></button>)}</div>}
    <div className="library-results">{groups.map(group=><section key={group}>{group&&<h3>{group}</h3>}<div className="library-grid">{shown.filter(d=>!group||d.group===group).map(card)}</div></section>)}
    {!shown.length&&<p className="muted">No diagram matches “{query}”.</p>}</div>
    {open&&<DiagramExplorer id={open} onClose={()=>setOpen(null)}/>}
  </Dialog>;
}
