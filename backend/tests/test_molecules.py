import ast
import json
from pathlib import Path
import subprocess
import sys
from xml.etree import ElementTree as ET

from httpx import ASGITransport, AsyncClient
import pytest

from bioez.app import create_app, prepare_answer, restored_block
from bioez.biology import render_block
from bioez.models import MoleculeBlock
from bioez.molecules import catalog, catalog_prompt_list, lookup_molecule, normalize_formula


def test_catalog_loads_all_111_verified_molecules():
    items = catalog()
    assert len(items) == 111
    for item in items:
        assert item['id'] and item['name'] and item['category'] and item['formula']
        assert ET.fromstring(item['svg']).tag.endswith('svg')
    prompt_list = catalog_prompt_list()
    assert 'Simple molecules:' in prompt_list
    assert 'D-Glucose' in prompt_list
    assert 'ATP' in prompt_list
    assert 'Vitamin C (L-Ascorbic acid)' in prompt_list


@pytest.mark.parametrize('name,expected_id,expected_formula', [
    ('D-Glucose', 'glucose', 'C6H12O6'),
    ('ATP', 'atp', 'C10H16N5O13P3'),
    ('Water', 'water', 'H2O'),
    ('Ammonia', 'ammonia', 'NH3'),
    ('L-Alanine', 'alanine', 'C3H7NO2'),
    ('L-Malate', 'malate', 'C4H4O5-2'),
])
def test_known_molecule_by_name_returns_verified_svg(name, expected_id, expected_formula):
    entry = lookup_molecule(name=name)
    assert entry is not None
    assert entry['id'] == expected_id
    assert entry['formula'] == expected_formula
    assert entry['iupac_name']
    assert ET.fromstring(entry['svg']).tag.endswith('svg')

    rendered = render_block(MoleculeBlock(type='molecule', name=name))
    assert rendered['molecule_id'] == expected_id
    assert rendered['formula'] == expected_formula
    assert rendered['iupac_name'] == entry['iupac_name']
    assert rendered['svg'] == entry['svg']
    assert 'smiles' not in rendered


@pytest.mark.parametrize('alias,expected_id', [
    ('dextrose', 'glucose'),
    ('adrenaline', 'epinephrine'),
    ('G6P', 'glucose_6_phosphate'),
    ('vitamin C', 'vitamin_c'),
    ('H₂O', 'water'),
    ('NH₃', 'ammonia'),
    ('NAD⁺', 'nad_plus'),
    ('α-ketoglutarate', 'alpha_ketoglutarate'),
    ('17β-estradiol', 'estradiol'),
    ('β-D-ribofuranose', 'ribose'),
    ('2-deoxy-β-D-ribofuranose', 'deoxyribose'),
    ('β-D-fructofuranose', 'fructose'),
    ('9H-adenine', 'adenine'),
    ('9H-guanine', 'guanine'),
    ('1H-cytosine', 'cytosine'),
])
def test_alias_matching(alias, expected_id):
    entry = lookup_molecule(name=alias)
    assert entry is not None and entry['id'] == expected_id


@pytest.mark.parametrize('smiles,expected_id', [
    ('CCO', 'ethanol'),
    ('C([C@@H]1[C@H]([C@@H]([C@H](C(O1)O)O)O)O)O', 'glucose'),
    ('C[C@@H](C(=O)O)N', 'alanine'),
    # Previous catalog SMILES for the 6 updated textbook-form molecules must stay accepted.
    ('C1[C@H]([C@H]([C@H](C(O1)O)O)O)O', 'ribose'),
    ('OC1OC[C@@H](O)[C@@H](O)[C@H]1O', 'ribose'),
    ('C(C=O)[C@@H]([C@@H](CO)O)O', 'deoxyribose'),
    ('O=CC[C@H](O)[C@H](O)CO', 'deoxyribose'),
    ('C1[C@H]([C@H]([C@@H](C(O1)(CO)O)O)O)O', 'fructose'),
    ('OCC1(O)OC[C@@H](O)[C@@H](O)[C@@H]1O', 'fructose'),
    ('C1=NC2=NC=NC(=C2N1)N', 'adenine'),
    ('Nc1ncnc2nc[nH]c12', 'adenine'),
    ('C1=NC2=C(N1)C(=O)NC(=N2)N', 'guanine'),
    ('Nc1nc2nc[nH]c2c(=O)[nH]1', 'guanine'),
    ('C1=C(NC(=O)N=C1)N', 'cytosine'),
    ('Nc1ccnc(=O)[nH]1', 'cytosine'),
    # New textbook-form SMILES also match.
    ('OC[C@H]1O[C@@H](O)[C@H](O)[C@@H]1O', 'ribose'),
    ('OC[C@H]1O[C@@H](O)C[C@@H]1O', 'deoxyribose'),
    ('OC[C@H]1O[C@](O)(CO)[C@@H](O)[C@@H]1O', 'fructose'),
    ('Nc1ncnc2[nH]cnc12', 'adenine'),
    ('Nc1nc2[nH]cnc2c(=O)[nH]1', 'guanine'),
    ('Nc1cc[nH]c(=O)n1', 'cytosine'),
])
def test_old_smiles_matching(smiles, expected_id):
    entry = lookup_molecule(smiles=smiles)
    assert entry is not None and entry['id'] == expected_id
    rendered = render_block(MoleculeBlock(type='molecule', smiles=smiles))
    assert rendered['molecule_id'] == expected_id
    assert ET.fromstring(rendered['svg']).tag.endswith('svg')


