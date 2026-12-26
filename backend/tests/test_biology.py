import json
import pytest
from bioez.app import prepare_answer, restored_block


def test_invalid_block_preserves_valid_neighbors_and_order():
    blocks, failed = prepare_answer(json.dumps({'blocks': [
        {'type': 'markdown', 'text': 'Before'},
        {'type': 'molecule'},
        {'type': 'markdown', 'text': 'After'},
    ]}))
    assert failed
    assert [b['type'] for b in blocks] == ['markdown', 'error', 'markdown']
    assert len({b['id'] for b in blocks}) == 3


@pytest.mark.parametrize('wrap', [
    lambda text: '```json\n' + text + '\n```',
    lambda text: 'Here is the answer:\n```json\n' + text + '\n```\nEnd of answer.',
    lambda text: '\ufeff' + text,
    lambda text: json.dumps(json.loads(text)['blocks']),
])
def test_molecule_answers_survive_presentation_wrappers(wrap):
    raw = json.dumps({'blocks': [
        {'type': 'markdown', 'text': 'D-Glucose is a six-carbon monosaccharide.'},
        {'type': 'molecule', 'name': 'D-Glucose', 'formula': 'C6H12O6'},
    ]})
    blocks, failed = prepare_answer(wrap(raw))
    assert not failed
    assert [block['type'] for block in blocks] == ['markdown', 'molecule']
    assert blocks[1]['formula'] == 'C6H12O6' and blocks[1]['svg']


def test_truncated_answer_is_not_silently_accepted():
    blocks, failed = prepare_answer('{"blocks":[{"type":"markdown","text":"Glucose')
    assert failed and blocks[0]['type'] == 'error'


def test_latex_survives_structured_json_decoding():
    text = r'Glucose is $\ce{C6H12O6}$. Its bond angles are $109.5^\circ$.'
    blocks, failed = prepare_answer(json.dumps({'blocks': [{'type': 'markdown', 'text': text}]}))
    assert not failed and blocks[0]['text'] == text


def test_single_backslash_latex_is_restored_from_json_escapes():
    raw = '{"blocks":[{"type":"markdown","text":"$\\text{CH}_3$ \\frac{1}{2} \\beta"}]}'
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert blocks[0]['text'] == r'$\text{CH}_3$ \frac{1}{2} \beta'


def test_model_reaction_mechanism_and_resonance_blocks_become_text_without_error():
    raw = json.dumps({'blocks': [
        {'type': 'reaction', 'caption': 'Glycolysis first step', 'reactants': [{'label': 'D-Glucose'}, {'label': 'ATP'}], 'products': [{'label': 'Glucose 6-phosphate'}, {'label': 'ADP'}], 'reagents': 'Hexokinase', 'conditions': 'Mg2+'},
        {'type': 'mechanism', 'caption': 'Substitution', 'steps': [{'smiles': '[OH-].CBr', 'label': 'Nucleophilic attack → transition state'}, {'smiles': 'CO.[Br-]', 'label': 'Products'}]},
        {'type': 'resonance', 'caption': 'Acetate delocalisation', 'contributors': [{'smiles': 'CC(=O)[O-]', 'label': 'Oxygen 1 negative'}, {'smiles': 'CC([O-])=O', 'label': 'Oxygen 2 negative'}], 'hybrid': {'label': 'Delocalised hybrid'}},
    ]})
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'markdown', 'markdown']
    assert 'Glycolysis first step' in blocks[0]['text'] and 'D-Glucose + ATP → Glucose 6-phosphate + ADP' in blocks[0]['text']
    assert 'Substitution' in blocks[1]['text'] and 'Nucleophilic attack' in blocks[1]['text'] and 'Products' in blocks[1]['text']
    assert 'Acetate delocalisation' in blocks[2]['text'] and 'Oxygen 1 negative' in blocks[2]['text'] and 'Oxygen 2 negative' in blocks[2]['text'] and 'Delocalised hybrid' in blocks[2]['text']


def test_saved_mechanism_and_resonance_blocks_restore_untouched():
    saved_mech = {'id': 'old-mech', 'type': 'mechanism', 'steps': [{'smiles': '[OH-].CBr', 'label': 'Step 1', 'svg': '<svg id="s1"/>'}, {'smiles': 'CO.[Br-]', 'label': 'Products', 'svg': '<svg id="s2"/>'}]}
    saved_res = {'id': 'old-res', 'type': 'resonance', 'caption': 'Acetate', 'contributors': [{'smiles': 'CC(=O)[O-]', 'label': 'Contributor 1', 'svg': '<svg id="c1"/>'}], 'hybrid': {'label': 'Hybrid', 'svg': '<svg id="h"/>'}}
    saved_retro = {'id': 'old-retro', 'type': 'reaction', 'arrow': 'retrosynthesis', 'reactants': [{'smiles': 'CCO', 'label': 'Ethanol', 'svg': '<svg/>'}], 'products': [{'smiles': 'CC=O', 'label': 'Ethanal', 'svg': '<svg/>'}], 'reagents': 'PCC', 'conditions': '', 'caption': 'Oxidation', 'svg': '<svg/>'}
    assert restored_block(saved_mech) == saved_mech
    assert restored_block(saved_res) == saved_res
    assert restored_block(saved_retro)['arrow'] == 'forward'
    assert restored_block(saved_retro)['svg'] == '<svg/>'
