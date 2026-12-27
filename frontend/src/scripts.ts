// Typography for model-written text: every subscript, superscript, charge, formula and equation
// ends up as KaTeX math. Code, links and math that is already well formed are left alone.
const CODE=/(```[\s\S]*?(?:```|$)|`[^`\n]*`|\]\([^)\s]*\)|https?:\/\/[^\s<>)]+)/;
const PROTECTED=/(```[\s\S]*?(?:```|$)|`[^`\n]*`|\]\([^)\s]*\)|https?:\/\/[^\s<>)]+|\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\\\n])+\$)/;
const outside=(text:string,pattern:RegExp,edit:(part:string)=>string)=>text.split(pattern).map((part,index)=>index%2?part:edit(part)).join('');

const GREEK:Record<string,string>={alpha:'α',beta:'β',gamma:'γ',delta:'δ',epsilon:'ε',varepsilon:'ε',zeta:'ζ',eta:'η',theta:'θ',kappa:'κ',lambda:'λ',mu:'μ',nu:'ν',xi:'ξ',pi:'π',rho:'ρ',sigma:'σ',tau:'τ',phi:'φ',varphi:'φ',chi:'χ',psi:'ψ',omega:'ω',Gamma:'Γ',Delta:'Δ',Theta:'Θ',Lambda:'Λ',Pi:'Π',Sigma:'Σ',Phi:'Φ',Psi:'Ψ',Omega:'Ω',
  times:'×',cdot:'·',pm:'±',approx:'≈',sim:'~',leq:'≤',le:'≤',geq:'≥',ge:'≥',neq:'≠',ne:'≠',infty:'∞',rightarrow:'→',to:'→',longrightarrow:'→',leftarrow:'←',leftrightarrow:'↔',rightleftharpoons:'⇌',uparrow:'↑',downarrow:'↓',circ:'°',degree:'°',propto:'∝',div:'÷'};

