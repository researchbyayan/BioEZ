"""Draw BioEZ's original labelled diagrams of cell parts, viruses, protists, fungi and animals.

Writes any that are missing from frontend/src/diagrams/sections (delete one to redraw it) and adds the entries to shared/diagrams.json.
Run: .venv/bin/python scripts/build-section-diagrams.py && .venv/bin/python scripts/sync-diagram-parts.py
"""
import json
import random
from html import escape
from math import cos, pi, sin
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'frontend' / 'src' / 'diagrams' / 'sections'
CATALOG = ROOT / 'shared' / 'diagrams.json'
VIOLET, PINK, GREEN, TEAL, AMBER, ORANGE, BLUE, CYAN, RED, PURPLE, PALE, LINE = (
    '#a78bfa', '#f472b6', '#86efac', '#34d399', '#fbbf24', '#fb923c', '#60a5fa', '#67e8f9', '#f87171', '#c084fc', '#ddd6fe', '#ece6f2')
DARK = '#2a2140'


def n(v):
    return f'{v:.1f}'.rstrip('0').rstrip('.')


def look(fill, op, stroke, w):
    return f'fill="{fill}" fill-opacity="{op}" stroke="{stroke}" stroke-width="{w}" stroke-linejoin="round"'


def E(x, y, rx, ry=None, fill=VIOLET, op=.45, rot=0, stroke=LINE, w=1.2):
    turn = f' transform="rotate({n(rot)} {n(x)} {n(y)})"' if rot else ''
    return f'<ellipse cx="{n(x)}" cy="{n(y)}" rx="{n(rx)}" ry="{n(rx if ry is None else ry)}" {look(fill, op, stroke, w)}{turn}/>'


def P(d, fill=VIOLET, op=.45, stroke=LINE, w=1.2):
    return f'<path d="{d}" {look(fill, op, stroke, w)}/>'


def S(d, stroke=LINE, w=2, op=1):
    return f'<path d="{d}" fill="none" stroke="{stroke}" stroke-width="{w}" stroke-opacity="{op}" stroke-linecap="round" stroke-linejoin="round"/>'


def R(x, y, w, h, r=4, fill=VIOLET, op=.45):
    return f'<rect x="{n(x)}" y="{n(y)}" width="{n(w)}" height="{n(h)}" rx="{r}" {look(fill, op, LINE, 1.2)}/>'


def smooth(pts, closed=True):
    """A Catmull-Rom curve through the points."""
    c = len(pts)
    get = (lambda i: pts[i % c]) if closed else (lambda i: pts[max(0, min(c - 1, i))])
    d = f'M{n(pts[0][0])} {n(pts[0][1])}'
    for i in range(c if closed else c - 1):
        a, b, e, f = get(i - 1), get(i), get(i + 1), get(i + 2)
        d += f'C{n(b[0] + (e[0] - a[0]) / 6)} {n(b[1] + (e[1] - a[1]) / 6)} {n(e[0] - (f[0] - b[0]) / 6)} {n(e[1] - (f[1] - b[1]) / 6)} {n(e[0])} {n(e[1])}'
    return d + ('Z' if closed else '')


def ring(cx, cy, rx, ry, count, start=0):
    return [(cx + rx * cos(start + 2 * pi * i / count), cy + ry * sin(start + 2 * pi * i / count), start + 2 * pi * i / count) for i in range(count)]


def tube(pts, colour, w, closed=False):
    d = smooth(pts, closed)
    return S(d, LINE, w + 2.4, .75) + S(d, colour, w)


class Diagram:
    def __init__(self, id, section, title, organism, group, keywords):
        self.meta = dict(id=id, kind='section', group=group, section=section, title=title, keywords=keywords, organism=organism)
        self.parts, self.labels, self.extra = [], [], ''

    def part(self, id, label, info, shapes, at=None, side='r'):
        self.parts.append(f'<g id="part-{id}" class="part" data-label="{escape(label)}" data-info="{escape(info)}">{shapes}</g>')
        if at:
            self.labels.append((label, at, side))

    def svg(self):
        out = ''
        for side in 'lr':
            mine = sorted((t for t in self.labels if t[2] == side), key=lambda t: t[1][-1])  # (x, y) or (x, y, height of the label)
            ys = []
            for _, at, _ in mine:
                ys.append(max(at[-1], ys[-1] + 27 if ys else 28))
            over = max(0, ys[-1] - 612) if ys else 0
            for i in range(len(ys) - 1, -1, -1):
                ys[i] = min(ys[i], (612 if i == len(ys) - 1 else ys[i + 1] - 27)) if over else ys[i]
            for (text, (x, y, *_), _), ly in zip(mine, ys):
                size = ' font-size="13.5"' if len(text) > 25 else ''
                x0, tx, anchor = (210, 204, 'end') if side == 'l' else (690, 696, 'start')
                out += (f'<line x1="{x0}" y1="{n(ly)}" x2="{n(x)}" y2="{n(y)}" stroke="#cbbfd8" stroke-width="1"/><circle cx="{n(x)}" cy="{n(y)}" r="2.2" fill="#fff"/>'
                        f'<text x="{tx}" y="{n(ly + 5)}" text-anchor="{anchor}"{size}>{escape(text)}</text>')
        m = self.meta
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 640" data-title="{escape(m["title"])}" data-section="{m["section"]}">'
                + '\n'.join(self.parts) + f'\n<g class="labels" font-family="Inter, Helvetica, Arial, sans-serif" font-size="15" fill="#ece6f2">{self.extra}{out}</g></svg>\n')


ALL = []


def diagram(*args):
    d = Diagram(*args)
    ALL.append(d)
    return d


def membrane():
    d = diagram('cell-membrane', 'Structure', 'Cell Membrane (Fluid Mosaic Model)', 'Cells', 'Cell Structure', 'plasma membrane fluid mosaic model phospholipid bilayer transport protein channel cholesterol glycoprotein')
    gaps = [(318, 372), (468, 528)]
    xs = [x for x in range(232, 672, 17) if not any(a - 8 < x < b + 8 for a, b in gaps)]
    d.part('tails', 'Fatty acid tails', 'Hydrophobic tails that face inwards, away from water. They stop ions and polar molecules from crossing freely.',
           ''.join(S(f'M{x - 3} 288q-3 14 0 28M{x + 3} 288q3 14 0 28M{x - 3} 352q-3 -14 0 -28M{x + 3} 352q3 -14 0 -28', AMBER, 2) for x in xs), (232, 304), 'l')
    d.part('heads', 'Phosphate heads', 'Hydrophilic heads that face the water on both sides of the membrane.', ''.join(E(x, 280, 7.6, fill=BLUE, op=.75) + E(x, 360, 7.6, fill=BLUE, op=.75) for x in xs), (232, 360), 'l')
    d.part('cholesterol', 'Cholesterol', 'Sits between the phospholipids of animal cells and keeps the membrane from becoming too fluid or too stiff.',
           ''.join(R(x, y, 7, 24, 3.5, ORANGE, .95) for x, y in ((291, 292), (438, 324), (580, 292))), (584, 304))
    d.part('channel', 'Channel protein', 'A protein with a water-filled pore that lets particular ions through by facilitated diffusion.',
           P('M322 262Q318 320 322 378Q336 386 341 372Q333 320 341 268Q336 254 322 262Z', PINK, .8) + P('M368 262Q372 320 368 378Q354 386 349 372Q357 320 349 268Q354 254 368 262Z', PINK, .8), (328, 372), 'l')
    d.part('integral', 'Integral (carrier) protein', 'Spans the whole membrane. Carrier proteins change shape to move substances across, sometimes using ATP.',
           P('M472 270Q484 246 500 258Q520 246 526 272Q518 320 527 366Q514 392 498 380Q478 392 470 366Q480 320 472 270Z', PURPLE, .8), (510, 366))
    d.part('peripheral', 'Peripheral protein', 'Attached to one surface only. Many are enzymes or link the membrane to the cytoskeleton.', E(412, 384, 27, 15, TEAL, .8) + E(610, 384, 24, 14, TEAL, .8), (616, 386))
    chain = [(500, 248), (492, 228), (508, 210), (494, 192), (512, 174)]
    d.part('glycoprotein', 'Carbohydrate chain', 'Sugar chains attached to proteins (glycoproteins) act as markers for cell recognition and as receptors.',
           S('M' + 'L'.join(f'{x} {y}' for x, y in chain) + 'M508 210L526 200L536 184', GREEN, 2) + ''.join(E(x, y, 6.5, fill=GREEN, op=.9) for x, y in chain + [(526, 200), (536, 184)]), (536, 184))
    d.part('glycolipid', 'Glycolipid', 'A phospholipid with a sugar chain attached, also used in cell recognition.', S('M283 272L278 252L290 236L280 218', CYAN, 2) + ''.join(E(x, y, 6, fill=CYAN, op=.9) for x, y in ((278, 252), (290, 236), (280, 218))), (280, 218), 'l')
    d.extra = '<text x="450" y="120" text-anchor="middle" fill="#cbbfd8">Outside the cell</text><text x="450" y="452" text-anchor="middle" fill="#cbbfd8">Cytoplasm</text>'


