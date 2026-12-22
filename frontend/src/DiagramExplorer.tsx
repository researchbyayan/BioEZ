import {useEffect,useMemo,useRef,useState,type PointerEvent as ReactPointerEvent} from 'react';
import {createPortal} from 'react-dom';
import {Dialog} from './Dialog';
import {createExploder} from './explodeModel';
import {DIAGRAMS,loadModel,loadSection,type DiagramEntry,type Part} from './diagramCatalog';

export const webgl=()=>{try{const c=document.createElement('canvas');return !!(c.getContext('webgl2')||c.getContext('webgl'));}catch{return false;}};

/** Starts work only once the element is on screen, so a long chat doesn't open many WebGL contexts. */
function useVisible(ref:React.RefObject<HTMLElement|null>,always:boolean){
  const [visible,setVisible]=useState(always);
  useEffect(()=>{if(always||visible||!ref.current)return;const observer=new IntersectionObserver(entries=>{if(entries.some(e=>e.isIntersecting)){setVisible(true);observer.disconnect();}},{rootMargin:'200px'});observer.observe(ref.current);return()=>observer.disconnect();},[always,visible,ref]);
  return visible;
}

function PartList({parts,active,hidden,onHover,onSelect,onToggle,onSetHidden}:{parts:Part[];active:string|null;hidden?:Set<string>;onHover:(id:string|null)=>void;onSelect:(id:string)=>void;onToggle?:(id:string)=>void;onSetHidden?:(ids:Set<string>)=>void}){
  const [filter,setFilter]=useState('');
  const shown=filter?parts.filter(p=>p.label.toLowerCase().includes(filter.toLowerCase())):parts;
  const visible=parts.length-(hidden?.size||0);
  const systems=[...new Set(parts.map(p=>p.system).filter((x):x is string=>!!x))];
  const ids=(list:Part[])=>new Set(list.map(p=>p.id));
  return <div className="explorer-parts-panel">
    {(parts.length>8||onSetHidden)&&<div className="parts-toolbar">
      {parts.length>8&&<input className="parts-filter" type="search" placeholder={`Filter ${parts.length} parts`} value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Filter parts"/>}
      {onSetHidden&&hidden&&systems.length>1&&<div className="parts-bulk" role="group" aria-label="Show or hide systems">{systems.map(system=>{
        const own=parts.filter(p=>p.system===system).map(p=>p.id),on=own.some(partId=>!hidden.has(partId));
        return <button type="button" key={system} aria-pressed={on} onClick={()=>onSetHidden(on?new Set([...hidden,...own]):new Set([...hidden].filter(partId=>!own.includes(partId))))}>{system}</button>;})}</div>}
      {onSetHidden&&hidden&&<div className="parts-bulk" role="group" aria-label="Show or hide parts">
        <span className="parts-count">{visible}/{parts.length} shown</span>
        <button type="button" onClick={()=>onSetHidden(new Set([...hidden].filter(id=>!shown.some(p=>p.id===id))))} disabled={!shown.some(p=>hidden.has(p.id))}>Show all</button>
        <button type="button" onClick={()=>onSetHidden(new Set([...hidden,...ids(shown)]))} disabled={shown.every(p=>hidden.has(p.id))}>Hide all</button>
        <button type="button" onClick={()=>onSetHidden(new Set(parts.filter(p=>p.id!==active).map(p=>p.id)))} disabled={!active} title="Hide everything except the selected part">Only selected</button>
        <button type="button" onClick={()=>onSetHidden(new Set(parts.filter(p=>!hidden.has(p.id)).map(p=>p.id)))} title="Show what is hidden and hide what is shown">Invert</button>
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
    :<p className="muted">Hover a part to identify it; click it to zoom in.</p>}</div>;
}

export type Cut={mode:'off'|'ts'|'ls';t:number};
export interface QuizFeedback{partId:string;status:'correct'|'wrong'|'reveal';partIds?:string[]}
interface ViewerProps {expand?:number;setExpand?:(value:number)=>void;cut?:Cut;toolsTarget?:HTMLElement|null;entry:DiagramEntry;focus?:string;compact?:boolean;hologram:boolean;onParts?:(parts:Part[])=>void;active:string|null;setActive:(id:string|null)=>void;zoomTo:{id:string;n:number}|null;hidden?:Set<string>;quizMode?:boolean;onPartClick?:(partId:string,hitPartIds?:string[])=>void;quizFeedback?:QuizFeedback|null}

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
  const tools=<div className="explorer-tools"><button type="button" aria-label="Zoom in" title="Zoom in" onClick={()=>zoom(1.25)}><i className="fas fa-plus"/></button><button type="button" aria-label="Zoom out" title="Zoom out" onClick={()=>zoom(1/1.25)}><i className="fas fa-minus"/></button><button type="button" aria-label="Reset view" title="Reset view" onClick={()=>{setView({x:0,y:0,k:1,animate:true});setActive(null);}}><i className="fas fa-compress"/></button>{!quizMode&&<button type="button" className="text-tool" aria-pressed={labels} onClick={()=>setLabels(!labels)}>{labels?'Hide labels':'Show labels'}</button>}</div>;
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
const BODY_SYSTEMS:Record<string,string>={skin:'Skin',muscles:'Muscles',skeleton:'Skeleton',heart:'Heart and vessels','blood-vessels':'Heart and vessels'};
const systemOf=(entry:string,part:string)=>entry==='human-body'?BODY_SYSTEMS[part]||'Organs':'';
const stillMotion=()=>window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;

function ModelViewer({expand=0,setExpand,entry,focus,compact,hologram,onParts,active,setActive,zoomTo,hidden,toolsTarget,cut,quizMode=false,onPartClick,quizFeedback}:ViewerProps){
  const host=useRef<HTMLDivElement>(null);
  const visible=useVisible(host,!compact);
  const [state,setState]=useState<'idle'|'loading'|'ready'|'nowebgl'|'error'>('idle');
  const api=useRef<ModelApi|null>(null);
  const quizModeRef=useRef(quizMode);quizModeRef.current=quizMode;
  const onPartClickRef=useRef(onPartClick);onPartClickRef.current=onPartClick;
  const tip=useRef<HTMLDivElement>(null);
  const [detail,setDetail]=useState<''|'loading'|'error'>('');
  useEffect(()=>{
    if(!visible)return;
    if(!webgl()){setState('nowebgl');return;}
    setState('loading');
    let live=true,dispose=()=>{};
    (async()=>{try{
      const [THREE,{GLTFLoader},{OrbitControls},model]=await Promise.all([import('three'),import('three/examples/jsm/loaders/GLTFLoader.js'),import('three/examples/jsm/controls/OrbitControls.js'),loadModel(entry.id)]);
      if(!live||!host.current)return;
      type Mesh=import('three').Mesh;type Std=import('three').MeshStandardMaterial;
      const el=host.current,width=el.clientWidth,height=el.clientHeight;
      const renderer=new THREE.WebGLRenderer({antialias:true,alpha:true});renderer.setPixelRatio(Math.min(2,window.devicePixelRatio));renderer.setSize(width,height);renderer.setClearColor(0x000000,0);renderer.localClippingEnabled=true;renderer.domElement.classList.add('model-canvas');el.querySelectorAll('canvas.model-canvas').forEach(c=>c.remove());el.prepend(renderer.domElement);
      const scene=new THREE.Scene(),camera=new THREE.PerspectiveCamera(40,width/height,0.01,5000);
      scene.add(new THREE.HemisphereLight(0xffffff,0x332244,1.6));const sun=new THREE.DirectionalLight(0xffffff,1.6);sun.position.set(3,5,4);scene.add(sun);const rim=new THREE.DirectionalLight(0xc084fc,1.1);rim.position.set(-4,-2,-3);scene.add(rim);
      const gltf=await new GLTFLoader().parseAsync(model.glb,'');
      // Cancelled while parsing (closed, or React re-running the effect): don't leave a frozen canvas behind.
      if(!live){renderer.dispose();renderer.domElement.remove();return;}
      const root=gltf.scene;scene.add(root);
      const box=new THREE.Box3().setFromObject(root),size=box.getSize(new THREE.Vector3()).length(),center=box.getCenter(new THREE.Vector3());
      root.position.sub(center);root.updateMatrixWorld(true);
      const fit=(target:import('three').Box3,margin:number)=>{const dims=target.getSize(new THREE.Vector3()),fov=camera.fov*Math.PI/180;return Math.max(dims.y/2/Math.tan(fov/2),Math.max(dims.x,dims.z)/2/Math.tan(fov/2)/camera.aspect)*margin+Math.max(dims.x,dims.z)/2;};
      const direction=new THREE.Vector3(0.55,0.25,0.8).normalize();
      camera.position.copy(direction.clone().multiplyScalar(fit(new THREE.Box3().setFromObject(root),1.25)));camera.near=size/500;camera.far=size*20;camera.updateProjectionMatrix();
      const controls=new OrbitControls(camera,renderer.domElement);controls.enableDamping=true;controls.autoRotate=!focus&&!quizModeRef.current;controls.autoRotateSpeed=0.8;controls.enableZoom=!compact||quizModeRef.current;controls.addEventListener('start',()=>{controls.autoRotate=false;});
      const byPart=new Map<string,Mesh[]>(),holo:Mesh[]=[];
      const holoMaterial=new THREE.ShaderMaterial({vertexShader:HOLO_VERTEX,fragmentShader:HOLO_FRAGMENT,uniforms:{tint:{value:new THREE.Color(0xb47cff)},strength:{value:0.42}},transparent:true,blending:THREE.AdditiveBlending,depthWrite:false});
      const meshes:Mesh[]=[];root.traverse(o=>{if((o as Mesh).isMesh)meshes.push(o as Mesh);});
      const register=(key:string,m:Mesh)=>{(byPart.get(key)||byPart.set(key,[]).get(key)!).push(m);const glow=new THREE.Mesh(m.geometry,holoMaterial);glow.raycast=()=>{};m.add(glow);holo.push(glow);};
      const prepare=(m:Mesh,parts:Part[])=>{if(!m.geometry.getAttribute('normal'))m.geometry.computeVertexNormals();const id=m.name.replace(/_\d+$/,'');const key=(parts.find(p=>id===p.id)||parts.find(p=>id.startsWith(p.id+'_')))?.id||id;m.material=(m.material as Std).clone();register(key,m);};
      meshes.forEach(m=>prepare(m,model.parts));
      const swatch=(id:string)=>{const m=byPart.get(id)?.[0]?.material as Std|undefined;return m?.color?'#'+m.color.getHexString():undefined;};
      let parts=model.parts;
      const announce=()=>onParts?.(parts.filter(p=>byPart.has(p.id)).map(p=>({...p,colour:swatch(p.id),system:p.system??systemOf(entry.id,p.id)})));
      announce();
      // Smoothly move the camera to frame one part (or the whole model).
      let tween:{from:import('three').Vector3;to:import('three').Vector3;tFrom:import('three').Vector3;tTo:import('three').Vector3;t:number}|null=null;let holoOn=hologram;let lastCut:Cut['mode']='off';
      const plane=new THREE.Plane(),modelBox=new THREE.Box3().setFromObject(root);
      const focusOn=(id:string|null)=>{
        // Reset while expanded: frame all the pieces again.
        if(!id&&exploder?.amount){tween=null;follow=true;return;}
        const meshes=id?byPart.get(id):null,target=new THREE.Box3();
        if(meshes?.length)meshes.forEach(m=>target.expandByObject(m));else target.setFromObject(root);
        follow=false;
        const c=target.getCenter(new THREE.Vector3()),distance=fit(target,meshes?.length?3.2:1.25);
        const dir=camera.position.clone().sub(controls.target).normalize();
        tween={from:camera.position.clone(),to:c.clone().add(dir.multiplyScalar(distance)),tFrom:controls.target.clone(),tTo:c,t:performance.now()};controls.autoRotate=false;
      };
      // Expanding: pieces and camera glide to their places; touching the view hands the camera to the learner.
      let exploder:ReturnType<typeof createExploder>|null=null,follow=false,detailed=entry.id!=='human-body',selected:string|null=null;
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
          for(const [lump,{model:name,system}] of Object.entries(BODY_DETAIL)){
            const data=await loadModel(name),extra=(await new GLTFLoader().parseAsync(data.glb,'')).scene;
            if(!live)return;
            // The muscle model carries a plain skeleton for context; the real bones come from their own model.
            const wanted=data.parts.filter(p=>p.id!=='skeleton');
            const found:Mesh[]=[];extra.traverse(o=>{if((o as Mesh).isMesh&&!/^skeleton(_\d+)?$/.test(o.name))found.push(o as Mesh);});
            // Same source and coordinates as the body, so they drop straight into place.
            root.add(extra);extra.updateMatrixWorld(true);
            const context:Mesh[]=[];extra.traverse(o=>{if((o as Mesh).isMesh&&!found.includes(o as Mesh))context.push(o as Mesh);});context.forEach(m=>{m.removeFromParent();m.geometry.dispose();});
            const at=exploder!.remove(lump);
            byPart.get(lump)?.forEach(m=>{m.removeFromParent();m.geometry.dispose();});byPart.delete(lump);
            found.forEach(m=>prepare(m,wanted));
            wanted.forEach(p=>{const list=byPart.get(p.id);if(list)exploder!.add(p.id,system,[...list],at);});
            parts=[...parts.filter(p=>p.id!==lump),...wanted.map(p=>({...p,system}))];
          }
          exploder!.set({});exploder!.step(0);
          api.current?.hologram(holoOn);api.current?.highlight(selected);announce();setDetail('');
        }catch(error){console.error('Detailed body failed',error);if(live)setDetail('error');}
      };
      const steer=()=>{
        const amount=exploder!.amount,box=exploder!.bounds(),fov=camera.fov*Math.PI/180;
        if(box.isEmpty())return null;
        const {width:w,height:h}=exploder!.flat,front=Math.max(0,Math.min(1,(amount-.45)/.45)),turn=front*front*(3-2*front);
        // Keep the bottom rows clear of the slider and the hint.
        const tall=el.clientHeight||600,clear=Math.min(.3,92/tall);
        const flatDistance=Math.max(h/2/Math.tan(fov/2)/(1-clear),w/2/Math.tan(fov/2)/camera.aspect)*1.06;
        const way=home.clone().lerp(new THREE.Vector3(0,0,1),turn).normalize(),target=box.getCenter(new THREE.Vector3()).lerp(new THREE.Vector3(0,-clear*flatDistance*Math.tan(fov/2),0),turn);
        return {target,position:target.clone().add(way.multiplyScalar(THREE.MathUtils.lerp(fit(box,1.15),flatDistance,turn)))};
      };
      api.current={
        expand:(amount,hiddenNow)=>{
          if(!exploder){if(!amount)return;startExpanding();}
          const changed=amount!==exploder!.amount;
          if(changed&&!exploder!.amount)home.copy(camera.position).sub(controls.target).normalize();
          exploder!.set({amount,...(hiddenNow?{hidden:hiddenNow}:{})});
          if(changed||amount>0){follow=true;tween=null;controls.autoRotate=false;}
          const flatView=amount>.8;controls.enableRotate=!flatView;controls.mouseButtons.LEFT=flatView?THREE.MOUSE.PAN:THREE.MOUSE.ROTATE;controls.touches.ONE=flatView?THREE.TOUCH.PAN:THREE.TOUCH.ROTATE;
          if(amount>0&&!detailed)void addDetail();
        },
        highlight:id=>{selected=id;byPart.forEach((meshes,key)=>meshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);const on=key===id;
          mat.emissive?.setHex(on?0x9333ea:0x000000);mat.emissiveIntensity=on?1.1:0;
          const faded=!!id&&!on;mat.opacity=faded?Math.min(base,0.2):xray(base,holoOn);mat.transparent=mat.opacity<1;mat.depthWrite=!faded;mat.needsUpdate=true;}));},
        highlightQuiz:feedback=>{
          const ids=new Set(feedback?.partIds?.length?feedback.partIds:feedback?.partId?[feedback.partId]:[]);
          const status=feedback?.status;
          const colour=status==='correct'?0x22c55e:status==='wrong'?0xef4444:0xf59e0b;
          const intensity=status==='reveal'?1.35:1.15;
          byPart.forEach((meshes,key)=>meshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);const on=ids.has(key);
            mat.emissive?.setHex(on?colour:0x000000);mat.emissiveIntensity=on?intensity:0;
            const faded=status==='reveal'&&ids.size>0&&!on;mat.opacity=faded?Math.min(base,0.16):xray(base,holoOn);mat.transparent=mat.opacity<1;mat.depthWrite=!faded;mat.needsUpdate=true;}));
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
              tween={from:camera.position.clone(),to:onPlane.clone().add(normal.clone().multiplyScalar(-distance)).add(Math.abs(normal.y)>0.9?new THREE.Vector3(0,0,distance*0.06):new THREE.Vector3(0,0,0)),tFrom:controls.target.clone(),tTo:onPlane,t:performance.now()};controls.autoRotate=false;}
          }else if(lastCut!=='off'){focusOn(null);}
          lastCut=mode;
          byPart.forEach(meshes=>meshes.forEach(m=>{const mat=m.material as Std;mat.clippingPlanes=planes;mat.clipShadows=true;mat.needsUpdate=true;}));
          holoMaterial.clippingPlanes=planes;holoMaterial.needsUpdate=true;
        },
        hologram:on=>{holoOn=on;holo.forEach(g=>{g.visible=on;});byPart.forEach(meshes=>meshes.forEach(m=>{const mat=m.material as Std;const base=(mat.userData.opacity??=mat.opacity);mat.opacity=xray(base,on);mat.transparent=mat.opacity<1;mat.needsUpdate=true;}));},
      };
      api.current.hologram(hologram);
      hidden?.forEach(id=>api.current?.visible(id,false));
      if(cut&&cut.mode!=='off')api.current.cut(cut);
      if(focus&&!quizModeRef.current){api.current.highlight(focus);if(!cut||cut.mode==='off')focusOn(focus);setActive(focus);}
      const ray=new THREE.Raycaster(),pointer=new THREE.Vector2();
      let down={x:0,y:0};
      const press=(e:PointerEvent)=>{down={x:e.clientX,y:e.clientY};};
      // Laid out flat, each piece owns its rectangle, so thin nerves and tiny bones are easy to point at.
      const flatKey=(event:PointerEvent)=>{
        if(!exploder||exploder.amount<.95)return null;
        const r=renderer.domElement.getBoundingClientRect();pointer.set(((event.clientX-r.left)/r.width)*2-1,-((event.clientY-r.top)/r.height)*2+1);ray.setFromCamera(pointer,camera);
        const at=ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0,0,1),0),new THREE.Vector3());
        return at?exploder.at(at.x,at.y):null;
      };
      const name=(event:PointerEvent)=>{
        const label=tip.current;if(!label)return;
        const key=event.buttons?null:flatKey(event),part=key?parts.find(p=>p.id===key):null;
        label.hidden=!part;if(!part)return;
        const r=el.getBoundingClientRect(),x=event.clientX-r.left;
        label.textContent=part.label;label.style.top=`${event.clientY-r.top+16}px`;
        label.style.left=x>r.width/2?'auto':`${x+12}px`;label.style.right=x>r.width/2?`${r.width-x+12}px`:'auto';
      };
      const leave=()=>{if(tip.current)tip.current.hidden=true;};
      const pick=(event:PointerEvent)=>{if(Math.abs(event.clientX-down.x)+Math.abs(event.clientY-down.y)>4)return;const r=renderer.domElement.getBoundingClientRect();pointer.set(((event.clientX-r.left)/r.width)*2-1,-((event.clientY-r.top)/r.height)*2+1);ray.setFromCamera(pointer,camera);
        const hits=ray.intersectObjects(root.children,true).filter(h=>h.object.visible&&(h.object as Mesh).isMesh&&h.object.raycast!==undefined&&!holo.includes(h.object as Mesh));
        if(quizModeRef.current){
          const hitIds:string[]=[];
          for(const h of hits){
            for(const [key,meshes] of byPart){
              if(meshes.includes(h.object as Mesh)){if(!hitIds.includes(key))hitIds.push(key);break;}
            }
          }
          if(hitIds.length)onPartClickRef.current?.(hitIds[0],hitIds);
          return;
        }
        const hit=hits[0];
        if(!hit){const near=flatKey(event);setActive(near);if(near&&!compact)focusOn(near);return;}
        for(const [key,meshes] of byPart)if(meshes.includes(hit.object as Mesh)){setActive(key);if(!compact)focusOn(key);return;}};
      renderer.domElement.addEventListener('pointerdown',press);renderer.domElement.addEventListener('pointerup',pick);renderer.domElement.addEventListener('pointermove',name);renderer.domElement.addEventListener('pointerleave',leave);
      const resize=()=>{const w=el.clientWidth,h=el.clientHeight;if(!w||!h)return;renderer.setSize(w,h);camera.aspect=w/h;camera.updateProjectionMatrix();if(exploder){exploder.set({aspect:w/h});if(exploder.amount)follow=true;}};
      const observer=new ResizeObserver(resize);observer.observe(el);
      let frame=0,last=performance.now();const tick=()=>{frame=requestAnimationFrame(tick);
        const time=performance.now(),share=stillMotion()?1:1-Math.exp(-7*Math.min(.1,(time-last)/1000));last=time;
        if(exploder){
          const moving=exploder.step(share);
          if(follow){const view=steer();if(view){camera.position.lerp(view.position,share);controls.target.lerp(view.target,share);if(!moving&&camera.position.distanceTo(view.position)<size*1e-4)follow=false;}}
        }
        if(tween){const p=Math.min(1,(performance.now()-tween.t)/700),e=1-Math.pow(1-p,3);camera.position.lerpVectors(tween.from,tween.to,e);controls.target.lerpVectors(tween.tFrom,tween.tTo,e);if(p>=1)tween=null;}
        
        holoMaterial.uniforms.strength.value=0.42+Math.sin(performance.now()/700)*0.08;controls.update();renderer.render(scene,camera);};tick();
      setState('ready');requestAnimationFrame(()=>renderer.domElement.classList.add('shown'));
      dispose=()=>{cancelAnimationFrame(frame);observer.disconnect();renderer.domElement.removeEventListener('pointerdown',press);renderer.domElement.removeEventListener('pointerup',pick);renderer.domElement.removeEventListener('pointermove',name);renderer.domElement.removeEventListener('pointerleave',leave);controls.dispose();renderer.dispose();holoMaterial.dispose();scene.traverse(o=>{const m=o as Mesh;if(!holo.includes(m)){m.geometry?.dispose();(m.material as import('three').Material|undefined)?.dispose?.();}});renderer.domElement.remove();};
    }catch(error){console.error('3D model failed',error);if(live)setState('error');}})();
    return()=>{live=false;dispose();api.current=null;};
  },[entry.id,visible]);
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
  return <div className={'explorer-stage model'+(hologram?' hologram':'')+(compact?' compact':'')+(quizMode?' quiz-mode':'')} ref={host}>
    {(state==='loading'||state==='idle')&&<p className="smiles-explorer-status explorer-overlay" role="status">Building the 3D model…</p>}
    {state==='error'&&<p className="notice error explorer-overlay" role="alert">This 3D model could not be loaded.</p>}
    {state==='nowebgl'&&<p className="notice explorer-overlay">The 3D view needs graphics acceleration (WebGL), which is turned off or unavailable on this computer.</p>}
    {state==='ready'&&quizMode&&<p className="explorer-hint">Drag to rotate · scroll to zoom · right-drag to pan · click the requested structure</p>}
    {state==='ready'&&!quizMode&&!compact&&<p className="explorer-hint">{detail==='loading'?'Loading every bone and muscle…':detail==='error'?'The bones and muscles could not be loaded one by one.':expand>.8?'Drag to move · scroll to zoom · point at a piece for its name':'Drag to rotate · scroll to zoom · right-drag to pan · click a part to zoom to it'}</p>}
    <div className="piece-tip" ref={tip} hidden/>
    {state==='ready'&&!quizMode&&!compact&&setExpand&&<div className="expand-control">
      <button type="button" onClick={()=>setExpand(expand?0:1)} aria-pressed={expand>0}>{expand?'Put together':'Expand'}</button>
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
  const props={expand,setExpand,entry,focus:quizMode?undefined:focus,compact,hologram,onParts:handleParts,active:shownActive,setActive,zoomTo:quizMode?null:zoomTo,hidden,toolsTarget,cut,quizMode,onPartClick,quizFeedback};
  const cutControl=entry.sectionable?<CutControl cut={cut} setCut={setCut}/>:null;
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
      {onExpand&&<button type="button" className="holo-toggle expand" onClick={onExpand}><i className="fas fa-expand" aria-hidden="true"/> Full view</button>}
    </div>
  </div>;
  return <><div className="explorer-layout">
    {viewer}
    <aside className="explorer-side">
      {(switcher||cutControl)&&<div className="explorer-cut">{switcher}{cutControl}</div>}
      <Info part={parts.find(p=>p.id===active)} onDetail={onDetail}/>
      <PartList parts={parts} active={shownActive} hidden={entry.kind==='model'?hidden:undefined} onHover={setHover} onSelect={select} onToggle={entry.kind==='model'?toggle:undefined} onSetHidden={entry.kind==='model'?setHidden:undefined}/>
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
const ORGANISMS=['Human','Plants','Bacteria'];
const GROUP_ORDER=['Whole body','Skeleton and muscles','Nervous system and senses','Circulatory system','Respiratory system','Digestive system','Urinary system','Immune and lymphatic system','Reproductive system','Skin','Roots','Stems','Leaves','Flowers and seeds','Cells'];
export function DiagramLibrary({onClose}:{onClose:()=>void}){
  const [open,setOpen]=useState<string|null>(null),[query,setQuery]=useState(''),[organism,setOrganism]=useState('Human');
  const listed=DIAGRAMS.filter(d=>!d.hidden);
  const shown=listed.filter(d=>query?(d.title+' '+d.keywords+' '+(d.organism||'')).toLowerCase().includes(query.toLowerCase()):(d.organism||'Human')===organism);
  const rank=(group:string)=>{const i=GROUP_ORDER.indexOf(group.replace(/^.* · /,''));return i<0?GROUP_ORDER.length:i;};
  shown.sort((a,b)=>rank(a.group)-rank(b.group)||(a.kind==='model'?0:1)-(b.kind==='model'?0:1));
  const groups=[...new Set(shown.map(d=>(query?`${d.organism} · `:'')+d.group))];
  const card=(d:DiagramEntry)=><button type="button" key={d.id} className={'library-card'+(d.id==='human-body'?' feature':'')} onClick={()=>setOpen(d.id)}>
    <span className="library-kind">{d.kind==='model'?'3D':d.section}</span><span>{d.title}</span>{d.id==='human-body'&&<small>Start here, then open any organ in detail</small>}</button>;
  return <Dialog title="Diagram library" onClose={onClose} className="diagram-library">
    <input className="library-search" type="search" placeholder="Search all diagrams (e.g. stem, kidney, eardrum)" value={query} onChange={e=>setQuery(e.target.value)} aria-label="Search diagrams"/>
    {!query&&<div className="organism-tabs" role="tablist" aria-label="Organism">{ORGANISMS.map(o=><button type="button" role="tab" key={o} aria-selected={organism===o} onClick={()=>setOrganism(o)}>{o}<span>{listed.filter(d=>(d.organism||'Human')===o).length}</span></button>)}</div>}
    {groups.map(group=><section key={group}><h3>{group}</h3><div className="library-grid">{shown.filter(d=>(query?`${d.organism} · `:'')+d.group===group).map(card)}</div></section>)}
    {!shown.length&&<p className="muted">No diagram matches “{query}”.</p>}
    {open&&<DiagramExplorer id={open} onClose={()=>setOpen(null)}/>}
  </Dialog>;
}
