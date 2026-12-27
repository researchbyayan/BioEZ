import importlib.util
import json
from bioez import cli_tools, prompt, providers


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
    monkeypatch.setattr(cli_tools, 'primer3_status', lambda **kw: 'unavailable')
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
    monkeypatch.setattr(cli_tools, 'primer3_status', lambda **kw: 'unavailable')
    only_rna = prompt.build_system()
    assert '{"type":"rna_fold"' in only_rna and 'ViennaRNA' in only_rna
    assert 'primers' not in only_rna and 'primer3' not in only_rna

    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec({'primer3'}))
    only_primers = prompt.build_system()
    assert '{"type":"primers"' in only_primers and 'primer3' in only_primers
    assert 'rna_fold' not in only_primers and 'ViennaRNA' not in only_primers


def test_system_prompt_offers_primers_when_manifest_downloadable_without_python_primer3(tmp_path, monkeypatch):
    monkeypatch.setattr(importlib.util, 'find_spec', _mock_find_spec(set()))
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    monkeypatch.setenv('BIOEZ_DATA_DIR', str(tmp_path))
    manifest_file = tmp_path / 'hf-assets-manifest.json'
    manifest_file.write_text(json.dumps({
        'schemaVersion': 1,
        'repo': 'researchbyayan/bioez-assets',
        'revision': 'a' * 40,
        'tools': {
            'primer3': {
                'mac-arm64': {
                    'path': 'tools/primer3/mac-arm64/archive.tar.gz',
                    'size': 1024,
                    'unpacked': 4096,
                    'sha256': 'b' * 64,
                },
            },
        },
    }), encoding='utf-8')
    monkeypatch.setenv('BIOEZ_ASSETS_MANIFEST', str(manifest_file))

    # Supported target in manifest -> primers offered, rna_fold omitted.
    monkeypatch.setattr(cli_tools, 'current_target', lambda *a, **kw: 'mac-arm64')
    downloadable_text = prompt.build_system()
    assert '{"type":"primers"' in downloadable_text and 'primer3' in downloadable_text
    assert 'rna_fold' not in downloadable_text and 'ViennaRNA' not in downloadable_text

    # Provider.request() picks up runtime build_system() dynamically.
    adapter = providers.Provider({'provider': 'gemini', 'model': 'gemini-3.1-flash-lite'}, 'SECRET')
    _, _, body = adapter.request([{'role': 'user', 'content': 'Check primers.'}])
    sent_system = body['systemInstruction']['parts'][0]['text']
    assert '{"type":"primers"' in sent_system and 'rna_fold' not in sent_system
    assert 'generationConfig' in body

    # Unsupported target -> primers omitted too.
    monkeypatch.setattr(cli_tools, 'current_target', lambda *a, **kw: 'freebsd-riscv64')
    unavailable_text = prompt.build_system()
    assert 'primers' not in unavailable_text and 'primer3' not in unavailable_text
    assert 'rna_fold' not in unavailable_text

    # Local installed CLI override -> primers offered, rna_fold still omitted.
    tool_dir = tmp_path / 'p3'
    tool_dir.mkdir()
    (tool_dir / ('oligotm.exe' if cli_tools.os.name == 'nt' else 'oligotm')).write_text('x', encoding='utf-8')
    (tool_dir / ('ntthal.exe' if cli_tools.os.name == 'nt' else 'ntthal')).write_text('x', encoding='utf-8')
    monkeypatch.setenv('BIOEZ_PRIMER3_DIR', str(tool_dir))
    installed_text = prompt.build_system()
    assert '{"type":"primers"' in installed_text and 'primer3' in installed_text
    assert 'rna_fold' not in installed_text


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


def test_single_backslash_latex_survives_json():
    from bioez.answer_format import decode_answer
    from bioez.study import extract_json_object
    raw = r'''{"blocks":[{"type":"markdown","text":"$3 \times 10^5$, $\frac{V}{K}$, $\beta$, $\nu$, $\rightarrow$, \theta, $\\tau$\nnew line\tcell\nne.g. text"}]}'''
    want = r'$3 \times 10^5$, $\frac{V}{K}$, $\beta$, $\nu$, $\rightarrow$, \theta, $\tau$' + '\nnew line\tcell\nne.g. text'
    assert decode_answer(raw)['blocks'][0]['text'] == want
    assert decode_answer('Here you go:\n' + raw)['blocks'][0]['text'] == want
    assert extract_json_object(raw)['blocks'][0]['text'] == want


def test_formulas_inside_bracket_math_are_not_wrapped_twice():
    from bioez.answer_format import biology_markdown
    for text in (r'\[\ce{CO2 + H2O <=> H2CO3}\]', r'so \(\ce{Ca^{2+}}\) binds'):
        assert biology_markdown(text) == text
    assert biology_markdown(r'free \ce{H2O} here') == r'free $\ce{H2O}$ here'
