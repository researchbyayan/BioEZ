import {useState,useMemo,memo,Children,type ReactNode} from 'react';
import ReactMarkdown, {type Components, type Options} from 'react-markdown';
import {chemScripts,KATEX} from './scripts';
import {ScienceText} from './ScienceText';
import {sourceURL} from './sourceLinks';
import {markdownTables} from './markdownTables';
import {prosePunctuation} from './prosePunctuation';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import rehypeHighlight from 'rehype-highlight';
import 'katex/contrib/mhchem';
import 'katex/dist/katex.min.css';
import 'highlight.js/styles/github.css';
import type {Block,Molecule} from './types';
import {displayName,plainChem,chemArrows,formulaText,moleculeCaption} from './chemText';
import {academic} from './italics';
import {RenderBoundary} from './RenderBoundary';
import {SequenceView,RnaFoldView,GeneMapView,PrimersView,ProteinView,DiagramView} from './BioBlocks';

type RemarkPlugins=NonNullable<Options['remarkPlugins']>;
type RehypePlugins=NonNullable<Options['rehypePlugins']>;

const REMARK_PLAIN:RemarkPlugins=[remarkGfm];
const REMARK_MATH:RemarkPlugins=[remarkGfm,remarkMath];
const REHYPE_PLAIN:RehypePlugins=[rehypeHighlight];
const REHYPE_MATH:RehypePlugins=[[rehypeKatex,KATEX],rehypeHighlight];

function AnswerLink({url}:{url:string}){
  const [error,setError]=useState('');
  return <><a className="reference-link" href={url} target="_blank" rel="noopener noreferrer" aria-label="Click Here" onClick={event=>{
    if(window.bioez?.openReference){event.preventDefault();void window.bioez.openReference(url).then(ok=>{if(ok===false)setError('Could not open this link.');}).catch(()=>setError('Could not open this link.'));}
  }}>Click Here</a>{error&&<span role="status"> {error}</span>}</>;
}

const MARKDOWN_COMPONENTS:Components={
  a:({children,href})=>sourceURL(href||'')?<AnswerLink url={href!}/>:<span>{children}</span>,
  table:({children})=><div className="markdown-table-scroll"><table>{children}</table></div>,
  td:({children,style})=><td style={style}>{Children.toArray(children).every(child=>typeof child==='string'&&/^[,;，\s]*$/.test(child))?'–':children}</td>,
};

