"""All displayed chemical geometry is generated locally, never supplied as model HTML."""
import re
from uuid import uuid4
from xml.etree import ElementTree as ET
from rdkit import Chem
from rdkit.Chem import rdDepictor, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D
from .models import Molecule
from .common_names import common_smiles, formula_smiles

SVG = 'http://www.w3.org/2000/svg'

def svg_bounds(root):
    """[x0, y0, x1, y1] of an SVG root, from its viewBox or else its pixel size."""
    if root.get('viewBox'):
        x, y, w, h = (float(v) for v in root.get('viewBox').split())
        return [x, y, x+w, y+h]
    return [0., 0., float(root.get('width','0').rstrip('px')), float(root.get('height','0').rstrip('px'))]

def fit_svg(root, bounds):
    """Set an SVG root's viewBox and pixel size to the given [x0, y0, x1, y1]."""
    root.set('viewBox', f'{bounds[0]} {bounds[1]} {bounds[2]-bounds[0]} {bounds[3]-bounds[1]}')
    root.set('width', f'{bounds[2]-bounds[0]}px'); root.set('height', f'{bounds[3]-bounds[1]}px')

def same_compound(a, b):
    """Same structure, ignoring stereochemistry (Mol objects)."""
    return Chem.MolToSmiles(a, isomericSmiles=False) == Chem.MolToSmiles(b, isomericSmiles=False)
ET.register_namespace('', SVG)

# Exact structure matches only; formulas cannot determine connectivity or names.
_NAMES = {Chem.MolToSmiles(Chem.MolFromSmiles(smiles),isomericSmiles=True):name for smiles,name in [
    ('c1ccccc1','benzene'),('Oc1ccccc1','phenol'),('O=S(=O)(O)c1ccccc1','benzenesulfonic acid'),
    ('[Na+].O=S(=O)([O-])c1ccccc1','sodium benzenesulfonate'),('[Na+].[O-]c1ccccc1','sodium phenolate'),
    ('CCO','ethanol'),('CC=O','ethanal'),('CC(=O)O','ethanoic acid'),('CCOC(C)=O','ethyl ethanoate'),
    ('ClCl','molecular chlorine'),('O','water'),('O=C=O','carbon dioxide'),('N','ammonia'),('C','methane'),('[Na+].[OH-]','sodium hydroxide')
]}

def structure_name(smiles, proposed=''):
    mol=Chem.MolFromSmiles(smiles)
    known=_NAMES.get(Chem.MolToSmiles(mol,isomericSmiles=True)) if mol else None
    return (known,'local') if known else (proposed.strip(),'model' if proposed.strip() else 'unavailable')

def enrich_names(block):
    result=dict(block)
    if block.get('type')=='molecule' or ('smiles' in block and 'svg' in block):
        result['iupac_name'],result['name_source']=structure_name(block['smiles'],block.get('iupac_name',''))
        if not result.get('formula'):
            mol=Chem.MolFromSmiles(block['smiles'])
            if mol:result['formula']=rdMolDescriptors.CalcMolFormula(mol)
    for side in ('reactants','products'):
        if side in block:result[side]=[enrich_names(item) for item in block[side]]
    return result

def molecule(smiles: str, formula: str | None = None, preserve_hydrogens=False):
    parameters=Chem.SmilesParserParams()
    parameters.removeHs=not preserve_hydrogens
    mol = Chem.MolFromSmiles(smiles,parameters)
    if mol is None:
        mol = bracket_charges(smiles,preserve_hydrogens)
    if mol is None and (written:=formula_smiles(smiles)):
        mol = Chem.MolFromSmiles(written,parameters)
    if mol is None or not mol.GetNumAtoms():
        raise ValueError(f'"{smiles[:80]}" is not valid SMILES. Write a SMILES string (e.g. ClC(Cl)=O for phosgene), not a molecular formula or name.')
    if mol.GetNumAtoms() > 250:
        raise ValueError('Diagrams are limited to 250 atoms per structure.')
    actual = rdMolDescriptors.CalcMolFormula(mol)
    if formula and normalize_formula(actual) != normalize_formula(formula):
        raise ValueError(f'Formula mismatch: the structure has formula {actual}, not {formula}.')
    return mol, actual

def bracket_charges(smiles, preserve_hydrogens=False):
    """Charges written outside brackets ("C+", or "O-" at a branch end) are a common slip ("-" elsewhere is a bond): c1ccc(C+)cc1 means
    the benzyl cation [CH2+]c1ccccc1. Bracket them and let RDKit add the hydrogens."""
    parts = re.split(r'(\[[^\]]*\])', smiles)
    fixed = ''.join(part if part.startswith('[') else re.sub(r'(Cl|Br|[BCNOSPFIcnosp])(\+|-(?=[).]|$))', r'[\1\2:999]', part) for part in parts)
    if fixed == smiles:
        return None
    mol = Chem.MolFromSmiles(fixed, sanitize=False)
    if mol is None:
        return None
    for atom in mol.GetAtoms():
        if atom.GetAtomMapNum() == 999:
            atom.SetAtomMapNum(0)
            atom.SetNoImplicit(False)
    try:
        Chem.SanitizeMol(mol)
    except (ValueError, RuntimeError):
        return None
    return mol if preserve_hydrogens else Chem.RemoveHs(mol)

