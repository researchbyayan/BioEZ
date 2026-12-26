"""Verified built-in catalog of 111 biology molecules (pure JSON, no chemistry engine)."""
from functools import lru_cache
import json
from pathlib import Path
import re
import sys

_SUB_MAP = str.maketrans('₀₁₂₃₄₅₆₇₈₉₊₋', '0123456789+-')
_SUP_MAP = str.maketrans('⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻', '0123456789+-')
_DASH_PRIME_MAP = str.maketrans({
    '\u2013': '-',  # en dash
    '\u2014': '-',  # em dash
    '\u2212': '-',  # minus sign
    '\u2011': '-',  # non-breaking hyphen
    '\u2032': "'",  # prime
    '\u2019': "'",  # right single quotation mark
})
_GREEK_MAP = (
    ('α', 'alpha'),
    ('β', 'beta'),
    ('γ', 'gamma'),
)

_SUP_CHARGE_RE = re.compile(r'([⁰¹²³⁴⁵⁶⁷⁸⁹]*[⁺⁻]|[⁺⁻][⁰¹²³⁴⁵⁶⁷⁸⁹]*)$')
_DELIM_CHARGE_RE = re.compile(r'(?:\^\{?|\s+|\()(\d*[+-]|[+-]\d*)[}\)]?$')
_SUB_TO_CHARGE_RE = re.compile(r'(?<=[₀₁₂₃₄₅₆₇₈₉])(\d+[+-])$')
_SIGN_CHARGE_RE = re.compile(r'([+-]\d*)$')

_DL_RE = re.compile(r'(?:^|[\s,(/-])([dl])-', re.I)
_RACEMIC_RE = re.compile(r'(?:^|[\s,(/-])(?:dl|d,l|l,d|rac)-|\bracemic\b', re.I)
_PAREN_STEREO_RE = re.compile(r'\(([^()]+)\)')
_CIP_ITEM_RE = re.compile(r'^(\d*[a-z]?)([rs])$', re.I)
_EZ_ITEM_RE = re.compile(r'^\d*([ez])$', re.I)

# Named geometric isomers whose trivial names oppose a catalog entry without using cis-/trans-.
_OPPOSING_GEOMETRIC = {
    'fumarate': re.compile(r'\bmaleat|\bmaleic\b', re.I),
    'oleic_acid': re.compile(r'\belaid', re.I),
}


def _catalog_path() -> Path | None:
    here = Path(__file__).resolve()
    candidates = [here.with_name('molecules.json')]
    meipass = getattr(sys, '_MEIPASS', '')
    if meipass:
        candidates.append(Path(meipass) / 'bioez' / 'molecules.json')
    candidates.append(here.parents[2] / 'shared' / 'molecules.json')
    for path in candidates:
        if path.exists():
            return path
    return None


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    """Return the built-in biology molecule catalog."""
    path = _catalog_path()
    if path is None:
        return []
    return json.loads(path.read_text(encoding='utf-8'))


@lru_cache(maxsize=1)
def catalog_prompt_list() -> str:
    """Compact listing of all molecule names grouped by category for the system prompt."""
    groups: dict[str, list[str]] = {}
    for entry in catalog():
        groups.setdefault(entry.get('category', 'Other'), []).append(entry['name'])
    return '; '.join(f"{category}: {', '.join(names)}" for category, names in groups.items())


def _normalize_charge(raw: str) -> str:
    cleaned = raw.translate(_SUP_MAP).translate(_SUB_MAP).translate(_DASH_PRIME_MAP)
    cleaned = re.sub(r'\s+', '', cleaned)
    if not cleaned:
        return ''
    match = re.fullmatch(r'(\d*)([+-])', cleaned)
    if match:
        digits, sign = match.groups()
        return sign if digits in ('', '1') else f'{sign}{int(digits)}'
    match = re.fullmatch(r'([+-])(\d*)', cleaned)
    if match:
        sign, digits = match.groups()
        return sign if digits in ('', '1') else f'{sign}{int(digits)}'
    return cleaned


