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

// Assets are bundled into lazily loaded chunks: the packaged app loads from file://, where fetch is unavailable.
const sections=import.meta.glob<string>('./diagrams/sections/*.svg',{query:'?raw',import:'default'});
const models=import.meta.glob<string>('./diagrams/models/*.glb',{query:'?inline',import:'default'});
const modelParts=import.meta.glob<{parts:Part[]}>('./diagrams/models/*.json',{import:'default'});

export async function loadSection(id:string){
  const load=sections[`./diagrams/sections/${id}.svg`];
  if(!load)throw new Error('Unknown diagram.');
  return load();
}

type Uint8ArrayWithBase64=Uint8ArrayConstructor&{fromBase64?:(value:string)=>Uint8Array<ArrayBuffer>};
function decodeBase64(b64:string):ArrayBuffer{
  const ctor=Uint8Array as Uint8ArrayWithBase64;
  if(typeof ctor.fromBase64==='function'){
    try{
      const bytes=ctor.fromBase64(b64);
      return bytes.byteOffset===0&&bytes.byteLength===bytes.buffer.byteLength?bytes.buffer:bytes.buffer.slice(bytes.byteOffset,bytes.byteOffset+bytes.byteLength);
    }catch{/* fall back to atob */}
  }
  const binary=atob(b64),bytes=new Uint8Array(binary.length);
  for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
  return bytes.buffer;
}

export async function loadModel(id:string){
  const [url,meta]=await Promise.all([models[`./diagrams/models/${id}.glb`]?.(),modelParts[`./diagrams/models/${id}.json`]?.()]);
  if(!url||!meta)throw new Error('Unknown model.');
  return {glb:decodeBase64(url.slice(url.indexOf(',')+1)),parts:meta.parts};
}