def normalize_formula(value):
    value = value.translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉', '0123456789')).replace(' ', '')
    # Compare atom inventories, allowing ordinary Hill/non-Hill ordering.
    tokens = re.findall(r'([A-Z][a-z]?)(\d*)', value)
    charge = re.sub(r'([A-Z][a-z]?)(\d*)', '', value)
    counts = {}
    for symbol, count in tokens:
        counts[symbol] = counts.get(symbol, 0) + int(count or 1)
    return sorted(counts.items()), charge

def spread_fragments(mol, gap=1.6):
    """Lay dot-disconnected species out left to right (SMILES order) instead of stacked."""
    fragments = Chem.GetMolFrags(mol)
    if len(fragments) < 2:
        return
    conformer, x = mol.GetConformer(), 0.0
    for fragment in fragments:
        points = [conformer.GetAtomPosition(i) for i in fragment]
        left, right = min(p.x for p in points), max(p.x for p in points)
        middle = (min(p.y for p in points)+max(p.y for p in points))/2
        for i, p in zip(fragment, points):
            conformer.SetAtomPosition(i, (p.x-left+x, p.y-middle, 0.0))
        x += right-left+gap

# Drawn before the app's dark-mode inversion, so this dark green displays as a light green.
HIGHLIGHT = (0.22, 0.5, 0.33)
# Element colours chosen so that, after the app's invert + hue-rotate(180°) dark-mode filter,
# heteroatoms stay bright (sulfur, nitrogen and chlorine were nearly invisible), while the
# untouched SVG/PNG export stays readable on white.
ATOM_PALETTE = {8: (0.87, 0.32, 0.32), 7: (0.2, 0.33, 0.65), 16: (0.3, 0.17, 0.0), 17: (0.0, 0.37, 0.0),
                35: (0.64, 0.34, 0.19), 53: (0.52, 0.29, 0.74), 15: (0.6, 0.25, 0.0), 9: (0.02, 0.27, 0.0),
                5: (0.47, 0.17, 0.17), 14: (0.33, 0.23, 0.08)}

def draw(mol, highlight: list[int] | None = None, stereo: bool = False):
    rdDepictor.Compute2DCoords(mol)
    spread_fragments(mol)
    # A fixed bond length and a canvas sized to the molecule keep every structure at one
    # scale, so small species are not blown up and large ones are not shrunk.
    drawer = rdMolDraw2D.MolDraw2DSVG(-1, -1)
    options = drawer.drawOptions()
    options.padding = 0.15
    options.clearBackground = False
    options.updateAtomPalette(ATOM_PALETTE)
    # On a flexible canvas the scaling factor sets the bond length (about 1.36 px per unit).
    options.scalingFactor = 28
    options.fixedFontSize = 15
    if stereo:
        options.addStereoAnnotation = True
    if highlight:
        atoms = set(highlight)
        bonds = [b.GetIdx() for b in mol.GetBonds() if b.GetBeginAtomIdx() in atoms and b.GetEndAtomIdx() in atoms]
        drawer.DrawMolecule(mol, highlightAtoms=sorted(atoms), highlightBonds=bonds,
                            highlightAtomColors={i: HIGHLIGHT for i in atoms}, highlightBondColors={i: HIGHLIGHT for i in bonds})
    else:
        drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    root = ET.fromstring(drawer.GetDrawingText())
    root.set('role', 'img')
    return ET.tostring(root, encoding='unicode')

def depiction_molecule(smiles, validated):
    # Keep explicit Kekulé bond positions when supplied. Chemical identity
    # and formula still come from the fully sanitized molecule above.
    if not any(atom.GetIsAromatic() for atom in validated.GetAtoms()):
        return validated
    display = Chem.MolFromSmiles(smiles, sanitize=False)
    if display is None or any(bond.GetIsAromatic() for bond in display.GetBonds()):
        return validated
    try:
        Chem.SanitizeMol(display, sanitizeOps=Chem.SanitizeFlags.SANITIZE_ALL ^ Chem.SanitizeFlags.SANITIZE_SETAROMATICITY)
        Chem.AssignStereochemistry(display, cleanIt=True, force=True)
        return display
    except (ValueError, RuntimeError):
        return validated

# Unambiguous name cues and what the structure must then contain. Catches a model naming
# one compound while supplying SMILES for another (e.g. "1-phenylethanone" drawn as acetone).
_NAME_CUES = [
    (r'phenyl|benz|tolu|anilin|phenol|anisol|xylen|styren|naphth', 'aromatic ring', lambda m: any(a.GetIsAromatic() for a in m.GetAtoms())),
    (r'cyclo', 'ring', lambda m: m.GetRingInfo().NumRings() > 0),
    (r'chlor', 'chlorine', lambda m: any(a.GetSymbol() == 'Cl' for a in m.GetAtoms())),
    (r'brom', 'bromine', lambda m: any(a.GetSymbol() == 'Br' for a in m.GetAtoms())),
    (r'iod', 'iodine', lambda m: any(a.GetSymbol() == 'I' for a in m.GetAtoms())),
    (r'fluor', 'fluorine', lambda m: any(a.GetSymbol() == 'F' for a in m.GetAtoms())),
    (r'amin|amid|nitr|azo|pyridin|anilin', 'nitrogen', lambda m: any(a.GetSymbol() == 'N' for a in m.GetAtoms())),
    (r'ol\b|al\b|one\b|oic|oate|ether|oxy|phenol|anisol|aldehyde|ketone', 'oxygen', lambda m: any(a.GetSymbol() == 'O' for a in m.GetAtoms())),
]