def normalize_formula(value: str) -> tuple[list[tuple[str, int]], str]:
    """Normalize molecular formula atom inventories (Hill/non-Hill) and net charge."""
    text = (value or '').strip().translate(_DASH_PRIME_MAP)
    if not text:
        return [], ''
    charge_raw = ''
    for pattern in (_SUP_CHARGE_RE, _DELIM_CHARGE_RE, _SUB_TO_CHARGE_RE, _SIGN_CHARGE_RE):
        match = pattern.search(text)
        if match:
            charge_raw = match.group(1)
            text = text[:match.start()].rstrip()
            break
    charge = _normalize_charge(charge_raw)
    body = text.translate(_SUB_MAP).translate(_SUP_MAP)
    body = re.sub(r'[\s_{}\[\]]+', '', body)
    tokens = re.findall(r'([A-Z][a-z]?)(\d*)', body)
    leftover = re.sub(r'([A-Z][a-z]?)(\d*)', '', body)
    counts: dict[str, int] = {}
    for symbol, count in tokens:
        counts[symbol] = counts.get(symbol, 0) + int(count or 1)
    if leftover:
        charge = f'{charge}|{leftover}' if charge else f'|{leftover}'
    return sorted(counts.items()), charge


def _norm_text(value: str) -> str:
    """Normalize whitespace, dashes, primes, subscripts/superscripts, Greek names and case.

    Never strips stereochemical prefixes (L-, D-, DL-, (R)-, (S)-, (E)-, (Z)-,
    cis-, trans-, alpha-, beta-) or charge signs (+, -).
    """
    text = (value or '').strip().translate(_DASH_PRIME_MAP).translate(_SUB_MAP).translate(_SUP_MAP)
    for greek, word in _GREEK_MAP:
        text = text.replace(greek, word)
    text = re.sub(r'\s+', ' ', text)
    return text.casefold()


def _extract_stereo_descriptors(text: str) -> tuple[list[tuple[str, str]], set[str]]:
    """Extract parenthesized CIP (R/S) pairs and E/Z descriptors from a chemical name."""
    rs_pairs: list[tuple[str, str]] = []
    ez_flags: set[str] = set()
    for group in _PAREN_STEREO_RE.findall(text):
        parts = [p.strip() for p in group.split(',') if p.strip()]
        if not parts:
            continue
        parsed_rs: list[tuple[str, str]] = []
        parsed_ez: set[str] = set()
        valid = True
        for part in parts:
            m_rs = _CIP_ITEM_RE.fullmatch(part)
            if m_rs:
                parsed_rs.append((m_rs.group(1).lower(), m_rs.group(2).lower()))
                continue
            m_ez = _EZ_ITEM_RE.fullmatch(part)
            if m_ez:
                parsed_ez.add(m_ez.group(1).lower())
                continue
            valid = False
            break
        if valid:
            rs_pairs.extend(parsed_rs)
            ez_flags.update(parsed_ez)
    return rs_pairs, ez_flags


def _entry_meta(entry: dict) -> dict:
    all_names = [entry['name'], *entry.get('aliases', []), entry.get('iupac_name', '')]
    own_norm = {_norm_text(entry['id'])}
    for item in all_names:
        norm = _norm_text(item)
        if norm:
            own_norm.add(norm)
    dl_set = {m.lower() for item in all_names for m in _DL_RE.findall(item)}
    rs_pairs, ez_flags = _extract_stereo_descriptors(entry.get('iupac_name', ''))
    for item in all_names:
        _, item_ez = _extract_stereo_descriptors(item)
        ez_flags.update(item_ez)
        if re.search(r'\btrans\b', item, re.I):
            ez_flags.add('e')
        if re.search(r'\bcis\b', item, re.I):
            ez_flags.add('z')
    rs_by_locant: dict[str, set[str]] = {}
    rs_configs: set[str] = set()
    for loc, cfg in rs_pairs:
        rs_configs.add(cfg)
        if loc:
            rs_by_locant.setdefault(loc, set()).add(cfg)
    is_chiral = bool(dl_set or rs_pairs or any('@' in s for s in entry.get('smiles', [])))
    norm_formula = normalize_formula(entry.get('formula', ''))
    is_acid = any(re.search(r'\bacid\b', item, re.I) for item in [entry['name'], *entry.get('aliases', [])])
    return {
        'own_norm': own_norm,
        'dl_set': dl_set,
        'is_chiral': is_chiral,
        'only_e': 'e' in ez_flags and 'z' not in ez_flags,
        'only_z': 'z' in ez_flags and 'e' not in ez_flags,
        'rs_by_locant': rs_by_locant,
        'rs_configs': rs_configs,
        'norm_formula': norm_formula,
        'charge': norm_formula[1],
        'is_acid': is_acid,
    }


