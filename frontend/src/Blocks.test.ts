import {describe,it,expect} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {AnswerBlock} from './Blocks';
import type {Block} from './types';
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><line x1="0" y1="20" x2="80" y2="20"/></svg>';
const render=(block:unknown)=>renderToStaticMarkup(createElement(AnswerBlock,{block:block as Block,onChoice:()=>{}}));
describe('read-only fallback for saved legacy blocks',()=>{
  it('shows saved mechanism drawings and labels stacked without interactive controls',()=>{
    const html=render({id:'m1',type:'mechanism',steps:[{label:'Step 1: Attack',svg},{label:'Step 2: Product',svg}]});
    expect(html).toContain('saved-drawings');
    expect(html).toContain('Step 1: Attack');
    expect(html).toContain('Step 2: Product');
    expect(html.match(/<img /g)).toHaveLength(2);
    expect(html).not.toContain('<button');
    expect(html).not.toContain('mechanism-family');
  });
  it('shows saved resonance drawings and labels stacked without interactive controls',()=>{
    const html=render({id:'r1',type:'resonance',caption:'Acetate',contributors:[{label:'Form A',svg},{label:'Form B',svg}],hybrid:{label:'Hybrid',svg}});
    expect(html).toContain('saved-drawings');
    expect(html).toContain('Acetate');
    expect(html).toContain('Form A');
    expect(html).toContain('Form B');
    expect(html).toContain('Hybrid');
    expect(html.match(/<img /g)).toHaveLength(3);
    expect(html).not.toContain('<button');
  });
  it('renders a saved reaction with a legacy retrosynthesis arrow as a forward arrow',()=>{
    const html=render({id:'rx',type:'reaction',caption:'Legacy route',arrow:'retrosynthesis',reactants:[{smiles:'CCO',label:'Ethanol',svg}],products:[{smiles:'CC=O',label:'Acetaldehyde',svg}],reagents:'',conditions:'',svg});
    expect(html).toContain('aria-label="reacts to form"');
    expect(html).not.toContain('can be made from');
  });
});

it('uses chlorine as the caption and formats its separate molecular formula',()=>{
 const html=render({id:'cl',type:'molecule',smiles:'ClCl',label:'Cl2',formula:'Cl2',iupac_name:'molecular chlorine',svg:'<svg width="100" height="80"/>'});
 expect(html).toContain('Chlorine');expect(html).toContain('Cl<sub>2</sub>');
 expect(html).not.toContain('structure-name">Cl2');
});

it('shows Click Here for both bare URLs and named Markdown links',()=>{
 const html=render({type:'markdown',text:'URL: https://doi.org/10.3945/an.112.002154 and [website](https://researchbyayan.github.io/BioEZ/).'});
 expect(html.match(/>Click Here<\/a>/g)).toHaveLength(2);
 expect(html).not.toContain('>https://');expect(html).not.toContain('>website</a>');
});

it('renders a collapsed table as a table rather than raw pipes',()=>{
 const html=render({type:'markdown',text:'| Ion | Formula ||---|---|| Carbonate | CO3 |'});
 expect(html).toContain('<table>');expect(html).toContain('<th>');expect(html).toContain('Carbonate');expect(html).not.toContain('||---');
});

it('typesets plain reagents in the card font: abbreviations, counts and charges, no KaTeX',()=>{
 const html=render({id:'r',type:'reaction',caption:'Grignard',reactants:[{smiles:'CC(C)=O',label:'Acetone',svg:'<svg/>'}],products:[{smiles:'CC(C)(C)O',label:'tert-Butanol',svg:'<svg/>'}],reagents:'1. Et2O; 2. H3O+',conditions:''});
 const reagents=html.slice(html.indexOf('reaction-reagents'));
 expect(reagents).toContain('Et<sub>2</sub></span>O');expect(reagents).toContain('H<sub>3</sub></span>O<sup>+</sup>');
 expect(reagents.slice(0,400)).not.toContain('katex');
});