def check_name(name, mol):
    lowered = name.lower()
    for pattern, needs, present in _NAME_CUES:
        if re.search(pattern, lowered) and not present(mol):
            raise ValueError(f'The name "{name[:80]}" does not match the supplied SMILES, which has no {needs} (formula {rdMolDescriptors.CalcMolFormula(mol)}). Correct the SMILES or the name.')

def resolve_common(spec: Molecule):
    """Draw the verified structure when the model names a common compound but writes a different SMILES."""
    local = common_smiles(spec.iupac_name, spec.label)
    if not local:
        return spec
    named, labelled=common_smiles(spec.iupac_name),common_smiles(spec.label)
    if named and labelled and not same_compound(Chem.MolFromSmiles(named),Chem.MolFromSmiles(labelled)):
        raise ValueError('The IUPAC name and label identify different compounds. Correct the name and structure before drawing this molecule.')
    given = Chem.MolFromSmiles(spec.smiles)
    reference = Chem.MolFromSmiles(local)
    same_graph = given is not None and same_compound(given,reference)
    explicit_stereo = bool(re.search(r'\([\d,RSZErsze-]+\)|\b[LD]-',spec.iupac_name+' '+spec.label))
    if explicit_stereo and spec.iupac_name and not named:
        if same_graph:
            return spec.model_copy(update={'formula':None})
        raise ValueError('The named stereochemistry could not be confirmed against the proposed structure. Correct the stereochemical name and SMILES.')
    reference_has_stereo=Chem.MolToSmiles(reference)!=Chem.MolToSmiles(reference,isomericSmiles=False)
    if same_graph and (not explicit_stereo or not reference_has_stereo or Chem.MolToSmiles(given)==Chem.MolToSmiles(reference)):
        # A generic name must not replace user/model-specified stereochemistry with
        # the one enantiomer that happens to occur in a reference table.
        return spec.model_copy(update={'formula':None})
    if not explicit_stereo:
        Chem.RemoveStereochemistry(reference)
        local=Chem.MolToSmiles(reference)
    # Once the named compound has a verified structure, calculate its formula locally.
    return spec.model_copy(update={'smiles': local, 'formula': None})

def structure_check(mol, declared=''):
    """Checks after Chemaxon's documented Structure Checker list, for one drawn molecule:
    placeholder atoms, unexplained isotopes or radicals, and alkali metals bonded covalently."""
    if any(a.GetAtomicNum()==0 for a in mol.GetAtoms()):
        raise ValueError('The structure contains a placeholder atom (*). Draw the actual atoms.')
    if any(a.GetIsotope() for a in mol.GetAtoms()) and not re.search(r'isotop|deuter|tritium|label|\b\d+[A-Z]|\[\d|-d\d?\b',declared,re.I):
        raise ValueError('The structure specifies an isotope that its name does not mention. Remove the isotope label, or name the labelled compound.')
    # A lone atom (e.g. [Mg] for "magnesium") is the free element, not an unexplained radical.
    if not (mol.GetNumAtoms()==1 and mol.GetAtomWithIdx(0).GetTotalNumHs()==0) and any(a.GetNumRadicalElectrons() for a in mol.GetAtoms()) and not re.search(r'radical|carbene|nitrene|oxygen|\bO2\b|dioxygen|nitric oxide|NO\b|nitrogen dioxide|triplet|biradical|diradical|\u2022|·',declared,re.I):
        raise ValueError('The structure has an unpaired electron, but it is not named as a radical. Add the missing hydrogens or bonds, or name the radical.')
    for bond in mol.GetBonds():
        ends={bond.GetBeginAtom().GetSymbol(),bond.GetEndAtom().GetSymbol()}
        if ends&{'Li','Na','K','Rb','Cs'} and ends&{'O','N','S','F','Cl','Br','I'}:
            raise ValueError('Alkali-metal salts are ionic: write them as separate ions, for example CC(=O)[O-].[Na+], not CC(=O)O[Na].')