def folded(x0, x1, top, bottom, count, depth, width=9):
    """The inner mitochondrial membrane: a rounded box with folds hanging from both sides."""
    r = (bottom - top) / 2
    step = (x1 - x0) / count
    d = f'M{n(x0)} {n(top)}'
    for i in range(count):
        c = x0 + step * (i + .5)
        d += f'L{n(c - width)} {n(top)}Q{n(c - width + 3)} {n(top + 4)} {n(c - width + 3)} {n(top + 12)}L{n(c - width + 3)} {n(top + depth)}Q{n(c)} {n(top + depth + 13)} {n(c + width - 3)} {n(top + depth)}L{n(c + width - 3)} {n(top + 12)}Q{n(c + width - 3)} {n(top + 4)} {n(c + width)} {n(top)}'
    d += f'L{n(x1)} {n(top)}A{n(r)} {n(r)} 0 0 1 {n(x1)} {n(bottom)}'
    for i in range(count - 1):
        c = x1 - step * (i + 1)
        d += f'L{n(c + width)} {n(bottom)}Q{n(c + width - 3)} {n(bottom - 4)} {n(c + width - 3)} {n(bottom - 12)}L{n(c + width - 3)} {n(bottom - depth)}Q{n(c)} {n(bottom - depth - 13)} {n(c - width + 3)} {n(bottom - depth)}L{n(c - width + 3)} {n(bottom - 12)}Q{n(c - width + 3)} {n(bottom - 4)} {n(c - width)} {n(bottom)}'
    return d + f'L{n(x0)} {n(bottom)}A{n(r)} {n(r)} 0 0 1 {n(x0)} {n(top)}Z'


def mitochondrion():
    d = diagram('ls-mitochondrion', 'L.S.', 'L.S. of a Mitochondrion', 'Cells', 'Organelles', 'mitochondria respiration cristae matrix ATP synthase krebs cycle organelle')
    capsule = lambda x0, x1, t, b: f'M{x0} {t}L{x1} {t}A{(b - t) / 2} {(b - t) / 2} 0 0 1 {x1} {b}L{x0} {b}A{(b - t) / 2} {(b - t) / 2} 0 0 1 {x0} {t}Z'
    d.part('outer-membrane', 'Outer membrane', 'A smooth membrane with porins that let small molecules through.', P(capsule(345, 555, 205, 435), PINK, .55, w=2.5), (345, 206), 'l')
    d.part('intermembrane-space', 'Intermembrane space', 'The narrow gap where protons build up, storing the energy used to make ATP.', P(capsule(345, 555, 214, 426), DARK, 1, 'none', 0), (590, 218))
    d.part('matrix', 'Matrix', 'The fluid inside, where the link reaction and the Krebs cycle take place.', P(folded(345, 555, 224, 416, 5, 112), ORANGE, .5, 'none', 0), (290, 352), 'l')
    d.part('inner-membrane', 'Inner membrane', 'Holds the electron transport chain. It is impermeable to protons, so they must return through ATP synthase.', S(folded(345, 555, 224, 416, 5, 112), AMBER, 4), (639, 285))
    folds = [345 + 42 * (i + .5) for i in range(5)]
    d.part('cristae', 'Cristae', 'Folds of the inner membrane that greatly increase the area for making ATP.', ''.join(R(x - 5, 222, 10, 118, 5, DARK, 1) for x in folds) + ''.join(R(555 - 42 * (i + 1) - 5, 300, 10, 118, 5, DARK, 1) for i in range(4)), (534, 260))
    low = [555 - 42 * (i + 1) for i in range(4)]
    d.part('atp-synthase', 'ATP synthase', 'Stalked particles on the inner membrane that make ATP as protons flow through them.',
           ''.join(S(f'M{x + s * 6} {y}l{s * 6} 0', CYAN, 2) + E(x + s * 14, y, 3.6, fill=CYAN, op=1, w=.6) for x in low for s in (-1, 1) for y in (364, 383, 402)), (443, 402), 'l')
    d.part('dna', 'Mitochondrial DNA', 'A small circular DNA molecule: mitochondria make some of their own proteins.', S(smooth([(288, 300), (300, 288), (314, 298), (326, 290), (322, 310), (306, 318), (292, 314)]), VIOLET, 3.5), (292, 302), 'l')
    random.seed(4)
    d.part('ribosomes', '70S ribosomes', 'Small ribosomes, like those of bacteria, that build mitochondrial proteins.', ''.join(E(x, y, 3.4, fill=GREEN, op=1, w=.5) for x, y in ((600, 330), (615, 312), (588, 372), (606, 360), (622, 340), (590, 300), (276, 338), (300, 380), (314, 352))), (606, 360))


def chloroplast():
    d = diagram('ls-chloroplast', 'L.S.', 'L.S. of a Chloroplast', 'Cells', 'Organelles', 'chloroplast photosynthesis thylakoid grana stroma light reaction calvin cycle organelle')
    d.part('outer-membrane', 'Outer membrane', 'The smooth outer boundary, permeable to small molecules.', E(450, 320, 226, 138, GREEN, .55, w=2.4), (288, 224), 'l')
    d.part('inner-membrane', 'Inner membrane', 'Controls what enters and leaves the stroma.', E(450, 320, 214, 127, TEAL, .8, w=2), (600, 230))
    d.part('stroma', 'Stroma', 'The fluid where the Calvin cycle uses ATP and NADPH to make sugar from carbon dioxide.', E(450, 320, 206, 119, '#14532d', 1, stroke='none', w=0), (560, 398))
    stacks = [(330, 288, 5), (412, 262, 7), (500, 268, 6), (578, 300, 5), (372, 366, 6), (462, 358, 7)]
    links = [((330, 306), (412, 306)), ((412, 288), (500, 288)), ((500, 308), (578, 308)), ((372, 384), (462, 384)), ((330, 318), (372, 372)), ((462, 372), (578, 332))]
    d.part('lamella', 'Stroma lamella', 'Membranes that connect the grana and share the light-harvesting work.', ''.join(S(f'M{a[0]} {a[1]}L{b[0]} {b[1]}', GREEN, 4) for a, b in links), (540, 308))
    d.part('granum', 'Granum', 'A stack of thylakoids, seen as a dark green spot under a light microscope.', ''.join(R(x - 27, y + i * 10, 54, 9, 4.5, '#4ade80', .85) for x, y, c in stacks for i in range(c)), (318, 303), 'l')
    d.part('thylakoid', 'Thylakoid', 'One flattened disc. Its membrane holds chlorophyll and carries out the light-dependent reactions.', ''.join(R(x - 27, y, 54, 9, 4.5, '#d9f99d', 1) for x, y, c in stacks), (412, 266), 'l')
    d.part('starch', 'Starch grain', 'Glucose made in photosynthesis, stored as starch.', E(545, 372, 30, 16, PALE, .9, -12) + E(300, 340, 17, 10, PALE, .9, 20), (556, 370))
    d.part('lipid', 'Lipid droplet (plastoglobule)', 'Stores lipids and pigments.', ''.join(E(x, y, 6, fill=AMBER, op=1, w=.8) for x, y in ((455, 236), (420, 418), (622, 330))), (455, 236))
    d.part('dna', 'Chloroplast DNA', 'Circular DNA that codes for some of the chloroplast’s own proteins.', S(smooth([(296, 372), (310, 366), (318, 378), (332, 380), (322, 394), (306, 388)]), PINK, 3), (306, 388), 'l')
    d.part('ribosomes', '70S ribosomes', 'Small ribosomes that make chloroplast proteins.', ''.join(E(x, y, 3, fill=CYAN, op=1, w=.4) for x, y in ((620, 296), (632, 314), (612, 352), (516, 414), (492, 224), (366, 246), (284, 312), (352, 408), (470, 428))), (516, 414))


