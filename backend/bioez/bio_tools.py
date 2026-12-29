"""Biology tools behind the sequence, rna_fold, gene_map, primers and protein answer blocks.

Every result is calculated here from the model's input or fetched from a public database,
so the numbers a learner sees come from Biopython, ViennaRNA, primer3 or NCBI/UniProt/RCSB,
not from the model. Heavy or optional libraries load only when a block needs them.
"""
import collections
import difflib
from functools import lru_cache
import io
import math
import os
import re

from . import cli_tools

TIMEOUT = 12
HEADERS = {'User-Agent': 'BioEZ/0.1 (https://github.com/researchbyayan/BioEZ)'}
DNA = set('ACGTN')
RNA_LETTERS = set('ACGUN')
PROTEIN = set('ACDEFGHIKLMNPQRSTVWYXBZU*')
NAMES = {'dna': 'DNA', 'rna': 'RNA', 'protein': 'protein'}
PURPLE = ['#b765f5', '#8b5cf6', '#d8b8f5', '#6d28d9', '#c084fc', '#a78bfa']


def clean_sequence(text, kind):
    """Strip FASTA headers, spaces, digits and line breaks; reject letters outside the alphabet."""
    lines = [line for line in str(text).splitlines() if not line.startswith('>')]
    sequence = re.sub(r'[\s\d]', '', ''.join(lines)).upper()
    if kind == 'rna':
        sequence = sequence.replace('T', 'U')
    alphabet = {'dna': DNA, 'rna': RNA_LETTERS, 'protein': PROTEIN}[kind]
    bad = sorted(set(sequence) - alphabet)
    if not sequence:
        raise ValueError(f'The {NAMES[kind]} sequence is empty.')
    if bad:
        raise ValueError(f'The {NAMES[kind]} sequence contains letters that are not allowed: {", ".join(bad[:8])}.')
    return sequence


def _get(url, **params):
    import httpx
    response = httpx.get(url, params=params or None, timeout=TIMEOUT, headers=HEADERS, follow_redirects=True)
    if response.status_code == 404:
        raise ValueError('The database has no record with that identifier.')
    response.raise_for_status()
    return response


def _limited(text, limit):
    return text if len(text) <= limit else text[:limit] + '…'