// Delimiters: \( \) and \[ \] become dollars, multi-line displays get their own lines, and a dollar
// that is money rather than math is escaped so it cannot swallow the words after it.
const stripInnerDollar=(body:string)=>{
  const trimmed=body.trim();
  if(trimmed.length>=2&&trimmed.startsWith('$')&&trimmed.endsWith('$')&&!trimmed.startsWith('$$')){
    const inner=trimmed.slice(1,-1).trim();
    if(!inner.includes('$'))return inner;
  }
  return trimmed;
};
function delimiters(text:string){
  // KaTeX rejects a bare operator as a script (V_\\max) and double superscripts (G^\\circ').
  text=outside(text,CODE,part=>part
    .replace(/([_^])\s*(\\(?:max|min|lim|log|ln|exp|sup|inf|det|dim))(?![A-Za-z])/g,'$1{$2}')
    .replace(/\^\s*\\circ\s*['′]/g,'^{\\circ\\prime}'));
  text=outside(text,CODE,part=>part
    .replace(/(\$\$[\s\S]+?)(?<!\\)\\(\$\$)/g,'$1$2')
    .replace(/\\\[([\s\S]+?)\\+(?:\]|\))/g,(_m,body:string)=>`$$${stripInnerDollar(body)}$$`)
    .replace(/\\\(([\s\S]+?)\\+\)/g,(_m,body:string)=>`$${stripInnerDollar(body).replace(/\s*\n\s*/g,' ').trim()}$`)
    .replace(/<(sub|sup)>([^<\n]{1,24})<\/\1>/gi,(_m,tag:string,body:string)=>`${tag.toLowerCase()==='sub'?'_':'^'}{${body}}`));
  text=text.replace(/^([ \t]*)([^\n]*?)\$\$([\s\S]*?)\$\$[ \t]*([^\n]*)/gm,(whole,indent:string,before:string,body:string,after:string)=>{
    if(before.includes('`')||before.includes('|')||(!body.includes('\n')&&!/^#{1,6}\s/.test(before)&&(before.trim()||after.trim())))return whole;
    return `${before.trim()?indent+before.trimEnd()+'\n':''}${indent}$$\n${indent}${body.trim()}\n${indent}$$${after.trim()?'\n'+indent+after:''}`;
  });
  return outside(text,/(```[\s\S]*?(?:```|$)|`[^`\n]*`|\$\$[\s\S]*?\$\$)/,part=>{
    let out='',at=0;
    while(at<part.length){
      const char=part[at];
      if(char==='\\'){out+=part.slice(at,at+2);at+=2;continue;}
      if(char!=='$'){out+=char;at++;continue;}
      const single=/^\$((?:\\.|[^$\\\n])+)\$(?!\d)/.exec(part.slice(at));
      const multi=!single?/^\$((?:\\.|[^$\\]){1,400})\$(?!\d)/.exec(part.slice(at)):null;
      const multiOk=!!multi&&!/\n\s*\n/.test(multi[1])&&/[\\^_=]/.test(multi[1])&&!/^\d[\d,.]*\s+[a-z]{3,}/.test(multi[1]);
      const match=single||(multiOk?multi:null);
      const body=match?.[1]||'';
      if(match&&(/[\\^_=]/.test(body)||!/^\s|\s$/.test(body))&&!/^\d[\d,.]*\s+[a-z]{3,}/.test(body)){out+=`$${body.replace(/\s*\n\s*/g,' ').trim().replace(/(?<!\\)%/g,'\\%')}$`;at+=match[0].length;}
      else{out+='\\$';at++;}
    }
    return out;
  }).split(/(\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\\\n])+\$)/).map((part,index)=>index%2?part
    // Blood gases: P_AO2 (alveolar), P_aCO2 (arterial), F_IO2 (inspired).
    .replace(/(?<![A-Za-z\\])([PFSC])_\{?([AaIiEvp])(O2|CO2|N2)\}?(?![A-Za-z0-9_])/g,'$1_{\\mathrm{$2}\\ce{$3}}')
    // LaTeX applies a bare script to one character only, so \alpha_12 and 10^-3 need braces. \ce has its own rules.
    .split(/(\\ce\{(?:[^{}]|\{[^{}]*\})*\})/).map((piece,i)=>i%2?piece:piece.replace(/([_^])([-−+]?\d{2,}|[-−+]\d+)(?!\d)/g,'$1{$2}')).join('')
    .replace(/([A-Za-z])_(H2O|CO2|O2|NO2|SO2|NH3|NH4|CH4)(?![A-Za-z0-9_])/g,'$1_{\\ce{$2}}')
    .replace(/([A-Za-z])_(atm|max|min|cat|obs|app|eff|half|eq|net|rest|tot|total|crit|inh|syn|deg|mem|rev|ref|cell|plasma|Na|Cl|Ca|Mg|Fe|Zn)(?![A-Za-z0-9_])/g,'$1_{\\text{$2}}'):part).join('');
}

// LaTeX commands left outside math: a fraction becomes math, symbols become their character.
const loose=(text:string)=>text
  .replace(/\\(?:frac|dfrac|tfrac|sqrt|ce)(?:\{(?:[^{}]|\{[^{}]*\})*\}){1,2}/g,'$$$&$$')
  .split(PROTECTED).map((part,index)=>index%2?part:part
    .replace(/\\(?:text|mathrm|textit|textbf|mathbf|mathit|operatorname)\{([^{}]*)\}/g,'$1')
    .replace(/\\%/g,'%')
    .replace(/\\Delta\s+(?=[A-Z])/g,'Δ').replace(/\\([A-Za-z]+)(?:\{\})?/g,(whole,name:string)=>GREEK[name]??whole)).join('');

const brace=(value:string)=>value.replace(/^\{|\}$/g,'').replace(/−/g,'-').trim();
const script=(value:string)=>{const body=brace(value);return /^[A-Za-z][A-Za-z ]+$/.test(body)?`{\\text{${body}}}`:`{${body}}`;};
// Named subscripts used in biology: V_max, k_cat, K_eq, t_1/2, E_Na, P_Cl. Anything longer is a file or variable name.
const NAMED='max|min|cat|obs|app|eff|half|eq|net|rest|ion|off|on|in|out|opt|tot|total|crit|inh|syn|deg|mem|rev|ref|cell|plasma|Na|Cl|Ca|Mg|Fe|Zn|ATP|ADP|AMP|NAD|NADH|O2|CO2';
const SUB=new RegExp(`(^|[^\\w\\\\$^])([A-Za-zΔµμΨψ]{1,2}|[A-Z]{3,5}(?=\\\\?_(?:[A-Za-z](?![A-Za-z0-9_])|\\{[^{}\\n]{1,20}\\}))|[A-Za-z]{1,3}\\)?(?=\\\\?_\\{))\\\\?_(\\{[^{}\\n]{1,20}\\}|1\\/2|(?:${NAMED})(?![A-Za-z0-9_])|[A-Za-z](?![A-Za-z0-9_])|\\d{1,2}(?![\\d_]))(?:\\^(\\{[^{}\\n]{1,20}\\}|[-−+]?\\d+|[+\\-−](?!\\w)))?`,'g');
const SUP=/(^|[^\w\\$.])((?:\d+(?:[.,]\d+)*|[A-Za-zµμα-ωΑ-Ω]{1,4}\d?|[)\]]))\^(\{[^{}\n]{1,24}\}|\d*[+\-−](?![\w])|[-−+]?\d+(?:\.\d+)?(?![\d.]*[A-Za-z])|[A-Za-z](?![A-Za-z]))/g;

const ELEMENTS=new Set('H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu'.split(' '));
// One-letter-element formulas that are safe to typeset. Without this list, genes, histone marks,
// flu strains and cell types that happen to spell elements (NOS2, H3K27, H5N1, C3) would be too.
const COMMON=new Set('H2 O2 O3 N2 CH4 H2O H2O2 HO2 CO2 SO2 SO3 SO4 NO2 NO3 N2O N2O4 NH2 NH3 NH4 H3O PO4 HPO4 H2PO4 H3PO4 PO3 P2O7 CO3 HCO3 H2CO3 HSO4 H2SO4 H2S HNO2 HNO3 KNO3 KH2PO4 K2HPO4 K3PO4 K2SO4 K2CO3 KHCO3 KIO3 KO2 I2 CS2 SF6 PF6 BF4 NF3'.split(' '));
const ORGANIC=/^(?:C\d*H\d+(?:[CHONPSFKI]\d*|Cl\d*|Br\d*|Na\d*)+|C\d+H\d+|HCOO?H?)$/;
const METAL='Ca|Mg|Fe|Cu|Zn|Mn|Co|Ni|Cd|Pb|Ba|Sr|Hg|Al|Cr|Sn|Mo|Se|S';
const SINGLE_ION=/^(?:H|Li|Na|K|Rb|Cs|Ag|Cu|F|Cl|Br|I)$/;
const SUBSCRIPT='₀₁₂₃₄₅₆₇₈₉',SUPERSCRIPT='⁰¹²³⁴⁵⁶⁷⁸⁹';
const FORMULA=/(?<![\w$\\{.])((?:\((?:[A-Z][a-z]?[0-9₀-₉]*)+\)[0-9₀-₉]*|[A-Z][a-z]?[0-9₀-₉]*){1,8})([⁰-⁹¹²³]*[⁺⁻]|\^\{?\d*[+\-−]\}?|\+(?![\w+])|[\-−](?![\w+\-−]))?(?![\w^_]|\.\d)/g;
function formula(token:string,charge:string|undefined){
  const symbols=token.match(/[A-Z][a-z]?/g)||[];
  if(!symbols.length||!symbols.every(symbol=>ELEMENTS.has(symbol))||/[a-z]{2}/.test(token.replace(/[A-Z][a-z]/g,'X')))return null;
  const plain=token.replace(/[₀-₉]/g,d=>String(SUBSCRIPT.indexOf(d))),marked=/[₀-₉]/.test(token)||!!charge&&/[⁺⁻^]/.test(charge);
  const counted=/\d/.test(plain),twoLetter=symbols.some(symbol=>symbol.length===2);
  const known=COMMON.has(plain)||ORGANIC.test(plain)||(twoLetter&&new Set(symbols).size>=2&&!/^(?:HeLa|Na?V\d?|CaV\d?)$/.test(plain));
  if(!marked&&!known&&!(charge&&!counted&&(SINGLE_ION.test(plain)||plain==='OH')))return null;
  if(!marked&&!counted&&!charge&&!(twoLetter&&symbols.length>=2)&&!ORGANIC.test(plain))return null;
  const sign=charge?charge.replace(/[⁰¹²³⁴⁵⁶⁷⁸⁹]/g,d=>String(SUPERSCRIPT.indexOf(d))).replace('⁺','+').replace(/[⁻−]/,'-').replace(/[\^{}]/g,''):'';
  return `$\\ce{${plain}${sign?'^{'+sign+'}':''}}$`;
}
// Charges typed on the line, where the digit belongs to the charge: Ca2+ is Ca²⁺, SO42- is SO₄²⁻.
const ions=(text:string)=>text
  // "H_2O" and "C_6H_{12}O_6" are one formula, not a letter with a subscript followed by more letters.
  .replace(/(?<![\w$\\{])(?:[A-Z][a-z]?(?:\\?_\{?\d{1,2}\}?)?){2,8}(?![\w{])/g,whole=>/_/.test(whole)&&whole.match(/[A-Z][a-z]?/g)!.every(symbol=>ELEMENTS.has(symbol))?whole.replace(/\\?_\{?(\d{1,2})\}?/g,(_m,n:string)=>n.replace(/\d/g,d=>SUBSCRIPT[Number(d)])):whole)
  .replace(new RegExp(`(?<![\\w$\\\\{])(${METAL})([2-6])([+\\-−])(?![\\w+])`,'g'),(whole,metal:string,n:string,sign:string)=>metal==='S'&&(n!=='2'||sign==='+')?whole:`$\\ce{${metal}^{${n}${sign==='+'?'+':'-'}}}$`)
  .replace(/(?<![\w$\\{])(HPO4|PO4|SO4|CO3|S2O3|SeO4)\s?([23])[-−](?![\w+])/g,'$$\\ce{$1^{$2-}}$$')
  .replace(/(?<![\w$\\{])(NADP?)(?:\^\{?\+\}?|\+|⁺)(?![\w+])/g,'$$\\mathrm{$1^{+}}$$')
  .replace(/(?<![\w$\\{])(FADH|FMNH|UQH|PQH|QH)2(?![\w+])/g,'$$\\mathrm{$1_{2}}$$')
  .replace(/(?<![A-Za-z0-9$\\{])(?:([PFSC])\\?_\{?([AaIiEvp])(O2|CO2|N2)\}?|(P)([Aa])(O2|CO2)|(F|S)([Iiap])(O2))(?![A-Za-z0-9_])/g,(_m,a,b,c,d,e,f,g,h,k)=>`$${a??d??g}_{\\mathrm{${b??e??h}}\\ce{${c??f??k}}}$`)
  .replace(/(?<![A-Za-z0-9$\\{])P(O2|CO2)(?![A-Za-z0-9_])/g,'$P_{\\ce{$1}}$')
  .replace(/\b(\d+(?:[.,]\d+)?)\s*(k?m|cm|mm|µm|μm|nm)([23])(?![A-Za-z0-9_^])/g,'$1 $\\mathrm{$2^{$3}}$');

function formatFormula(whole:string,token:string,charge:string|undefined){
  const formatted=formula(token,charge);
  if(formatted)return formatted;
  if(!token.includes('('))return whole;
  return whole.replace(/\(([^()\s]+)\)/g,(group,inner:string)=>{
    const parts=/^([A-Za-z0-9₀-₉]+)([⁰-⁹¹²³]*[⁺⁻]|\^\{?\d*[+\-−]\}?|[+\-−])?$/.exec(inner);
    const innerFmt=parts?formula(parts[1],parts[2]):null;
    return innerFmt?`(${innerFmt})`:group;
  });
}

// Unwrap protein/complex/peptide names mistakenly put inside \ce{...} (e.g. \ce{C3bBb}, \ce{-Val-Glu-Lys-}).
const unwrapBioCe=(text:string)=>outside(text,CODE,part=>part.replace(/\$\\ce\{([^{}\n]+)\}\$|\\ce\{([^{}\n]+)\}/g,(whole,inMath:string|undefined,bare:string|undefined)=>{
  const body=(inMath??bare??'').trim();
  if(!body||/[\s+]|->|<=>|<-/.test(body))return whole;
  const outsideParens=body.replace(/\([^)]*\)/g,'');
  if(/\d[a-z]/.test(outsideParens)||/^-?(?:[A-Z][a-z]{2})(?:-[A-Z][a-z]{2})+-?$/.test(body))return body;
  return whole;
}));

export function chemScripts(text:string){
  text=delimiters(text);
  text=unwrapBioCe(text);
  text=outside(text,PROTECTED,loose);
  text=outside(text,PROTECTED,ions);
  text=outside(text,PROTECTED,part=>part.replace(FORMULA,(whole,token:string,charge)=>formatFormula(whole,token,charge)));
  text=outside(text,PROTECTED,part=>part
    .replace(SUB,(_m,before,base,sub,sup)=>`${before}$\\mathrm{${base}_${script(sub)}${sup?'^'+script(sup):''}}$`)
    .replace(SUP,(_m,before,base,sup)=>`${before}$\\mathrm{${base}^${script(sup)}}$`));
  // Scripts with nothing recognisable before them (from <sub>/<sup> tags) still sit on the line correctly.
  return outside(text,PROTECTED,part=>part.replace(/([_^])(\{[^{}\n]{1,24}\})/g,(_m,mark:string,body:string)=>`\${}${mark}${script(body)}$`));
}

// One set of KaTeX options for every place that shows math. Common commands KaTeX lacks are defined here.
export const KATEX={trust:false,strict:'ignore' as const,throwOnError:false,errorColor:'inherit',maxExpand:1000,maxSize:20,
  macros:{'\\celsius':'{^{\\circ}\\mathrm{C}}','\\degreeCelsius':'{^{\\circ}\\mathrm{C}}','\\micro':'\\mathrm{\\mu}','\\unit':'\\mathrm{#1}','\\si':'\\mathrm{#1}','\\SI':'{#1\\,\\mathrm{#2}}','\\qty':'{#1\\,\\mathrm{#2}}','\\num':'{#1}','\\textsubscript':'_{\\text{#1}}','\\textsuperscript':'^{\\text{#1}}'}};

// Splits text into plain and math pieces, for titles, captions, flashcards and quiz choices.
export function mathPieces(text:string):{math:boolean;value:string}[]{
  return chemScripts(text).split(/(\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\\\n])+\$)/).map((part,index)=>index%2?{math:true,value:part.replace(/^\$+|\$+$/g,'')}:{math:false,value:part.replace(/\\\$/g,'$')}).filter(piece=>piece.value);
}

// The same text without any markup, for quotes and tooltips: "$V_{max}$ 10^5" is "Vmax 10⁵".
const UP:Record<string,string>={'+':'⁺','-':'⁻','−':'⁻',n:'ⁿ',...Object.fromEntries([...SUPERSCRIPT].map((c,i)=>[String(i),c]))};
export function plainMath(text:string){
  return mathPieces(text).map(piece=>!piece.math?piece.value:piece.value
    .replace(/\\ce\{((?:[^{}]|\{[^{}]*\})*)\}/g,(_m,body:string)=>body.replace(/([A-Za-z)])(\d+)/g,'$1_{$2}').replace(/<=>/g,'⇌').replace(/->/g,'→'))
    .replace(/\\[dt]?frac\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}/g,'($1)/($2)')
    .replace(/\\(?:text|mathrm|textit|textbf|mathbf|mathit|operatorname)\{([^{}]*)\}/g,'$1')
    .replace(/\\([A-Za-z]+)/g,(_m,name:string)=>GREEK[name]??(/^(?:max|min|lim|log|ln|exp|sup|inf|sin|cos|tan)$/.test(name)?name:''))
    .replace(/\^\{?([-+−\dn]+)\}?/g,(_m,body:string)=>[...body].map(c=>UP[c]??c).join(''))
    .replace(/_\{?(\d+)\}?/g,(_m,body:string)=>[...body].map(d=>SUBSCRIPT[Number(d)]).join(''))
    .replace(/\\[,;:! ]/g,' ').replace(/[_^{}\\]/g,'')).join('');
}