def molecule_result(spec: Molecule):
    original=spec
    spec = resolve_common(spec)
    mol, formula = molecule(spec.smiles, spec.formula)
    declared=spec.iupac_name+' '+spec.label
    structure_check(mol, declared)
    if re.search(r'\((?:\d*[RSrs],?)+\)',declared) and not any(atom.GetChiralTag()!=Chem.ChiralType.CHI_UNSPECIFIED for atom in mol.GetAtoms()):
        raise ValueError('The R/S name specifies stereochemistry, but the structure does not. Supply explicit chiral SMILES before drawing this enantiomer.')
    if re.search(r'\([EZ]\)|\b(?:cis|trans)-',declared) and not any(atom.GetChiralTag()!=Chem.ChiralType.CHI_UNSPECIFIED for atom in mol.GetAtoms()) and not any(bond.GetStereo() not in (Chem.BondStereo.STEREONONE,Chem.BondStereo.STEREOANY) for bond in mol.GetBonds()):
        raise ValueError('The name specifies cis/trans or E/Z stereochemistry, but the structure does not. Supply stereochemical SMILES.')
    canonical = Chem.MolToSmiles(mol, isomericSmiles=True)
    name,source=structure_name(canonical,spec.iupac_name)
    if source == 'model':
        check_name(name, mol)
    corrections=[]
    if original.smiles!=spec.smiles:
        corrections.append('Structure resolved from the local compound reference.')
    if original.formula and normalize_formula(original.formula)!=normalize_formula(formula):
        corrections.append(f'Molecular formula corrected from {original.formula} to {formula} using the verified structure.')
    return {'smiles':canonical,'label':spec.label,'formula':formula,'iupac_name':name,'name_source':source,'svg':draw(depiction_molecule(spec.smiles,mol)),**({'validation_notes':corrections} if corrections else {})}

_SUB = str.maketrans('0123456789+-', '₀₁₂₃₄₅₆₇₈₉₊₋')
_SUP = str.maketrans('0123456789+-', '⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻')

def plain_chem(text):
    """Export text without LaTeX: $\\text{AlCl}_3$ -> AlCl₃, CH3OH -> CH₃OH."""
    text = re.sub(r'\\(?:text|mathrm|ce|mathbf|textbf)\{([^{}]*)\}', r'\1', text or '')
    text = re.sub(r'_\{?([0-9+-]+)\}?', lambda m: m.group(1).translate(_SUB), text)
    text = re.sub(r'\^\{?([0-9+-]+)\}?', lambda m: m.group(1).translate(_SUP), text)
    text = text.replace('\\rightarrow', '→').replace('\\to', '→').replace('\\Delta', 'Δ').replace('\\,', ' ')
    text = re.sub(r'[$\\{}]', '', text)
    return re.sub(r'([A-Z][a-z]?|\))(\d+)', lambda m: m.group(1)+m.group(2).translate(_SUB), text)

def formula_text(formula):
    match = re.match(r'^(.*?)([+-]\d*)$', formula or '')
    body, charge = (match.group(1), match.group(2)) if match else (formula or '', '')
    return re.sub(r'(\d+)', lambda m: m.group(1).translate(_SUB), body) + (charge[1:]+charge[0]).translate(_SUP) if charge else re.sub(r'(\d+)', lambda m: m.group(1).translate(_SUB), body)

def display_name(name):
    """Capitalise after locants and italic prefixes, as the app does: tert-Butanol, 2-Acetyloxybenzoic acid."""
    return re.sub(r"^((?:[\d\s,'′]+-|\([^)]*\)-|[A-Z\d,'′]+-|(?:n|sec|tert|cis|trans|o|m|p|endo|exo)-)*)([a-z])", lambda m: m.group(1)+m.group(2).upper(), name or '')

