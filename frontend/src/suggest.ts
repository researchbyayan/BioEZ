import type {Block,Message} from './types';

type Mode='concise'|'balanced';

// "Mitosis" reads as "mitosis" mid-sentence; names like "ATP" or "D-Glucose" keep their case.
const plain=(name:string)=>/^[A-Z][a-z]+$/.test(name)?name.toLowerCase():name;

// The biology topic the conversation is about: the latest visual or molecular block BioEZ showed.
export function topic(messages:Message[]){
  for(const message of [...messages].reverse()){
    if(message.role!=='assistant'||!Array.isArray(message.content))continue;
    for(const block of [...message.content as Block[]].reverse()){
      if(block.type==='diagram'){
        const label=block.focus_label||block.title;
        if(label)return plain(label);
      }
      if(block.type==='protein'){
        const label=block.name||block.label;
        if(label)return plain(label);
      }
      if(block.type==='gene_map'&&block.title)return plain(block.title);
      if(block.type==='sequence'&&block.label)return plain(block.label);
      if(block.type==='molecule'){
        const label=block.name||block.label;
        if(label)return plain(label);
      }
    }
  }
  return '';
}

const BY_MODE:Record<Mode,(t:string)=>string>={
  concise:t=>`What is the main role of ${t}?`,
  balanced:t=>`How does ${t} work in biology?`,
};
const BY_COMMAND:Record<string,(t:string)=>string>={
  versus:t=>`${t} vs a related structure or process`,
  stepbystep:t=>`Walk through ${t} step by step`,
  practice:t=>`A practice question on ${t}`,
  calc:t=>`Calculate concentrations or yields involving ${t}`,
};

// The faded suggestion in the composer follows the chosen mode or command, using the
// topic in context. Explain keeps the model's own follow-up when it proposed one.
export function composerSuggestion(messages:Message[],mode:Mode,command:string){
  const last=messages[messages.length-1];
  const proposed=last?.role==='assistant'?cleanSuggestion(last.follow_ups?.[0]):undefined;
  const subject=topic(messages);
  if(command)return subject?BY_COMMAND[command.replace('/','')]?.(subject):undefined;
  if(mode==='balanced'&&proposed)return proposed;
  return subject?BY_MODE[mode](subject):proposed;
}


export function cleanSuggestion(value:unknown):string|undefined{
  if(typeof value!=='string')return;
  let text=value.trim();
  if(/^["{\[]/.test(text)){
    try{
      const decoded:unknown=JSON.parse(text);
      if(typeof decoded==='string')text=decoded.trim();
      else if(decoded&&typeof decoded==='object'&&!Array.isArray(decoded)&&Object.keys(decoded).join()==='question'&&typeof (decoded as {question:unknown}).question==='string')text=(decoded as {question:string}).question.trim();
      else return;
    }catch{return;}
  }
  text=text.replace(/^['"]|['"]$/g,'').replace(/^\/\w+\s*/,'');
  if(text.length<6||text.length>140||text.split(/\s+/).length>24||/[{}<>`$\\\n\r]/.test(text)||text.startsWith('['))return;
  return text;
}