@lru_cache(maxsize=1)
def _indexes() -> tuple[dict[str, dict], dict[str, dict], dict[str, dict]]:
    by_text: dict[str, dict] = {}
    by_smiles: dict[str, dict] = {}
    meta_by_id: dict[str, dict] = {}
    for entry in catalog():
        meta = _entry_meta(entry)
        meta_by_id[entry['id']] = meta
        for key in meta['own_norm']:
            by_text[key] = entry
        for smi in entry.get('smiles', []):
            cleaned = smi.strip()
            if cleaned:
                by_smiles[cleaned] = entry
    return by_text, by_smiles, meta_by_id


def _text_compatible(raw_text: str, entry: dict, meta: dict) -> bool:
    norm = _norm_text(raw_text)
    if not norm or norm in meta['own_norm']:
        return True

    # Reject racemic / DL requests for any chiral molecule.
    if _RACEMIC_RE.search(norm) and meta['is_chiral']:
        return False

    # Reject opposite D-/L- stereoisomers (or D-/L- on an achiral entry).
    query_dl = {m.lower() for m in _DL_RE.findall(norm)}
    if query_dl:
        if not meta['is_chiral']:
            return False
        if 'd' in query_dl and 'l' in meta['dl_set'] and 'd' not in meta['dl_set']:
            return False
        if 'l' in query_dl and 'd' in meta['dl_set'] and 'l' not in meta['dl_set']:
            return False

    # Reject opposing cis/trans or (E)/(Z) geometry.
    query_rs, query_ez = _extract_stereo_descriptors(norm)
    if re.search(r'\btrans\b', norm):
        query_ez.add('e')
    if re.search(r'\bcis\b', norm):
        query_ez.add('z')
    if 'z' in query_ez and meta['only_e']:
        return False
    if 'e' in query_ez and meta['only_z']:
        return False
    opposing_geom = _OPPOSING_GEOMETRIC.get(entry['id'])
    if opposing_geom and opposing_geom.search(norm):
        return False

    # Reject contradicting (R)/(S) CIP stereodescriptors.
    if query_rs:
        if not meta['rs_configs']:
            return False
        for loc, cfg in query_rs:
            if loc and loc in meta['rs_by_locant'] and cfg not in meta['rs_by_locant'][loc]:
                return False
            if not loc and len(meta['rs_configs']) == 1 and cfg not in meta['rs_configs']:
                return False

    # Reject contradicting charge / protonation states (acid vs anion, neutral vs ion).
    charge = meta['charge']
    if charge.startswith('-'):
        if re.search(r'\bacid\b', norm):
            return False
    elif charge == '':
        if re.search(r'[+-]$|\b(?:ion|anion|cation|ammonium|nh4\+)\b', norm):
            return False
        if meta['is_acid'] and re.search(r'ate\b', norm):
            return False
    elif charge.startswith('+'):
        if re.search(r'-$|\banion\b', norm):
            return False

    return True


def lookup_molecule(
    *,
    name: str = '',
    label: str = '',
    iupac_name: str = '',
    smiles: str = '',
    formula: str = '',
) -> dict | None:
    """Match a molecule strictly against the verified biology catalog.

    Returns None when the molecule is outside the catalog or when any supplied
    field indicates a different isomer, charge state, or compound.
    """
    by_text, by_smiles, meta_by_id = _indexes()
    smiles_clean = (smiles or '').strip()
    formula_clean = (formula or '').strip()
    texts = [v.strip() for v in (name or '', label or '', iupac_name or '') if (v or '').strip()]

    candidate: dict | None = None
    if smiles_clean:
        candidate = by_smiles.get(smiles_clean)
        if candidate is None:
            return None

    for text in texts:
        matched = by_text.get(_norm_text(text))
        if matched is not None:
            if candidate is not None and matched['id'] != candidate['id']:
                return None
            candidate = matched

    if candidate is None:
        return None

    meta = meta_by_id[candidate['id']]
    for text in texts:
        if not _text_compatible(text, candidate, meta):
            return None

    if formula_clean and normalize_formula(formula_clean) != meta['norm_formula']:
        return None

    return dict(candidate)