def dna():
    d = diagram('dna-double-helix', 'Structure', 'DNA Double Helix', 'Cells', 'Genetic Material', 'dna structure double helix nucleotide base pair adenine thymine guanine cytosine backbone groove')
    # The minus sign makes the helix right-handed, as real B-DNA is: strands in front rise to the right.
    amp, top, bottom, period = -88, 40, 600, 280
    f = lambda y, s, shift: (450 + s * amp * sin(2 * pi * (y - top) / period + shift), y)
    a = [f(top + i * 10, 1, 0) for i in range(57)]
    b = [f(top + i * 10, 1, 2.3) for i in range(57)]
    pairs = [(top + 14 + i * 20, i) for i in range(28)]
    kinds = {'at': (AMBER, RED), 'gc': (TEAL, BLUE)}
    names = {'at': ('Adenine–thymine pair', 'Held together by two hydrogen bonds.'), 'gc': ('Guanine–cytosine pair', 'Held together by three hydrogen bonds, so it is harder to separate.')}
    order = 'at gc gc at at gc at gc at at gc gc at gc at gc at at gc at gc gc at gc at at gc at'.split()
    shapes = {'at': '', 'gc': ''}
    spots = {}
    for y, i in pairs:
        p, q = f(y, 1, 0), f(y, 1, 2.3)
        if abs(p[0] - q[0]) < 26:
            continue
        mid = (p[0] + q[0]) / 2
        one, two = kinds[order[i]] if i % 3 else kinds[order[i]][::-1]
        shapes[order[i]] += S(f'M{n(p[0])} {y}L{n(mid)} {y}', one, 7) + S(f'M{n(mid)} {y}L{n(q[0])} {y}', two, 7) + S(f'M{n(mid)} {y - 5}l0 10', '#1a1426', 2)
        spots.setdefault(order[i], []).append((mid, y))
    d.part('at', *names['at'], shapes['at'], (spots['at'][2][0] - 14, spots['at'][2][1]), 'l')
    d.part('gc', *names['gc'], shapes['gc'], (spots['gc'][5][0] - 14, spots['gc'][5][1]), 'l')
    cross = [i for i in range(1, 57) if (a[i][0] - b[i][0]) * (a[i - 1][0] - b[i - 1][0]) <= 0]
    clear = [i for i in range(2, 57, 4) if all(abs(i - c) > 2 for c in cross)]
    d.part('backbone-1', 'Sugar–phosphate backbone (5′ to 3′)', 'Alternating deoxyribose and phosphate. This strand runs from 5′ at the top to 3′ at the bottom.', S(smooth(a, False), LINE, 14, .8) + S(smooth(a, False), VIOLET, 11), None)
    d.part('backbone-2', 'Sugar–phosphate backbone (3′ to 5′)', 'The partner strand runs the opposite way: the strands are antiparallel.', S(smooth(b, False), LINE, 14, .8) + S(smooth(b, False), PINK, 11), None)
    # At every other crossing the first strand passes in front, so the two read as a helix.
    d.parts.append('<g pointer-events="none">' + ''.join(S(smooth(a[max(0, i - 3):i + 3], False), LINE, 14, .8) + S(smooth(a[max(0, i - 4):i + 4], False), VIOLET, 11) for i in cross[::2]) + '</g>')
    d.part('phosphate', 'Phosphate group', 'Gives DNA its negative charge and joins one sugar to the next.', ''.join(E(x, y, 4.2, fill='#fff', op=.95, w=.5) for x, y in [s[i] for s in (a, b) for i in clear]), a[6], 'l')
    d.labels += [('Backbone (5′ to 3′)', a[49], 'r'), ('Backbone (3′ to 5′)', b[14], 'r')]


def mitosis():
    d = diagram('mitosis-stages', 'Stages', 'Stages of Mitosis', 'Cells', 'Cell Division', 'mitosis cell cycle interphase prophase metaphase anaphase telophase cytokinesis chromosome spindle division')
    where = [(170, 170), (450, 170), (730, 170), (170, 460), (450, 460), (730, 460)]
    cell = lambda x, y, rx=108, ry=96: E(x, y, rx, ry, VIOLET, .2, w=2)
    def chromosome(x, y, c, s=1, rot=0):
        return f'<g transform="translate({n(x)} {n(y)}) rotate({rot}) scale({s})">' + S('M-8 -15Q-1 0 -8 15M8 -15Q1 0 8 15', c, 6.5) + E(0, 0, 3, fill='#fff', op=1, w=.5) + '</g>'
    def arm(x, y, c, s):
        return S(f'M{x} {y - 9}Q{x + s * 14} {y} {x} {y + 9}', c, 6.5)
    pole = lambda x, y: ''.join(S(f'M{x} {y}l{n(11 * cos(a))} {n(11 * sin(a))}', AMBER, 1.4) for a in [i * pi / 4 for i in range(8)]) + E(x, y, 4, fill=AMBER, op=1)
    fibres = lambda x, y, r=90: ''.join(S(f'M{x - r} {y}Q{x} {y + k} {x + r} {y}', AMBER, 1, .75) for k in (-120, -70, -25, 25, 70, 120))
    x, y = where[0]
    random.seed(2)
    squiggle = lambda cx, cy, r, c: S(smooth([(cx + random.uniform(-r, r), cy + random.uniform(-r, r)) for _ in range(9)], False), c, 2.2)
    d.part('interphase', 'Interphase', 'Not part of mitosis itself. The cell grows and copies its DNA, which is loosely spread through the nucleus.', cell(x, y) + E(x, y, 52, 48, PURPLE, .35) + squiggle(x, y, 31, BLUE) + squiggle(x, y, 31, PINK) + E(x + 18, y - 16, 10, fill=AMBER, op=.8))
    x, y = where[1]
    d.part('prophase', 'Prophase', 'Chromosomes condense and become visible as two joined chromatids. The nuclear envelope breaks down and the spindle forms.',
           cell(x, y) + f'<ellipse cx="{x}" cy="{y}" rx="58" ry="54" fill="{PURPLE}" fill-opacity=".2" stroke="{LINE}" stroke-width="1.4" stroke-dasharray="9 7"/>' + pole(x - 84, y) + pole(x + 84, y) + chromosome(x - 26, y - 16, BLUE, 1, 30) + chromosome(x + 20, y - 24, PINK, 1, -25) + chromosome(x - 14, y + 26, PINK, .8, 70) + chromosome(x + 28, y + 20, BLUE, .8, 10))
    x, y = where[2]
    d.part('metaphase', 'Metaphase', 'Chromosomes line up at the equator, each attached to spindle fibres from both poles.', cell(x, y) + fibres(x, y) + pole(x - 90, y) + pole(x + 90, y) + ''.join(chromosome(x, y + k, c, .85) for k, c in ((-54, BLUE), (-18, PINK), (18, BLUE), (54, PINK))))
    x, y = where[3]
    d.part('anaphase', 'Anaphase', 'The centromeres split and sister chromatids are pulled to opposite poles.', cell(x, y, 118, 90) + fibres(x, y, 100) + pole(x - 100, y) + pole(x + 100, y) + ''.join(arm(x + s * 50, y + k, c, s) for s in (-1, 1) for k, c in ((-39, BLUE), (-13, PINK), (13, BLUE), (39, PINK))))
    x, y = where[4]
    waist = lambda x, y, g: P(f'M{x} {y - g}C{x + 20} {y - 82} {x + 122} {y - 90} {x + 122} {y}C{x + 122} {y + 90} {x + 20} {y + 82} {x} {y + g}C{x - 20} {y + 82} {x - 122} {y + 90} {x - 122} {y}C{x - 122} {y - 90} {x - 20} {y - 82} {x} {y - g}Z', VIOLET, .2, w=2)
    d.part('telophase', 'Telophase', 'Chromosomes reach the poles and uncoil. A new nuclear envelope forms around each set.', waist(x, y, 46) + ''.join(E(x + s * 66, y, 36, 40, PURPLE, .35) + ''.join(arm(x + s * 66 + k, y + j, c, 1) for k, j, c in ((-14, -14, BLUE), (8, -10, PINK), (-10, 14, PINK), (10, 16, BLUE))) for s in (-1, 1)))
    x, y = where[5]
    d.part('cytokinesis', 'Cytokinesis', 'The cytoplasm divides, leaving two genetically identical daughter cells.', ''.join(E(x + s * 60, y, 58, 66, VIOLET, .2, w=2) + E(x + s * 60, y, 30, 29, PURPLE, .35) + squiggle(x + s * 60, y, 17, BLUE) + squiggle(x + s * 60, y, 17, PINK) for s in (-1, 1)))
    d.extra = ''.join(f'<text x="{x}" y="{y + 128}" text-anchor="middle" font-weight="600">{i + 1}. {t}</text>' for i, ((x, y), t) in enumerate(zip(where, ('Interphase', 'Prophase', 'Metaphase', 'Anaphase', 'Telophase', 'Cytokinesis'))))


def phage():
    d = diagram('virus-bacteriophage', 'Structure', 'Bacteriophage (T4)', 'Microbes', 'Viruses', 'bacteriophage phage virus T4 capsid tail fibre lytic cycle lysogenic bacteria')
    d.part('fibres', 'Tail fibres', 'Long, jointed legs that recognise and attach to receptors on the bacterium.', ''.join(tube_line([(450 + s * 16, 470), (450 + s * a, 400), (450 + s * b, 556)], CYAN, 5) for s in (-1, 1) for a, b in ((70, 104), (112, 168), (150, 206))), (264, 500), 'l')
    d.part('capsid', 'Capsid (head)', 'A protein shell, shaped like a stretched icosahedron, that protects the DNA.', P('M450 48L528 94L528 204L450 252L372 204L372 94Z', VIOLET, .45, w=2.5) + S('M372 94L450 132L528 94M450 132L450 48M372 204L450 172L528 204M450 172L450 252M372 94L372 204M450 132L372 204M450 132L528 204M450 132L450 172', LINE, 1, .55), (384, 100), 'l')
    d.part('dna', 'Double-stranded DNA', 'The viral genome. It is injected into the bacterium while the capsid stays outside.', S(smooth([(400, 116), (496, 108), (404, 134), (500, 140), (398, 158), (502, 168), (402, 184), (494, 196), (420, 208), (450, 228)], False), PINK, 4), (496, 140))
    d.part('collar', 'Collar', 'Joins the head to the tail.', R(424, 252, 52, 11, 4, AMBER, .9), (470, 257))
    d.part('core', 'Tail tube (core)', 'The hollow tube through which DNA passes into the host cell.', R(442, 263, 16, 190, 3, PALE, .9), (450, 272), 'l')
    d.part('sheath', 'Contractile sheath', 'Contracts like a spring and drives the tail tube through the cell wall.', ''.join(R(428, 280 + i * 15.5, 12, 13.5, 3, TEAL, .85) + R(460, 280 + i * 15.5, 12, 13.5, 3, TEAL, .85) for i in range(11)), (468, 350))
    d.part('baseplate', 'Base plate', 'The hexagonal plate that controls attachment and injection.', P('M412 452L488 452L500 466L488 480L412 480L400 466Z', ORANGE, .85), (494, 466))
    d.part('pins', 'Tail pins', 'Short spikes that lock the virus onto the surface.', ''.join(P(f'M{x - 5} 480L{x + 5} 480L{x} 502Z', RED, .9) for x in (414, 432, 450, 468, 486)), (486, 494))


