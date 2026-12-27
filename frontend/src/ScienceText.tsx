import {useMemo} from 'react';
import katex from 'katex';
import 'katex/contrib/mhchem';
import 'katex/dist/katex.min.css';
import {KATEX,mathPieces} from './scripts';
import {prosePunctuation} from './prosePunctuation';

// A line of text with its formulas and symbols typeset. KaTeX escapes its input and trust is off.
export function ScienceText({text}:{text?:string|null}){
  const pieces=useMemo(()=>mathPieces(prosePunctuation(text||'')).map(piece=>piece.math?{...piece,value:katex.renderToString(piece.value,{...KATEX,macros:{...KATEX.macros}})}:piece),[text]);
  return <>{pieces.map((piece,index)=>piece.math?<span key={index} dangerouslySetInnerHTML={{__html:piece.value}}/>:piece.value)}</>;
}
