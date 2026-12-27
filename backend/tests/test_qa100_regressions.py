"""Offline regression tests reproducing BioEZ app bugs discovered during QA-100 Round 1."""
import json
import xml.etree.ElementTree as ET

from bioez import bio_tools
from bioez.answer_format import biology_markdown, decode_answer
from bioez.answer_policy import prose
from bioez.app import prepare_answer
from bioez.followups import suggest_followups
from bioez.providers import Provider
from bioez.styles import command_issue


def test_biology_markdown_preserves_and_repairs_mismatched_latex_before_ce():
    # Inline \(...\) and display \[...\] (including mismatched \[...\)) must NOT double-wrap \ce{} in $...$
    # and mismatched \[...\) must be repaired to balanced \[...\] for KaTeX rendering (Q027, Q051, Q059, Q061, Q084).
    inline = r'At \(37^\circ\text{C}\), the reaction \(\ce{CO2 + H2O <=> HCO3^- + H^+}\) is fast.'
    out_inline = biology_markdown(inline)
    assert out_inline == inline
    assert r'\($' not in out_inline

    mismatched = r'Entry:\n\[\ce{Oxaloacetate + Acetyl-CoA + H2O -> Citrate + CoA-SH + H+}\)'
    out_mis = biology_markdown(mismatched)
    assert r'\[$' not in out_mis and r'\)' not in out_mis
    assert r'\[\ce{Oxaloacetate + Acetyl-CoA + H2O -> Citrate + CoA-SH + H+}\]' in out_mis

    # Over-escaped trailing \\ right before newline in plain prose must be cleaned (Q014).
    escaped_nl = '1. First step.\\\\\n2. Second step.'
    assert biology_markdown(escaped_nl) == '1. First step.\n2. Second step.'


def test_decode_answer_merges_trailing_json_and_promotes_misplaced_followups():
    # Trailing top-level follow_ups / references objects after root } (Q019, Q026, Q054, Q056).
    raw = (
        '{"blocks":[{"type":"markdown","text":"Answer prose."}]}\n'
        '{"references":[{"title":"Alberts MBOC"}]}\n'
        '{"follow_ups":["What happens next?"]}'
    )
    data = decode_answer(raw)
    assert data['follow_ups'] == ['What happens next?']
    assert data['references'] == [{'title': 'Alberts MBOC'}]

    # Misplaced {"type":"follow_ups"} inside blocks must be promoted rather than failing validation (Q027, Q052).
    raw_misplaced = json.dumps({
        'blocks': [
            {'type': 'markdown', 'text': 'Dopamine and GABA act at synapses.'},
            {'type': 'follow_ups', 'question': 'How do antipsychotics alter dopamine signaling?'},
        ]
    })
    data2 = decode_answer(raw_misplaced)
    assert [b['type'] for b in data2['blocks']] == ['markdown']
    assert data2['follow_ups'] == ['How do antipsychotics alter dopamine signaling?']
    blocks, failed = prepare_answer(raw_misplaced)
    assert not failed and [b['type'] for b in blocks] == ['markdown']


def test_prepare_answer_extracts_embedded_block_json_from_markdown():
    # Models sometimes embed {"blocks":[{"type":"diagram",...}]} or {"type":"protein",...} inside markdown text (Q001, Q034, Q060).
    raw = json.dumps({
        'blocks': [{
            'type': 'markdown',
            'text': 'Human ubiquitin has a beta-grasp fold.\n\n{"type":"diagram","name":"ts-dicot-stem","caption":"Dicot stem."}',
        }]
    })
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'diagram']
    assert '{"type":"diagram"' not in blocks[0]['text']
    assert blocks[1]['name'] == 'ts-dicot-stem'

    # Nested triple-brace wrapper {{{"blocks":[{{"type":"diagram",...}}]}} inside markdown (Q034).
    raw_nested = json.dumps({
        'blocks': [
            {
                'type': 'markdown',
                'text': 'Stem anatomy.\n\n{{{"blocks":[{{"type":"diagram","name":"ts-dicot-stem","caption":"T.S."}}]}}',
            },
            {'type': 'diagram', 'name': 'ts-dicot-stem', 'caption': 'T.S.'},
        ]
    })
    blocks2, failed2 = prepare_answer(raw_nested)
    assert not failed2
    assert '{{{' not in blocks2[0]['text']
    assert [b['type'] for b in blocks2] == ['markdown', 'diagram']