def tube_line(pts, colour, w):
    d = 'M' + 'L'.join(f'{n(x)} {n(y)}' for x, y in pts)
    return S(d, LINE, w + 2.4, .75) + S(d, colour, w)


def hiv():
    d = diagram('virus-hiv', 'Structure', 'Retrovirus (HIV)', 'Microbes', 'Viruses', 'HIV AIDS retrovirus virus RNA reverse transcriptase envelope gp120 gp41 capsid')
    c = (450, 320)
    spikes = ring(*c, 1, 1, 16, .12)
    at = lambda r, a: (c[0] + r * cos(a), c[1] + r * sin(a))
    d.part('gp41', 'gp41', 'The stem that anchors gp120 and fuses the virus with the host membrane.', ''.join(S(f'M{n(at(184, a)[0])} {n(at(184, a)[1])}L{n(at(216, a)[0])} {n(at(216, a)[1])}', AMBER, 6) for _, _, a in spikes), at(207, spikes[1][2]))
    d.part('gp120', 'gp120', 'The outer knob that binds CD4 on helper T cells.', ''.join(E(*at(222, a), 13, 10, ORANGE, .95, a * 180 / pi + 90) for _, _, a in spikes), at(224, spikes[14][2]))
    d.part('envelope', 'Lipid envelope', 'A membrane taken from the host cell as the virus buds out.', E(*c, 194, fill=PURPLE, op=.55, w=2), at(188, 3.7), 'l')
    d.part('matrix', 'Matrix protein (p17)', 'Lines the inside of the envelope and holds its shape.', E(*c, 180, fill=BLUE, op=.7), at(174, 3.2), 'l')
    d.parts.append('<g pointer-events="none">' + E(*c, 166, fill=DARK, op=1) + '</g>')
    d.part('capsid', 'Capsid (p24)', 'A cone-shaped protein core around the RNA and enzymes.', P(smooth([(392, 208), (450, 188), (510, 208), (520, 270), (494, 370), (474, 440), (450, 456), (426, 440), (406, 370), (380, 270)]), TEAL, .4, w=3), (404, 370), 'l')
    d.part('rna', 'Viral RNA (two copies)', 'The single-stranded genome. It is copied into DNA and inserted into the host’s chromosomes.', ''.join(S(smooth([(430 + k, 226), (446 + k, 252), (424 + k, 280), (444 + k, 310), (428 + k, 340), (440 + k, 372), (436 + k * .8, 400)], False), PINK, 4) for k in (0, 34)), (478, 310))
    d.part('rt', 'Reverse transcriptase', 'Copies the viral RNA into DNA. It is the target of many HIV drugs.', E(410, 262, 9, fill=RED, op=1) + E(492, 262, 9, fill=RED, op=1) + E(452, 330, 9, fill=RED, op=1), (496, 262))
    d.part('protease', 'Protease and integrase', 'Protease cuts viral proteins to size; integrase inserts viral DNA into the host genome.', ''.join(E(x, y, 7, fill=GREEN, op=1) for x, y in ((404, 226), (500, 226), (412, 314), (488, 318), (454, 426))), (500, 226))


def slipper(cx, cy, length, width, scale=1):
    pts = [(-1, 0), (-.86, -.62), (-.5, -.95), (0, -1), (.45, -.82), (.82, -.5), (1, 0), (.85, .5), (.45, .86), (0, 1), (-.5, .95), (-.86, .6)]
    return [(cx + x * length * scale, cy + y * width * scale) for x, y in pts]


def paramecium():
    d = diagram('protist-paramecium', 'Structure', 'Paramecium', 'Microbes', 'Protists', 'paramecium protist ciliate cilia contractile vacuole macronucleus micronucleus oral groove unicellular protozoa')
    outline = slipper(450, 320, 218, 92)
    hairs = ''
    for i in range(96):
        a = 2 * pi * i / 96
        k = i / 96 * 12
        p, q, f = outline[int(k) % 12], outline[(int(k) + 1) % 12], k % 1
        x, y = p[0] + (q[0] - p[0]) * f, p[1] + (q[1] - p[1]) * f
        dx, dy = (x - 450) / 218, (y - 320) / 92
        m = (dx * dx * .3 + dy * dy) ** .5 or 1
        hairs += f'M{n(x - 2 * dx)} {n(y - 2 * dy)}q{n(9 * dx * .5 + 3)} {n(9 * dy / m)} {n(18 * dx * .5 + 1)} {n(18 * dy / m)}'
    d.part('cilia', 'Cilia', 'Thousands of short hairs that beat in waves to move the cell and sweep in food.', S(hairs, CYAN, 1.6), (560, 226))
    d.part('pellicle', 'Pellicle', 'A firm but flexible covering that keeps the slipper shape.', P(smooth(outline), VIOLET, .5, w=3), (258, 274), 'l')
    d.part('cytoplasm', 'Cytoplasm', 'Streams around the cell, carrying food vacuoles as they are digested.', P(smooth(slipper(450, 320, 218, 92, .94)), '#3b2f5e', .95, 'none', 0), (600, 352))
    d.part('oral-groove', 'Oral groove', 'A ciliated channel that directs food towards the mouth.', P('M352 412Q372 372 420 358Q452 352 462 366Q438 372 420 388Q404 404 402 415Z', AMBER, .65), (380, 396), 'l')
    d.part('cytostome', 'Cytostome (cell mouth)', 'Where food enters and is packed into a food vacuole.', E(464, 362, 9, fill=ORANGE, op=1), (464, 362))
    d.part('macronucleus', 'Macronucleus', 'The large nucleus that controls everyday activities.', E(440, 306, 48, 27, PURPLE, .85, -12), (424, 292, 236), 'l')
    d.part('micronucleus', 'Micronucleus', 'The small nucleus used in sexual reproduction (conjugation).', E(486, 326, 12, fill=PINK, op=1), (490, 326))
    star = lambda x, y: ''.join(S(f'M{n(x + 15 * cos(a))} {n(y + 15 * sin(a))}L{n(x + 31 * cos(a))} {n(y + 31 * sin(a))}', BLUE, 3.4) for a in [i * pi / 4 for i in range(8)]) + E(x, y, 13, fill=BLUE, op=.85)
    d.part('contractile-vacuole', 'Contractile vacuole', 'Collects extra water through radiating canals and pumps it out.', star(326, 306) + star(572, 300), (326, 306), 'l')
    d.part('food-vacuole', 'Food vacuole', 'A bubble in which bacteria are digested.', ''.join(E(x, y, r, fill=GREEN, op=.7) for x, y, r in ((508, 372, 13), (540, 350, 11), (390, 262, 12), (510, 272, 12), (446, 258, 9))), (508, 374))
    d.part('anal-pore', 'Anal pore (cytoproct)', 'Where undigested waste leaves the cell.', E(562, 390, 7, 5, RED, 1, -20), (562, 391))


def amoeba():
    d = diagram('protist-amoeba', 'Structure', 'Amoeba', 'Microbes', 'Protists', 'amoeba protist pseudopodia phagocytosis contractile vacuole unicellular protozoa')
    outer = [(250, 300), (292, 268), (352, 262), (372, 208), (394, 138), (430, 134), (444, 196), (476, 232), (532, 206), (590, 158), (622, 182), (596, 240), (578, 290), (628, 330), (660, 372), (636, 402), (570, 386), (532, 418), (526, 482), (490, 506), (462, 470), (432, 420), (360, 430), (300, 462), (268, 440), (300, 392), (300, 348), (258, 332)]
    inside = [(450 + (x - 450) * .9, 320 + (y - 320) * .9) for x, y in outer]
    d.part('membrane', 'Plasma membrane', 'A thin, flexible boundary with no fixed shape.', P(smooth(outer), VIOLET, .5, w=3), (300, 370), 'l')
    d.part('ectoplasm', 'Ectoplasm', 'The clear, stiffer outer layer of cytoplasm.', P(smooth([(450 + (x - 450) * .97, 320 + (y - 320) * .97) for x, y in outer]), CYAN, .28, 'none', 0), (592, 248))
    d.part('endoplasm', 'Endoplasm', 'The grainy, flowing inner cytoplasm that streams into a growing pseudopodium.', P(smooth(inside), '#4a3a78', .9, 'none', 0) + ''.join(E(x, y, 2, fill=PALE, op=.8, w=0) for x, y in ((340, 330), (360, 380), (410, 390), (470, 400), (520, 250), (404, 230), (420, 180), (560, 350), (600, 362), (500, 450), (330, 300), (560, 220), (440, 290), (480, 300))), (500, 440))
    d.part('pseudopodium', 'Pseudopodium', 'A temporary “false foot” used for crawling and for surrounding food.', P(smooth([(384, 214), (398, 146), (426, 142), (436, 200), (412, 222)]), PINK, .35, 'none', 0) + P(smooth([(560, 206), (594, 168), (612, 184), (588, 232)]), PINK, .35, 'none', 0), (412, 152), 'l')
    d.part('nucleus', 'Nucleus', 'Controls the cell and divides before binary fission.', E(420, 326, 38, 33, PURPLE, .9) + E(424, 322, 12, fill=PINK, op=.9), (394, 322), 'l')
    d.part('contractile-vacuole', 'Contractile vacuole', 'Collects extra water and bursts at the surface to remove it.', E(528, 330, 27, fill=BLUE, op=.75), (540, 330))
    d.part('food-vacuole', 'Food vacuole', 'Food taken in by phagocytosis, being digested by enzymes.', ''.join(E(x, y, 17, 15, GREEN, .5) + E(x - 3, y, 6, fill=TEAL, op=1) for x, y in ((480, 266), (356, 346), (478, 372))), (484, 260))


