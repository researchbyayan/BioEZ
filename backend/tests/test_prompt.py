import importlib.util
from bioez import prompt


def _mock_find_spec(available):
    def fake(name, package=None):
        if name in available:
            return object()
        return None
    return fake


def test_system_prompt_offers_optional_bio_tools_when_installed(monkeypatch):
    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec({'RNA', 'primer3'}))
    text = prompt.build_system()
    assert '{"type":"rna_fold"' in text
    assert 'An rna_fold block folds RNA with ViennaRNA' in text
    assert '{"type":"primers"' in text
    assert 'A primers block runs primer3' in text


def test_system_prompt_omits_optional_bio_tools_when_missing(monkeypatch):
    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec(set()))
    text = prompt.build_system()
    assert 'rna_fold' not in text
    assert 'ViennaRNA' not in text
    assert 'primers' not in text
    assert 'primer3' not in text
    assert '{"type":"sequence"' in text
    assert '{"type":"gene_map"' in text
    assert '{"type":"protein"' in text
    assert '{"type":"diagram"' in text
    assert '\n\n{"type":"gene_map"' not in text
    assert '  A gene_map block' not in text


def test_system_prompt_gates_rna_fold_and_primers_independently(monkeypatch):
    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec({'RNA'}))
    only_rna = prompt.build_system()
    assert '{"type":"rna_fold"' in only_rna and 'ViennaRNA' in only_rna
    assert 'primers' not in only_rna and 'primer3' not in only_rna

    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec({'primer3'}))
    only_primers = prompt.build_system()
    assert '{"type":"primers"' in only_primers and 'primer3' in only_primers
    assert 'rna_fold' not in only_primers and 'ViennaRNA' not in only_primers


def test_module_system_prompt_matches_current_environment():
    assert prompt.SYSTEM == prompt.build_system()
    assert '\u2014' not in prompt.SYSTEM


def test_system_prompt_removes_chemistry_engine_claims_and_lists_molecule_catalog():
    text = prompt.build_system()
    assert 'RDKit' not in text
    assert 'SMILES' not in text
    assert 'PubChem' not in text
    assert '"type":"reaction"' not in text
    assert '{"type":"molecule","name":"D-Glucose","formula":"C6H12O6"}' in text
    for expected in ('Water', 'D-Glucose', 'L-Alanine', 'ATP', 'L-Malate', 'Cholesterol', 'Vitamin C (L-Ascorbic acid)'):
        assert expected in text
