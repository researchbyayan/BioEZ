import json
from xml.etree import ElementTree as ET
import pytest
from bioez.biology import molecule_result, formula_only_question, render_block
from bioez.models import Molecule, ReactionBlock
from bioez.app import prepare_answer

@pytest.mark.parametrize('smiles,formula',[('CCO','C2H6O'),('c1ccccc1','C6H6'),('[NH4+]','H4N+'),('N[C@@H](C)C(=O)O','C3H7NO2')])
def test_molecule_preserves_formula_and_valid_svg(smiles,formula):
    result=molecule_result(Molecule(smiles=smiles,formula=formula,label='Example'))
    assert result['formula']==formula
    assert ET.fromstring(result['svg']).tag.endswith('svg')
    assert 'encoding' not in result
    if '@' in smiles:
        assert '@' in result['smiles']

@pytest.mark.parametrize('smiles,formula',[('not smiles',None),('CCO','C3H8'),('CO(C)C',None)])
def test_invalid_biology_is_not_drawn(smiles,formula):
    with pytest.raises(ValueError):molecule_result(Molecule(smiles=smiles,formula=formula))

@pytest.mark.parametrize('question',['C2H6O','Draw C2H6O','Show the structure of C₂H₆O','Convert C2H6O to SMILES'])
def test_formula_only_never_guesses_isomer(question):
    assert formula_only_question(question)['type']=='clarification'

def test_context_and_isomer_requests_pass_to_model():
    assert formula_only_question('Draw ethanol (C2H6O)') is None
    assert formula_only_question('Show possible isomers of C2H6O') is None
    assert formula_only_question('H2O')['smiles']=='O'

def test_reaction_composes_reagents_and_products():
    block=ReactionBlock(type='reaction',reactants=[Molecule(smiles='CCO'),Molecule(smiles='CC(=O)O')],products=[Molecule(smiles='CCOC(C)=O'),Molecule(smiles='O')],reagents='H2SO4',conditions='Heat',caption='Esterification')
    result=render_block(block)
    assert 'H₂SO₄' in result['svg'] and 'Heat' in result['svg']
    assert len(result['reactants'])==2 and len(result['products'])==2
    ET.fromstring(result['svg'])

def test_names_use_connectivity_and_unknown_names_stay_explicit():
    from bioez.biology import enrich_names
    result=molecule_result(Molecule(smiles='Oc1ccccc1',label='Product'))
    assert result['iupac_name']=='phenol' and result['name_source']=='local'
    assert result['formula']=='C6H6O'
    assert molecule_result(Molecule(smiles='CCCO',iupac_name='propan-1-ol'))['iupac_name']=='propan-1-ol'
    assert molecule_result(Molecule(smiles='CCCO'))['iupac_name']==''
    old=enrich_names({'type':'molecule','smiles':'c1ccccc1','label':'Benzene','svg':'<svg/>'})
    assert old['iupac_name']=='benzene' and old['formula']=='C6H6'

def test_text_equation_without_reaction_requests_repair():
    blocks,failed=prepare_answer(json.dumps({'blocks':[{'type':'markdown','text':r'Fusion: $\\ce{C6H5SO3Na + 2NaOH -> C6H5ONa + Na2SO3 + H2O}$'}]}))
    assert failed and blocks[-1]['type']=='error'
    assert 'reaction drawing' in blocks[-1]['text']

def test_benzenesulfonate_fusion_has_drawn_named_participants():
    block=ReactionBlock(type='reaction',reactants=[Molecule(smiles='[Na+].O=S(=O)([O-])c1ccccc1')],products=[Molecule(smiles='[Na+].[O-]c1ccccc1')],reagents='2 NaOH',conditions='Fusion, heat',caption='Alkali fusion')
    result=render_block(block)
    assert result['reactants'][0]['iupac_name']=='sodium benzenesulfonate'
    assert result['products'][0]['iupac_name']=='sodium phenolate'
    assert 'Sodium phenolate' in result['svg']
    assert result['products'][0]['formula']=='C6H5NaO'

def test_invalid_block_preserves_valid_neighbors_and_order():
    blocks,failed=prepare_answer(json.dumps({'blocks':[{'type':'markdown','text':'Before'},{'type':'molecule','smiles':'bogus'},{'type':'markdown','text':'After'}]}))
    assert failed
    assert [b['type'] for b in blocks]==['markdown','error','markdown']
    assert len({b['id'] for b in blocks})==3