def test_em_dash_sanitizer_uses_en_dash_in_standalone_table_cells():
    # Standalone table cell | — | must become | – |, never | , | (Q005), while inline prose still becomes ", ".
    table = '| Feature | A | B |\n|---|---|---|\n| Nucleus | Present | \u2014 |'
    cleaned = prose(table)
    assert '\u2014' not in cleaned
    assert '| \u2013 |' in cleaned
    assert '| , |' not in cleaned
    assert prose('Osmosis \u2014 water movement') == 'Osmosis, water movement'


def test_prepare_answer_deduplicates_molecules_and_strips_nonchemical_stubs():
    # Repeated catalog molecules must be deduplicated (Q052), and non-chemical stubs like DNA/DNA stripped (Q006).
    raw = json.dumps({
        'blocks': [
            {'type': 'markdown', 'text': 'Dopamine acts on GPCRs while DNA encodes proteins and K+ exits cells.'},
            {'type': 'molecule', 'name': 'Dopamine'},
            {'type': 'molecule', 'name': 'Dopamine'},
            {'type': 'molecule', 'name': 'DNA', 'formula': 'DNA'},
            {'type': 'molecule', 'name': 'Potassium', 'formula': 'K+'},
        ]
    })
    blocks, failed = prepare_answer(raw)
    assert not failed
    mols = [b for b in blocks if b['type'] == 'molecule']
    assert len(mols) == 1 and mols[0]['molecule_id'] == 'dopamine'


def test_suggest_followups_ignores_uncataloged_svgless_molecule_stubs():
    # Unmatched stubs like Sodium ion or Paclitaxel must not generate "synthesized or broken down" follow-ups (Q053, Q067).
    blocks = [
        {'type': 'markdown', 'text': 'Paclitaxel stabilizes microtubules.'},
        {'type': 'molecule', 'name': 'Paclitaxel', 'formula': 'C47H51NO14'},
        {'type': 'molecule', 'name': 'Sodium ion', 'formula': 'Na+'},
    ]
    assert suggest_followups(blocks, None) == []


def test_gene_map_prefers_explicit_features_over_example_accession(monkeypatch):
    # Copying example accession NM_000518 alongside explicit custom features must not overwrite them with HBB (Q015).
    called = False
    def fail_genbank(acc):
        nonlocal called
        called = True
        raise AssertionError(f'Should not fetch GenBank {acc} when explicit features are supplied')
    monkeypatch.setattr(bio_tools, '_features_from_genbank', fail_genbank)
    res = bio_tools.gene_map_result({
        'accession': 'NM_000518',
        'title': 'E. coli lac operon',
        'length': 5500,
        'features': [
            {'name': 'lacZ', 'start': 100, 'end': 3100, 'strand': 1, 'kind': 'gene'},
            {'name': 'lacY', 'start': 3200, 'end': 4400, 'strand': 1, 'kind': 'gene'},
        ],
    })
    assert not called
    assert res['title'] == 'E. coli lac operon'
    assert [f['name'] for f in res['features']] == ['lacZ', 'lacY']