def test_textbook_forms_for_sugars_nucleobases_and_ammonia():
    by_id = {item['id']: item for item in catalog()}

    # Five-membered beta-D-furanose sugars (as in RNA, DNA, sucrose / F6P).
    ribose = by_id['ribose']
    assert ribose['formula'] == 'C5H10O5'
    assert ribose['iupac_name'] == '(2R,3R,4S,5R)-5-(hydroxymethyl)oxolane-2,3,4-triol'
    assert 'OC[C@H]1O[C@@H](O)[C@H](O)[C@@H]1O' in ribose['smiles']

    deoxyribose = by_id['deoxyribose']
    assert deoxyribose['formula'] == 'C5H10O4'
    assert deoxyribose['iupac_name'] == '(2R,4S,5R)-5-(hydroxymethyl)oxolane-2,4-diol'
    assert 'OC[C@H]1O[C@@H](O)C[C@@H]1O' in deoxyribose['smiles']

    fructose = by_id['fructose']
    assert fructose['formula'] == 'C6H12O6'
    assert fructose['iupac_name'] == '(2R,3S,4S,5R)-2,5-bis(hydroxymethyl)oxolane-2,3,4-triol'
    assert 'OC[C@H]1O[C@](O)(CO)[C@@H](O)[C@@H]1O' in fructose['smiles']

    # Nucleobase tautomers with H on the glycosidic nitrogen (9H purines, 1H cytosine).
    adenine = by_id['adenine']
    assert adenine['formula'] == 'C5H5N5'
    assert adenine['iupac_name'] == '9H-purin-6-amine'
    assert adenine['smiles'][1] == 'Nc1ncnc2[nH]cnc12'

    guanine = by_id['guanine']
    assert guanine['formula'] == 'C5H5N5O'
    assert guanine['iupac_name'] == '2-amino-1,9-dihydropurin-6-one'
    assert guanine['smiles'][1] == 'Nc1nc2[nH]cnc2c(=O)[nH]1'

    cytosine = by_id['cytosine']
    assert cytosine['formula'] == 'C4H5N3O'
    assert cytosine['iupac_name'] == '4-amino-1H-pyrimidin-2-one'
    assert cytosine['smiles'][1] == 'Nc1cc[nH]c(=O)n1'

    # Shown formula for ammonia is NH3, never Hill-order H3N.
    ammonia = by_id['ammonia']
    assert ammonia['formula'] == 'NH3'
    assert all(item['formula'] != 'H3N' for item in catalog())
    assert lookup_molecule(name='Ammonia', formula='H3N')['id'] == 'ammonia'


@pytest.mark.parametrize('kwargs', [
    {'name': 'aspirin'},
    {'name': 'caffeine'},
    {'name': 'benzene'},
    {'smiles': 'c1ccccc1'},
    {'name': 'benzene', 'smiles': 'c1ccccc1'},
])
def test_unknown_molecule_returns_no_error_and_no_svg(kwargs):
    assert lookup_molecule(**kwargs) is None
    rendered = render_block(MoleculeBlock(type='molecule', **kwargs))
    assert rendered['type'] == 'molecule'
    assert 'svg' not in rendered


