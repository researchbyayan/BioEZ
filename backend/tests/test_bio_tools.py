import json
import sys
import xml.etree.ElementTree as ET
import pytest
from bioez.app import prepare_answer
from bioez import bio_tools


def render(*blocks):
    return prepare_answer(json.dumps({'blocks': list(blocks)}))


def test_dna_sequence_facts_translation_and_reverse_complement():
    blocks, failed = render({'type': 'sequence', 'kind': 'dna', 'sequence': '>demo\nATG GCC ATT GTA ATG GGC CGC TGA AAG', 'label': 'Demo'})
    assert not failed and blocks[0]['type'] == 'sequence'
    facts = dict(blocks[0]['facts'])
    assert facts['Length'] == '27 nt' and facts['GC content'] == '51.9%'
    assert blocks[0]['translation'] == 'MAIVMGR'
    assert blocks[0]['reverse_complement'] == 'CTTTCAGCGGCCCATTACAATGGCCAT'
    assert blocks[0]['transcript'].startswith('AUGGCC')


def test_protein_sequence_properties():
    blocks, failed = render({'type': 'sequence', 'kind': 'protein', 'sequence': 'MVHLTPEEKSAVTALWGKVNVDEVGGEALGRLLVVYPWTQRFFESFGDLSTPDAVMGNPKVKAHGKKVLGAFSDGLAHLDNLKGTFATLSELHCDKLHVDPENFRLLGNVLVCVLAHHFGKEFTPPVQAAYQKVVAGVANALAHKYH'})
    facts = dict(blocks[0]['facts'])
    assert not failed and facts['Length'] == '147 amino acids' and facts['Molecular weight'].startswith('16.')


def test_invalid_letters_are_a_readable_error():
    blocks, failed = render({'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGXQ'})
    assert failed and blocks[0]['type'] == 'error' and 'DNA sequence contains letters' in blocks[0]['text']


def test_rna_fold_returns_structure_energy_and_drawing():
    pytest.importorskip('RNA')
    blocks, failed = render({'type': 'rna_fold', 'sequence': 'GGGAAAUCCCAGGGAAACCCU'})
    assert not failed and blocks[0]['structure'] == '(((....)))((((...))))'
    assert blocks[0]['mfe'] < 0 and blocks[0]['svg'].startswith('<svg')