def sequence_result(kind, text):
    from Bio.Seq import Seq
    from Bio.SeqUtils import gc_fraction, molecular_weight
    sequence = clean_sequence(text, kind)
    if len(sequence) > 50000:
        raise ValueError('Sequences are limited to 50,000 letters.')
    facts = []
    result = {'sequence': sequence, 'length': len(sequence)}
    if kind in ('dna', 'rna'):
        seq = Seq(sequence)
        unit = 'nt'
        facts.append(['Length', f'{len(sequence):,} {unit}'])
        facts.append(['GC content', f'{gc_fraction(seq):.1%}'])
        counts = ', '.join(f'{base} {sequence.count(base)}' for base in ('ACGU' if kind == 'rna' else 'ACGT'))
        facts.append(['Base counts', counts])
        if 'N' not in sequence:
            facts.append(['Molecular weight (single strand)', f'{molecular_weight(seq, seq_type="RNA" if kind == "rna" else "DNA") / 1000:,.2f} kDa'])
        result['reverse_complement'] = _limited(str(seq.reverse_complement_rna() if kind == 'rna' else seq.reverse_complement()), 3000)
        if kind == 'dna':
            result['transcript'] = _limited(str(seq.transcribe()), 3000)
        start = sequence.find('ATG' if kind == 'dna' else 'AUG')
        if start >= 0 and len(sequence) - start >= 6:
            coding = seq[start:start + (len(sequence) - start) // 3 * 3]
            protein = str(coding.translate(to_stop=True))
            if protein:
                result['translation'] = _limited(protein, 3000)
                stopped = len(protein) < len(coding) // 3
                facts.append(['Open reading frame', f'From position {start + 1}: {len(protein)} amino acids' + ('' if stopped else ' (no stop codon in this stretch)')])
        if len(sequence) >= 6 and len(sequence) % 3 == 0 and start != 0:
            frame1 = str(seq.translate(to_stop=False))
            if frame1:
                facts.append(['Frame +1 translation', _limited(frame1, 3000)])
                if 'translation' not in result:
                    result['translation'] = _limited(frame1, 3000)
    else:
        from Bio.SeqUtils.ProtParam import ProteinAnalysis
        standard = sequence.replace('*', '')
        facts.append(['Length', f'{len(standard):,} amino acids'])
        if standard and set(standard) <= set('ACDEFGHIKLMNPQRSTVWY'):
            analysis = ProteinAnalysis(standard)
            facts.append(['Molecular weight', f'{analysis.molecular_weight() / 1000:,.2f} kDa'])
            facts.append(['Isoelectric point (pI)', f'{analysis.isoelectric_point():.2f}'])
            facts.append(['Hydropathy (GRAVY)', f'{analysis.gravy():.3f}'])
            facts.append(['Instability index', f'{analysis.instability_index():.1f} ({"stable" if analysis.instability_index() < 40 else "unstable"} in a test tube)'])
            top = sorted(((aa, standard.count(aa) / len(standard)) for aa in set(standard)), key=lambda item: (-item[1], item[0]))[:5]
            facts.append(['Most common residues', ', '.join(f'{aa} {share:.1%}' for aa, share in top)])
    result['facts'] = facts
    result['source'] = 'Calculated locally with Biopython.'
    return result


def rna_fold_result(text):
    sequence = clean_sequence(text, 'rna')
    if len(sequence) > 1000:
        raise ValueError('RNA folding is limited to 1,000 nucleotides.')
    try:
        import bioez_native
    except ImportError:
        bioez_native = None
    if bioez_native is not None:
        structure, energy, pairs = bioez_native.fold_rna(sequence)
        points = bioez_native.rna_layout_coords(structure)
        svg = _rna_svg_from_points(sequence, structure, points)
        return {'sequence': sequence, 'structure': structure, 'mfe': round(energy, 2), 'pairs': pairs, 'svg': svg,
                'source': 'Minimum free energy structure predicted locally with BioEZ Native (Turner 2004 / Zuker MFE, 37 °C). A prediction, not a measured structure.'}
    try:
        import RNA
    except ImportError as exc:
        raise ValueError('RNA folding (ViennaRNA) is not installed in this build of BioEZ.') from exc
    structure, energy = RNA.fold(sequence)
    svg = _rna_svg(sequence, structure, RNA)
    pairs = structure.count('(')
    return {'sequence': sequence, 'structure': structure, 'mfe': round(energy, 2), 'pairs': pairs, 'svg': svg,
            'source': 'Minimum free energy structure predicted locally with ViennaRNA (RNAfold, 37 °C). A prediction, not a measured structure.'}


INK = '#ece6f2'
MUTED = '#a79bb5'


def _point_to_segment_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    denom = dx * dx + dy * dy
    if denom <= 1e-9:
        return math.hypot(px - x1, py - y1)
    t = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / denom))
    return math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))


def _dot_bracket_pairs(structure):
    stack, pairs = [], []
    for i, ch in enumerate(structure):
        if ch == '(':
            stack.append(i)
        elif ch == ')' and stack:
            pairs.append((stack.pop(), i))
    pairs.sort()
    return pairs