def test_unmatched_molecule_kept_or_omitted_depending_on_markdown_prose():
    # Kept as text-only molecule block (no svg, no error) when markdown does not mention it.
    blocks, failed = prepare_answer(json.dumps({'blocks': [
        {'type': 'markdown', 'text': 'NSAIDs inhibit cyclooxygenase enzymes.'},
        {'type': 'molecule', 'name': 'Aspirin', 'formula': 'C9H8O4'},
    ]}))
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'molecule']
    assert 'svg' not in blocks[1]

    # Kept when markdown mentions name but omits the formula provided on the block.
    blocks, failed = prepare_answer(json.dumps({'blocks': [
        {'type': 'markdown', 'text': 'Aspirin inhibits cyclooxygenase enzymes.'},
        {'type': 'molecule', 'name': 'Aspirin', 'formula': 'C9H8O4'},
    ]}))
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'molecule']

    # Omitted when markdown already mentions both name and formula (plain, subscripted, or \ce{}).
    for prose in (
        'Aspirin (C9H8O4) inhibits cyclooxygenase enzymes.',
        'Aspirin (C₉H₈O₄) inhibits cyclooxygenase enzymes.',
        r'Aspirin ($\ce{C9H8O4}$) inhibits cyclooxygenase enzymes.',
    ):
        blocks, failed = prepare_answer(json.dumps({'blocks': [
            {'type': 'markdown', 'text': prose},
            {'type': 'molecule', 'name': 'Aspirin', 'formula': 'C9H8O4'},
        ]}))
        assert not failed
        assert [b['type'] for b in blocks] == ['markdown']

    # Omitted when block has no formula and markdown already mentions the name.
    blocks, failed = prepare_answer(json.dumps({'blocks': [
        {'type': 'markdown', 'text': 'Caffeine antagonizes adenosine receptors.'},
        {'type': 'molecule', 'name': 'Caffeine'},
    ]}))
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown']


@pytest.mark.parametrize('kwargs', [
    {'name': 'D-alanine'},
    {'name': 'D-serine'},
    {'name': 'D-lactate'},
    {'name': 'D-malate'},
    {'name': 'D-glutamate'},
    {'name': 'D-ascorbic acid'},
    {'name': 'L-glucose'},
    {'name': 'L-fructose'},
    {'name': 'L-galactose'},
    {'name': 'L-ribose'},
    {'name': 'L-deoxyribose'},
    {'name': 'L-isocitrate'},
    {'name': 'L-glyceraldehyde 3-phosphate'},
    {'name': 'DL-alanine'},
    {'name': 'racemic lactate'},
    {'name': 'trans-oleic acid'},
    {'name': 'elaidic acid'},
    {'name': 'maleate'},
    {'name': 'cis-fumarate'},
    # Wrong-isomer SMILES (D-alanine) must never match even when paired with a generic label.
    {'smiles': 'C[C@H](C(=O)O)N'},
    {'smiles': 'C[C@H](C(=O)O)N', 'label': 'Alanine'},
    # Contradicting stereo across fields.
    {'name': 'Alanine', 'label': 'D-Alanine'},
    {'name': 'L-Alanine', 'iupac_name': '(2R)-2-aminopropanoic acid'},
    {'name': 'D-Alanine', 'smiles': 'C[C@@H](C(=O)O)N'},
    {'name': 'Fumarate', 'label': 'cis-fumarate'},
    {'name': 'Oleic acid', 'label': 'trans-oleic acid'},
    {'name': 'Ethanol', 'label': 'Water'},
    {'smiles': 'CCO', 'name': 'D-Glucose'},
])
def test_wrong_isomer_guard_rejects_mismatch(kwargs):
    assert lookup_molecule(**kwargs) is None
    rendered = render_block(MoleculeBlock(type='molecule', **kwargs))
    assert 'svg' not in rendered


@pytest.mark.parametrize('kwargs', [
    {'name': 'malic acid'},
    {'name': 'citric acid'},
    {'name': 'pyruvic acid'},
    {'name': 'lactic acid'},
    {'name': 'succinic acid'},
    {'name': 'fumaric acid'},
    {'name': 'oxaloacetic acid'},
    {'name': 'isocitric acid'},
    {'name': 'aspartate'},
    {'name': 'ammonium'},
    {'name': 'NH4+'},
    {'name': 'Ammonia', 'formula': 'NH4+'},
    {'name': 'Ammonia', 'label': 'ammonium'},
    {'name': 'L-Glutamic acid', 'formula': 'C5H8NO4-'},
    {'name': 'L-Glutamate', 'formula': 'C5H9NO4'},
    {'name': 'L-Malate', 'label': 'malic acid'},
    {'name': 'L-Aspartic acid', 'label': 'aspartate'},
])
def test_wrong_charge_guard_rejects_mismatch(kwargs):
    assert lookup_molecule(**kwargs) is None
    rendered = render_block(MoleculeBlock(type='molecule', **kwargs))
    assert 'svg' not in rendered


def test_normalize_formula_handles_hill_order_subscripts_and_charges():
    assert normalize_formula('NH3') == normalize_formula('H3N')
    assert normalize_formula('H₂O') == normalize_formula('H2O')
    assert normalize_formula('C₆H₅O₇³⁻') == normalize_formula('C6H5O7-3')
    assert normalize_formula('C₄H₄O₅²⁻') == normalize_formula('C4H4O5-2')
    assert normalize_formula('C4H4O5^2-') == normalize_formula('C4H4O5-2')
    assert normalize_formula('C₅H₈NO₄⁻') == normalize_formula('C5H8NO4-1')
    assert normalize_formula('NH₄⁺') == normalize_formula('H4N+1')
    assert normalize_formula('C5H9NO4') != normalize_formula('C5H8NO4-')
    assert lookup_molecule(name='Ammonia', formula='NH3')['id'] == 'ammonia'
    assert lookup_molecule(name='Citrate', formula='C₆H₅O₇³⁻')['id'] == 'citrate'