def euglena():
    d = diagram('protist-euglena', 'Structure', 'Euglena', 'Microbes', 'Protists', 'euglena protist flagellum eyespot stigma chloroplast paramylon mixotroph unicellular')
    body = [(442, 170), (478, 172), (520, 226), (536, 310), (522, 400), (490, 480), (458, 572), (448, 572), (412, 480), (382, 400), (370, 310), (388, 226)]
    d.part('flagellum', 'Flagellum', 'A long whip that pulls the cell through water.', tube([(464, 226), (462, 170), (488, 122), (452, 80), (494, 34)], CYAN, 4), (470, 98))
    d.part('pellicle', 'Pellicle', 'Flexible protein strips under the membrane that let the cell change shape.', P(smooth(body), VIOLET, .5, w=3), (384, 400), 'l')
    d.part('cytoplasm', 'Cytoplasm', 'Holds the organelles.', P(smooth([(452 + (x - 452) * .92, 360 + (y - 360) * .95) for x, y in body]), '#33284f', .95, 'none', 0), (456, 530))
    d.part('reservoir', 'Reservoir', 'A flask-shaped pocket from which the flagellum emerges.', P('M456 178Q452 204 440 222Q436 250 464 252Q490 250 486 222Q472 204 470 178Z', PALE, .5), (482, 236))
    d.part('stigma', 'Eyespot (stigma)', 'A red pigment spot that helps the cell swim towards light.', E(432, 212, 10, 8, RED, 1), (430, 212), 'l')
    d.part('contractile-vacuole', 'Contractile vacuole', 'Pumps out extra water through the reservoir.', E(418, 252, 16, fill=BLUE, op=.85), (414, 252), 'l')
    d.part('chloroplast', 'Chloroplast', 'Makes food by photosynthesis when there is light.', ''.join(E(x, y, 25, 11, '#4ade80', .8, r) for x, y, r in ((502, 280, 60), (400, 300, -70), (504, 340, 80), (404, 372, 80), (492, 410, -70), (430, 430, 60), (470, 470, -60), (440, 296, 20))), (506, 344))
    d.part('nucleus', 'Nucleus', 'Contains the DNA and a clear nucleolus.', E(454, 366, 28, 30, PURPLE, .95) + E(454, 366, 10, fill=PINK, op=1), (438, 362), 'l')
    d.part('paramylon', 'Paramylon granule', 'Stored carbohydrate, similar to starch.', ''.join(E(x, y, 9, 6, AMBER, .95, r) for x, y, r in ((470, 312, 20), (424, 336, -30), (476, 434, 40), (452, 502, 0), (444, 460, 10))), (452, 502), 'l')


def yeast():
    d = diagram('fungus-yeast', 'Structure', 'Budding Yeast Cell', 'Fungi', 'Fungi', 'yeast saccharomyces fungus budding asexual reproduction fermentation unicellular')
    mother = lambda k: E(410, 350, 170 - k, 150 - k, VIOLET, .5)
    d.part('wall', 'Cell wall (chitin and glucan)', 'A tough outer wall. Fungal walls contain chitin, not cellulose.', P('M556 262A170 150 0 1 0 578 332C584 318 596 316 606 312A72 72 0 1 0 540 236C548 248 552 254 556 262Z', AMBER, .5, w=3), (272, 262), 'l')
    d.part('membrane', 'Plasma membrane', 'Controls what enters and leaves the cell.', P('M546 270A158 138 0 1 0 566 332C574 312 590 306 602 301A61 61 0 1 0 550 238C552 252 550 260 546 270Z', PINK, .7), (300, 440), 'l')
    d.part('cytoplasm', 'Cytoplasm', 'Where glycolysis and fermentation take place.', P('M536 274A150 130 0 1 0 556 334C566 306 588 298 600 294A54 54 0 1 0 556 240C558 254 548 262 536 274Z', '#33284f', 1, 'none', 0), (420, 470))
    d.part('bud', 'Bud', 'A new cell growing from the parent. It receives its own nucleus, then separates.', E(601, 242, 50, 48, PURPLE, .35, stroke='none', w=0), (624, 220))
    d.part('vacuole', 'Vacuole', 'Stores water, ions and nutrients and breaks down waste.', E(352, 374, 66, 58, BLUE, .5), (330, 384), 'l')
    d.part('nucleus', 'Nucleus', 'Holds the chromosomes; it divides into the bud.', E(474, 330, 42, 36, PURPLE, .95, -20) + E(484, 324, 13, fill=PINK, op=1), (490, 344))
    d.part('mitochondrion', 'Mitochondrion', 'Carries out aerobic respiration when oxygen is available.', ''.join(E(x, y, 23, 10, ORANGE, .9, r) + S(f'M{x - 10} {y}l4 -4l5 8l5 -8l5 6', '#5b2b0d', 1.3) for x, y, r in ((392, 268, -10), (456, 432, 15), (590, 262, 0))), (460, 434))
    d.part('storage', 'Glycogen and lipid granules', 'Energy stores.', ''.join(E(x, y, 6, fill=AMBER, op=1, w=.6) for x, y in ((440, 276), (428, 396), (506, 386), (516, 404), (330, 290), (446, 384))), (512, 394))
    d.part('bud-scar', 'Bud scar', 'A ring of chitin left where an earlier bud separated.', E(262, 316, 8, 25, RED, .9, 10), (260, 318), 'l')


def mushroom():
    d = diagram('fungus-mushroom', 'Structure', 'Mushroom (Basidiomycete Fruiting Body)', 'Fungi', 'Fungi', 'mushroom agaricus basidiomycete fungus gills cap stipe mycelium hyphae spores')
    d.part('mycelium', 'Mycelium (hyphae)', 'The feeding body of the fungus: a network of threads that digests food outside its cells and absorbs it.',
           ''.join(S(smooth([(450 + random.Random(i).uniform(-16, 16), 520)] + [(450 + (random.Random(i * 7 + k).uniform(-1, 1) * 34 + (i - 7) * 22) * k / 2, 520 + k * 22) for k in range(1, 5)], False), PALE, 1.6, .9) for i in range(15)), (560, 580))
    d.part('stipe', 'Stipe (stalk)', 'Lifts the cap so spores can be carried away by air.', P('M424 250Q430 380 414 500Q450 520 486 500Q470 380 476 250Z', PALE, .55, w=2) + S('M440 262Q444 390 434 498M460 262Q456 390 466 498', LINE, 1, .5), (470, 420))
    d.part('volva', 'Volva', 'The cup left at the base when the young mushroom breaks out of its veil. Not every species has one.', P('M394 470Q396 530 450 534Q504 530 506 470Q490 492 478 486Q450 506 422 486Q410 492 394 470Z', AMBER, .6), (404, 500), 'l')
    d.part('gills', 'Gills (lamellae)', 'Thin plates covered with basidia, the cells that make spores.', P('M276 246Q450 292 624 246Q560 226 450 226Q340 226 276 246Z', ORANGE, .6) + ''.join(S(f'M{450 + k * 7} {n(230)}Q{450 + k * 13} {n(244)} {450 + k * 16.4} {n(268 - (k / 10) ** 2 * 18)}', '#7c2d12', 1.5) for k in range(-10, 11)), (332, 252), 'l')
    d.part('cap', 'Cap (pileus)', 'Protects the gills.', P('M262 244Q268 92 450 84Q632 92 638 244Q620 254 600 246Q450 214 300 246Q280 254 262 244Z', RED, .65, w=2.4), (320, 156), 'l')
    d.part('scales', 'Scales', 'Remains of the veil that once covered the whole mushroom.', ''.join(E(x, y, a, a * .65, '#fff7ed', .95) for x, y, a in ((370, 142, 15), (450, 116, 17), (532, 146, 14), (412, 190, 12), (490, 184, 14), (330, 200, 11), (576, 200, 12))), (534, 144))
    d.part('ring', 'Ring (annulus)', 'What is left of the veil that covered the young gills.', P('M416 316Q450 334 484 316L498 340Q450 366 402 340Z', PINK, .75), (490, 336))
    d.part('spores', 'Basidiospores', 'Spores shed from the gills, each able to grow into a new mycelium.', ''.join(E(x, y, 2.6, fill=AMBER, op=1, w=0) for x, y in ((330, 290), (352, 312), (310, 326), (372, 286), (346, 350), (548, 288), (570, 312), (590, 336), (536, 326), (560, 356), (606, 300), (326, 372), (584, 380))), (590, 336))