def test_rna_svg_end_labels_stay_inside_viewbox_and_clear_of_nucleotides():
    import pytest
    pytest.importorskip('RNA')
    # Stem-loops with bases close to 5' and 3' ends (Q016 two-hairpin + Q056 terminator).
    for seq in ('GGGAAAUCCCAGGGAAACCCU', 'GGGAGCCCUGGAAAGGGCUCCUUUUUUUU'):
        res = bio_tools.rna_fold_result(seq)
        root = ET.fromstring(res['svg'])
        ns = {'svg': 'http://www.w3.org/2000/svg'}
        vx, vy, vw, vh = [float(v) for v in root.attrib['viewBox'].split()]
        circles = [(float(c.attrib['cx']), float(c.attrib['cy'])) for c in root.findall('svg:circle', ns)]
        poly = root.find('svg:polyline', ns)
        pts = [tuple(float(v) for v in pair.split(',')) for pair in poly.attrib['points'].split()]
        end_labels = [t for t in root.findall('svg:text', ns) if t.text in ('5\u2032', '3\u2032')]
        assert len(end_labels) == 2
        for t in end_labels:
            tx, ty = float(t.attrib['x']), float(t.attrib['y'])
            assert vx + 2 <= tx <= vx + vw - 2
            assert vy + 6 <= ty <= vy + vh - 2
            # Label center must stay clearly separated from every nucleotide circle (r = 8.5) and backbone segment.
            min_dist = min(((tx - cx) ** 2 + (ty - 4 - cy) ** 2) ** 0.5 for cx, cy in circles)
            assert min_dist >= 14.0, f'Label {t.text} too close to nucleotide: {min_dist:.1f}px'
            min_seg = min(
                bio_tools._point_to_segment_dist(tx, ty - 4, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
                for i in range(len(pts) - 1)
            )
            assert min_seg >= 10.0, f'Label {t.text} overlaps backbone: {min_seg:.1f}px'


def test_sequence_result_reports_frame1_translation_for_exon_fragments():
    # Exon fragments without an initial ATG (like BRAF exon 15 in Q055) should still report Frame +1 translation.
    braf_wt = 'GATTTTGGTCTAGCTACAGTGAAATCTCGATGGAGT'
    res = bio_tools.sequence_result('dna', braf_wt)
    facts = dict(res['facts'])
    assert 'Frame +1 translation' in facts
    assert 'DFGLATVKSRWS' in facts['Frame +1 translation']


def test_calc_command_accepts_final_results_followed_by_short_interpretation():
    # /calc answers that put a 1-sentence interpretation after Final results should not get a mode error (Q090).
    blocks = [{
        'type': 'markdown',
        'text': '1. Given values.\n\nFinal results:\n* E_K = -88.8 mV\n* V_m = -67.3 mV\n\nV_m lies closest to E_K because P_K dominates.',
    }]
    assert command_issue('calc', blocks) is None


def test_nvidia_nemotron_has_generous_output_token_budget():
    # Prevent premature finish_reason='length' on long /calc and /stepbystep derivations (Q044, Q051, Q086).
    provider = Provider(
        {'provider': 'compatible', 'model': 'nvidia/nemotron-3.5-super-vl-120b-a12b', 'endpoint': 'https://integrate.api.nvidia.com/v1'},
        'NOT-A-REAL-KEY',
    )
    _, _, body = provider.request([{'role': 'user', 'content': 'Solve step by step.'}])
    assert body['max_tokens'] >= 16384


def test_decode_answer_promotes_misplaced_references_and_content_followups_inside_blocks():
    # Models put {"type":"references","references":[...]}, {"references":[...]}, or {"type":"follow_ups","content":[...]} inside blocks[] (Q005, Q016).
    raw = json.dumps({
        'blocks': [
            {'type': 'markdown', 'text': 'Prokaryotes lack a membrane-bound nucleus.'},
            {'type': 'references', 'references': [{'title': 'Alberts MBOC'}]},
            {'references': [{'title': 'Sambrook & Russell'}]},
            {'type': 'follow_ups', 'content': ['How do plant cells differ from animal cells?']},
            {'follow_ups': ['What is the role of plasmids?']},
        ]
    })
    data = decode_answer(raw)
    assert [b['type'] for b in data['blocks']] == ['markdown']
    assert [r['title'] for r in data['references']] == ['Alberts MBOC', 'Sambrook & Russell']
    assert data['follow_ups'] == ['How do plant cells differ from animal cells?', 'What is the role of plasmids?']
    blocks, failed = prepare_answer(raw)
    assert not failed and [b['type'] for b in blocks] == ['markdown']
    assert len(blocks[0]['references']) == 2


def test_embedded_block_extraction_strips_trailing_json_followups_tail():
    # Model embedded a diagram JSON followed by ],"follow_ups":[...]} inside markdown (Q009).
    raw = json.dumps({
        'blocks': [{
            'type': 'markdown',
            'text': 'Mitosis produces two identical daughter cells.\n\n{"type":"diagram","name":"mitosis-stages","caption":"Mitosis stages."}], "follow_ups":["What happens in cytokinesis?"]}',
        }]
    })
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'diagram']
    assert 'follow_ups' not in blocks[0]['text']
    assert ']}' not in blocks[0]['text']


