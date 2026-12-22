import catalog from '../../shared/diagrams.json';

export interface Part {id:string;label:string;info?:string;colour?:string;detail?:string;system?:string}
export interface DiagramEntry {id:string;kind:'model'|'section';group:string;title:string;section?:string;keywords:string;credit:string;hidden?:boolean;sectionable?:boolean;twin?:string;organism?:string}

const ORIGINAL='Original BioEZ illustration (MIT).';
const ANATOMY='BodyParts3D, © The Database Center for Life Science, licensed under CC Attribution 4.0 International. Simplified for BioEZ.';
const EAR='SPL Inner Ear Atlas (Bartling, Jakab, Kikinis), Open Anatomy Project, 3D Slicer License. Simplified for BioEZ.';
const HRA='HuBMAP Human Reference Atlas (CCF 3D Reference Object Library v1.2), CC BY 4.0. Simplified for BioEZ.';
export const DIAGRAMS:DiagramEntry[]=(catalog as Omit<DiagramEntry,'credit'>[]).map(d=>({...d,credit:d.id==='organ-ear'?EAR:d.id.startsWith('human-')?ANATOMY:d.id.startsWith('organ-')?HRA:ORIGINAL}));

// Assets are bundled into lazily loaded chunks: the packaged app loads from file://, where fetch is unavailable.
const sections=import.meta.glob<string>('./diagrams/sections/*.svg',{query:'?raw',import:'default'});
const models=import.meta.glob<string>('./diagrams/models/*.glb',{query:'?inline',import:'default'});
const modelParts=import.meta.glob<{parts:Part[]}>('./diagrams/models/*.json',{import:'default'});

export async function loadSection(id:string){
  const load=sections[`./diagrams/sections/${id}.svg`];
  if(!load)throw new Error('Unknown diagram.');
  return load();
}

export async function loadModel(id:string){
  const [url,meta]=await Promise.all([models[`./diagrams/models/${id}.glb`]?.(),modelParts[`./diagrams/models/${id}.json`]?.()]);
  if(!url||!meta)throw new Error('Unknown model.');
  const binary=atob(url.slice(url.indexOf(',')+1)),bytes=new Uint8Array(binary.length);
  for(let i=0;i<binary.length;i++)bytes[i]=binary.charCodeAt(i);
  return {glb:bytes.buffer,parts:meta.parts};
}