@pytest.mark.parametrize('wrap',[
    lambda text:'```json\n'+text+'\n```',
    lambda text:'Here is the answer:\n```json\n'+text+'\n```\nEnd of answer.',
    lambda text:'\ufeff'+text,
    lambda text:json.dumps(json.loads(text)['blocks']),
])
def test_benzene_answers_survive_presentation_wrappers(wrap):
    raw=json.dumps({'blocks':[{'type':'markdown','text':'Benzene has two equivalent Kekulé contributors.'},{'type':'molecule','smiles':'C1=CC=CC=C1','label':'Benzene','formula':'C6H6'}]})
    blocks,failed=prepare_answer(wrap(raw))
    assert not failed
    assert [block['type'] for block in blocks]==['markdown','molecule']
    assert blocks[1]['formula']=='C6H6' and blocks[1]['svg']

def test_truncated_answer_is_not_silently_accepted():
    blocks,failed=prepare_answer('{"blocks":[{"type":"markdown","text":"Benzene')
    assert failed and blocks[0]['type']=='error'

def test_latex_survives_structured_json_decoding():
    text=r'Benzene is $\ce{C6H6}$. Its bond angles are $120^\circ$.'
    blocks,failed=prepare_answer(json.dumps({'blocks':[{'type':'markdown','text':text}]}))
    assert not failed and blocks[0]['text']==text

def test_kekule_contributors_keep_distinct_bonds_but_same_identity():
    first=molecule_result(Molecule(smiles='C1=CC=CC=C1',formula='C6H6',label='Contributor I'))
    second=molecule_result(Molecule(smiles='C1C=CC=CC=1',formula='C6H6',label='Contributor II'))
    assert first['smiles']==second['smiles']=='c1ccccc1'
    assert first['formula']==second['formula']=='C6H6'
    assert first['svg']!=second['svg']
    assert first['svg'].count('class="bond-')==second['svg'].count('class="bond-')

def test_single_backslash_latex_is_restored_from_json_escapes():
    raw='{"blocks":[{"type":"markdown","text":"$\\text{CH}_3$ \\frac{1}{2} \\beta"},{"type":"reaction","reactants":[{"smiles":"c1ccccc1"}],"products":[{"smiles":"Clc1ccccc1"}],"reagents":"$\\text{AlCl}_3$"}]}'
    blocks,failed=prepare_answer(raw)
    assert not failed
    assert blocks[0]['text']==r'$\text{CH}_3$ \frac{1}{2} \beta'
    assert blocks[1]['reagents']==r'$\text{AlCl}_3$'

def test_name_that_contradicts_structure_is_rejected_for_repair():
    raw='{"blocks":[{"type":"reaction","reactants":[{"smiles":"c1ccccc1","iupac_name":"benzene"}],"products":[{"smiles":"CC(C)=O","iupac_name":"4-phenylbutan-2-one"}]}]}'
    blocks,failed=prepare_answer(raw)
    assert failed and 'no an aromatic ring' not in blocks[0]['text'] and 'aromatic ring' in blocks[0]['text']
    ok,failed=prepare_answer('{"blocks":[{"type":"molecule","smiles":"CC(=O)c1ccccc1","iupac_name":"1-phenylethanone"},{"type":"molecule","smiles":"CC(O)C","iupac_name":"propan-2-ol"},{"type":"molecule","smiles":"ClC1CCCCC1","iupac_name":"chlorocyclohexane"}]}')
    assert not failed

def test_common_compound_names_override_wrong_model_smiles():
    raw='{"blocks":[{"type":"reaction","reactants":[{"smiles":"c1ccccc1","iupac_name":"benzene"}],"products":[{"smiles":"CC(C)=O","iupac_name":"benzaldehyde","formula":"C7H6O"}],"reagents":"CO, HCl, AlCl3/CuCl"}]}'
    blocks,failed=prepare_answer(raw)
    assert not failed
    product=blocks[0]['products'][0]
    assert product['formula']=='C7H6O' and product['smiles']=='O=Cc1ccccc1'

def test_structure_3d_returns_conformer_and_properties():
    from bioez.biology import structure_3d
    result=structure_3d('CC(=O)Oc1ccccc1C(=O)O')
    assert result['force_field']=='MMFF94' and result['molblock'].count('\n')>20
    assert result['properties']['molar_mass']==180.16 and result['properties']['h_bond_donors']==1
    assert structure_3d('[Na+].[Cl-]')['properties']['formal_charge']==0