def rhizopus():
    d = diagram('fungus-rhizopus', 'Structure', 'Bread Mould (Rhizopus)', 'Fungi', 'Fungi', 'rhizopus bread mould mold fungus sporangium stolon rhizoid hyphae spores zygomycete')
    roots = lambda x: ''.join(tube(p, TEAL, 3.4) for p in ([(x, 462), (x - 22, 500), (x - 48, 546)], [(x, 462), (x - 6, 516), (x - 12, 572)], [(x, 462), (x + 20, 506), (x + 26, 560)], [(x, 462), (x + 34, 496), (x + 62, 536)], [(x - 17, 492), (x - 34, 500), (x - 62, 512)]))
    d.part('rhizoids', 'Rhizoids', 'Root-like hyphae that anchor the mould, release enzymes and absorb food.', roots(330) + roots(570), (283, 544), 'l')
    d.part('stolon', 'Stolon', 'A horizontal hypha that spreads across the food and starts new colonies.', tube([(226, 446), (270, 436), (330, 462), (396, 424), (450, 412), (508, 426), (570, 462), (630, 434), (676, 446)], PURPLE, 9), (450, 412))
    heads = [(330, 200, 330), (272, 250, 326), (392, 256, 334), (570, 178, 570), (632, 244, 575), (510, 250, 566)]
    d.part('sporangiophore', 'Sporangiophore', 'An upright hypha that holds the sporangium in the air.', ''.join(tube([(b, 460), (b + (x - b) * .55, 380), (x, y + 10)], VIOLET, 7) for x, y, b in heads), (330, 330), 'l')
    d.part('sporangium', 'Sporangium', 'The case in which spores form. It turns black when ripe, giving bread mould its colour.', ''.join(E(x, y, 34, fill=BLUE, op=.45, w=2) for x, y, _ in heads), (544, 160))
    d.part('columella', 'Columella', 'The dome at the tip of the stalk, inside the sporangium.', ''.join(P(f'M{x - 14} {y + 31}Q{x - 17} {y + 4} {x} {y + 2}Q{x + 17} {y + 4} {x + 14} {y + 31}Z', PINK, .9) for x, y, _ in heads), (634, 256))
    dots = ''
    for x, y, _ in heads:
        for px, py, _a in ring(x, y, 25, 25, 15):
            if py < y + 16:
                dots += E(px, py, 3.2, fill=AMBER, op=1, w=.4)
        for px, py, _a in ring(x, y - 3, 17, 14, 9, .3):
            if py < y - 2:
                dots += E(px, py, 3.2, fill=AMBER, op=1, w=.4)
    d.part('spores', 'Spores (sporangiospores)', 'Light, dry spores released into the air when the sporangium bursts.', dots + ''.join(E(x, y, 3.2, fill=AMBER, op=1, w=.4) for x, y in ((430, 150), (452, 120), (470, 164), (440, 192), (486, 130), (410, 110))), (330, 182), 'l')


def hydra():
    d = diagram('animal-hydra', 'L.S.', 'L.S. of Hydra', 'Animals', 'Invertebrates', 'hydra cnidarian coelenterate tentacle nematocyst gastrovascular cavity bud asexual diploblastic invertebrate')
    tent = [[(410, 196), (362, 160), (312, 168), (268, 128), (240, 144)], [(424, 184), (396, 128), (352, 92), (340, 44)], [(476, 184), (506, 128), (548, 96), (562, 46)], [(490, 196), (538, 162), (590, 172), (632, 130), (660, 146)]]
    d.part('tentacle', 'Tentacle', 'Catches prey and passes it to the mouth.', ''.join(tube(t, PINK, 15) for t in tent), (300, 162), 'l')
    d.part('cnidocytes', 'Cnidocytes (stinging cells)', 'Fire tiny harpoons called nematocysts that paralyse prey.', ''.join(E(x, y, 4, fill=AMBER, op=1, w=.6) for t in tent for x, y in [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in zip(t, t[1:])]), (570, 169))
    d.part('epidermis', 'Epidermis', 'The outer cell layer, with muscle, nerve and stinging cells.', P('M398 200Q420 172 450 168Q480 172 502 200Q514 300 506 420Q500 500 484 552Q450 566 416 552Q400 500 394 420Q386 300 398 200Z', BLUE, .7, w=2), (400, 470), 'l')
    d.part('mesoglea', 'Mesoglea', 'A thin jelly between the two cell layers. It has no cells of its own.', P('M410 208Q428 184 450 180Q472 184 490 208Q501 300 493 420Q487 492 474 536Q450 546 426 536Q413 492 407 420Q399 300 410 208Z', '#fef3c7', .95, 'none', 0), (407, 400), 'l')
    d.part('gastrodermis', 'Gastrodermis', 'The inner layer, which releases enzymes and absorbs food.', P('M414 210Q430 189 450 185Q470 189 486 210Q497 300 489 420Q483 490 471 531Q450 540 429 531Q417 490 411 420Q403 300 414 210Z', ORANGE, .85, 'none', 0), (482, 440))
    d.part('cavity', 'Gastrovascular cavity', 'The single digestive space. Food enters and waste leaves through the same opening.', P('M443 170L457 170Q458 200 468 224Q479 310 472 420Q466 480 458 512Q450 518 442 512Q434 480 428 420Q421 310 432 224Q442 200 443 170Z', '#1d1630', 1), (450, 350))
    d.part('mouth', 'Mouth', 'The only opening of the digestive cavity.', E(450, 170, 10, 5, RED, 1), (456, 170))
    d.part('hypostome', 'Hypostome', 'The cone that carries the mouth, ringed by tentacles.', P('M418 190Q432 172 440 171L442 190Z', GREEN, .9) + P('M482 190Q468 172 460 171L458 190Z', GREEN, .9), (428, 184), 'l')
    d.part('bud', 'Bud', 'A new hydra growing by asexual reproduction. It drops off when mature.', ''.join(tube(t, PINK, 6) for t in ([(590, 286), (602, 262), (592, 240)], [(604, 292), (628, 276), (640, 252)], [(612, 302), (640, 302), (660, 288)])) + P('M500 380Q536 368 574 300Q592 276 610 290Q624 304 604 326Q566 384 502 420Z', BLUE, .7, w=2) + P('M500 392Q540 376 584 312Q592 304 598 312Q560 374 501 406Z', '#1d1630', 1), (560, 356))
    d.part('testis', 'Testis', 'Makes sperm. Many hydra form testes near the top and an ovary lower down.', P('M397 262Q372 270 394 288Z', CYAN, .95) + P('M394 306Q370 316 394 332Z', CYAN, .95), (384, 272), 'l')
    d.part('ovary', 'Ovary', 'Makes an egg, usually in the lower part of the body.', P('M501 458Q532 474 494 500Z', PURPLE, .95), (510, 476))
    d.part('basal-disc', 'Basal disc', 'Sticky base that holds the animal to a surface.', P('M412 550Q450 566 488 550Q496 566 486 572Q450 584 414 572Q404 566 412 550Z', TEAL, .9), (474, 570))


