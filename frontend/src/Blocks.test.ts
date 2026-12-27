import {describe,it,expect} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {AnswerBlock,AnswerBlocks} from './Blocks';
import type {Block} from './types';
const svg='<svg xmlns="http://www.w3.org/2000/svg" width="80" height="40"><line x1="0" y1="20" x2="80" y2="20"/></svg>';
const render=(block:unknown)=>renderToStaticMarkup(createElement(AnswerBlock,{block:block as Block,onChoice:()=>{}}));
const renderAll=(blocks:unknown[])=>renderToStaticMarkup(createElement(AnswerBlocks,{blocks:blocks as Block[],onChoice:()=>{}}));

describe('molecule blocks',()=>{
  it('renders a catalog molecule with SVG, name, formula, IUPAC name and Save PNG without SMILES or explorer controls',()=>{
    const html=render({
      id:'m1',
      type:'molecule',
      molecule_id:'d-glucose',
      name:'D-Glucose',
      formula:'C6H12O6',
      iupac_name:'(2R,3S,4R,5R)-2,3,4,5,6-pentahydroxyhexanal',
      smiles:'OC[C@H]1OC(O)[C@H](O)[C@@H](O)[C@@H]1O',
      svg,
    });
    expect(html).toContain('molecule-card');
    expect(html).toContain('molecule-figure');
    expect(html).toContain('<img ');
    expect(html).toContain('D-Glucose');
    expect(html).toContain('C<sub>6</sub>H<sub>12</sub>O<sub>6</sub>');
    expect(html).toContain('Pentahydroxyhexanal');
    expect(html).toContain('Save PNG');
    expect(html).not.toContain('OC[C@H]1');
    expect(html).not.toContain('Structure');
    expect(html).not.toContain('structure-popover');
  });

  it('renders an unknown text-only molecule without SVG as a plain text line with no card or broken image',()=>{
    const html=render({id:'m2',type:'molecule',name:'Taxol',formula:'C47H51NO14'});
    expect(html).toContain('molecule-plain');
    expect(html).toContain('Taxol');
    expect(html).toContain('C<sub>47</sub>H<sub>51</sub>NO<sub>14</sub>');
    expect(html).not.toContain('<img');
    expect(html).not.toContain('molecule-card');
    expect(html).not.toContain('role="alert"');
  });

  it('groups consecutive SVG molecules in a row and renders text-only molecules inline',()=>{
    const html=renderAll([
      {id:'m1',type:'molecule',name:'ATP',formula:'C10H16N5O13P3',svg},
      {id:'m2',type:'molecule',name:'ADP',formula:'C10H15N5O10P2',svg},
      {id:'m3',type:'molecule',name:'Unknown cofactor',formula:'C12H20O6'},
    ]);
    expect(html.match(/molecule-row/g)).toHaveLength(1);
    expect(html.match(/molecule-card/g)).toHaveLength(2);
    expect(html).toContain('molecule-plain');
    expect(html).toContain('Unknown cofactor');
  });

  it('uses chlorine as the caption for legacy formula-only diatomic molecules',()=>{
    const html=render({id:'cl',type:'molecule',smiles:'ClCl',label:'Cl2',formula:'Cl2',iupac_name:'molecular chlorine',svg});
    expect(html).toContain('Chlorine');
    expect(html).toContain('Cl<sub>2</sub>');
    expect(html).not.toContain('molecule-name">Cl2');
  });

  it('formats ammonia as NH3 and charged formulas with proper superscripts rather than raw -3/-2',()=>{
    const ammoniaHtml=render({id:'nh3',type:'molecule',name:'Ammonia',formula:'NH3',iupac_name:'azane',svg});
    expect(ammoniaHtml).toContain('NH<sub>3</sub>');
    expect(ammoniaHtml).not.toContain('H<sub>3</sub>N');

    const citrateHtml=render({id:'cit',type:'molecule',name:'Citrate',formula:'C6H5O7-3',iupac_name:'2-hydroxypropane-1,2,3-tricarboxylate',svg});
    expect(citrateHtml).toContain('C<sub>6</sub>H<sub>5</sub>O<sub>7</sub><sup>3\u2212</sup>');
    expect(citrateHtml).not.toContain('-3');
    expect(citrateHtml).not.toContain('<sup>\u22123</sup>');

    const malateHtml=render({id:'mal',type:'molecule',name:'L-Malate',formula:'C4H4O5-2',svg});
    expect(malateHtml).toContain('C<sub>4</sub>H<sub>4</sub>O<sub>5</sub><sup>2\u2212</sup>');
    expect(malateHtml).not.toContain('-2');

    const achHtml=render({id:'ach',type:'molecule',name:'Acetylcholine',formula:'C7H16NO2+',svg});
    expect(achHtml).toContain('C<sub>7</sub>H<sub>16</sub>NO<sub>2</sub><sup>+</sup>');
  });
});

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
  it('renders a saved reaction with SVG as a clean read-only card with Save PNG',()=>{
    const html=render({id:'rx1',type:'reaction',caption:'Glycolysis step',reactants:[{label:'D-Glucose'}],products:[{label:'Glucose-6-phosphate'}],reagents:'ATP, hexokinase',conditions:'Mg2+',svg});
    expect(html).toContain('saved-reaction-card');
    expect(html).toContain('<img ');
    expect(html).toContain('Glycolysis step');
    expect(html).toContain('hexokinase');
    expect(html).toContain('Save PNG');
  });
  it('renders a saved reaction without SVG as a plain text equation with no error or broken image',()=>{
    const html=render({id:'rx2',type:'reaction',caption:'Fermentation',arrow:'forward',reactants:[{label:'Pyruvate',formula:'C3H4O3'}],products:[{label:'Ethanol',formula:'C2H6O'},{label:'Carbon dioxide',formula:'CO2'}],reagents:'NADH',conditions:'anaerobic'});
    expect(html).toContain('reaction-plain');
    expect(html).toContain('Fermentation');
    expect(html).toContain('Pyruvate (C₃H₄O₃) → Ethanol (C₂H₆O) + Carbon dioxide (CO₂)');
    expect(html).toContain('NADH; anaerobic');
    expect(html).not.toContain('<img');
    expect(html).not.toContain('role="alert"');
  });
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

it('does not corrupt mutation or protein names in clarification prompts and options',()=>{
  const html=render({id:'c1',type:'clarification',question:'Which BRAF V600E or K48 pathway do you mean?',options:['BRAF V600E inhibitor','K48-linked ubiquitin','SH2 domain']});
  expect(html).toContain('V600E');
  expect(html).toContain('K48-linked');
  expect(html).toContain('SH2 domain');
  expect(html).not.toContain('V<sub>600</sub>');
  expect(html).not.toContain('K<sub>48</sub>');
  expect(html).not.toContain('H<sub>2</sub>');
});
