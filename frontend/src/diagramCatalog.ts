import catalog from '../../shared/diagrams.json';

export interface Part {id:string;label:string;info?:string;colour?:string;detail?:string;system?:string}
export interface DiagramEntry {id:string;kind:'model'|'section';group:string;title:string;section?:string;keywords:string;credit:string;hidden?:boolean;sectionable?:boolean;twin?:string;organism?:string}

/** Library tabs, in order. */
export const ORGANISMS=['Human','Animals','Plants','Fungi','Microbes','Cells'] as const;
/** Order of the groups inside each tab. */
export const GROUP_ORDER=['Whole Body','Bones and Joints','Nervous System and Senses','Circulatory System','Respiratory System','Digestive System','Urinary System','Immune and Lymphatic System','Reproductive System','Skin','Invertebrates','Vertebrates','Roots','Stems','Leaves','Flowers and Seeds','Fungi','Bacteria','Viruses','Protists','Whole Cells','Cell Structure','Organelles','Genetic Material','Cell Division'];
const VIEWS:Record<string,string>={'T.S.':'Cross Section','L.S.':'Longitudinal Section','V.S.':'Vertical Section','A.S.':'Labelled Drawing','External':'External View'};
/** What kind of picture this is, in plain words. */
export const viewName=(d:{kind:string;section?:string})=>d.kind==='model'?'3D Model':VIEWS[d.section||'']??d.section??'Labelled Drawing';
/** "T.S. of a Dicot Stem" reads as "Dicot Stem" where the view is already named beside it. */
export const shortTitle=(title:string)=>title.replace(/^[TLV]\.S\. of (?:an? |the )?/,'');

const ORIGINAL='Original BioEZ illustration (MIT).';
const ANATOMY='BodyParts3D, © The Database Center for Life Science, licensed under CC Attribution 4.0 International. Simplified for BioEZ.';
const EAR='SPL Inner Ear Atlas (Bartling, Jakab, Kikinis), Open Anatomy Project, 3D Slicer License. Simplified for BioEZ.';
const HRA='HuBMAP Human Reference Atlas (CCF 3D Reference Object Library v1.2), CC BY 4.0. Simplified for BioEZ.';
export const DIAGRAMS:DiagramEntry[]=(catalog as Omit<DiagramEntry,'credit'>[]).map(d=>({...d,credit:d.id==='organ-ear'?EAR:d.id==='human-body-female'?HRA+' Skin reshaped and hair added for BioEZ.':d.id.startsWith('organ-')?HRA:d.id==='human-body'?ANATOMY+' Hair added for BioEZ.':d.id.startsWith('human-')?ANATOMY:ORIGINAL}));
export const DIAGRAM_BY_ID:Record<string,DiagramEntry>=Object.fromEntries(DIAGRAMS.map(d=>[d.id,d]));

// 2D section SVGs and 3D part metadata stay built in; 3D .glb meshes are fetched on demand via Electron IPC (or dev server).
const sections=import.meta.glob<string>('./diagrams/sections/*.svg',{query:'?raw',import:'default'});
const modelParts=import.meta.glob<{parts:Part[]}>('./diagrams/models/*.json',{import:'default'});

export class ModelLoadError extends Error{
  code:'cancelled'|'load_failed';
  cancelled:boolean;
  constructor(message:string,cancelled=false){
    super(message);
    this.name='ModelLoadError';
    this.cancelled=cancelled;
    this.code=cancelled?'cancelled':'load_failed';
  }
}

export async function loadSection(id:string){
  const load=sections[`./diagrams/sections/${id}.svg`];
  if(!load)throw new Error('Unknown diagram.');
  return load();
}

function toArrayBuffer(data:Uint8Array|ArrayBuffer):ArrayBuffer{
  if(data instanceof ArrayBuffer)return data;
  if(data.buffer instanceof ArrayBuffer){
    return data.buffer.slice(data.byteOffset,data.byteOffset+data.byteLength);
  }
  const copy=new Uint8Array(data.byteLength);
  copy.set(data);
  return copy.buffer;
}

export async function loadModel(id:string):Promise<{glb:ArrayBuffer;parts:Part[]}>{
  const loadMeta=modelParts[`./diagrams/models/${id}.json`];
  if(!loadMeta)throw new ModelLoadError('Unknown model.',false);
  const bridgeLoad=typeof window!=='undefined'?window.bioez?.loadModel:undefined;
  if(typeof bridgeLoad==='function'){
    const [meta,res]=await Promise.all([
      loadMeta(),
      bridgeLoad(id).catch((err:unknown)=>{
        const msg=err instanceof Error?err.message.replace(/^Error invoking remote method '[^']+': (?:Error: )?/,''):'';
        throw new ModelLoadError(msg||'Could not load this 3D model.',false);
      }),
    ]);
    if(!res?.ok||!res.data){
      throw new ModelLoadError(
        res?.message||(res?.cancelled?'3D model download cancelled.':'Could not load this 3D model.'),
        !!res?.cancelled,
      );
    }
    return {glb:toArrayBuffer(res.data as Uint8Array|ArrayBuffer),parts:meta.parts};
  }
  const [meta,resp]=await Promise.all([
    loadMeta(),
    fetch(`/src/diagrams/models/${id}.glb`).catch(()=>{
      throw new ModelLoadError('Could not load this 3D model.',false);
    }),
  ]);
  if(!resp.ok)throw new ModelLoadError('Could not load this 3D model.',false);
  return {glb:await resp.arrayBuffer(),parts:meta.parts};
}