def earthworm():
    d = diagram('ts-earthworm', 'T.S.', 'T.S. of an Earthworm', 'Animals', 'Invertebrates', 'earthworm annelid transverse section typhlosole coelom nephridium setae muscle invertebrate')
    c = (450, 320)
    d.part('cuticle', 'Cuticle', 'A thin, moist covering through which gases are exchanged.', E(*c, 212, 206, PALE, .85), (290, 184), 'l')
    d.part('epidermis', 'Epidermis', 'Makes mucus that keeps the skin moist for breathing.', E(*c, 207, 201, PINK, 1) + ''.join(S(f'M{n(450 + 192 * cos(a))} {n(320 + 186 * sin(a))}L{n(450 + 206 * cos(a))} {n(320 + 200 * sin(a))}', '#831843', .9) for a in [i * pi / 60 for i in range(120)]), (252, 290), 'l')
    d.part('circular-muscle', 'Circular muscle', 'Contracts to make the worm long and thin.', E(*c, 191, 185, ORANGE, 1) + S('M' + 'M'.join(f'{n(450 + 184 * cos(a))} {n(320 + 178 * sin(a))}A184 178 0 0 1 {n(450 + 184 * cos(a + .2))} {n(320 + 178 * sin(a + .2))}' for a in [i * pi / 14 for i in range(28)]), '#7c2d12', 1.2), (620, 250))
    d.part('coelom', 'Coelom', 'The fluid-filled body cavity. The fluid acts as a skeleton for the muscles to push against.', E(*c, 177, 171, '#241b3a', 1), (560, 350))
    blocks = ''
    for a0, a1 in ((-1.42, -.62), (-.5, .42), (.56, 1.38), (1.76, 2.58), (2.72, 3.64), (3.76, 4.56)):
        pts = [(450 + 175 * cos(a0 + (a1 - a0) * t / 12), 320 + 169 * sin(a0 + (a1 - a0) * t / 12)) for t in range(13)]
        inner = [(450 + 136 * cos(a1 - (a1 - a0) * t / 12), 320 + 130 * sin(a1 - (a1 - a0) * t / 12)) for t in range(13)]
        blocks += P('M' + 'L'.join(f'{n(x)} {n(y)}' for x, y in pts + inner) + 'Z', RED, .75) + S(''.join(f'M{n(pts[t][0])} {n(pts[t][1])}L{n(inner[12 - t][0])} {n(inner[12 - t][1])}' for t in range(1, 12)), '#450a0a', 1)
    d.part('longitudinal-muscle', 'Longitudinal muscle', 'Contracts to make the worm short and fat.', blocks, (600, 312))
    d.part('intestine', 'Intestine wall', 'Digests food and absorbs nutrients.', E(450, 312, 82, 78, AMBER, .75, w=2), (374, 336), 'l')
    d.part('lumen', 'Intestine lumen', 'Holds soil and food as they pass through.', E(450, 314, 69, 65, '#3f2d12', 1), (420, 352), 'l')
    d.part('typhlosole', 'Typhlosole', 'An infolding that increases the area for absorption.', P('M430 252Q434 280 424 304Q428 336 450 338Q472 336 476 304Q466 280 470 252Q450 246 430 252Z', AMBER, .95), (462, 306))
    d.part('dorsal-vessel', 'Dorsal blood vessel', 'Carries blood forwards. It contracts, so it helps pump the blood.', E(450, 218, 15, 13, RED, 1), (456, 214))
    d.part('ventral-vessel', 'Ventral blood vessel', 'Carries blood backwards along the body.', E(450, 412, 12, 10, BLUE, 1), (444, 412), 'l')
    d.part('nerve-cord', 'Ventral nerve cord', 'The main nerve, running along the underside.', E(450, 450, 19, 12, GREEN, 1) + E(443, 449, 4, fill='#14532d', op=1, w=0) + E(457, 449, 4, fill='#14532d', op=1, w=0), (464, 452))
    d.part('nephridium', 'Nephridium', 'Removes nitrogen-containing waste, like a simple kidney.', ''.join(tube([(450 + s * 96, 346), (450 + s * 112, 372), (450 + s * 92, 392), (450 + s * 114, 408), (450 + s * 98, 424)], CYAN, 5) for s in (-1, 1)), (354, 392), 'l')
    d.part('setae', 'Setae', 'Bristles that grip the soil.', ''.join(S(f'M{n(450 + 168 * cos(a))} {n(320 + 162 * sin(a))}L{n(450 + 224 * cos(a))} {n(320 + 218 * sin(a))}', '#fde68a', 4.5) for a in (.43, .55, 1.4 - .02, 1.5, pi - .43, pi - .55, pi - 1.38, pi - 1.5)), (450 + 218 * cos(.43), 320 + 212 * sin(.43)))


def insect():
    d = diagram('animal-insect', 'External', 'External Anatomy of an Insect (Grasshopper)', 'Animals', 'Invertebrates', 'grasshopper insect arthropod exoskeleton head thorax abdomen antenna compound eye wing leg spiracle')
    leg = lambda pts, w=7: tube_line(pts, TEAL, w)
    d.part('abdomen', 'Abdomen', 'Holds the digestive and reproductive organs. It is divided into segments.', P('M414 298Q520 296 622 322Q650 334 646 348Q560 388 414 384Z', GREEN, .7, w=2) + S(''.join(f'M{x} {n(299 + (x - 414) * .09)}Q{x + 7} 340 {x} {n(384 - (x - 414) * .115)}' for x in range(440, 636, 26)), '#14532d', 1.6), (622, 350))
    d.part('spiracles', 'Spiracles', 'Openings that let air into the tracheae, the tubes that carry oxygen to the tissues.', ''.join(E(x, 360 - (x - 453) * .05, 3.6, fill=RED, op=1, w=.7) for x in range(453, 632, 26)), (479, 359))
    d.part('wing', 'Forewing', 'A leathery wing that covers and protects the folded hind wing.', P('M388 288Q480 256 600 286Q652 300 666 318Q560 330 396 312Z', AMBER, .7, w=2) + S('M396 300Q520 282 654 314M430 292Q540 278 620 298M420 308Q520 304 620 318', '#78350f', 1.1), (560, 290))
    d.part('hind-leg', 'Hind leg (jumping)', 'Large muscles in the femur power the jump.', P('M430 356Q470 262 546 214Q562 214 556 232Q500 300 446 372Z', TEAL, .85, w=2) + leg([(552, 224), (594, 470), (640, 480)], 6), (578, 380))
    d.part('thorax', 'Thorax', 'Three segments that carry the legs and wings.', P('M336 276Q380 262 418 288L420 384Q380 398 338 372Z', PURPLE, .85, w=2) + S('M364 270Q370 330 362 384M392 274Q398 330 392 390', LINE, 1.2, .7), (380, 276, 212), 'l')
    d.part('legs', 'Walking legs', 'Two pairs of jointed legs: coxa, trochanter, femur, tibia and tarsus.', leg([(352, 376), (322, 412), (312, 474), (286, 482)]) + leg([(396, 386), (412, 422), (402, 476), (376, 484)]), (314, 456), 'l')
    d.part('head', 'Head', 'Carries the eyes, antennae and mouthparts.', P('M342 278Q292 250 268 290Q256 340 282 376Q314 382 340 366Z', GREEN, .8, w=2), (278, 346), 'l')
    d.part('eye', 'Compound eye', 'Made of many small lenses. It is very good at detecting movement.', E(300, 300, 17, 21, RED, .95, 10) + S('M290 292l20 14M288 304l20 12M294 286l18 12M310 288l-20 18M312 300l-20 16', '#450a0a', .9), (296, 300), 'l')
    d.part('ocellus', 'Ocellus (simple eye)', 'Senses light and dark but does not form an image.', E(279, 286, 5, fill=AMBER, op=1), (279, 286), 'l')
    d.part('antenna', 'Antenna', 'Senses touch and smell.', tube([(290, 268), (264, 216), (222, 176)], CYAN, 4) + tube([(300, 264), (292, 206), (264, 156)], CYAN, 4), (274, 172), 'l')
    d.part('mouthparts', 'Mouthparts', 'Strong mandibles for biting and chewing leaves.', P('M276 370Q270 398 284 406Q296 404 298 378Z', ORANGE, .95) + S('M298 378Q306 396 296 410', LINE, 2.6), (280, 396), 'l')
    d.part('tympanum', 'Tympanum', 'The hearing organ, on the first abdominal segment.', E(428, 326, 9, 12, PINK, 1), (430, 330))


def fish():
    d = diagram('animal-fish', 'External', 'External Anatomy of a Bony Fish', 'Animals', 'Vertebrates', 'fish bony teleost vertebrate fin operculum gill lateral line scales caudal dorsal pectoral')
    def fin(d_, rays, id_, label, info, at, side='r'):
        d.part(id_, label, info, P(d_, ORANGE, .75, w=1.8) + S(rays, '#7c2d12', 1.2), at, side)
    fin('M600 312Q640 268 684 240Q668 318 686 398Q640 366 600 330Z', ''.join(f'M612 321L{678 - abs(k) * .02} {321 + k}' for k in (-66, -44, -22, 0, 22, 44, 62)), 'caudal-fin', 'Caudal fin (tail)', 'Pushes the fish forwards.', (662, 290))
    fin('M368 226Q396 158 446 172Q470 196 486 226Z', 'M388 222L404 174M408 220L424 168M430 220L444 174M452 222L462 192', 'dorsal-1', 'First dorsal fin (spiny)', 'Stops the fish from rolling. Its spines also protect it.', (420, 180), 'l')
    fin('M494 230Q516 186 552 200Q564 230 572 262Z', 'M510 232L526 198M530 238L544 200M550 246L556 212', 'dorsal-2', 'Second dorsal fin (soft)', 'Adds stability.', (548, 212))
    fin('M480 400Q500 452 536 448Q554 410 566 366Z', 'M498 398L516 440M520 390L536 444M540 382L548 420', 'anal-fin', 'Anal fin', 'Keeps the fish steady from below.', (524, 432))
    fin('M364 412Q376 468 414 474Q428 444 424 412Z', 'M380 414L394 464M396 414L408 470M410 414L418 452', 'pelvic-fin', 'Pelvic fin', 'Used for steering, stopping and hovering. Fish have a pair.', (404, 460), 'l')
    d.part('body', 'Body with scales', 'Overlapping scales protect the body and reduce friction. The shape is streamlined.',
           P('M220 326Q262 246 372 222Q500 206 606 306Q612 321 606 336Q500 430 372 416Q262 400 220 326Z', BLUE, .6, w=2.4) + S(''.join(f'M{x} {y}q9 8 0 16' for r, y in enumerate(range(240, 400, 16)) for x in range(368 + (r % 2) * 9, 590, 18) if abs(y + 8 - 321) < 100 - max(0, x - 430) * .46), PALE, 1, .7), (500, 380))
    d.part('head', 'Head', 'Holds the brain, sense organs and mouth.', P('M220 326Q258 250 344 229Q366 320 344 411Q258 394 220 326Z', TEAL, .55, 'none', 0), (300, 262), 'l')
    d.part('operculum', 'Operculum (gill cover)', 'A bony flap that protects the gills and helps pump water over them.', P('M312 262Q362 278 358 330Q354 378 316 392Q338 330 312 262Z', PURPLE, .85, w=2), (346, 370), 'l')
    d.part('pectoral-fin', 'Pectoral fin', 'Used for steering and braking. Fish have a pair.', P('M366 350Q410 338 440 366Q420 392 374 372Z', AMBER, .95) + S('M374 358L430 362M376 364L424 374M376 368L408 382', '#78350f', 1.2), (386, 372), 'l')
    d.part('lateral-line', 'Lateral line', 'A row of sense organs that detect vibrations and water movement.', S('M362 300Q470 286 602 320', '#fde68a', 3.5), (560, 308))
    d.part('eye', 'Eye', 'A round lens moves back and forth to focus.', E(278, 306, 14, fill='#fff', op=.95) + E(278, 306, 7, fill='#111', op=1), (272, 306), 'l')
    d.part('nostril', 'Nostril', 'Used for smelling, not for breathing.', E(250, 304, 4, 3, PINK, 1), (250, 304), 'l')
    d.part('mouth', 'Mouth', 'Takes in food and the water that flows over the gills.', S('M221 327Q240 338 260 336', RED, 4), (238, 334), 'l')