def _rna_svg_from_points(sequence, structure, points):
    """Transparent, dark-theme RNA secondary-structure SVG from 2D nucleotide coordinates."""
    from xml.sax.saxutils import escape
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    pad = 28
    scale = 2.6
    width, height = (max(xs) - min(xs)) * scale + 2 * pad, (max(ys) - min(ys)) * scale + 2 * pad
    at = lambda i: ((points[i][0] - min(xs)) * scale + pad, (points[i][1] - min(ys)) * scale + pad)
    coords = [at(i) for i in range(len(sequence))]
    colour = {frozenset('GC'): '#b765f5', frozenset('AU'): '#7dd3fc', frozenset('GU'): '#fbbf24'}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.1f} {height:.1f}" width="{width:.0f}" height="{height:.0f}">']
    parts.append('<polyline fill="none" stroke="%s" stroke-width="2" stroke-linejoin="round" points="%s"/>' % (MUTED, ' '.join('%.1f,%.1f' % c for c in coords)))
    segments = [(coords[i][0], coords[i][1], coords[i + 1][0], coords[i + 1][1]) for i in range(len(coords) - 1)]
    for i, j in _dot_bracket_pairs(structure):
        (x1, y1), (x2, y2) = coords[i], coords[j]
        segments.append((x1, y1, x2, y2))
        pair = frozenset(sequence[i] + sequence[j])
        dash = ' stroke-dasharray="3 3"' if pair == frozenset('GU') else ''
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{colour.get(pair, MUTED)}" stroke-width="3.2" stroke-linecap="round"{dash}/>')
    for i, base in enumerate(sequence):
        x, y = coords[i]
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="8.5" fill="#1d1427" stroke="{MUTED}" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{y + 4:.1f}" text-anchor="middle" font-family="Inter, Helvetica, Arial, sans-serif" font-size="11" font-weight="600" fill="{INK}">{escape(base)}</text>')
    placed_labels = []
    for label, i in (("5′", 0), ("3′", len(sequence) - 1)):
        x, y = coords[i]
        best_pos = (max(10.0, x - 20.0), y)
        best_score = -1.0
        for step in range(16):
            angle = step * (2.0 * math.pi / 16.0)
            cx = x + 20.0 * math.cos(angle)
            cy = y + 20.0 * math.sin(angle)
            if not (10.0 <= cx <= width - 10.0 and 12.0 <= cy <= height - 8.0):
                continue
            min_node = min(math.hypot(cx - ox, cy - oy) for ox, oy in coords)
            min_seg = min((_point_to_segment_dist(cx, cy, x1, y1, x2, y2) for x1, y1, x2, y2 in segments), default=min_node)
            min_lbl = min((math.hypot(cx - lx, cy - ly) for lx, ly in placed_labels), default=999.0)
            score = min(min_node, min_seg + 2.0, min_lbl)
            if score > best_score:
                best_score = score
                best_pos = (cx, cy)
        placed_labels.append(best_pos)
        parts.append(f'<text x="{best_pos[0]:.1f}" y="{best_pos[1] + 4:.1f}" text-anchor="middle" font-family="Inter, Helvetica, Arial, sans-serif" font-size="11" fill="{MUTED}">{label}</text>')
    parts.append('</svg>')
    return ''.join(parts)


def _rna_svg(sequence, structure, RNA):
    """Transparent, dark-theme drawing of the fold from ViennaRNA's own layout coordinates."""
    layout = RNA.get_xy_coordinates(structure)
    points = [(layout.get(i).X, layout.get(i).Y) for i in range(len(sequence))]
    return _rna_svg_from_points(sequence, structure, points)


def _features_from_genbank(accession):
    from Bio import SeqIO
    if not re.fullmatch(r'[A-Za-z]{1,6}_?\d{1,10}(?:\.\d{1,3})?', accession):
        raise ValueError('Use an NCBI nucleotide accession such as NM_000518.')
    text = _get('https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi', db='nucleotide', id=accession, rettype='gb', retmode='text').text
    if len(text) > 5_000_000:
        raise ValueError('That GenBank record is too large to map.')
    record = SeqIO.read(io.StringIO(text), 'genbank')
    if len(record) > 2_000_000:
        raise ValueError('Gene maps are limited to records of up to 2 Mb.')
    features = []
    for feature in record.features:
        if feature.type not in ('gene', 'CDS', 'exon', "5'UTR", "3'UTR", 'mRNA', 'promoter', 'rep_origin', 'polyA_signal', 'sig_peptide'):
            continue
        qualifiers = feature.qualifiers
        name = (qualifiers.get('gene') or qualifiers.get('product') or qualifiers.get('note') or [feature.type])[0]
        features.append({'name': f'{feature.type}: {name}' if feature.type not in ('gene', 'CDS') else f'{name} ({feature.type})',
                         'start': int(feature.location.start) + 1, 'end': int(feature.location.end),
                         'strand': feature.location.strand or 0, 'kind': feature.type})
        if len(features) >= 40:
            break
    return record.id, record.description, len(record), features


def _tick_step(length, target=6):
    if length <= target:
        return 1
    raw = length / target
    power = 10 ** int(math.floor(math.log10(raw)))
    for mult in (1, 2, 5, 10):
        if mult * power >= raw:
            return int(mult * power)
    return int(10 * power)