def test_prepare_answer_deduplicates_sequence_and_markdown_and_drops_element_symbol_stubs():
    # Duplicate sequence/markdown blocks (Q005, Q006) and bare Sodium stub when prose uses Na+ (Q053).
    raw = json.dumps({
        'blocks': [
            {'type': 'markdown', 'text': 'Rapid Na+ influx causes depolarization while K+ efflux drives repolarization.'},
            {'type': 'markdown', 'text': 'Rapid Na+ influx causes depolarization while K+ efflux drives repolarization.'},
            {'type': 'molecule', 'name': 'Sodium'},
            {'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGGTGCATCTGACTCCTGAGGAG'},
            {'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGGTGCATCTGACTCCTGAGGAG'},
        ]
    })
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'sequence']


def test_biology_markdown_repairs_stray_backslash_before_closing_display_math():
    # Stray backslash before closing $$ in Hill equation (Q011) and doubled backslash before \) in inline math (Q011-rep3).
    bad = r'$$Y=\frac{P_{\ce{O2}}^n}{P_{50}^n+P_{\ce{O2}}^n}\$$'
    assert biology_markdown(bad) == r'$$Y=\frac{P_{\ce{O2}}^n}{P_{50}^n+P_{\ce{O2}}^n}$$'
    assert biology_markdown(r'tetramer \(\alpha_2\beta_2\\) binds') == r'tetramer \(\alpha_2\beta_2\) binds'


def test_decode_answer_merges_bare_trailing_references_after_premature_root_brace():
    # Model closed root object right before ,"references":[...]} (Q011-rep2).
    raw = '{"blocks":[{"type":"markdown","text":"Hemoglobin is a tetramer."}],"follow_ups":["What is the Bohr effect?"]},"references":[{"title":"Lehninger Principles of Biochemistry"}]}'
    data = decode_answer(raw)
    assert [r['title'] for r in data['references']] == ['Lehninger Principles of Biochemistry']
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert blocks[0]['references'][0]['title'] == 'Lehninger Principles of Biochemistry'


def test_embedded_block_extraction_cleans_dangling_comma_and_bracket_fragments():
    # Consecutive embedded JSON blocks left dangling ',' or ',]' in markdown (Q002-rep2, Q083-rep1).
    raw = json.dumps({
        'blocks': [{
            'type': 'markdown',
            'text': 'Photosynthesis occurs in chloroplasts.\n\n{"type":"diagram","name":"plant-stoma"},\n{"type":"molecule","name":"Adenine"},]',
        }]
    })
    blocks, failed = prepare_answer(raw)
    assert not failed
    assert [b['type'] for b in blocks] == ['markdown', 'diagram', 'molecule']
    assert blocks[0]['text'] == 'Photosynthesis occurs in chloroplasts.'


def test_decode_answer_preserves_richer_blocks_on_duplicate_blocks_key():
    # Duplicate "blocks" key in one JSON object must not let bare stubs overwrite markdown/protein blocks (Q040).
    raw = (
        '{"blocks":[{"type":"markdown","text":"Lysozyme cleaves peptidoglycan."},'
        '{"type":"molecule","name":"D-Glucose"}],'
        '"blocks":[{"type":"molecule","name":"N-acetylmuramic acid"}]}'
    )
    data = decode_answer(raw)
    assert any(b.get('type') == 'markdown' for b in data['blocks'])
    assert 'Lysozyme' in data['blocks'][0]['text']