def egg():
    d = diagram('animal-hen-egg', 'L.S.', 'L.S. of a Hen’s Egg', 'Animals', 'Vertebrates', 'egg hen chicken bird yolk albumen chalaza shell embryo amniote vertebrate')
    def shape(k):
        return f'M{230 + k} 322C{230 + k} {202 + k} {350} {152 + k} {470} {152 + k}C{590 - k * .4} {152 + k} {672 - k} {230 + k * .7} {672 - k} 322C{672 - k} {414 - k * .7} {590 - k * .4} {492 - k} {470} {492 - k}C{350} {492 - k} {230 + k} {442 - k} {230 + k} 322Z'
    d.part('shell', 'Shell', 'Calcium carbonate with thousands of pores for gas exchange.', P(shape(0), '#fed7aa', .9, w=2), (270, 222), 'l')
    d.part('outer-membrane', 'Outer shell membrane', 'Lies against the shell and helps keep out bacteria.', P(shape(9), PINK, .9, 'none', 0), (294, 432), 'l')
    d.part('air-cell', 'Air space', 'Forms at the blunt end as the egg cools. The chick takes its first breaths here.', P(shape(14), '#1d1630', 1, 'none', 0), (644, 318))
    left = 'M247 322C247 220 356 169 470 169C536 169 590 192 622 232Q594 322 622 412C590 452 536 475 470 475C356 475 247 424 247 322Z'
    d.part('inner-membrane', 'Inner shell membrane', 'Encloses the egg white and separates from the outer membrane at the air space.', P(left, PURPLE, .95), (609, 290))
    d.part('thin-albumen', 'Thin albumen', 'Watery egg white that supplies water and protein.', P('M252 322C252 224 360 174 470 174C534 174 586 196 616 234Q589 322 616 410C586 448 534 470 470 470C360 470 252 420 252 322Z', '#35506f', 1, 'none', 0), (560, 420))
    d.part('thick-albumen', 'Thick albumen', 'Firmer egg white that cushions the yolk.', E(434, 322, 146, 112, CYAN, .4), (330, 372), 'l')
    d.part('chalaza', 'Chalaza', 'Twisted cords that hold the yolk in the centre.', ''.join(S(smooth([(434 + s * 78 + s * i * 8, 322 + (5 if i % 2 else -5)) for i in range(9)], False), '#f8fafc', 4) for s in (-1, 1)), (320, 320), 'l')
    d.part('vitelline-membrane', 'Vitelline membrane', 'The thin membrane around the yolk.', E(434, 322, 80, 78, '#fff7ed', .95), (490, 266))
    d.part('yolk', 'Yolk', 'Food for the embryo: fats, proteins and vitamins.', E(434, 322, 76, 74, AMBER, 1, stroke='none', w=0) + ''.join(E(434, 322, r, r - 2, 'none', 0, stroke='#b45309', w=1) for r in (58, 40, 22)), (470, 350))
    d.part('germinal-disc', 'Germinal disc', 'The spot on the yolk that becomes the chick if the egg is fertilised.', E(434, 254, 17, 6, '#fff', 1), (430, 253), 'l')


def stomata():
    d = diagram('plant-stoma', 'Surface View', 'Stoma (Open) in Surface View', 'Plants', 'Leaves', 'stoma stomata guard cell pore transpiration gas exchange epidermis leaf')
    d.part('epidermal-cells', 'Epidermal cells', 'Flat, clear cells that fit together like a jigsaw. They have no chloroplasts.',
           P('M250 76L652 76Q678 76 678 100L678 542Q678 568 652 568L250 568Q222 568 222 542L222 100Q222 76 250 76Z', '#3b2f5e', .9, 'none', 0) + ''.join(P(smooth(p), VIOLET, .3, w=2) for p in ([(236, 90), (330, 76), (440, 92), (446, 150), (380, 180), (338, 240), (270, 226), (226, 170)], [(458, 92), (560, 74), (662, 96), (672, 170), (626, 230), (560, 238), (520, 182), (454, 150)], [(236, 240), (320, 250), (328, 320), (320, 392), (240, 404), (222, 320)], [(664, 240), (580, 250), (572, 320), (580, 392), (660, 404), (678, 320)], [(232, 420), (330, 402), (384, 462), (446, 492), (440, 560), (330, 568), (230, 548)], [(668, 420), (570, 402), (516, 462), (454, 492), (458, 560), (570, 568), (672, 548)])), (270, 150), 'l')
    d.part('epidermal-nucleus', 'Nucleus of epidermal cell', 'Each epidermal cell has a nucleus.', ''.join(E(x, y, 17, 14, PURPLE, .85) for x, y in ((290, 180), (610, 170), (268, 284), (628, 330), (320, 510), (590, 510))), (628, 330))
    d.part('guard-cell', 'Guard cell', 'A bean-shaped cell. A pair swells with water to open the pore and goes limp to close it.', P('M448 172C340 166 334 474 448 468C452 458 450 446 444 438C404 400 404 240 444 202C450 194 452 182 448 172Z', TEAL, .6, w=2.4) + P('M452 172C560 166 566 474 452 468C448 458 450 446 456 438C496 400 496 240 456 202C450 194 448 182 452 172Z', TEAL, .6, w=2.4), (378, 390), 'l')
    d.part('inner-wall', 'Thick inner wall', 'Thicker than the outer wall, so the cell bends outwards as it swells and the pore opens.', S('M444 204C405 242 405 398 444 436', AMBER, 7) + S('M456 204C495 242 495 398 456 436', AMBER, 7), (484, 350))
    d.part('pore', 'Stomatal pore', 'The opening through which carbon dioxide enters and oxygen and water vapour leave.', P('M450 206C488 244 488 396 450 434C412 396 412 244 450 206Z', '#120c1e', 1, w=1), (450, 300))
    d.part('chloroplasts', 'Chloroplasts', 'Guard cells are the only epidermal cells with chloroplasts.', ''.join(E(450 + s * x, y, 9, 6.5, '#4ade80', 1, r) for s in (-1, 1) for x, y, r in ((46, 212, 30), (66, 252, 60), (72, 372, 80), (56, 416, 50), (57, 272, 80), (62, 396, 60))), (516, 252))
    d.part('guard-nucleus', 'Nucleus of guard cell', 'Controls the guard cell.', E(382, 320, 11, 17, PURPLE, 1) + E(518, 320, 11, 17, PURPLE, 1), (380, 320), 'l')


def main():
    for draw in (membrane, mitochondrion, chloroplast, dna, mitosis, phage, hiv, paramecium, amoeba, euglena, yeast, mushroom, rhizopus, hydra, earthworm, insect, fish, egg, stomata):
        draw()
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    known = {entry['id']: entry for entry in catalog}
    drawn = 0
    for d in ALL:
        # Finished drawings were shaded and detailed by hand afterwards, so they are never overwritten.
        path = OUT / f"{d.meta['id']}.svg"
        if not path.exists():
            path.write_text(d.svg(), encoding='utf-8')
            drawn += 1
        if d.meta['id'] in known:
            known[d.meta['id']].update(d.meta)
        else:
            catalog.append(dict(d.meta))
    CATALOG.write_text('[\n' + ',\n'.join(' ' + json.dumps(e, ensure_ascii=False) for e in catalog) + '\n]\n', encoding='utf-8')
    print(drawn, 'new diagrams drawn')


if __name__ == '__main__':
    main()