def _gene_map_svg(length, features):
    """Transparent, dark-theme SVG gene map in the style of _rna_svg."""
    from xml.sax.saxutils import escape
    width = 720
    pad_x = 28.0
    plot_w = width - 2 * pad_x
    span = max(int(length), 1)
    to_x = lambda pos: pad_x + (pos / span) * plot_w

    kinds = sorted({f.get('kind') or 'feature' for f in features})
    colour = {kind: PURPLE[i % len(PURPLE)] for i, kind in enumerate(kinds)}

    items = []
    for idx, f in enumerate(features):
        x1 = to_x(f['start'] - 1)
        x2 = to_x(f['end'])
        if x2 - x1 < 4.0:
            mid = (x1 + x2) / 2.0
            x1 = max(pad_x, min(pad_x + plot_w - 4.0, mid - 2.0))
            x2 = x1 + 4.0
        cx = (x1 + x2) / 2.0
        label = _limited(str(f['name']), 40)
        label_w = max(24.0, len(label) * 6.8 + 12.0)
        half_w = label_w / 2.0
        lx = min(max(cx, 8.0 + half_w), width - 8.0 - half_w)
        items.append({
            'idx': idx, 'x1': x1, 'x2': x2, 'cx': cx,
            'strand': int(f.get('strand') or 0),
            'fill': colour[f.get('kind') or 'feature'],
            'label': label, 'lx': lx,
            'l_left': lx - half_w, 'l_right': lx + half_w,
        })

    # Pack overlapping feature bars onto stacked tracks so none hide each other.
    feat_rows = []
    for item in sorted(items, key=lambda it: (it['x1'], -(it['x2'] - it['x1']), it['idx'])):
        placed = None
        for r, end_x in enumerate(feat_rows):
            if end_x + 2.0 <= item['x1']:
                placed = r
                feat_rows[r] = item['x2']
                break
        if placed is None:
            placed = len(feat_rows)
            feat_rows.append(item['x2'])
        item['feat_row'] = placed

    # Stack labels into non-overlapping horizontal rows above the feature tracks.
    label_rows = []
    for item in sorted(items, key=lambda it: (it['l_left'], it['cx'], it['idx'])):
        placed = None
        for r, end_x in enumerate(label_rows):
            if end_x + 8.0 <= item['l_left']:
                placed = r
                label_rows[r] = item['l_right']
                break
        if placed is None:
            placed = len(label_rows)
            label_rows.append(item['l_right'])
        item['label_row'] = placed

    top_pad = 14.0
    label_row_h = 20.0
    leader_gap = 12.0
    bar_h = 16.0
    feat_row_h = 22.0
    n_label_rows = len(label_rows)
    n_feat_rows = max(1, len(feat_rows))
    feat_top_area = top_pad + n_label_rows * label_row_h + (leader_gap if n_label_rows else 0.0)
    axis_y = feat_top_area + n_feat_rows * feat_row_h + 8.0
    height = int(round(axis_y + 28.0))

    label_y = lambda r: top_pad + (n_label_rows - 1 - r) * label_row_h + 11.0
    feat_cy = lambda r: feat_top_area + (n_feat_rows - 1 - r) * feat_row_h + bar_h / 2.0

    font = 'Inter, Helvetica, Arial, sans-serif'
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}">']

    # Thin leader lines connecting stacked labels to their features.
    for item in items:
        ly = label_y(item['label_row']) + 3.0
        fy = feat_cy(item['feat_row']) - bar_h / 2.0
        parts.append(f'<line x1="{item["lx"]:.1f}" y1="{ly:.1f}" x2="{item["cx"]:.1f}" y2="{fy:.1f}" stroke="{MUTED}" stroke-width="0.9" stroke-opacity="0.65"/>')

    # Base line and round-tick position scale.
    parts.append(f'<line x1="{pad_x:.1f}" y1="{axis_y:.1f}" x2="{width - pad_x:.1f}" y2="{axis_y:.1f}" stroke="{MUTED}" stroke-width="1.5"/>')
    step = _tick_step(span)
    tick = 0
    while tick <= span:
        tx = to_x(tick)
        parts.append(f'<line x1="{tx:.1f}" y1="{axis_y:.1f}" x2="{tx:.1f}" y2="{axis_y + 5.0:.1f}" stroke="{MUTED}" stroke-width="1.2"/>')
        parts.append(f'<text x="{tx:.1f}" y="{axis_y + 18.0:.1f}" text-anchor="middle" font-family="{font}" font-size="10" fill="{MUTED}">{tick}</text>')
        tick += step

    # Strand arrows (+1 right, -1 left) and plain boxes (strand 0).
    for item in items:
        x1, x2 = item['x1'], item['x2']
        cy = feat_cy(item['feat_row'])
        top, bot = cy - bar_h / 2.0, cy + bar_h / 2.0
        head = min(10.0, (x2 - x1) * 0.45)
        strand = item['strand']
        fill = item['fill']
        if strand > 0:
            body_end = max(x1, x2 - head)
            pts = f'{x1:.1f},{top:.1f} {body_end:.1f},{top:.1f} {x2:.1f},{cy:.1f} {body_end:.1f},{bot:.1f} {x1:.1f},{bot:.1f}'
            parts.append(f'<polygon points="{pts}" fill="{fill}" fill-opacity="0.88" stroke="{INK}" stroke-opacity="0.35" stroke-width="0.8"/>')
        elif strand < 0:
            body_start = min(x2, x1 + head)
            pts = f'{x2:.1f},{top:.1f} {body_start:.1f},{top:.1f} {x1:.1f},{cy:.1f} {body_start:.1f},{bot:.1f} {x2:.1f},{bot:.1f}'
            parts.append(f'<polygon points="{pts}" fill="{fill}" fill-opacity="0.88" stroke="{INK}" stroke-opacity="0.35" stroke-width="0.8"/>')
        else:
            parts.append(f'<rect x="{x1:.1f}" y="{top:.1f}" width="{x2 - x1:.1f}" height="{bar_h:.1f}" rx="2" fill="{fill}" fill-opacity="0.88" stroke="{INK}" stroke-opacity="0.35" stroke-width="0.8"/>')

    # Stacked non-overlapping labels.
    for item in items:
        ly = label_y(item['label_row'])
        parts.append(f'<text x="{item["lx"]:.1f}" y="{ly:.1f}" text-anchor="middle" font-family="{font}" font-size="11" font-weight="500" fill="{INK}" stroke="#1d1427" stroke-width="4" stroke-linejoin="round" paint-order="stroke">{escape(item["label"])}</text>')

    parts.append('</svg>')
    return ''.join(parts)