def test_export_text_and_teaching_analysis():
    from bioez.biology import plain_chem, analyse
    assert plain_chem(r'Dimethyl sulfate, $\text{AlCl}_3$')=='Dimethyl sulfate, AlCl₃'
    groups={g['name']:g['atoms'] for g in analyse('CC(=O)Oc1ccccc1C(=O)O')['groups']}
    assert groups['Ester']==[1,2,3] and 'Carboxylic acid' in groups
    assert analyse('C[C@H](N)C(=O)O')['stereo']==['C2: S']

@pytest.mark.parametrize('symbol,catalyst',[('Br','FeBr3'),('Cl','AlCl3')])
def test_halogenation_catalyst_alone_does_not_supply_halogen(symbol,catalyst):
    with pytest.raises(ValueError,match='actual halogenating reagent'):
        render_block(ReactionBlock(type='reaction',reactants=[Molecule(smiles='c1ccccc1')],products=[Molecule(smiles=symbol+'c1ccccc1')],reagents=catalyst))
    result=render_block(ReactionBlock(type='reaction',reactants=[Molecule(smiles='c1ccccc1')],products=[Molecule(smiles=symbol+'c1ccccc1')],reagents=f'{symbol}2, {catalyst}'))
    assert result['svg']
    explicit=render_block(ReactionBlock(type='reaction',reactants=[Molecule(smiles='c1ccccc1'),Molecule(smiles=symbol+symbol)],products=[Molecule(smiles=symbol+'c1ccccc1')],reagents=catalyst))
    assert explicit['svg']

def test_identity_structure_is_a_molecule_not_a_reaction():
    raw={'type':'reaction','reactants':[{'smiles':'CCCCO','label':'1-Butanol','iupac_name':'butan-1-ol'}],'products':[{'smiles':'CCCCO','label':'1-Butanol'}],'caption':'Structure of 1-butanol'}
    blocks,failed=prepare_answer(json.dumps({'blocks':[raw]}))
    assert not failed and blocks[0]['type']=='molecule'
    assert blocks[0]['formula']=='C4H10O' and blocks[0]['iupac_name']=='butan-1-ol'


@pytest.mark.parametrize('smiles,pairs',[('O',2),('[OH-]',3),('N',1),('[NH4+]',0),('[OH3+]',1),('C',0),('C#N',1),('[CH3-]',1)])
def test_lewis_pair_count_respects_valence_and_charge(smiles,pairs):
    from bioez.biology import lewis_drawing,molecule
    mol,_=molecule(smiles)
    for explicit in [False,True]:
        svg=lewis_drawing(mol,explicit)
        root=ET.fromstring(svg)
        dots=[e for e in root.iter() if e.get('class')=='lone-pair-electron']
        assert len(dots)==2*pairs and root.get('data-lone-pairs')==str(pairs)
        assert 'viewBox' in root.attrib


def test_explicit_hydrogens_cannot_exceed_the_structure_limit():
    from bioez.biology import lewis_drawing,molecule
    mol,_=molecule('C'*90)
    assert lewis_drawing(mol,True) is None
    assert lewis_drawing(mol,False)

@pytest.mark.parametrize('placeholder',['None','none','NULL','N/A','Not applicable','—'])
def test_butane_identity_with_absent_annotation_strings_is_one_structure(placeholder):
    raw={'type':'reaction','reactants':[{'smiles':'CCCC','label':'Butane'}],'products':[{'smiles':'CCCC','label':'Butane'}],'reagents':placeholder,'conditions':placeholder,'caption':'Structure of Butane'}
    blocks,failed=prepare_answer(json.dumps({'blocks':[raw]}))
    assert not failed and len(blocks)==1
    assert blocks[0]['type']=='molecule' and blocks[0]['formula']=='C4H10'
    assert blocks[0]['smiles']=='CCCC'


def test_saved_butane_identity_card_is_restored_as_one_molecule():
    from bioez.app import restored_block
    raw={'id':'saved-butane','type':'reaction','reactants':[{'smiles':'CCCC','label':'Butane','svg':'old'}],'products':[{'smiles':'CCCC','label':'Butane','svg':'old'}],'reagents':'None','conditions':'None','caption':'Structure of Butane','svg':'old reaction'}
    restored=restored_block(raw)
    assert restored['id']=='saved-butane' and restored['type']=='molecule'
    assert restored['formula']=='C4H10' and restored['svg']!='old reaction'


def test_identity_scheme_never_becomes_a_fake_transformation_even_with_labels():
    blocks,failed=prepare_answer(json.dumps({'blocks':[{'type':'reaction','reactants':[{'smiles':'CCCC','label':'Butane'}],'products':[{'smiles':'CCCC','label':'Butane'}],'reagents':'not needed','conditions':'room temperature'}]}))
    assert not failed and blocks[0]['type']=='molecule'