async def test_old_saved_chats_open_untouched_without_rewriting_sqlite(tmp_path):
    app = create_app(tmp_path, 'test-token')
    store = app.state.store
    cid = store.create('Legacy chemistry chat')
    saved_blocks = [
        {'id': 'm-with-svg', 'type': 'molecule', 'label': 'Benzene', 'smiles': 'c1ccccc1', 'formula': 'C6H6', 'iupac_name': 'benzene', 'svg': '<svg id="saved-benzene"/>'},
        {'id': 'm-no-svg', 'type': 'molecule', 'label': 'Aspirin', 'formula': 'C9H8O4'},
        {
            'id': 'r-with-svg',
            'type': 'reaction',
            'reactants': [{'smiles': 'CCO', 'label': 'Ethanol', 'svg': '<svg id="r1"/>'}],
            'products': [{'smiles': 'CC=O', 'label': 'Ethanal', 'svg': '<svg id="p1"/>'}],
            'reagents': 'PCC',
            'conditions': 'CH2Cl2',
            'caption': 'Oxidation',
            'arrow': 'forward',
            'svg': '<svg id="saved-rxn"/>',
        },
        {
            'id': 'r-no-svg',
            'type': 'reaction',
            'reactants': [{'smiles': 'CCCC', 'label': 'Butane'}],
            'products': [{'smiles': 'CCCC', 'label': 'Butane'}],
            'reagents': 'None',
            'conditions': 'None',
            'caption': 'Identity scheme',
        },
    ]
    mid = store.add(cid, 'assistant', saved_blocks)
    raw_before = store.db.execute('SELECT content FROM messages WHERE id=?', (mid,)).fetchone()[0]

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer test-token'}) as client:
        response = await client.get(f'/conversations/{cid}')
        assert response.status_code == 200
        returned = response.json()['messages'][0]['content']
        assert all(b['type'] != 'error' for b in returned)
        assert returned == saved_blocks

    raw_after = store.db.execute('SELECT content FROM messages WHERE id=?', (mid,)).fetchone()[0]
    assert raw_after == raw_before
    # Direct restored_block call preserves saved data without RDKit.
    assert restored_block(saved_blocks[0]) == saved_blocks[0]
    assert restored_block(saved_blocks[2]) == saved_blocks[2]


def test_no_rdkit_imports_in_app_code():
    root = Path(__file__).resolve().parents[2]
    offenders = []
    for folder in ('backend/bioez', 'server'):
        directory = root / folder
        if not directory.exists():
            continue
        for py_file in directory.rglob('*.py'):
            tree = ast.parse(py_file.read_text(encoding='utf-8'), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name == 'rdkit' or alias.name.startswith('rdkit.'):
                            offenders.append(f'{py_file.relative_to(root)}:{node.lineno}')
                elif isinstance(node, ast.ImportFrom):
                    mod = node.module or ''
                    if mod == 'rdkit' or mod.startswith('rdkit.'):
                        offenders.append(f'{py_file.relative_to(root)}:{node.lineno}')
    assert offenders == [], f'Found RDKit imports in app code: {offenders}'


def test_backend_runs_with_rdkit_import_blocked(tmp_path):
    script = """
import asyncio
import importlib.abc
from pathlib import Path
import sys

class BlockRDKit(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path, target=None):
        if fullname == 'rdkit' or fullname.startswith('rdkit.'):
            raise ImportError('rdkit is blocked in this test')
        return None

sys.meta_path.insert(0, BlockRDKit())

import bioez.app
import bioez.biology
import bioez.molecules
import bioez.prompt
import bioez.processing
from httpx import ASGITransport, AsyncClient
from bioez.models import MoleculeBlock

async def main():
    app = bioez.app.create_app(Path(sys.argv[1]), 'tok')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer tok'}) as client:
        res = await client.get('/health')
        assert res.status_code == 200 and res.json()['ok'] is True
    rendered = bioez.biology.render_block(MoleculeBlock(type='molecule', name='D-Glucose'))
    assert rendered['molecule_id'] == 'glucose'
    assert rendered['svg'].startswith('<svg')
    assert 'rdkit' not in sys.modules

asyncio.run(main())
"""
    backend_dir = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        [sys.executable, '-c', script, str(tmp_path)],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}'