def test_filter_unmentioned_cards_drops_spurious_cards_but_keeps_requested_or_mentioned():
    from bioez.app import filter_unmentioned_cards
    # Spurious Adenine + organ-kidney on a bacteriology question are dropped; bacterium is kept.
    blocks = [
        {'type': 'markdown', 'text': 'Gram-positive bacteria have a thick peptidoglycan cell wall.'},
        {'type': 'molecule', 'molecule_id': 'adenine', 'name': 'Adenine', 'label': 'Adenine', 'formula': 'C5H5N5', 'svg': '<svg/>'},
        {'type': 'molecule', 'molecule_id': 'l_lactate', 'name': 'L-Lactate', 'label': 'L-Lactate', 'formula': 'C3H5O3-', 'svg': '<svg/>'},
        {'type': 'diagram', 'name': 'organ-kidney', 'title': 'Human Kidney', 'group': 'Urinary System'},
        {'type': 'diagram', 'name': 'bacterium', 'title': 'Bacterium', 'group': 'Microbes'},
    ]
    kept = filter_unmentioned_cards(blocks, 'Compare lactose metabolism in Gram-positive bacteria.')
    assert [(b['type'], b.get('name')) for b in kept] == [('markdown', None), ('diagram', 'bacterium')]
    # Never drop a card the learner asked to see, even if prose is short.
    asked = [
        {'type': 'markdown', 'text': 'An alcohol.'},
        {'type': 'molecule', 'molecule_id': 'ethanol', 'name': 'Ethanol', 'label': 'Ethanol', 'formula': 'C2H6O', 'svg': '<svg/>'},
        {'type': 'diagram', 'name': 'human-skeleton', 'title': 'Human Skeleton', 'group': 'Skeletal System', 'focus_label': 'Left femur'},
    ]
    kept_asked = filter_unmentioned_cards(asked, 'Draw ethanol and highlight the femur.')
    assert len(kept_asked) == 3
    # Generic "Viruses" in prose must NOT keep an unrelated HIV diagram (Q007).
    flu = [
        {'type': 'markdown', 'text': 'Viruses are not cells, so antibiotics do not treat influenza.'},
        {'type': 'diagram', 'name': 'virus-hiv', 'title': 'Retrovirus (HIV)', 'group': 'Viruses', 'focus_label': 'gp41'},
    ]
    assert [b['type'] for b in filter_unmentioned_cards(flu, 'Why do antibiotics fail against influenza?')] == ['markdown']


def test_tool_contradiction_issue_flags_prose_contradicting_calculated_cards():
    from bioez.app import tool_contradiction_issue
    # 1. Sequence GC% / length / parenthesized bases / reverse complement contradiction.
    seq_bad = [
        {'type': 'markdown', 'text': 'This 26-base coding fragment has a GC content of 41.7%.'},
        {'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGGTGCATCTGACTCCTGAGGAG', 'length': 24,
         'reverse_complement': 'CTCCTCAGGAGTCAGATGCACCAT', 'transcript': 'AUGGUGCAUCUGACUCCUGAGGAG',
         'translation': 'MVHLTPEE',
         'facts': [['Length', '24 nt'], ['GC content', '54.2%'], ['Molecular weight (single strand)', '7.49 kDa']]},
    ]
    issue = tool_contradiction_issue(seq_bad)
    assert issue is not None and '54.2%' in issue and '24' in issue
    seq_paren = [
        {'type': 'markdown', 'text': 'Wild-type fragment (26 bases): reverse complement CTCCTCAGGAGTCAGAGCACCAT.'},
        seq_bad[1],
    ]
    issue_paren = tool_contradiction_issue(seq_paren)
    assert issue_paren is not None and '24' in issue_paren
    seq_ok = [
        {'type': 'markdown', 'text': 'This 24 nt sequence has 54.2% GC content and translates to MVHLTPEE.'},
        seq_bad[1],
    ]
    assert tool_contradiction_issue(seq_ok) is None

    # 2. RNA fold MFE / dot-bracket contradiction.
    rna_bad = [
        {'type': 'markdown', 'text': 'Predicted dot-bracket ....((((....))))........ with MFE -13.50 kcal/mol.'},
        {'type': 'rna_fold', 'sequence': 'GGGGCUUCGGCCCCUAAUUCGGGCCUAAAA',
         'structure': '..(((.(((((......)))))))).....', 'mfe': -6.3, 'pairs': 8},
    ]
    rna_issue = tool_contradiction_issue(rna_bad)
    assert rna_issue is not None and '-6.3' in rna_issue
    rna_ok = [
        {'type': 'markdown', 'text': 'Predicted MFE is -6.30 kcal/mol with 8 base pairs.'},
        rna_bad[1],
    ]
    assert tool_contradiction_issue(rna_ok) is None

    # 3. Primers nested pair dict + Unicode minus Tm difference / cross-dimer contradiction (Q036).
    primers_bad = [
        {'type': 'markdown', 'text': 'The Tm difference is 0.4 °C and cross-dimer is −4.4 kcal/mol.'},
        {'type': 'primers', 'pair': {'tm_difference': 0.0, 'cross_dimer_dg': -2.96}, 'primers': [
            {'name': 'HBB-F', 'length': 20, 'gc': 55.0, 'tm': 59.1, 'hairpin_dg': 0.2, 'self_dimer_dg': -3.6},
            {'name': 'HBB-R', 'length': 20, 'gc': 50.0, 'tm': 59.1, 'hairpin_dg': 0.0, 'self_dimer_dg': -1.9},
        ]},
    ]
    p_issue = tool_contradiction_issue(primers_bad)
    assert p_issue is not None and '0.0' in p_issue and '-2.96' in p_issue
    primers_ok = [
        {'type': 'markdown', 'text': 'Both primers have Tm 59.1 °C (Tm difference 0.0 °C) and cross-dimer −2.96 kcal/mol.'},
        primers_bad[1],
    ]
    assert tool_contradiction_issue(primers_ok) is None