def gene_map_result(block):
    explicit_features = [dict(f) for f in (block.get('features') or [])[:40]]
    if block.get('accession') and not explicit_features:
        accession, title, length, features = _features_from_genbank(block['accession'].strip())
        source = f'Features from NCBI GenBank record {accession}; drawn locally by BioEZ.'
    else:
        length = int(block.get('length') or 0)
        features = explicit_features
        if not features:
            raise ValueError('A gene map needs either an NCBI accession or a list of features.')
        length = max(length, max(f['end'] for f in features))
        accession, title = '', block.get('title') or 'Gene map'
        source = 'Feature positions supplied in the answer; drawn locally by BioEZ.'
    for f in features:
        if not 1 <= f['start'] <= f['end'] <= length:
            raise ValueError(f'Feature "{f["name"]}" lies outside the 1–{length} sequence.')
    svg = _gene_map_svg(length, features)
    return {'title': title, 'accession': accession, 'length': length, 'features': features, 'svg': svg, 'source': source}


def primers_result(primers):
    cleaned = cli_tools.validate_primers_input(primers)
    if os.environ.get('BIOEZ_PRIMER3_DIR', '').strip():
        return cli_tools.primers_via_cli(primers)
    try:
        import bioez_native
    except ImportError:
        bioez_native = None
    if bioez_native is not None:
        try:
            return bioez_native.analyze_primers(cleaned)
        except Exception as exc:
            raise ValueError('Primer analysis tool failed.') from exc
    try:
        import primer3
    except ImportError:
        return cli_tools.primers_via_cli(primers)
    from Bio.SeqUtils import gc_fraction
    rows = []
    sequences = []
    for name, sequence in cleaned:
        sequences.append(sequence)
        try:
            hairpin = primer3.calc_hairpin(sequence)
            dimer = primer3.calc_homodimer(sequence)
            tm = round(primer3.calc_tm(sequence), 1)
        except Exception as exc:
            raise ValueError('Primer analysis tool failed.') from exc
        rows.append({'name': name, 'sequence': sequence, 'length': len(sequence),
                     'tm': tm, 'gc': round(gc_fraction(sequence) * 100, 1),
                     'hairpin_dg': round(hairpin.dg / 1000, 2) if hairpin.structure_found else None,
                     'self_dimer_dg': round(dimer.dg / 1000, 2) if dimer.structure_found else None})
    pair = None
    if len(sequences) == 2:
        try:
            hetero = primer3.calc_heterodimer(*sequences)
        except Exception as exc:
            raise ValueError('Primer analysis tool failed.') from exc
        pair = {'tm_difference': round(abs(rows[0]['tm'] - rows[1]['tm']), 1),
                'cross_dimer_dg': round(hetero.dg / 1000, 2) if hetero.structure_found else None}
    return {'primers': rows, 'pair': pair, 'source': cli_tools.PRIMERS_SOURCE}