def reaction_result(block):
    left = [molecule_result(spec) for spec in block.reactants]
    right = [molecule_result(spec) for spec in block.products]
    carbons=lambda items:sum(sum(a.GetAtomicNum()==6 for a in Chem.MolFromSmiles(item['smiles']).GetAtoms()) for item in items)
    carbon_free=r'(?:H2SO4|HCl|HBr|NaOH|KOH|H2O|FeCl3|FeBr3|acid(?: catalyst)?|base|heat|dilute base|strong base)'
    agents=[part.strip() for part in re.split(r',|;|\bthen\b',block.reagents,flags=re.I) if part.strip()]
    if carbons(right)>carbons(left) and agents and all(re.fullmatch(carbon_free,part,re.I) for part in agents):
        raise ValueError('The reaction creates carbon atoms without a carbon-bearing reactant or reagent. Include the missing organic reactant before drawing the scheme.')
    # A Lewis-acid catalyst label is not a stoichiometric halogen source.
    # Restrict this check to unambiguous catalyst-only schemes; do not claim
    # complete atom balancing when the schema has no stoichiometric coefficients.
    atom_count=lambda items,symbol:sum(sum(a.GetSymbol()==symbol for a in Chem.MolFromSmiles(item['smiles']).GetAtoms()) for item in items)
    for symbol,catalysts in [('Br',r'(?:FeBr3|AlBr3)'),('Cl',r'(?:FeCl3|AlCl3)')]:
        if agents and atom_count(right,symbol)>atom_count(left,symbol) and all(re.fullmatch(catalysts+r'|heat|light|UV',part,re.I) for part in agents):
            raise ValueError(f'The drawn scheme adds {symbol} but lists only a catalyst or energy input. Include the actual halogenating reagent, not just its catalyst.')
    mark_changes(left, right)
    # Compose trusted RDKit geometry in a single downloadable SVG, keeping each
    # structure at its own drawn size so all participants share one scale.
    import textwrap
    scale, gap, arrow = 1.0, 40, 200
    def size(item):
        root = ET.fromstring(item['svg'])
        return float(root.get('width','600').rstrip('px'))*scale, float(root.get('height','340').rstrip('px'))*scale
    sizes = [size(item) for item in left+right]
    cells = [max(w, 150) for w,_ in sizes]
    tallest = max(h for _,h in sizes)
    mid = 30 + tallest/2
    name_lines=[textwrap.wrap(display_name(item['iupac_name'] or item['label']) or formula_text(item['formula']),24) for item in left+right]
    width = sum(cells) + gap*(len(cells)-2) + arrow
    height = tallest + 70 + 18*max(len(lines) for lines in name_lines)
    root = ET.Element(f'{{{SVG}}}svg', {'viewBox':f'0 0 {width:.0f} {height:.0f}','width':f'{width:.0f}','height':f'{height:.0f}','role':'img'})
    def add_text(x,y,text,size='16'):
        node = ET.SubElement(root, f'{{{SVG}}}text', {'x':f'{x:.1f}','y':f'{y:.1f}','text-anchor':'middle','font-family':'sans-serif','font-size':size,'fill':'#172d35'})
        node.text = text
    x, position = 0, 0
    for side in (left,right):
        for index,item in enumerate(side):
            (w,h), cell, lines = sizes[position], cells[position], name_lines[position]
            nested = ET.fromstring(item['svg'])
            nested.set('x',f'{x+(cell-w)/2:.1f}'); nested.set('y',f'{mid-h/2:.1f}'); nested.set('width',f'{w:.1f}'); nested.set('height',f'{h:.1f}')
            root.append(nested)
            for line,text in enumerate(lines):add_text(x+cell/2,tallest+55+line*18,text,'14')
            add_text(x+cell/2,tallest+55+len(lines)*18,formula_text(item['formula']),'12')
            x += cell
            position += 1
            if index < len(side)-1:
                add_text(x+gap/2,mid+8,'+', '24')
                x += gap
        if side is left:
            ET.SubElement(root,f'{{{SVG}}}path',{'d':f'M {x+15:.1f} {mid:.1f} H {x+arrow-15:.1f} m -12 -7 l 12 7 l -12 7','fill':'none','stroke':'#172d35','stroke-width':'2'})
            # Reagents/conditions wrap instead of silently clipping long labels.
            reagents = textwrap.wrap(plain_chem(block.reagents), 26)
            for line,text in enumerate(reagents):
                add_text(x+arrow/2,mid-12-(len(reagents)-1-line)*18,text,'13')
            for line,text in enumerate(textwrap.wrap(plain_chem(block.conditions), 26)):
                add_text(x+arrow/2,mid+24+line*18,text,'13')
            x += arrow
    return {'reactants':left,'products':right,'svg':ET.tostring(root,encoding='unicode')}

def _bio_result(block, bio_tools):
    if block.type == 'sequence':
        return bio_tools.sequence_result(block.kind, block.sequence)
    if block.type == 'rna_fold':
        return bio_tools.rna_fold_result(block.sequence)
    if block.type == 'gene_map':
        return bio_tools.gene_map_result(block.model_dump())
    if block.type == 'primers':
        return bio_tools.primers_result([p.model_dump() for p in block.primers])
    if block.type == 'diagram':
        return bio_tools.diagram_result(block.model_dump())
    return bio_tools.protein_result(block.model_dump())


def render_block(block):
    result = block.model_dump()
    result['id'] = str(uuid4())
    if block.type in ('sequence', 'rna_fold', 'gene_map', 'primers', 'protein', 'diagram'):
        from . import bio_tools
        try:
            result.update(_bio_result(block, bio_tools))
        except ValueError:
            raise
        except Exception as exc:  # network failures and library errors become a readable block error
            name = type(exc).__name__
            raise ValueError('The online database could not be reached; check your connection and retry.' if 'HTTP' in name or 'Connect' in name or 'Timeout' in name else f'The {block.type.replace("_", " ")} tool could not process this input.') from exc
        return result
    if block.type == 'molecule':
        result.update(molecule_result(block))
    elif block.type == 'reaction':
        # Models sometimes spell absent annotations as strings instead of omitting them.
        absent={'none','null','n/a','not applicable','no reagents','no conditions','-','\u2014'}
        block=block.model_copy(update={field:'' if getattr(block,field).strip().casefold() in absent else getattr(block,field) for field in ('reagents','conditions')})
        result.update(block.model_dump())
        if len(block.reactants)==len(block.products)==1:
            left=molecule_result(block.reactants[0]);right=molecule_result(block.products[0])
            if left['smiles']==right['smiles']:
                from .models import MoleculeBlock
                return render_block(MoleculeBlock(type='molecule',**block.reactants[0].model_dump()))
        result.update(reaction_result(block))
    return result

_SIMPLE = {'H2O':('O','Water'),'CO2':('O=C=O','Carbon dioxide'),'NH3':('N','Ammonia'),'CH4':('C','Methane')}

