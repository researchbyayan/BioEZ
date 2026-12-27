import {describe,it,expect} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {chemScripts,mathPieces,plainMath} from './scripts';
import {Markdown} from './Blocks';
import {ScienceText} from './ScienceText';
const same=(...texts:string[])=>{for(const text of texts)expect(chemScripts(text)).toBe(text);};
const to=(cases:Record<string,string>)=>{for(const [text,want] of Object.entries(cases))expect(chemScripts(text)).toBe(want);};

describe('formulas and charges',()=>{
  it('typesets real formulas',()=>to({
    'an alkyl halide (e.g., CH₃Cl) and AlCl₃.':'an alkyl halide (e.g., $\\ce{CH3Cl}$) and $\\ce{AlCl3}$.',
    'With only HCl, nothing happens':'With only $\\ce{HCl}$, nothing happens',
    'sulfate SO₄²⁻ ions':'sulfate $\\ce{SO4^{2-}}$ ions','44 | CO₂− |':'44 | $\\ce{CO2^{-}}$ |',
    'the H2O+ ion and NH4+':'the $\\ce{H2O^{+}}$ ion and $\\ce{NH4^{+}}$','a H2O-soluble salt':'a $\\ce{H2O}$-soluble salt',
    'C6H12O6 + 6 O2':'$\\ce{C6H12O6}$ + 6 $\\ce{O2}$','**H2O**':'**$\\ce{H2O}$**','Ca(OH)2':'$\\ce{Ca(OH)2}$',
    '[CH3COO-] / [CH3COOH]':'[$\\ce{CH3COO^{-}}$] / [$\\ce{CH3COOH}$]','CH3CH2OH and HCOOH':'$\\ce{CH3CH2OH}$ and $\\ce{HCOOH}$'}));
  it('puts the digit of an ion in its charge',()=>to({
    'Ca2+ and Mg2+, Fe3+':'$\\ce{Ca^{2+}}$ and $\\ce{Mg^{2+}}$, $\\ce{Fe^{3+}}$','Ca²⁺':'$\\ce{Ca^{2+}}$','Fe^{3+}':'$\\ce{Fe^{3+}}$','the Br^- ion':'the $\\ce{Br^{-}}$ ion',
    'PO43- and SO4^2-':'$\\ce{PO4^{3-}}$ and $\\ce{SO4^{2-}}$','Na+/K+-ATPase':'$\\ce{Na^{+}}$/$\\ce{K^{+}}$-ATPase','NAD+ to NADH':'$\\mathrm{NAD^{+}}$ to NADH','[H+]':'[$\\ce{H^{+}}$]','HCO3-':'$\\ce{HCO3^{-}}$','Ca2+-dependent':'$\\ce{Ca^{2+}}$-dependent',
    '2 FADH2, FMNH2 and QH2':'2 $\\mathrm{FADH_{2}}$, $\\mathrm{FMNH_{2}}$ and $\\mathrm{QH_{2}}$',
    'alveolar PO2 high and PCO2 low':'alveolar $P_{\\ce{O2}}$ high and $P_{\\ce{CO2}}$ low',
    'roughly 70 m2 and 10 cm3':'roughly 70 $\\mathrm{m^{2}}$ and 10 $\\mathrm{cm^{3}}$'}));
  it('leaves gene, protein, strain and cell names alone',()=>same('H3K27me3 and H3K4','H5N1 and H1N1 flu','NOS2, SOCS3, KCNH2, NF1 and P53','Th1 and Th2 cells','C3 and C4 plants','HeLa cells','NaV1.7 and CaV1.2','blood type O+ or B+','OK, I see','Use CO and NO carefully? No.','DNA and RNA strands','62 (M+)','C=C double bond','P450','CD4+ T cells','F1 and F2'));
  it('formats a real formula inside a protein complex name without mangling the protein',()=>to({
    'produces C3(H2O) and C3(H2O)Bb':'produces C3($\\ce{H2O}$) and C3($\\ce{H2O}$)Bb',
    'unwraps $\\ce{C3bBb}$ and $\\ce{C3bBbC3b}$ and $\\ce{-Val-Glu-Lys-}$':'unwraps C3bBb and C3bBbC3b and -Val-Glu-Lys-',
  }));
});
describe('subscripts and superscripts',()=>{
  it('handles kinetics and variables',()=>to({
    'water is H_2O':'water is $\\ce{H2O}$','V_max and K_m':'$\\mathrm{V_{\\text{max}}}$ and $\\mathrm{K_{m}}$','k_{cat}':'$\\mathrm{k_{\\text{cat}}}$','t_1/2':'$\\mathrm{t_{1/2}}$','p_i^2':'$\\mathrm{p_{i}^{2}}$','GABA_A and GABA_B':'$\\mathrm{GABA_{A}}$ and $\\mathrm{GABA_{B}}$'}));
  it('handles powers and units',()=>to({
    '10^5 cells':'$\\mathrm{10^{5}}$ cells','1.5 × 10^-3 M':'1.5 × $\\mathrm{10^{-3}}$ M','s^-1 min^-1':'$\\mathrm{s^{-1}}$ $\\mathrm{min^{-1}}$','R^2 = 0.98':'$\\mathrm{R^{2}}$ = 0.98','e^{-kt}':'$\\mathrm{e^{-kt}}$','2^n':'$\\mathrm{2^{n}}$'}));
  it('reads HTML tags',()=>to({'H<sub>2</sub>O':'$\\ce{H2O}$','10<sup>5</sup>':'$\\mathrm{10^{5}}$'}));
  it('leaves names, accessions, code and links alone',()=>same('file_name and x_value','NM_000546 and NP_000537','see section 2^nd','`snake_case H2O`','https://x.org/H2O_2','[a](https://x.org/H2O)','```\nCa2+ $x\n```'));
});
describe('LaTeX',()=>{
  it('repairs bare operators and equations stuck to a heading',()=>{
    expect(chemScripts('$V_\\max$ and $K_{\\max}$')).toBe('$V_{\\max}$ and $K_{\\max}$');
    expect(chemScripts('## Growth\\[N = rN\\]')).toBe('## Growth\n$$\nN = rN\n$$');
  });
  it('writes suggested questions with real characters',()=>{
    expect(plainMath('How does Ca2+ change n_H and $V_{\\max}$?')).toBe('How does Ca²⁺ change nH and Vmax?');
  });
  it('leaves good math alone',()=>same('$H_2O$','$\\ce{H2O}$','$$\nx^2\n$$','$p<0.05$'));
  it('accepts the other delimiters',()=>{
    expect(chemScripts('so \\(x^2\\) holds')).toBe('so $x^2$ holds');
    expect(chemScripts('written \\(\\alpha_2\\beta_2\\\\) here')).toBe('written $\\alpha_2\\beta_2$ here');
    expect(chemScripts('\\[y_1 = 2\\]')).toBe('$$\ny_1 = 2\n$$');
    expect(chemScripts('\\[V_m = -70\\text{ mV}\\)')).toBe('$$\nV_m = -70\\text{ mV}\n$$');
    expect(chemScripts('see \\($\\ce{CO2 + H2O}$\\) inline')).toBe('see $\\ce{CO2 + H2O}$ inline');
  });
  it('formats ion-subscripted physiological symbols consistently',()=>to({
    'P_K : P_Na : P_Cl':'$\\mathrm{P_{K}}$ : $\\mathrm{P_{\\text{Na}}}$ : $\\mathrm{P_{\\text{Cl}}}$',
    'E_Na and E_Cl':'$\\mathrm{E_{\\text{Na}}}$ and $\\mathrm{E_{\\text{Cl}}}$',
  }));
  it('keeps money as text',()=>{
    expect(chemScripts('costs $50 and $60')).toBe('costs \\$50 and \\$60');
    expect(chemScripts('costs $5 but $x^2$ is math')).toBe('costs \\$5 but $x^2$ is math');
  });
  it('rescues commands left outside math',()=>to({'\\alpha-helix, 3 \\times 4':'α-helix, 3 × 4','\\frac{1}{2} left':'$\\frac{1}{2}$ left','5 \\text{mL}':'5 mL','\\Delta G < 0':'ΔG < 0'}));
  it('keeps percent signs',()=>{
    expect(chemScripts('$50% \\pm 2%$')).toBe('$50\\% \\pm 2\\%$');
    expect(chemScripts('hemoglobin is 50\\% saturated')).toBe('hemoglobin is 50% saturated');
  });
  it('repairs a stray backslash before closing display math, double-superscript degree-prime, unbraced math subscripts, and multi-line single-dollar math',()=>{
    expect(chemScripts('$$Y=\\frac{P_{\\ce{O2}}^n}{P_{50}^n+P_{\\ce{O2}}^n}\\$$')).toBe('$$\nY=\\frac{P_{\\ce{O2}}^n}{P_{50}^n+P_{\\ce{O2}}^n}\n$$');
    expect(chemScripts('\\(\\Delta G = \\Delta G^\\circ\' + RT\\ln Q\\)')).toBe('$\\Delta G = \\Delta G^{\\circ\\prime} + RT\\ln Q$');
    expect(chemScripts('$$P_{AO_2} = F_{IO_2}(P_atm - P_H2O)$$')).toBe('$$\nP_{AO_2} = F_{IO_2}(P_{\\text{atm}} - P_{\\ce{H2O}})\n$$');
    expect(chemScripts('Molar mass $= (6 \\times 12.01)\n + (12 \\times 1.008)\n = 180.16$ g/mol')).toBe('Molar mass $= (6 \\times 12.01) + (12 \\times 1.008) = 180.16$ g/mol');
  });
  it('writes blood gases and multi-digit scripts',()=>{
    to({'PaCO2':'$P_{\\mathrm{a}\\ce{CO2}}$','P_AO2':'$P_{\\mathrm{A}\\ce{O2}}$','FiO2':'$F_{\\mathrm{i}\\ce{O2}}$','SpO2':'$S_{\\mathrm{p}\\ce{O2}}$'});
    expect(chemScripts('$P_AO2 = F_IO2 - P_aCO2/R$')).toBe('$P_{\\mathrm{A}\\ce{O2}} = F_{\\mathrm{I}\\ce{O2}} - P_{\\mathrm{a}\\ce{CO2}}/R$');
    expect(chemScripts('$\\alpha_12 K_2$, $10^-3$ and $x^2$')).toBe('$\\alpha_{12} K_2$, $10^{-3}$ and $x^2$');
    expect(chemScripts('$\\ce{SO4^2-}$ and $\\ce{^14C}$')).toBe('$\\ce{SO4^2-}$ and $\\ce{^14C}$');
    expect(plainMath('PaCO2 and SpO2')).toBe('PaCO₂ and SpO₂');
  });
  it('does not change its own output',()=>{for(const text of ['Ca2+ V_max 10^5 H2O','costs $5 and x^2','\\[a\\]'])expect(chemScripts(chemScripts(text))).toBe(chemScripts(text));});
});
it('writes quotes without markup',()=>{
  expect(plainMath('$V_{max}$, 10^5, $\\ce{Ca^{2+}}$ and $\\frac{V}{K_m}$')).toBe('Vmax, 10⁵, Ca²⁺ and (V)/(Km)');
});
describe('what the reader sees',()=>{
  const answer=(text:string)=>renderToStaticMarkup(createElement(Markdown,{text}));
  const line=(text:string)=>renderToStaticMarkup(createElement(ScienceText,{text}));
  const visible=(html:string)=>html.replace(/<annotation[\s\S]*?<\/annotation>/g,'').replace(/<[^>]+>/g,'');
  it('never shows raw markers or a KaTeX error',()=>{
    for(const text of ['Ca2+ and 10^-3 M','V_max/K_m','$$\\frac{V_{max}[S]}{K_m+[S]}$$','a list\n\n- $\\ce{CO2 + H2O <=> H2CO3}$\n- \\(\\Delta G^{\\circ\'}\\)','| Ion | Conc |\n|---|---|\n| K+ | 10^2 |','5 $\\micro$M at 37 $\\celsius$'])
      for(const html of [answer(text),line(text)]){expect(html).toContain('class="katex"');expect(html).not.toContain('katex-error');expect(visible(html)).not.toMatch(/[\\^$]|_\{|_m/);}
  });
  it('keeps plain sentences plain and escapes HTML',()=>{
    expect(line('The cell cycle has 4 phases.')).toBe('The cell cycle has 4 phases.');
    expect(line('<img src=x onerror=alert(1)>')).not.toContain('<img');
    expect(mathPieces('costs $5')).toEqual([{math:false,value:'costs $5'}]);
  });
});