def protein_result(block):
    result = {'source': []}
    if block.get('uniprot'):
        accession = block['uniprot'].strip().upper()
        if not re.fullmatch(r'[A-Z0-9]{6,10}(?:-\d+)?', accession):
            raise ValueError('Use a UniProt accession such as P68871.')
        data = _get(f'https://rest.uniprot.org/uniprotkb/{accession}.json').json()
        description = data.get('proteinDescription', {})
        name = (description.get('recommendedName') or (description.get('submissionNames') or [{}])[0]).get('fullName', {}).get('value', '')
        function = next((c['texts'][0]['value'] for c in data.get('comments', []) if c.get('commentType') == 'FUNCTION' and c.get('texts')), '')
        location = next((', '.join(l['location']['value'] for l in c.get('subcellularLocations', [])[:4]) for c in data.get('comments', []) if c.get('commentType') == 'SUBCELLULAR LOCATION'), '')
        result.update({'uniprot': data.get('primaryAccession', accession), 'name': name,
                       'gene': ((data.get('genes') or [{}])[0].get('geneName') or {}).get('value', ''),
                       'organism': data.get('organism', {}).get('scientificName', ''),
                       'length': data.get('sequence', {}).get('length'), 'function': _limited(re.sub(r'\s*\(PubMed:[^)]*\)', '', function), 900),
                       'location': location})
        result['source'].append(f'UniProt {result["uniprot"]}')
    if block.get('pdb'):
        pdb = block['pdb'].strip().upper()
        if not re.fullmatch(r'[0-9][A-Z0-9]{3}', pdb):
            raise ValueError('Use a four-character PDB ID such as 4HHB.')
        entry = _get(f'https://data.rcsb.org/rest/v1/core/entry/{pdb}').json()
        info = entry.get('rcsb_entry_info', {})
        resolution = (info.get('resolution_combined') or [None])[0]
        result.update({'pdb': pdb, 'pdb_title': _limited(entry.get('struct', {}).get('title', ''), 300),
                       'method': (info.get('experimental_method') or '').title(),
                       'resolution': round(resolution, 2) if isinstance(resolution, (int, float)) else None})
        result['source'].append(f'RCSB PDB {pdb}')
    if not result['source']:
        raise ValueError('A protein block needs a UniProt accession, a PDB ID, or both.')
    result['source'] = 'Looked up live from ' + ' and '.join(result['source']) + '.'
    return result


async def protein_structure(pdb):
    """Coordinates for the 3D viewer, fetched on demand rather than stored in the chat."""
    import httpx
    pdb = pdb.strip().upper()
    if not re.fullmatch(r'[0-9][A-Z0-9]{3}', pdb):
        raise ValueError('Use a four-character PDB ID such as 4HHB.')
    async with httpx.AsyncClient(timeout=20, headers=HEADERS, follow_redirects=True) as client:
        response = await client.get(f'https://files.rcsb.org/download/{pdb}.pdb')
        if response.status_code == 404:
            raise ValueError('This entry has no PDB-format file (large structures are mmCIF only).')
        response.raise_for_status()
        if len(response.content) > 8_000_000:
            raise ValueError('This structure is too large to show in the 3D viewer.')
        return {'pdb': pdb, 'data': response.text}


@lru_cache(maxsize=1)
def diagram_catalog():
    """Built-in explorable diagrams, shared with the frontend (shared/diagrams.json)."""
    import json
    from pathlib import Path
    here = Path(__file__).resolve()
    for path in (here.with_name('diagrams.json'), here.parents[2] / 'shared' / 'diagrams.json'):
        if path.exists():
            return json.loads(path.read_text(encoding='utf-8'))
    return []