def formula_only_question(text):
    """Catch formula-only structure requests before asking a model to guess an isomer."""
    cleaned = text.strip().translate(str.maketrans('₀₁₂₃₄₅₆₇₈₉','0123456789'))
    # Explicitly underspecified formula questions remain ambiguous even when a user
    # adds a sentence describing the missing information.
    if re.search(r'no (?:other|identifying)|forgot (?:the )?name|without guessing',cleaned,re.I) and not re.search(r'isomers|ethanol|ether|propan|methanol',cleaned,re.I):
        formulas=re.findall(r'\b(?:[A-Z][a-z]?\d*){2,15}\b',cleaned)
        if len(set(formulas))==1:
            cleaned=formulas[0]
    match = re.fullmatch(r'(?:(?i:(?:please\s+)?(?:draw|convert|show|give|what is)(?:\s+(?:the|a|molecular|structure|of|for|smiles))*\s+))?((?:[A-Z][a-z]?\d*){1,15})(?i:\s+(?:to\s+)?(?:SMILES|structure))?[?.!]?\s*', cleaned)
    if not match:
        return None
    formula = match.group(1)
    if formula in _SIMPLE:
        smiles,label = _SIMPLE[formula]
        from .models import MoleculeBlock
        return render_block(MoleculeBlock(type='molecule',smiles=smiles,label=label,formula=formula))
    return {'id':str(uuid4()),'type':'clarification','question':f'{formula} alone does not specify the atom connectivity. Which compound do you mean, or would you like possible isomers?', 'options':['Show possible isomers', 'I will provide the compound name or SMILES']}

def structure_3d(smiles: str):
    """3D conformer (ETKDG + MMFF, approach from chem-skill/ChemClaw) and RDKit descriptors."""
    # Only the modules used here: AllChem and Descriptors would pull most of RDKit into the app.
    from rdkit.Chem import rdDistGeom, rdForceFieldHelpers
    mol, formula = molecule(smiles)
    properties = {
        'formula': formula,
        'molar_mass': round(rdMolDescriptors._CalcMolWt(mol), 2),
        'exact_mass': round(rdMolDescriptors.CalcExactMolWt(mol), 4),
        'logp': round(rdMolDescriptors.CalcCrippenDescriptors(mol)[0], 2),
        'tpsa': round(rdMolDescriptors.CalcTPSA(mol), 1),
        'h_bond_donors': rdMolDescriptors.CalcNumHBD(mol),
        'h_bond_acceptors': rdMolDescriptors.CalcNumHBA(mol),
        'rotatable_bonds': rdMolDescriptors.CalcNumRotatableBonds(mol),
        'rings': rdMolDescriptors.CalcNumRings(mol),
        'aromatic_rings': rdMolDescriptors.CalcNumAromaticRings(mol),
        'stereocentres': len(Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)),
        'formal_charge': Chem.GetFormalCharge(mol),
        'heavy_atoms': mol.GetNumHeavyAtoms(),
    }
    hydrogens = Chem.AddHs(mol)
    params = rdDistGeom.ETKDGv3()
    params.randomSeed = 42
    if rdDistGeom.EmbedMolecule(hydrogens, params) != 0:
        params.useRandomCoords = True
        if rdDistGeom.EmbedMolecule(hydrogens, params) != 0:
            return {'molblock': None, 'force_field': None, 'properties': properties}
    force_field = 'MMFF94'
    try:
        if rdForceFieldHelpers.MMFFHasAllMoleculeParams(hydrogens):
            rdForceFieldHelpers.MMFFOptimizeMolecule(hydrogens, maxIters=2000)
        else:
            force_field = 'UFF'
            rdForceFieldHelpers.UFFOptimizeMolecule(hydrogens, maxIters=2000)
    except (ValueError, RuntimeError):
        force_field = None
    return {'molblock': Chem.MolToMolBlock(hydrogens), 'force_field': force_field, 'properties': properties}


# Functional groups for the teaching view (SMARTS written for BioEZ; idea from chemdraw-mcp/openmolclaw).
_GROUPS = [
    ('Carboxylic acid', '[CX3](=O)[OX2H1]'), ('Carboxylate', '[CX3](=O)[OX1-]'), ('Acyl chloride', '[CX3](=O)[Cl]'),
    ('Acid anhydride', '[CX3](=O)[OX2][CX3](=O)'), ('Ester', '[CX3;$(C[#6])](=O)[OX2H0;$(O[#6])]'), ('Amide', '[NX3][CX3](=[OX1])'),
    ('Aldehyde', '[CX3H1](=O)'), ('Ketone', '[CX3;$(C([#6])[#6])]=O'), ('Nitrile', '[CX2]#[NX1]'), ('Nitro group', '[N+](=O)[O-]'),
    ('Sulfonic acid', '[SX4](=O)(=O)[OX2H1]'), ('Phenol', '[OX2H1;$(Oc)]'), ('Alcohol', '[OX2H1;$(O[CX4])]'),
    ('Ether', '[OD2;$(O([#6;!$(C=O)])[#6;!$(C=O)])]'), ('Amine', '[NX3;!$(N[C,S]=[O,S,N]);!$(N[#7,#8]);!$(N-a)]'), ('Aniline-type amine', '[NX3;H2,H1;!$(NC=O)]c'),
    ('Imine', '[CX3]=[NX2]'), ('Thiol', '[SX2H1]'), ('Alkene', '[CX3]=[CX3]'), ('Alkyne', '[CX2]#[CX2]'),
    ('Aryl halide', 'c[F,Cl,Br,I]'), ('Haloalkane', '[CX4][F,Cl,Br,I]'), ('Benzene ring', 'c1ccccc1'),
]
_GROUP_PATTERNS = [(name, Chem.MolFromSmarts(smarts)) for name, smarts in _GROUPS]