def test_primer_pair_analysis():
    pytest.importorskip('primer3')
    blocks, failed = render({'type': 'primers', 'primers': [{'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'}, {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'}]})
    assert not failed and [p['tm'] for p in blocks[0]['primers']] == [58.4, 56.1]
    assert blocks[0]['pair']['tm_difference'] == 2.3


def test_gene_map_from_listed_features_is_drawn_and_bounds_checked():
    blocks, failed = render({'type': 'gene_map', 'title': 'Operon', 'length': 3000, 'features': [{'name': 'lacZ', 'start': 100, 'end': 2000, 'kind': 'gene'}]})
    assert not failed and blocks[0]['svg'].startswith('<svg') and blocks[0]['length'] == 3000
    assert blocks[0]['title'] == 'Operon' and blocks[0]['accession'] == ''
    assert 'BioEZ' in blocks[0]['source'] and 'DNA Features Viewer' not in blocks[0]['source'] and '\u2014' not in blocks[0]['source']
    blocks, failed = render({'type': 'gene_map', 'length': 500, 'features': [{'name': 'x', 'start': 400, 'end': 300}]})
    assert failed and 'outside' in blocks[0]['text']


def test_gene_map_svg_layout_strands_labels_escaping_and_cap(monkeypatch):
    monkeypatch.setitem(sys.modules, 'matplotlib', None)
    monkeypatch.setitem(sys.modules, 'dna_features_viewer', None)
    features = [
        {'name': 'Promoter <P1> & box', 'start': 100, 'end': 250, 'strand': 0, 'kind': 'promoter'},
        {'name': 'lacZ forward', 'start': 260, 'end': 1400, 'strand': 1, 'kind': 'gene'},
        {'name': 'lacI reverse', 'start': 280, 'end': 900, 'strand': -1, 'kind': 'CDS'},
    ]
    result = bio_tools.gene_map_result({'title': 'Operon', 'length': 3000, 'features': features})
    assert set(result) == {'title', 'accession', 'length', 'features', 'svg', 'source'}
    svg = result['svg']
    root = ET.fromstring(svg)
    ns = {'svg': 'http://www.w3.org/2000/svg'}
    assert root.attrib['width'] == '720' and root.attrib['viewBox'].startswith('0 0 720 ')
    # Strand +1 and -1 render as arrows (<polygon>); strand 0 renders as a plain box (<rect>), with no background rect.
    polygons = root.findall('svg:polygon', ns)
    rects = root.findall('svg:rect', ns)
    assert len(polygons) == 2 and len(rects) == 1
    assert all(el.attrib.get('fill') in bio_tools.PURPLE for el in polygons + rects)
    # Verify +1 arrow points right (tip has max x) and -1 arrow points left (tip has min x).
    plus_pts = [tuple(float(v) for v in p.split(',')) for p in polygons[0].attrib['points'].split()]
    minus_pts = [tuple(float(v) for v in p.split(',')) for p in polygons[1].attrib['points'].split()]
    assert plus_pts[2][0] == max(x for x, _ in plus_pts)
    assert minus_pts[2][0] == min(x for x, _ in minus_pts)
    # Round scale ticks appear as text elements, and feature labels are XML-escaped and stacked without overlap.
    texts = root.findall('svg:text', ns)
    tick_values = {t.text for t in texts if t.attrib.get('fill') == bio_tools.MUTED}
    assert {'0', '500', '1000', '1500', '2000', '2500', '3000'} <= tick_values
    label_nodes = [t for t in texts if t.attrib.get('fill') == bio_tools.INK]
    assert len(label_nodes) == 3
    assert '&lt;P1&gt; &amp; box' in svg
    # Close features stack into more than one label row and have leader lines.
    assert len({t.attrib['y'] for t in label_nodes}) >= 2
    assert len(root.findall('svg:line', ns)) >= len(features) + 1 + len(tick_values)
    # Short sequences keep integer ticks.
    short = bio_tools.gene_map_result({'title': 'Short', 'length': 4, 'features': [{'name': 'site', 'start': 1, 'end': 3, 'strand': 1}]})
    short_ticks = {t.text for t in ET.fromstring(short['svg']).findall('svg:text', ns) if t.attrib.get('fill') == bio_tools.MUTED}
    assert short_ticks == {'0', '1', '2', '3', '4'}
    # Direct calls cap at 40 features.
    many = [{'name': f'f{i}', 'start': i * 20 + 1, 'end': i * 20 + 15, 'strand': 1, 'kind': 'gene'} for i in range(50)]
    capped = bio_tools.gene_map_result({'title': 'Many', 'length': 1200, 'features': many})
    assert len(capped['features']) == 40 and ET.fromstring(capped['svg']).attrib['width'] == '720'


def test_protein_lookup_uses_uniprot_and_pdb(monkeypatch):
    replies = {
        'https://rest.uniprot.org/uniprotkb/P68871.json': {'primaryAccession': 'P68871', 'proteinDescription': {'recommendedName': {'fullName': {'value': 'Hemoglobin subunit beta'}}},
            'genes': [{'geneName': {'value': 'HBB'}}], 'organism': {'scientificName': 'Homo sapiens'}, 'sequence': {'length': 147},
            'comments': [{'commentType': 'FUNCTION', 'texts': [{'value': 'Involved in oxygen transport (PubMed:123).'}]}]},
        'https://data.rcsb.org/rest/v1/core/entry/4HHB': {'struct': {'title': 'DEOXYHAEMOGLOBIN'}, 'rcsb_entry_info': {'experimental_method': 'X-ray', 'resolution_combined': [1.74]}},
    }
    class Reply:
        def __init__(self, data): self.data = data
        def json(self): return self.data
    monkeypatch.setattr(bio_tools, '_get', lambda url, **params: Reply(replies[url]))
    blocks, failed = render({'type': 'protein', 'uniprot': 'P68871', 'pdb': '4HHB'})
    assert not failed
    b = blocks[0]
    assert (b['name'], b['gene'], b['length'], b['pdb'], b['resolution']) == ('Hemoglobin subunit beta', 'HBB', 147, '4HHB', 1.74)
    assert b['function'] == 'Involved in oxygen transport.'


def test_offline_lookup_is_a_readable_error(monkeypatch):
    import httpx
    def offline(url, **params):
        raise httpx.ConnectError('offline')
    monkeypatch.setattr(bio_tools, '_get', offline)
    blocks, failed = render({'type': 'protein', 'pdb': '4HHB'})
    assert failed and 'could not be reached' in blocks[0]['text']


def test_diagram_blocks_use_the_built_in_catalog():
    blocks, failed = render({'type': 'diagram', 'name': 'organ-heart', 'caption': 'Look at the valves.'})
    assert not failed and blocks[0]['title'] == 'Human Heart' and blocks[0]['kind'] == 'model'
    blocks, failed = render({'type': 'diagram', 'name': 'ts-dicot-stem'})
    assert not failed and blocks[0]['kind'] == 'section'  # drawn 2D sections are available alongside the 3D organs
    assert len(blocks[0]['id']) == 36  # the block keeps its own id; the diagram is named separately
    blocks, failed = render({'type': 'diagram', 'name': 'made-up-diagram'})
    assert failed and 'no built-in diagram' in blocks[0]['text']


def test_every_catalog_diagram_has_its_asset():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / 'frontend' / 'src' / 'diagrams'
    for entry in bio_tools.diagram_catalog():
        folder, suffix = ('models', '.glb') if entry['kind'] == 'model' else ('sections', '.svg')
        assert (root / folder / (entry['id'] + suffix)).exists(), entry['id']


def test_diagram_focus_matches_a_named_part():
    blocks, failed = render({'type': 'diagram', 'name': 'human-skeleton', 'focus': 'Femur'})
    assert not failed and (blocks[0]['focus'], blocks[0]['focus_label']) == ('left-femur', 'Left femur')
    blocks, _ = render({'type': 'diagram', 'name': 'organ-kidney', 'focus': 'renal pyramid', 'cut': 'ls'})
    assert (blocks[0]['focus'], blocks[0]['cut']) == ('renal-pyramid', 'ls')
    blocks, failed = render({'type': 'diagram', 'name': 'ls-eye', 'focus': 'tympanic membrane'})
    assert not failed and (blocks[0]['name'], blocks[0]['focus']) == ('organ-ear', 'tympanic-membrane')  # switched to a diagram that has it
    blocks, failed = render({'type': 'markdown', 'text': 'x'}, {'type': 'diagram', 'name': 'organ-heart', 'focus': 'unicorn horn'})
    assert not failed and [b['type'] for b in blocks] == ['markdown']  # no diagram has it: left out


def test_diagram_catalog_is_cached_and_fuzzy_miss_is_fast():
    import time
    assert bio_tools.diagram_catalog() is bio_tools.diagram_catalog()
    # Close misspellings still resolve across diagrams.
    ear = bio_tools.diagram_result({'name': 'ls-eye', 'focus': 'timpanum'})
    assert (ear['name'], ear['focus']) == ('organ-ear', 'tympanic-membrane')
    stapes = bio_tools.diagram_result({'name': 'ls-eye', 'focus': 'stapies'})
    assert (stapes['name'], stapes['focus']) == ('organ-ear', 'stapes')
    # Warm fuzzy misses must stay sub-millisecond (well under old 589 ms full scan).
    bio_tools.diagram_result({'name': 'organ-heart', 'focus': 'unicorn horn'})
    started = time.perf_counter()
    for _ in range(50):
        missed = bio_tools.diagram_result({'name': 'organ-heart', 'focus': 'unicorn horn'})
        assert missed.get('unrelated') is True
    avg_ms = (time.perf_counter() - started) * 1000 / 50
    assert avg_ms < 5.0, f'diagram_result fuzzy miss regressed to {avg_ms:.2f} ms'


def test_bioez_native_fast_path_for_primers_and_rna_without_gpl_or_viennarna(monkeypatch):
    pytest.importorskip('bioez_native')
    # Block primer3 and RNA completely so bioez_native alone powers both tools.
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    monkeypatch.setitem(sys.modules, 'primer3', None)
    monkeypatch.setitem(sys.modules, 'RNA', None)

    p_res = bio_tools.primers_result([
        {'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'},
        {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'},
    ])
    assert set(p_res) == {'primers', 'pair', 'source'}
    assert 'BioEZ Native' in p_res['source'] and '\u2014' not in p_res['source']
    assert [p['tm'] for p in p_res['primers']] == [58.4, 56.1]
    assert [p['gc'] for p in p_res['primers']] == [50.0, 45.0]
    assert p_res['pair']['tm_difference'] == 2.3
    assert isinstance(p_res['pair']['cross_dimer_dg'], float)

    r_res = bio_tools.rna_fold_result('GGGAAAUCCCAGGGAAACCCU')
    assert set(r_res) == {'sequence', 'structure', 'mfe', 'pairs', 'svg', 'source'}
    assert 'BioEZ Native' in r_res['source'] and '\u2014' not in r_res['source']
    assert r_res['structure'] == '(((....)))((((...))))'
    assert r_res['mfe'] < 0 and r_res['pairs'] == 7
    assert ET.fromstring(r_res['svg']).tag.endswith('svg')


def test_primers_and_rna_fallback_cleanly_when_bioez_native_unavailable(monkeypatch):
    monkeypatch.delenv('BIOEZ_PRIMER3_DIR', raising=False)
    monkeypatch.setitem(sys.modules, 'bioez_native', None)

    if pytest.importorskip('primer3', reason='primer3 fallback check'):
        p_res = bio_tools.primers_result([
            {'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'},
            {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'},
        ])
        assert [p['tm'] for p in p_res['primers']] == [58.4, 56.1]
        assert p_res['pair']['tm_difference'] == 2.3
        assert 'primer3' in p_res['source']

    if pytest.importorskip('RNA', reason='ViennaRNA fallback check'):
        r_res = bio_tools.rna_fold_result('GGGAAAUCCCAGGGAAACCCU')
        assert r_res['structure'] == '(((....)))((((...))))'
        assert r_res['mfe'] < 0 and r_res['svg'].startswith('<svg')
        assert 'ViennaRNA' in r_res['source']