def _entry_index(entry):
    exact_map = {}
    part_names = []
    words = {}
    for p in entry.get('parts', []):
        sid = _slug(p['id'])
        ns = (sid, sid.removeprefix('part-'), _slug(p['label']))
        part_names.append((p, ns))
        for n in ns:
            exact_map.setdefault(n, p)
            for w in (n, n.removeprefix('part-').split('-')[0]):
                if len(w) > 3:
                    words[w] = p
    words_by_first = collections.defaultdict(list)
    for w, p in words.items():
        words_by_first[w[0]].append((w, len(w), p))
    return exact_map, part_names, words_by_first, words


@lru_cache(maxsize=1)
def _diagram_index():
    """Precomputed exact, substring-trigram, and fuzzy-gram lookup indexes over visible diagrams."""
    visible = tuple(sorted((d for d in diagram_catalog() if not d.get('hidden')), key=lambda d: d['kind'] != 'model'))
    by_id = {}
    per_id = {}
    global_exact = collections.defaultdict(list)
    sub_trigram = collections.defaultdict(set)
    fuzzy_words = []
    fuzzy_trigram = collections.defaultdict(set)
    fuzzy_bigram = collections.defaultdict(set)
    for d_idx, entry in enumerate(visible):
        eid = entry['id']
        by_id[eid] = entry
        exact_map, part_names, words_by_first, words = _entry_index(entry)
        per_id[eid] = (exact_map, part_names, words_by_first)
        for key, part in exact_map.items():
            hits = global_exact[key]
            if len(hits) < 2:
                hits.append((eid, entry, part))
        seen_sub = set()
        for _, ns in part_names:
            for n in ns:
                for i in range(len(n) - 2):
                    tri = n[i:i + 3]
                    if tri not in seen_sub:
                        seen_sub.add(tri)
                        sub_trigram[tri].add(d_idx)
        wlist = list(words.items())
        fuzzy_words.append((entry, wlist))
        for w_idx, (w, _) in enumerate(wlist):
            ch = w[0]
            wlen = len(w)
            for i in range(wlen - 2):
                fuzzy_trigram[(ch, w[i:i + 3])].add((d_idx, w_idx))
            # Bigram index is only queried for short inputs (len < 7), where cutoff 0.6 caps candidate length at 14.
            if wlen <= 14:
                for i in range(wlen - 1):
                    fuzzy_bigram[(ch, w[i:i + 2])].add((d_idx, w_idx))
    return visible, by_id, per_id, global_exact, sub_trigram, fuzzy_words, fuzzy_trigram, fuzzy_bigram


def _fuzzy_in_items(exact, items):
    if not exact or not items:
        return None
    la = len(exact)
    min_lb = (3 * la + 6) // 7
    max_lb = (7 * la) // 3
    matcher = difflib.SequenceMatcher()
    matcher.set_seq2(exact)
    best_r = 0.6
    best_p = None
    for w, lb, p in items:
        if lb < min_lb or lb > max_lb:
            continue
        matcher.set_seq1(w)
        if matcher.quick_ratio() >= best_r:
            r = matcher.ratio()
            if r >= best_r and (best_p is None or r > best_r):
                best_r = r
                best_p = p
    return best_p


def _find_part(entry, focus, fuzzy=True):
    exact = _slug(focus)
    if not exact:
        return None
    no_side = re.sub(r'^(left|right)-', '', exact)
    index = _diagram_index()
    indexed = index[2].get(entry.get('id'))
    if indexed is not None and entry is index[1].get(entry.get('id')):
        exact_map, part_names, words_by_first = indexed
    else:
        exact_map, part_names, words_by_first, _ = _entry_index(entry)
    # Exact name first, then without "left/right" (paired bones may be one part), then a partial match.
    part = exact_map.get(exact) or (exact_map.get(no_side) if no_side != exact else None)
    if part is None:
        wanted_list = (exact,) if no_side == exact else (exact, no_side)
        for wanted in wanted_list:
            part = next((p for p, ns in part_names if any(wanted in n for n in ns)), None)
            if part is not None:
                break
    if part is None and fuzzy:  # a close misspelling ("timpanum" for tympanic membrane, "stapies")
        part = _fuzzy_in_items(exact, words_by_first.get(exact[0]))
    return part