const REFERENCE_DEF_RE=/^\[[^\]]+\]:\s+\S/m;
const FENCE_OPEN_RE=/^[ \t]{0,3}(`{3,}|~{3,})/;

// Split Markdown on blank lines outside fenced code blocks and $$ display-math blocks
// so completed top-level blocks stay referentially identical across streaming updates.
export function splitMarkdownBlocks(source:string):string[]{
  if(!source)return [];
  const normalized=source.replace(/\r\n?/g,'\n');
  if(REFERENCE_DEF_RE.test(normalized))return [normalized];
  const lines=normalized.split('\n');
  const blocks:string[]=[];
  let current:string[]=[];
  let fenceChar='';
  let fenceLen=0;
  let inDisplayMath=false;

  const flush=()=>{
    if(!current.length)return;
    const chunk=current.join('\n').trim();
    if(chunk)blocks.push(chunk);
    current=[];
  };

  for(const line of lines){
    if(fenceChar){
      current.push(line);
      const trimmed=line.trimStart();
      if(trimmed.startsWith(fenceChar.repeat(fenceLen))&&trimmed.slice(fenceLen).replace(new RegExp(`^${fenceChar}+`),'').trim()===''){
        fenceChar='';
        fenceLen=0;
      }
      continue;
    }
    const fenceMatch=FENCE_OPEN_RE.exec(line);
    if(fenceMatch){
      fenceChar=fenceMatch[1][0];
      fenceLen=fenceMatch[1].length;
      current.push(line);
      continue;
    }
    if(line.trim()==='$$'){
      inDisplayMath=!inDisplayMath;
      current.push(line);
      continue;
    }
    if(!inDisplayMath&&line.trim()===''){
      flush();
      continue;
    }
    current.push(line);
  }
  flush();
  return blocks;
}

function needsMathPlugins(text:string):boolean{
  return text.includes('$')||text.includes('\\ce{')||text.includes('\\(')||text.includes('\\[');
}

const MarkdownBlock=memo(function MarkdownBlock({text}:{text:string}){
  const prepared=useMemo(()=>chemScripts(prosePunctuation(markdownTables(text))),[text]);
  const hasMath=needsMathPlugins(prepared);
  return <ReactMarkdown
    remarkPlugins={hasMath?REMARK_MATH:REMARK_PLAIN}
    rehypePlugins={hasMath?REHYPE_MATH:REHYPE_PLAIN}
    skipHtml
    components={MARKDOWN_COMPONENTS}
  >{prepared}</ReactMarkdown>;
});

export const Markdown=memo(function Markdown({text}:{text:string}){
  const blocks=useMemo(()=>splitMarkdownBlocks(text),[text]);
  return <div className="markdown">{blocks.map((block,index)=><MarkdownBlock key={index} text={block}/>)}</div>;
});

const svgURL=(svg:string)=>'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);

export function Formula({value}:{value:string}){
  const match=value.match(/^(.*?)([+-])(\d*)$/);
  const body=match?match[1]:value;
  const charge=match?match[3]+(match[2]==='-'?'\u2212':'+'):'';
  return <>{body.split(/(\d+)/).map((part,index)=>/^\d+$/.test(part)?<sub key={index}>{part}</sub>:part)}{charge&&<sup>{charge}</sup>}</>;
}
export {displayName};

// Inline formula/arrow formatting for clarification options and legacy saved reaction details.
function ChemText({text}:{text:string}){
  return <ScienceText text={chemArrows(text)}/>;
}

export async function savePNG(svg:string){
  const image=new Image();image.src=svgURL(svg);await image.decode();
  const canvas=document.createElement('canvas');
  const scale=Math.min(3,4096/Math.max(image.naturalWidth,image.naturalHeight));
  canvas.width=Math.ceil(image.naturalWidth*scale);canvas.height=Math.ceil(image.naturalHeight*scale);
  const ctx=canvas.getContext('2d');if(!ctx)throw new Error('Image export is unavailable.');
  ctx.fillStyle='#ffffff';ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(image,0,0,canvas.width,canvas.height);
  await window.bioez.saveImage({format:'png',data:canvas.toDataURL('image/png').split(',')[1]});
}

function moleculeTitle(m:Molecule){
  const raw=m.name||m.label||m.iupac_name||'';
  const resolved=moleculeCaption(m.smiles,raw,m.formula);
  return resolved?displayName(resolved):'';
}

const MoleculeView=memo(function MoleculeView({molecule:m}:{molecule:Molecule}){
  const [error,setError]=useState('');
  const title=moleculeTitle(m);
  const formulaDisplay=m.formula?formulaText(m.formula):'';
  const sameAsFormula=!!(m.formula&&(title.toLowerCase()===m.formula.toLowerCase()||title===formulaDisplay));
  const iupac=m.iupac_name&&displayName(m.iupac_name).toLowerCase()!==title.toLowerCase()?displayName(m.iupac_name):'';

  if(!m.svg){
    const text=title&&m.formula&&!sameAsFormula
      ?<>{academic(title)} (<Formula value={m.formula}/>)</>
      :m.formula&&sameAsFormula?<Formula value={m.formula}/>
      :title?academic(title)
      :m.formula?<Formula value={m.formula}/>
      :null;
    if(!text)return null;
    return <p className="molecule-plain">{text}</p>;
  }

  const alt=`${title||m.formula||'Molecule'} structure`;
  return <figure className="chem-card molecule-card">
    <div className="molecule-figure"><img src={svgURL(m.svg)} alt={alt}/></div>
    <figcaption className="molecule-caption">
      <div className="molecule-meta">
        {title&&!sameAsFormula&&<strong className="molecule-name">{academic(title)}</strong>}
        {m.formula&&<span className="molecule-formula"><Formula value={m.formula}/></span>}
        {iupac&&<span className="molecule-iupac">{academic(iupac)}</span>}
      </div>
      <button type="button" className="molecule-save" aria-label="Save PNG" title="Save PNG" onClick={()=>void savePNG(m.svg!).catch(e=>setError(String(e)))}><i className="fas fa-download" aria-hidden="true"/></button>
    </figcaption>
    {error&&<p className="notice error" role="alert">{error}</p>}
  </figure>;
});

function reactionSpeciesText(m:Molecule){
  const title=moleculeTitle(m);
  const formulaDisplay=m.formula?formulaText(m.formula):'';
  if(title&&m.formula&&title.toLowerCase()!==m.formula.toLowerCase()&&title!==formulaDisplay)return `${title} (${formulaDisplay})`;
  return title||formulaDisplay;
}

// Read-only fallback for saved reaction blocks from earlier chats.
const SavedReactionView=memo(function SavedReactionView({block:b}:{block:Extract<Block,{type:'reaction'}>}){
  const [error,setError]=useState('');
  const details=[b.reagents,b.conditions].map(v=>(v||'').trim()).filter(Boolean).join('; ');
  if(b.svg){
    const alt=b.caption||'Saved reaction diagram';
    return <figure className="chem-card saved-reaction-card">
      <figcaption className="saved-reaction-head">
        <div className="saved-reaction-meta">
          {b.caption&&<strong>{academic(b.caption)}</strong>}
          {details&&<span className="saved-reaction-details"><ChemText text={details}/></span>}
        </div>
        <button type="button" className="molecule-save" aria-label="Save PNG" title="Save PNG" onClick={()=>void savePNG(b.svg!).catch(e=>setError(String(e)))}><i className="fas fa-download" aria-hidden="true"/></button>
      </figcaption>
      <div className="saved-reaction-figure"><img src={svgURL(b.svg)} alt={alt}/></div>
      {error&&<p className="notice error" role="alert">{error}</p>}
    </figure>;
  }
  const left=(b.reactants||[]).map(reactionSpeciesText).filter(Boolean).join(' + ');
  const right=b.arrow==='no_reaction'?'No reaction':(b.products||[]).map(reactionSpeciesText).filter(Boolean).join(' + ');
  const arrow=b.arrow==='equilibrium'?' ⇌ ':' → ';
  const equation=left&&right?`${left}${arrow}${right}`:left||right;
  if(!b.caption&&!equation&&!details)return null;
  return <p className="reaction-plain">
    {b.caption&&<><strong>{academic(b.caption)}</strong>{(equation||details)?': ':''}</>}
    {equation&&<span>{equation}</span>}
    {details&&<span className="reaction-plain-details">{equation?' (':''}<ChemText text={details}/>{equation?')':''}</span>}
  </p>;
});

// Read-only fallback for saved mechanism and resonance blocks from earlier chats.
const SavedDrawings=memo(function SavedDrawings({title,panels}:{title?:string;panels:{svg?:string|null;label?:string}[]}){
  const items=panels.filter(panel=>panel.svg||panel.label);
  if(!items.length)return null;
  return <figure className="chem-card saved-drawings">
    {title&&<figcaption><strong>{title}</strong></figcaption>}
    <div className="saved-drawings-list">
      {items.map((panel,index)=><div className="saved-drawing-panel" key={index}>
        {panel.svg&&<img src={svgURL(panel.svg)} alt={panel.label||`Saved drawing ${index+1}`}/>}
        {panel.label&&<p>{panel.label}</p>}
      </div>)}
    </div>
  </figure>;
});

export const AnswerBlocks=memo(function AnswerBlocks({blocks,onChoice}:{blocks:Block[];onChoice:(text:string)=>void}){
  const result:ReactNode[]=[];
  for(let index=0;index<blocks.length;index++){
    const block=blocks[index];
    if(block.type==='molecule'&&block.svg){
      const molecules=[block];
      while(blocks[index+1]?.type==='molecule'&&(blocks[index+1] as Extract<Block,{type:'molecule'}>).svg)molecules.push(blocks[++index] as typeof block);
      result.push(<div className="molecule-row" key={block.id}>{molecules.map(m=><RenderBoundary key={m.id}><MoleculeView molecule={m}/></RenderBoundary>)}</div>);
    }else result.push(<RenderBoundary key={block.id}><AnswerBlock block={block} onChoice={onChoice}/></RenderBoundary>);
  }
  return <>{result}</>;
});

export const AnswerBlock=memo(function AnswerBlock({block:b,onChoice}:{block:Block;onChoice:(text:string)=>void}){
  if(b.type==='markdown')return <Markdown text={b.text}/>;
  if(b.type==='error')return <div className="notice error" role="alert">{b.text}</div>;
  if(b.type==='molecule')return <MoleculeView molecule={b}/>;
  if(b.type==='clarification')return <div className="clarification"><span className="eyebrow">A little more context</span><p><ChemText text={b.question}/></p><div className="choices">{b.options.map(option=><button key={option} onClick={()=>onChoice(plainChem(option))}><span className="choice-label"><ChemText text={option}/> ↗</span></button>)}</div></div>;
  if(b.type==='reaction')return <SavedReactionView block={b}/>;
  if(b.type==='resonance'){
    const panels=[...(b.contributors||[]).map((c,i)=>({svg:c.svg,label:c.label||`Contributor ${i+1}`})),...(b.hybrid?[{svg:b.hybrid.svg,label:b.hybrid.label}]:[])];
    return <SavedDrawings title={b.caption} panels={panels}/>;
  }
  if(b.type==='mechanism')return <SavedDrawings title={b.caption} panels={b.steps||[]}/>;
  if(b.type==='sequence')return <SequenceView block={b}/>;
  if(b.type==='rna_fold')return <RnaFoldView block={b}/>;
  if(b.type==='gene_map')return <GeneMapView block={b}/>;
  if(b.type==='primers')return <PrimersView block={b}/>;
  if(b.type==='protein')return <ProteinView block={b}/>;
  if(b.type==='diagram')return <DiagramView block={b}/>;
  return null;
});