def test_empty_molecule_card_is_dropped_only_when_there_is_text():
    import json
    from bioez.app import prepare_answer
    card = {'type': 'molecule', 'name': 'BMP4'}
    blocks, _ = prepare_answer(json.dumps({'blocks': [{'type': 'markdown', 'text': 'Morphogens pattern the neural tube.'}, card]}))
    assert [b['type'] for b in blocks] == ['markdown']
    blocks, _ = prepare_answer(json.dumps({'blocks': [card]}))
    assert blocks and blocks[0]['type'] == 'molecule'


def _md(text):
    return {'type': 'markdown', 'text': text}


def test_card_filter_keeps_requested_pictures_and_other_languages():
    from bioez.app import filter_unmentioned_cards
    cell = {'type': 'diagram', 'name': 'animal-cell'}
    glucose = {'type': 'molecule', 'name': 'D-Glucose', 'molecule_id': 'd-glucose'}
    # A follow-up such as "show me a picture of it" names nothing, but the picture was asked for.
    assert cell in filter_unmentioned_cards([_md('Here it is, with the parts labelled.'), cell], 'show me a picture of it')
    # Card names are English, so an answer in another language cannot be matched against them.
    assert glucose in filter_unmentioned_cards([_md('La glucosa es un azúcar que usan las células para obtener energía.'), glucose], '¿Qué es la glucosa?')
    assert cell in filter_unmentioned_cards([_md('الخلية هي وحدة الحياة'), cell], 'ما هي الخلية؟')
    # Unrelated cards in an ordinary English answer still go.
    assert cell not in filter_unmentioned_cards([_md('Enzymes lower the activation energy of a reaction and are not used up.'), cell], 'What do enzymes do?')


def test_number_check_ignores_general_guidance_and_uses_real_primer_names():
    from bioez.app import tool_contradiction_issue
    primers = {'type': 'primers', 'primers': [{'name': 'ACTB-left', 'gc': 52.4, 'tm': 58.1}, {'name': 'ACTB-right', 'gc': 50.0, 'tm': 57.5}],
               'pair': {'tm_difference': 0.6, 'cross_dimer_dg': -4.0}}
    dna = {'type': 'sequence', 'kind': 'dna', 'length': 24, 'sequence': 'A' * 24, 'facts': [['GC content', '54.2%']]}
    rna = {'type': 'rna_fold', 'mfe': -5.2, 'structure': '((((....))))', 'sequence': 'GGGGAAAACCCC', 'pairs': 4}
    for card, text in ((primers, 'Primer GC content should be 40–60%.'), (primers, 'A primer Tm of 60 °C is a common target.'),
                       (primers, 'Keep the Tm difference under 5 °C.'), (primers, 'A cross-dimer below −9 kcal/mol is a concern.'),
                       (dna, 'Human genome GC content averages about 41%.'),
                       (rna, 'Each GC stack contributes a free energy of about −3.3 kcal/mol.')):
        assert tool_contradiction_issue([_md(text), card]) is None, text
    for card, text in ((primers, 'The forward primer has GC 70%.'), (primers, 'ACTB-left has a Tm of 71 °C.'),
                       (dna, 'GC content is 60%.'), (rna, 'The MFE is −9.0 kcal/mol.')):
        assert tool_contradiction_issue([_md(text), card]), text