def _find_part_in_others(skip_id, focus):
    """Search all visible diagrams other than skip_id, 3D models first: exact/partial before fuzzy."""
    exact = _slug(focus)
    if not exact:
        return None
    no_side = re.sub(r'^(left|right)-', '', exact)
    wanted_list = (exact,) if no_side == exact else (exact, no_side)
    visible, _, per_id, global_exact, sub_trigram, fuzzy_words, fuzzy_trigram, fuzzy_bigram = _diagram_index()

    # Pass 1: exact or substring match in model-first diagram order (matches legacy fuzzy=False pass).
    cand_ids = set()
    for wanted in wanted_list:
        for eid, _, _ in global_exact.get(wanted, ()):
            if eid != skip_id:
                cand_ids.add(eid)
    sub_diag_indices = None
    for wanted in wanted_list:
        if len(wanted) >= 3:
            sets = [sub_trigram.get(wanted[i:i + 3]) for i in range(len(wanted) - 2)]
            if all(sets):
                sets.sort(key=len)
                common = set(sets[0])
                for s in sets[1:]:
                    common &= s
                    if not common:
                        break
                if common:
                    sub_diag_indices = common if sub_diag_indices is None else (sub_diag_indices | common)
        else:
            sub_diag_indices = set(range(len(visible)))
            break
    if cand_ids or sub_diag_indices:
        indices = sorted(sub_diag_indices) if sub_diag_indices else []
        if cand_ids:
            idx_set = set(indices)
            for idx, d in enumerate(visible):
                if d['id'] in cand_ids and idx not in idx_set:
                    indices.append(idx)
            indices.sort()
        for d_idx in indices:
            d = visible[d_idx]
            if d['id'] == skip_id:
                continue
            exact_map, part_names, _ = per_id[d['id']]
            part = exact_map.get(exact) or (exact_map.get(no_side) if no_side != exact else None)
            if part is None:
                for wanted in wanted_list:
                    part = next((p for p, ns in part_names if any(wanted in n for n in ns)), None)
                    if part is not None:
                        break
            if part is not None:
                return d, part

    # Pass 2: fuzzy match via trigram/bigram inverted index grouped by first character.
    la = len(exact)
    min_lb = (3 * la + 6) // 7
    max_lb = (7 * la) // 3
    ch = exact[0]
    counts = collections.Counter()
    if la >= 7:
        for i in range(la - 2):
            for key in fuzzy_trigram.get((ch, exact[i:i + 3]), ()):
                counts[key] += 1
        min_hits = max(1, (la - 2) // 6)
    else:
        for i in range(la - 1):
            for key in fuzzy_bigram.get((ch, exact[i:i + 2]), ()):
                counts[key] += 1
        min_hits = 1
    by_diag = collections.defaultdict(list)
    for (d_idx, w_idx), c in counts.items():
        if c >= min_hits:
            by_diag[d_idx].append(w_idx)
    if not by_diag:
        return None
    matcher = difflib.SequenceMatcher()
    matcher.set_seq2(exact)
    for d_idx in sorted(by_diag):
        d, wlist = fuzzy_words[d_idx]
        if d['id'] == skip_id:
            continue
        best_r = 0.6
        best_p = None
        for w_idx in by_diag[d_idx]:
            w, p = wlist[w_idx]
            lb = len(w)
            if lb < min_lb or lb > max_lb:
                continue
            matcher.set_seq1(w)
            if matcher.quick_ratio() >= best_r:
                r = matcher.ratio()
                if r >= best_r and (best_p is None or r > best_r):
                    best_r = r
                    best_p = p
        if best_p is not None:
            return d, best_p
    return None


def diagram_result(block):
    by_id = _diagram_index()[1]
    entry = by_id.get(block['name'].strip())
    if entry is None:
        raise ValueError(f'BioEZ has no built-in diagram "{block["name"]}". Use one of the listed diagram names, or answer without it.')
    focus = block.get('focus') or ''
    part = _find_part(entry, focus) if focus else None
    if focus and part is None:
        # The chosen diagram lacks the structure (the coccyx in the skeleton, the eardrum in the eye): use another
        # diagram that has it, a 3D model first and a 2D drawing otherwise.
        found = _find_part_in_others(entry['id'], focus)
        if found:
            entry, part = found
    result = {'name': entry['id'], 'title': entry['title'], 'kind': entry['kind'], 'section': entry.get('section', ''), 'group': entry['group'], 'focus': '', 'focus_label': '', 'cut': block.get('cut') or '' if entry.get('sectionable') else ''}
    if part:
        result.update(focus=part['id'], focus_label=part['label'])
    elif focus:
        result['unrelated'] = True  # no diagram has it: leave it out rather than show the wrong anatomy
    return result


def _slug(text):
    return re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-')
