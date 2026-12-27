import {expect,test} from 'vitest';
import {answerText} from './answer';
test('copy answer preserves explanation, catalog molecules and biology blocks without SVG markup',()=>{
  expect(answerText([
    {id:'1',type:'markdown',text:'Before'},
    {id:'2',type:'molecule',molecule_id:'d-glucose',name:'D-Glucose',formula:'C6H12O6',svg:'<svg/>'},
    {id:'3',type:'protein',label:'Hemoglobin',name:'Hemoglobin subunit beta',gene:'HBB',uniprot:'P68871',pdb:'4HHB',function:'Transports oxygen.',source:'UniProt'},
    {id:'4',type:'markdown',text:'After'},
  ])).toBe('Before\n\nD-Glucose (C₆H₁₂O₆)\n\nHemoglobin subunit beta\nGene: HBB\nUniProt: P68871\nPDB: 4HHB\nTransports oxygen.\n\nAfter');
});
test('copied legacy reactions use capitalised names, real subscripts and no empty separators',()=>{
  const m=(iupac_name:string,formula:string)=>({iupac_name,formula,label:''});
  expect(answerText([{id:'r',type:'reaction',caption:'Saved pathway',reactants:[m('pyruvic acid','C3H4O3')],products:[m('lactic acid','C3H6O3')],reagents:'NADH, LDH',conditions:''}]))
    .toBe('Saved pathway\nPyruvic acid (C₃H₄O₃) → Lactic acid (C₃H₆O₃)\nConditions: NADH, LDH');
});
test('copied answers keep labels from saved legacy blocks',()=>{
  expect(answerText([
    {id:'m',type:'mechanism',steps:[{label:'Attack',svg:'<svg/>'},{label:'Product',svg:'<svg/>'}]},
    {id:'r',type:'resonance',caption:'Acetate',contributors:[{label:'Form A',svg:'<svg/>'},{label:'Form B',svg:'<svg/>'}],hybrid:{label:'Hybrid',svg:'<svg/>'}}
  ])).toBe('1. Attack\n2. Product\n\nAcetate\nForm A\nForm B\nHybrid');
});
test('copied answers format NH3 and superscript ion charges cleanly',()=>{
  expect(answerText([
    {id:'1',type:'molecule',molecule_id:'ammonia',name:'Ammonia',formula:'NH3',svg:'<svg/>'},
    {id:'2',type:'molecule',molecule_id:'citrate',name:'Citrate',formula:'C6H5O7-3',svg:'<svg/>'},
    {id:'3',type:'molecule',molecule_id:'malate',name:'L-Malate',formula:'C4H4O5-2',svg:'<svg/>'},
    {id:'4',type:'molecule',molecule_id:'acetylcholine',name:'Acetylcholine',formula:'C7H16NO2+',svg:'<svg/>'},
  ])).toBe('Ammonia (NH₃)\n\nCitrate (C₆H₅O₇³⁻)\n\nL-Malate (C₄H₄O₅²⁻)\n\nAcetylcholine (C₇H₁₆NO₂⁺)');
});