def test_condensed_formula_written_as_smiles_is_drawn():
    from bioez.models import ReactionBlock
    result = render_block(ReactionBlock(type='reaction', reactants=[{'smiles': 'CHCl3'}, {'smiles': 'O=O'}], products=[{'smiles': 'COCl2'}, {'smiles': 'HCl'}]))
    assert [m['formula'] for m in result['products']] == ['CCl2O', 'HCl']


def test_unbracketed_charges_and_structure_checks():
    from rdkit import Chem
    from bioez.biology import molecule, structure_check
    assert Chem.MolToSmiles(molecule('c1ccc(C+)cc1')[0])=='[CH2+]c1ccccc1'
    assert Chem.MolToSmiles(molecule('CC(=O)O-')[0])=='CC(=O)[O-]'
    for smiles,name in [('C*','x'),('[13CH4]','methane'),('[CH3]','methane'),('CC(=O)O[Na]','sodium acetate')]:
        try:
            structure_check(Chem.MolFromSmiles(smiles),name);assert False,smiles
        except ValueError:
            pass
    structure_check(Chem.MolFromSmiles('[CH3]'),'methyl radical')
    structure_check(Chem.MolFromSmiles('CC(=O)[O-].[Na+]'),'sodium acetate')
    # A free element is drawn as a lone atom, not flagged as a radical.
    structure_check(Chem.MolFromSmiles('[Mg]'),'Magnesium')


def test_reaction_arrow_kinds():
    from bioez.models import ReactionBlock
    base={'type':'reaction','reactants':[{'smiles':'CC(=O)O','label':'Acetic acid'}],'products':[{'smiles':'CC(=O)OCC','label':'Ethyl acetate'}]}
    assert ReactionBlock(**base).arrow=='forward'
    assert ReactionBlock(**base,arrow='reversible').arrow=='equilibrium'
    assert ReactionBlock(**base,arrow='no reaction').arrow=='no_reaction'
    assert ReactionBlock(**base,arrow='retrosynthesis').arrow=='forward'


def test_model_mechanism_and_resonance_blocks_become_text_without_error():
    raw=json.dumps({'blocks':[
        {'type':'mechanism','caption':'Substitution','steps':[{'smiles':'[OH-].CBr','label':'Nucleophilic attack → transition state'},{'smiles':'CO.[Br-]','label':'Products'}]},
        {'type':'resonance','caption':'Acetate delocalisation','contributors':[{'smiles':'CC(=O)[O-]','label':'Oxygen 1 negative'},{'smiles':'CC([O-])=O','label':'Oxygen 2 negative'}],'hybrid':{'label':'Delocalised hybrid'}},
    ]})
    blocks,failed=prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks]==['markdown','markdown']
    assert 'Substitution' in blocks[0]['text'] and 'Nucleophilic attack' in blocks[0]['text'] and 'Products' in blocks[0]['text']
    assert 'Acetate delocalisation' in blocks[1]['text'] and 'Oxygen 1 negative' in blocks[1]['text'] and 'Oxygen 2 negative' in blocks[1]['text'] and 'Delocalised hybrid' in blocks[1]['text']


def test_saved_mechanism_and_resonance_blocks_restore_untouched():
    from bioez.app import restored_block
    saved_mech={'id':'old-mech','type':'mechanism','steps':[{'smiles':'[OH-].CBr','label':'Step 1','svg':'<svg id="s1"/>'},{'smiles':'CO.[Br-]','label':'Products','svg':'<svg id="s2"/>'}]}
    saved_res={'id':'old-res','type':'resonance','caption':'Acetate','contributors':[{'smiles':'CC(=O)[O-]','label':'Contributor 1','svg':'<svg id="c1"/>'}],'hybrid':{'label':'Hybrid','svg':'<svg id="h"/>'}}
    saved_retro={'id':'old-retro','type':'reaction','arrow':'retrosynthesis','reactants':[{'smiles':'CCO','label':'Ethanol','svg':'<svg/>'}],'products':[{'smiles':'CC=O','label':'Ethanal','svg':'<svg/>'}],'reagents':'PCC','conditions':'','caption':'Oxidation','svg':'<svg/>'}
    assert restored_block(saved_mech)==saved_mech
    assert restored_block(saved_res)==saved_res
    assert restored_block(saved_retro)['arrow']=='forward'