def functional_groups(mol):
    groups, claimed = [], set()
    for name, pattern in _GROUP_PATTERNS:
        matches = [m for m in mol.GetSubstructMatches(pattern) if not (name in ('Ketone', 'Ether', 'Alcohol', 'Aldehyde') and set(m) <= claimed)]
        if not matches:
            continue
        atoms = sorted({i for m in matches for i in m})
        if name != 'Benzene ring':
            claimed.update(atoms)
        groups.append({'name': name, 'count': len(matches), 'atoms': atoms})
    return groups

def stereo_labels(mol):
    from rdkit.Chem import rdCIPLabeler
    labelled = Chem.Mol(mol)
    try:
        rdCIPLabeler.AssignCIPLabels(labelled)
    except (ValueError, RuntimeError):
        return []
    labels = [f"{a.GetSymbol()}{a.GetIdx()+1}: {a.GetProp('_CIPCode')}" for a in labelled.GetAtoms() if a.HasProp('_CIPCode')]
    labels += [f"Double bond {b.GetBeginAtomIdx()+1}–{b.GetEndAtomIdx()+1}: {b.GetProp('_CIPCode')}" for b in labelled.GetBonds() if b.HasProp('_CIPCode')]
    return labels


def add_lone_pairs(root, drawer, display, bounds):
    """Lone pairs as two dots and radicals as one dot, placed in the widest free directions
    around the atom. Directions taken by bonds, the H of an OH/NH label and the charge sign
    (drawn at the upper right) are kept clear."""
    import math
    total_pairs=0
    table=Chem.GetPeriodicTable()
    # Each label's drawn extent (RDKit tags a label's glyph paths class="atom-N"), so the dots
    # can sit around the letters actually drawn rather than around the atom's anchor point.
    import re as _re
    extents={}
    for element in root.iter():
        name=element.get('class') or ''
        if element.tag.endswith('path') and _re.fullmatch(r'atom-\d+',name):
            values=[float(v) for v in _re.findall(r'-?\d+(?:\.\d+)?',element.get('d',''))]
            xs,ys=values[0::2],values[1::2]
            if xs and ys:
                box=extents.get(int(name[5:]),[min(xs),min(ys),max(xs),max(ys)])
                extents[int(name[5:])]=[min(box[0],*xs),min(box[1],*ys),max(box[2],*xs),max(box[3],*ys)]
    for atom in display.GetAtoms():
        # Limit to main-group atoms with an ordinary Lewis electron count.
        if atom.GetAtomicNum() not in {5,6,7,8,9,14,15,16,17,35,53}:continue
        radicals=atom.GetNumRadicalElectrons()
        electrons=table.GetNOuterElecs(atom.GetAtomicNum())-atom.GetTotalValence()-atom.GetFormalCharge()-radicals
        count=max(0,int(electrons)//2)
        if count>4:continue
        total_pairs+=count
        if not count and not radicals:continue
        point=drawer.GetDrawCoords(atom.GetIdx())
        taken=[math.atan2(drawer.GetDrawCoords(n.GetIdx()).y-point.y,drawer.GetDrawCoords(n.GetIdx()).x-point.x)%(2*math.pi) for n in atom.GetNeighbors()]
        if atom.GetTotalNumHs() and atom.GetAtomicNum()!=6:
            # The label's H sits on the side away from the bonds.
            mean=sum(math.cos(t) for t in taken)
            taken.append(0.0 if mean<=0 else math.pi)
        if atom.GetFormalCharge():
            taken.append(7*math.pi/4)
        slots=count+radicals
        # Textbook placement: dots sit above, below, left or right of the symbol when those
        # sides are free; diagonals only when a cardinal side is taken.
        def clearance(angle):
            return min((abs((angle-t+math.pi)%(2*math.pi)-math.pi) for t in taken),default=math.pi)
        candidates=[i*math.pi/4 for i in range(8)]
        directions=[]
        for _ in range(slots):
            free=[c for c in candidates if c not in directions]
            best=max(free,key=lambda c:(min(clearance(c),*(abs((c-d+math.pi)%(2*math.pi)-math.pi) for d in directions)) if directions else clearance(c))+(.3 if c%(math.pi/2)==0 else 0))
            directions.append(best)
        box=extents.get(atom.GetIdx())
        if box:
            # Centre on the drawn letters; clear them by 5 px on every side.
            centre_x,centre_y=(box[0]+box[2])/2,(box[1]+box[3])/2
            rx,ry=max(11,(box[2]-box[0])/2+5),max(11,(box[3]-box[1])/2+5)
        else:
            centre_x,centre_y,rx,ry=point.x,point.y,13,13
        if not atom.GetDegree() and not atom.GetTotalNumHs() and slots==4:
            # A lone ion such as Br⁻ or Cl⁻: the four pairs sit right, below, left and above.
            directions=[0.0,math.pi/2,math.pi,3*math.pi/2]
        # Radicals take the last slot(s); pairs the rest.
        for index,angle in enumerate(directions):
            single=index>=count
            # The dots ride an ellipse sized to the label: wide symbols (Br, Cl, OH) push the side dots
            # out so they never touch the letters, and the top/bottom pairs stay close above/below.
            if box:
                # Textbook placement: side pairs just outside the label's left/right edge, top/bottom
                # pairs over the element's own letter (the anchor), diagonals at the label's corners.
                c,sn=math.cos(angle),math.sin(angle)
                cx=box[2]+4 if c>.3 else box[0]-4 if c<-.3 else point.x
                cy=box[3]+4 if sn>.3 else box[1]-4 if sn<-.3 else centre_y
            else:
                cx=centre_x+rx*math.cos(angle);cy=centre_y+ry*math.sin(angle)
            for offset in ((0,) if single else (-2.6,2.6)):
                x=cx-offset*math.sin(angle);y=cy+offset*math.cos(angle)
                ET.SubElement(root,f'{{{SVG}}}circle',{'cx':f'{x:.2f}','cy':f'{y:.2f}','r':'1.7' if single else '1.45','fill':'#172d35','class':'radical-electron' if single else 'lone-pair-electron','data-atom':str(atom.GetIdx())})
                bounds=[min(bounds[0],x-5),min(bounds[1],y-5),max(bounds[2],x+5),max(bounds[3],y+5)]
    root.set('data-lone-pairs',str(total_pairs))
    return bounds

def lewis_drawing(mol, explicit_hydrogens=False, pairs=True):
    """CPU-only depiction; lone pairs follow valence, formal charge and radicals."""
    display=Chem.AddHs(mol) if explicit_hydrogens else Chem.Mol(mol)
    if display.GetNumAtoms()>250:
        return None
    rdDepictor.Compute2DCoords(display)
    spread_fragments(display)
    drawer=rdMolDraw2D.MolDraw2DSVG(-1,-1)
    options=drawer.drawOptions()
    options.fixedBondLength=28
    options.clearBackground=False
    if explicit_hydrogens:
        for atom in display.GetAtoms():
            if atom.GetAtomicNum()==6 and not atom.GetFormalCharge() and not atom.GetIsotope() and not atom.GetNumRadicalElectrons():
                options.atomLabels[atom.GetIdx()]='C'
    options.fixedFontSize=16
    options.padding=.24
    options.addStereoAnnotation=True
    options.updateAtomPalette(ATOM_PALETTE)
    drawer.DrawMolecule(display);drawer.FinishDrawing()
    root=ET.fromstring(drawer.GetDrawingText());root.set('role','img')
    bounds=svg_bounds(root)
    if pairs:bounds=add_lone_pairs(root,drawer,display,bounds)
    fit_svg(root, bounds)
    return ET.tostring(root,encoding='unicode')

def analyse(smiles: str):
    """Teaching view: functional groups with highlighted drawings, CIP stereo labels and identifiers."""
    mol, _ = molecule(smiles)
    groups = functional_groups(mol)
    for group in groups:
        group['svg'] = draw(Chem.Mol(mol), highlight=group['atoms'])
    try:
        inchi = Chem.MolToInchi(mol)
        key = Chem.InchiToInchiKey(inchi) if inchi else ''
    except (ValueError, RuntimeError):
        inchi, key = '', ''
    return {'lewis_svg':lewis_drawing(mol),'hydrogens_svg':lewis_drawing(mol,True,False),'lewis_hydrogens_svg':lewis_drawing(mol,True,True),'groups': groups, 'stereo_svg': draw(Chem.Mol(mol), stereo=True), 'stereo': stereo_labels(mol), 'inchi': inchi, 'inchikey': key}

def mark_changes(left, right):
    """Highlight atoms outside the maximum common substructure of the main reactant and product."""
    from rdkit.Chem import rdFMCS
    heavy = lambda item: Chem.MolFromSmiles(item['smiles']).GetNumHeavyAtoms()
    if not left or not right:
        return
    product = max(right, key=heavy)
    product_mol = Chem.MolFromSmiles(product['smiles'])
    if product_mol.GetNumHeavyAtoms() < 2:
        return
    # The main reactant is the one sharing the largest common substructure with the product.
    best = None
    for item in left:
        mol = Chem.MolFromSmiles(item['smiles'])
        if mol.GetNumHeavyAtoms() < 2:
            continue
        found = rdFMCS.FindMCS([mol, product_mol], timeout=1, ringMatchesRingOnly=True, completeRingsOnly=True)
        if found.numAtoms and not found.canceled and (best is None or found.numAtoms > best[2].numAtoms):
            best = (item, mol, found)
    if best is None:
        return
    reactant, reactant_mol, result = best
    mols = [reactant_mol, product_mol]
    core = Chem.MolFromSmarts(result.smartsString)
    for item, mol in ((reactant, mols[0]), (product, mols[1])):
        kept = set(mol.GetSubstructMatch(core))
        changed = [a.GetIdx() for a in mol.GetAtoms() if a.GetIdx() not in kept]
        if kept and changed:
            item['svg_changes'] = draw(Chem.Mol(depiction_molecule(item['smiles'], mol)), highlight=changed)
