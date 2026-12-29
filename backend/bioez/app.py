from .answer_policy import prose as clean_prose, references, move_references
import asyncio
import collections
import json
import secrets
import re
import os
import sys
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Literal
from pathlib import Path
from uuid import uuid4
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, TypeAdapter, ValidationError, field_validator
from .models import Block, ChatRequest, ProviderConfig, GeminiModelsRequest
from .storage import Store, Credentials, move_history, move_services
from .providers import Provider, ProviderError, close_shared_client
from .stream_prose import StreamProseExtractor
from .prompt import build_system
from .answer_format import decode_answer, readable_fallback, biology_markdown
from .lazy import lazy, lazy_function
_biology = lazy('bioez.biology')
render_block = lazy_function(_biology, 'render_block')
from .molecules import normalize_formula
from .processing import process_biology, ProcessingError, prewarm
from . import autopick
from .catalog import Catalog
from .vision import interpret_images, VISION_SYSTEM
from .styles import answer_system, style_issue, split_command, COMMANDS, command_issue
from .followups import suggest_followups, clean_next_question
from .tutor import create_tutor_router, export_tutor_data, clear_tutor_data
from .study import create_study_router, export_study_data, clear_study_data
from .mastery import create_mastery_router, export_mastery_data, clear_mastery_data

block_adapter = TypeAdapter(Block)

class ConversationUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    pinned: bool = False
    archived: bool | None = None

class SuggestRequest(BaseModel):
    mode: Literal['concise','balanced']
    command: str = Field('', max_length=20)
    @field_validator('mode', mode='before')
    @classmethod
    def legacy_mode(cls, value):
        return 'balanced' if value == 'mechanism' else value


class ConversationRewind(BaseModel):
    before_message_id: str = Field(min_length=1,max_length=100)

def account(config):
    return config['provider'] + ':' + config.get('endpoint','')

# Repair rounds for answers whose drawings or biology fail validation.
MAX_REPAIRS = 3

def keyless(config):
    # Validation only allows auth_mode 'none' for a loopback compatible gateway.
    return config['provider']=='ollama' or config.get('auth_mode')=='none'

_ESCAPES = {'\t':'t','\x08':'b','\x0c':'f','\r':'r'}

def restore_latex(value):
    """Undo JSON escapes that ate a single LaTeX backslash (\\text -> tab + "ext", \\frac, \\beta, \\rightarrow)."""
    if isinstance(value,str):
        return re.sub(r'[\t\x08\x0c\r](?=[A-Za-z])',lambda m:'\\'+_ESCAPES[m.group(0)],value)
    if isinstance(value,list):
        return [restore_latex(v) for v in value]
    if isinstance(value,dict):
        return {k:restore_latex(v) for k,v in value.items()}
    return value

def _diagram_as_text(item):
    """Turn a model-emitted reaction, mechanism or resonance block into readable Markdown text."""
    lines = []
    if item.get('type') == 'reaction':
        caption = item.get('caption')
        if isinstance(caption, str) and caption.strip():
            lines.append(caption.strip())
        def side_text(entries):
            names = []
            if isinstance(entries, list):
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    for field in ('label', 'name', 'iupac_name', 'formula', 'smiles'):
                        val = entry.get(field)
                        if isinstance(val, str) and val.strip():
                            names.append(val.strip())
                            break
            return ' + '.join(names)
        left = side_text(item.get('reactants'))
        right = side_text(item.get('products'))
        arrow_map = {'equilibrium': '⇌', 'reversible': '⇌', '<=>': '⇌', '⇌': '⇌', 'no_reaction': '↛', 'no reaction': '↛'}
        arrow = arrow_map.get(str(item.get('arrow') or '').strip().lower(), '→')
        absent = {'none', 'null', 'n/a', 'not applicable', 'no reagents', 'no conditions', '-', '\u2014'}
        notes = []
        for field in ('reagents', 'conditions'):
            val = item.get(field)
            if isinstance(val, list):
                val = ', '.join(str(v).strip() for v in val if str(v).strip())
            if isinstance(val, str) and val.strip() and val.strip().casefold() not in absent:
                notes.append(val.strip())
        if left or right:
            equation = f'{left} {arrow} {right}'.strip()
            if notes:
                equation += f' ({"; ".join(notes)})'
            lines.append(equation)
        elif notes:
            lines.append('; '.join(notes))
        return '\n'.join(lines).strip()
    for key in ('caption', 'text'):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            lines.append(value.strip())
    if not lines and item.get('type') == 'mechanism':
        for key in ('name', 'family'):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                lines.append(value.strip())
                break
    entries = item.get('steps') if item.get('type') == 'mechanism' else item.get('contributors')
    if isinstance(entries, list):
        labels = [entry['label'].strip() for entry in entries if isinstance(entry, dict) and isinstance(entry.get('label'), str) and entry['label'].strip()]
        if item.get('type') == 'mechanism':
            lines.extend(f'{i}. {label}' for i, label in enumerate(labels, 1))
        else:
            lines.extend(f'- {label}' for label in labels)
    hybrid = item.get('hybrid')
    if item.get('type') == 'resonance' and isinstance(hybrid, dict) and isinstance(hybrid.get('label'), str) and hybrid['label'].strip():
        lines.append(f"- {hybrid['label'].strip()}")
    return '\n'.join(lines).strip()


def _prose_mentions_formula(prose_text: str, formula: str) -> bool:
    target = normalize_formula(formula)
    if not target[0]:
        return False
    if formula.strip().casefold() in prose_text.casefold():
        return True
    cleaned = re.sub(r'\\(?:ce|text|mathrm|mathbf)\{([^{}]*)\}', r' \1 ', prose_text)
    cleaned = re.sub(r'[_^{}]', '', cleaned)
    for token in re.findall(r'[A-Z][A-Za-z0-9₀-₉⁰-⁹⁺⁻+-]{0,40}', cleaned):
        if normalize_formula(token) == target:
            return True
    return False


_ELEMENT_SYMBOLS = {
    'sodium': 'Na', 'sodium ion': 'Na',
    'potassium': 'K', 'potassium ion': 'K',
    'chloride': 'Cl', 'chloride ion': 'Cl', 'chlorine': 'Cl',
    'calcium': 'Ca', 'calcium ion': 'Ca',
    'magnesium': 'Mg', 'magnesium ion': 'Mg',
    'iron': 'Fe', 'iron ion': 'Fe',
    'zinc': 'Zn', 'zinc ion': 'Zn',
    'hydrogen': 'H', 'hydrogen ion': 'H', 'proton': 'H',
}


def _prose_mentions_molecule(prose_text: str, block: dict) -> bool:
    if not prose_text.strip():
        return False
    norm_prose = re.sub(r'\s+', ' ', prose_text.replace('\u2013', '-').replace('\u2212', '-').replace('\u2032', "'")).casefold()
    candidates = [block.get('name', ''), block.get('label', ''), block.get('iupac_name', '')]
    names = [re.sub(r'\s+', ' ', c.strip().replace('\u2013', '-').replace('\u2212', '-').replace('\u2032', "'")).casefold() for c in candidates if isinstance(c, str) and c.strip()]
    formula = (block.get('formula') or '').strip()
    if formula:
        # Non-chemical formula strings that merely repeat the macromolecule name (e.g. name="DNA", formula="DNA")
        # should not keep an unmatched pictureless stub on screen when prose already discusses it.
        if formula.casefold() in names and any(n in norm_prose for n in names):
            return True
        if _prose_mentions_formula(prose_text, formula):
            if any(n in norm_prose for n in names):
                return True
            # Simple monatomic ions (K+, Na+, Cl-) may be written by symbol in prose even if the block is named "Potassium".
            if re.fullmatch(r'[A-Z][a-z]?\d*[+-]', formula):
                return True
        return False
    if not names:
        return False
    if any(n in norm_prose for n in names):
        return True
    # Bare monatomic element stubs without a formula (e.g. {"name":"Sodium"}) are redundant when prose mentions Na+/Na.
    for n in names:
        sym = _ELEMENT_SYMBOLS.get(n)
        if sym and re.search(rf'(?<![A-Za-z]){re.escape(sym)}(?:[0-9₀-₉⁰-⁹]*[+\-⁺⁻]|(?![A-Za-z]))', prose_text):
            return True
    return False


_EMBEDDED_BLOCK_TYPES = {'molecule', 'clarification', 'sequence', 'rna_fold', 'gene_map', 'primers', 'protein', 'diagram'}


def _extract_embedded_blocks(blocks: list) -> list:
    """Promote complete structured block JSON accidentally embedded inside markdown text."""
    expanded = []
    decoder = json.JSONDecoder()
    for item in blocks:
        if not (isinstance(item, dict) and item.get('type') == 'markdown' and isinstance(item.get('text'), str)):
            expanded.append(item)
            continue
        text = item['text']
        if '"type"' not in text and '"blocks"' not in text:
            expanded.append(item)
            continue
        # Only inspect outside fenced code blocks.
        parts = re.split(r'(```[\s\S]*?```)', text)
        extracted = []
        for idx in range(0, len(parts), 2):
            seg = parts[idx]
            if '"type"' not in seg and '"blocks"' not in seg:
                continue
            out = []
            pos = 0
            n = len(seg)
            while pos < n:
                brace = seg.find('{', pos)
                if brace == -1:
                    out.append(seg[pos:])
                    break
                # Handle extra accidental braces like {{{"blocks":[{{"type":...}}]}}
                raw_start = brace
                cand_start = brace
                while cand_start + 1 < n and seg[cand_start + 1] == '{':
                    cand_start += 1
                parsed = None
                parsed_end = None
                try:
                    val, end = decoder.raw_decode(seg, cand_start)
                    parsed, parsed_end = val, end
                except ValueError:
                    # Also try normalizing doubled braces inside a triple-brace leak.
                    if cand_start > raw_start:
                        slice_end = seg.find('\n\n', raw_start)
                        snippet = seg[raw_start:(slice_end if slice_end != -1 else n)]
                        collapsed = re.sub(r'\{\{+', '{', snippet)
                        collapsed = re.sub(r'\}\}+', '}', collapsed)
                        try:
                            val, _ = decoder.raw_decode(collapsed, 0)
                            parsed, parsed_end = val, raw_start + len(snippet)
                        except ValueError:
                            pass
                if isinstance(parsed, dict):
                    promoted = []
                    if isinstance(parsed.get('blocks'), list) and parsed['blocks'] and all(isinstance(b, dict) and b.get('type') in _EMBEDDED_BLOCK_TYPES for b in parsed['blocks']):
                        promoted = parsed['blocks']
                    elif parsed.get('type') in _EMBEDDED_BLOCK_TYPES:
                        promoted = [parsed]
                    if promoted:
                        out.append(seg[pos:raw_start])
                        extracted.extend(promoted)
                        while parsed_end < n and seg[parsed_end] == '}':
                            parsed_end += 1
                        # Strip trailing leaked JSON suffix such as `],"follow_ups":[...]}` or `],"references":[...]}`
                        tail = seg[parsed_end:]
                        tail_m = re.match(r'^\s*\]?\s*,\s*"(?:follow_ups|references)"\s*:', tail)
                        if tail_m:
                            wrapped = '{' + tail[tail.find('"'):]
                            try:
                                _, wend = decoder.raw_decode(wrapped, 0)
                                parsed_end += tail.find('"') + (wend - 1)
                                while parsed_end < n and seg[parsed_end] in '}] \t':
                                    parsed_end += 1
                            except ValueError:
                                pass
                        else:
                            # Clean dangling JSON array separators (',' or ',]' or ']') between/after embedded objects.
                            dangling = re.match(r'^[ \t]*(?:,[ \t]*\]?|\]+)(?=\s*(?:\{|"|\n|$))', tail)
                            if dangling:
                                parsed_end += dangling.end()
                        pos = parsed_end
                        continue
                out.append(seg[pos:brace + 1])
                pos = brace + 1
            parts[idx] = ''.join(out)
        cleaned_text = ''.join(parts).strip()
        if cleaned_text:
            expanded.append({**item, 'text': cleaned_text})
        expanded.extend(extracted)
    return expanded


def prepare_answer(text):
    try:
        data = clean_prose(decode_answer(text))
    except (ValueError, TypeError):
        return [error_block('The model did not return a valid structured answer.')], True
    if not isinstance(data,dict) or not isinstance(data.get('blocks'),list) or not 1 <= len(data['blocks']) <= 50:
        return [error_block('The model returned an invalid answer structure.')], True
    result, failed = [], False
    # A Markdown table split into one block per row is joined back into one table.
    joined=[]
    for item in data['blocks']:
        if isinstance(item,dict) and item.get('type')=='markdown' and isinstance(item.get('text'),str) and item['text'].lstrip().startswith('|') and joined and isinstance(joined[-1],dict) and joined[-1].get('type')=='markdown' and joined[-1].get('text','').rstrip().split('\n')[-1].lstrip().startswith('|'):
            joined[-1]={**joined[-1],'text':joined[-1]['text'].rstrip()+'\n'+item['text'].strip()}
        else:
            joined.append(item)
    data['blocks']=_extract_embedded_blocks(joined)
    for item in data['blocks']:
        try:
            if isinstance(item,dict) and item.get('type') in ('reaction','mechanism','resonance'):
                prose = _diagram_as_text(restore_latex(item))
                if prose:
                    result.append({'id':str(uuid4()),'type':'markdown','text':biology_markdown(prose)})
                continue
            # Preserve prose accidentally attached to an otherwise typed molecule block.
            if isinstance(item,dict) and item.get('type')=='molecule' and isinstance(item.get('text'),str):
                prose=item['text']
                item={k:v for k,v in item.items() if k!='text'}
                if prose.strip():
                    result.append(render_block(block_adapter.validate_python({'type':'markdown','text':restore_latex(prose)})))
            block = block_adapter.validate_python(restore_latex(item))
            if block.type=='markdown':
                block=block.model_copy(update={'text':biology_markdown(block.text)})
            rendered=render_block(block)
            if rendered.get('unrelated'):
                continue
            result.append(rendered)
        except (ValidationError,ValueError,RuntimeError) as exc:
            failed = True
            # Validation errors may contain user/model data but never credentials.
            message = str(exc)[:500] if isinstance(exc,ValueError) and not isinstance(exc,ValidationError) else 'A model answer block did not match the required biology format.'
            if isinstance(exc,ValidationError):
                # Field paths and messages only (no input values) so the repair request is actionable.
                details = '; '.join(f"{'.'.join(map(str,e['loc'])) or 'block'}: {e['msg']}" for e in exc.errors(include_input=False,include_url=False)[:6])
                message = f"{message[:-1]} ({item.get('type','unknown') if isinstance(item,dict) else 'unknown'} block: {details})."[:500]
            result.append(error_block(message))
    prose_text = '\n'.join(b.get('text', '') for b in result if isinstance(b, dict) and b.get('type') == 'markdown' and isinstance(b.get('text'), str))
    if prose_text:
        result = [
            b for b in result
            if not (isinstance(b, dict) and b.get('type') == 'molecule' and not b.get('svg')
                    # A card with neither a picture nor a formula shows nothing the text does not already say.
                    and (not (b.get('formula') or '').strip() or _prose_mentions_molecule(prose_text, b)))
        ]
    # Deduplicate identical blocks emitted repeatedly in the same turn.
    deduped, seen_keys = [], set()
    for b in result:
        if not isinstance(b, dict):
            deduped.append(b)
            continue
        btype = b.get('type')
        key = None
        if btype == 'molecule':
            key = ('mol-id', b['molecule_id']) if b.get('molecule_id') else (
                'mol-nf',
                (b.get('name') or b.get('label') or '').strip().casefold(),
                (b.get('formula') or '').strip().casefold(),
            )
        elif btype == 'diagram':
            key = ('diag', b.get('name', ''), b.get('focus', ''), b.get('cut', ''))
        elif btype == 'sequence':
            key = ('seq', b.get('kind', ''), b.get('sequence', ''))
        elif btype == 'rna_fold':
            key = ('rna', b.get('sequence', ''))
        elif btype == 'protein':
            key = ('prot', b.get('uniprot', ''), b.get('pdb', ''))
        elif btype == 'gene_map':
            key = ('gmap', b.get('accession', ''), b.get('title', ''), b.get('length', 0))
        elif btype == 'markdown':
            norm_md = re.sub(r'\s+', ' ', (b.get('text') or '').strip())
            if len(norm_md) >= 24:
                key = ('md', norm_md)
        if key is not None:
            if key in seen_keys:
                continue
            seen_keys.add(key)
        deduped.append(b)
    result = deduped
    if result and (refs:=references(data.get("references",[]))):
        result[0]["references"]=refs
    return clean_prose(result), failed

def _norm_search_text(text: str) -> str:
    return re.sub(r'\s+', ' ', (text or '').replace('\u2013', '-').replace('\u2014', '-').replace('\u2212', '-').replace('\u2032', "'")).casefold()


def _word_in_text(term: str, norm_text: str) -> bool:
    t = _norm_search_text(term).strip()
    if len(t) < 2:
        return False
    suffix = 's?' if len(t) >= 5 and t.isalpha() else ''
    return bool(re.search(rf'(?<![a-z0-9]){re.escape(t)}{suffix}(?![a-z0-9])', norm_text))


_ACID_BASE_PAIRS = (
    ('glutamate', 'glutamic acid'), ('aspartate', 'aspartic acid'), ('malate', 'malic acid'),
    ('lactate', 'lactic acid'), ('pyruvate', 'pyruvic acid'), ('citrate', 'citric acid'),
    ('acetate', 'acetic acid'), ('succinate', 'succinic acid'), ('fumarate', 'fumaric acid'),
    ('oxaloacetate', 'oxaloacetic acid'), ('formate', 'formic acid'), ('butyrate', 'butyric acid'),
    ('folate', 'folic acid'), ('ascorbate', 'ascorbic acid'), ('bicarbonate', 'hydrogen carbonate'),
)

_DIAGRAM_EXTRA_STEMS = {
    'bacterium': ('bacteri', 'prokaryot', 'peptidoglycan', 'gram-positive', 'gram-negative', 'gram positive', 'gram negative', 'nucleoid', 'plasmid'),
    'animal-cell': ('animal cell', 'eukaryot', 'organelle', 'endoplasmic', 'golgi', 'lysosome', 'centrosome', 'cytoplasm'),
    'plant-cell': ('plant cell', 'vacuole', 'chloroplast', 'cell wall', 'plasmodesmata', 'eukaryot'),
    'plant-stoma': ('stoma', 'stomata', 'guard cell', 'transpiration', 'photosynthes', 'leaf'),
    'ls-mitochondrion': ('mitochondri', 'cristae', 'oxidative phosphorylation', 'krebs', 'citric acid', 'electron transport'),
    'ls-chloroplast': ('chloroplast', 'thylakoid', 'granum', 'grana', 'stroma', 'photosystem', 'photosynthes'),
    'organ-kidney': ('kidney', 'renal', 'nephron', 'glomerul', 'ureter', 'urinary', 'loop of henle'),
    'ls-kidney': ('kidney', 'renal', 'nephron', 'glomerul', 'ureter', 'urinary'),
    'organ-heart': ('heart', 'cardiac', 'atrium', 'ventricle', 'aorta', 'vena cava', 'myocardi', 'valve'),
    'ls-heart': ('heart', 'cardiac', 'atrium', 'ventricle', 'aorta', 'vena cava', 'myocardi', 'valve'),
    'organ-lungs': ('lung', 'alveol', 'bronch', 'pulmonary', 'trachea', 'gas exchange'),
    'organ-liver': ('liver', 'hepat', 'bile', 'urea cycle'),
    'organ-spleen': ('spleen', 'splenic', 'red pulp', 'white pulp', 'marginal zone'),
    'human-skeleton': ('skelet', 'bone', 'femur', 'skull', 'spine', 'vertebra', 'rib', 'humerus', 'tibia', 'pelvis', 'marrow', 'osteoblast', 'osteocyte', 'osteoclast'),
    'human-muscles': ('muscl', 'gluteus', 'biceps', 'triceps', 'quadriceps', 'deltoid', 'sarcomere', 'myosin', 'actin', 'myofibril'),
    'vs-skin': ('skin', 'epiderm', 'dermis', 'keratinocyt', 'melanocyt', 'integument', 'stratum'),
    'ts-spinal-cord': ('spinal', 'hemisection', 'dorsal column', 'spinothalamic', 'corticospinal', 'funiculus', 'grey matter', 'gray matter', 'white matter'),
    'mitosis-stages': ('mitosis', 'mitotic', 'meiosis', 'cell division', 'prophase', 'metaphase', 'anaphase', 'telophase', 'cytokinesis', 'chromatid'),
    'dna-double-helix': ('dna', 'double helix', 'nucleotide', 'base pair', 'deoxyribose', 'codon', 'gene', 'chromosom', 'transcription', 'replication', 'crispr', 'cas9'),
    'virus-hiv': ('hiv', 'retrovir', 'tar rna', 'reverse transcriptase', 'gp120'),
}

_DIAGRAM_STOPWORDS = {
    'human', 'system', 'section', 'longitudinal', 'transverse', 'vertical', 'and', 'of', 'the',
    'in', 'a', 'an', 'cell', 'cells', 'structure', 'stages', 'model', 'female', 'male', 'long',
    'small', 'large', 'compact', 'organ', 'body', 'animal', 'animals', 'plant', 'plants',
    'fungus', 'fungi', 'protist', 'protists', 'virus', 'viruses', 'microbe', 'microbes',
    'ts', 'ls', 'vs', 'wall', 'membrane', 'layer', 'space', 'tube', 'ring', 'part', 'left', 'right',
    'upper', 'lower', 'inner', 'outer', 'base', 'pair', 'side', 'head', 'tail', 'neck', 'cortex',
    'medulla', 'capsule', 'fluid', 'matrix', 'tissue', 'fiber', 'fibers', 'band', 'zone', 'lobe',
    'duct', 'canal', 'pore', 'sac', 'cavity', 'surface', 'region', 'border', 'margin', 'line',
    'branch', 'trunk', 'plate', 'core', 'coat', 'sheath', 'envelope', 'stalk', 'foot', 'cap',
    'channel', 'pump', 'chain', 'strand', 'group', 'blood', 'vessel', 'vessels', 'artery', 'vein', 'nerve',
}


def _molecule_mentioned(block: dict, raw_ctx: str, norm_ctx: str) -> bool:
    terms = []
    for k in ('name', 'label', 'iupac_name'):
        v = block.get(k)
        if isinstance(v, str) and v.strip():
            terms.append(v.strip())
    formula = (block.get('formula') or '').strip()
    mid = block.get('molecule_id')
    if mid:
        from .molecules import catalog as mol_catalog
        entry = next((m for m in mol_catalog() if m.get('id') == mid), None)
        if entry:
            for v in (entry.get('name', ''), *entry.get('aliases', []), entry.get('iupac_name', '')):
                if isinstance(v, str) and v.strip():
                    terms.append(v.strip())
            if not formula:
                formula = (entry.get('formula') or '').strip()
    expanded = []
    for t in terms:
        expanded.append(t)
        nt = _norm_search_text(t)
        stripped = re.sub(r'^(?:[dl]|dl|alpha|beta|gamma|cis|trans)-', '', nt).strip()
        if stripped and stripped != nt:
            expanded.append(stripped)
        for a, b in _ACID_BASE_PAIRS:
            if a in nt:
                expanded.append(b)
            if b in nt:
                expanded.append(a)
    for t in expanded:
        if _word_in_text(t, norm_ctx):
            return True
    if formula and _prose_mentions_formula(raw_ctx, formula):
        return True
    return False


def _diagram_mentioned(block: dict, norm_ctx: str) -> bool:
    name = (block.get('name') or '').strip()
    if not name:
        return True
    stems = list(_DIAGRAM_EXTRA_STEMS.get(name, ()))
    from .bio_tools import diagram_catalog
    entry = next((d for d in diagram_catalog() if d.get('id') == name), None)
    words = []
    if entry:
        for src in (entry.get('id', '').replace('-', ' '), entry.get('title', ''), entry.get('group', '')):
            for w in re.findall(r'[a-z]{3,}', _norm_search_text(src)):
                if w not in _DIAGRAM_STOPWORDS:
                    words.append(w)
        for part in entry.get('parts', []):
            for w in re.findall(r'[a-z]{5,}', _norm_search_text(part.get('label', ''))):
                if w not in _DIAGRAM_STOPWORDS:
                    words.append(w)
    else:
        for w in re.findall(r'[a-z]{3,}', _norm_search_text(name.replace('-', ' '))):
            if w not in _DIAGRAM_STOPWORDS:
                words.append(w)
    if block.get('focus_label'):
        for w in re.findall(r'[a-z]{4,}', _norm_search_text(block['focus_label'])):
            if w not in _DIAGRAM_STOPWORDS:
                words.append(w)
    for stem in stems:
        if stem in norm_ctx:
            return True
    for w in set(words):
        if _word_in_text(w, norm_ctx):
            return True
    return False


_ASKS_FOR_VISUAL = re.compile(r'\b(?:show|draw|sketch|illustrate|visuali[sz]e|diagrams?|pictures?|images?|figures?|models?|3d|structures?|label)\b', re.I)
_ENGLISH = re.compile(r'\b(?:the|and|is|are|of|that|with|what|how|why|does|have|has|from|this|which|by|it|its)\b', re.I)


def _reads_as_english(text: str) -> bool:
    words = re.findall(r'[^\W\d_]+', text)
    return len(_ENGLISH.findall(text)) >= max(1, len(words) * 0.06)


def filter_unmentioned_cards(blocks: list, question: str = '') -> list:
    """Drop spurious molecule or diagram cards mentioned in neither the question nor the prose."""
    prose_parts = []
    for b in blocks:
        if isinstance(b, dict) and b.get('type') == 'markdown' and isinstance(b.get('text'), str):
            # Exclude meta-disclaimer sentences such as "An L.S. kidney diagram is not relevant here."
            cleaned = re.sub(r'[^.\n]*\bdiagram\b[^.\n]*(?:not relevant|not part of|only to satisfy|does not depict)[^.\n]*\.?', '', b['text'], flags=re.I)
            prose_parts.append(cleaned)
    raw_ctx = ((question or '') + '\n' + '\n'.join(prose_parts)).strip()
    # Card names are English, so text in another language cannot be matched against them.
    if not raw_ctx or not _reads_as_english(raw_ctx):
        return blocks
    norm_ctx = _norm_search_text(raw_ctx)
    kept = []
    for b in blocks:
        if not isinstance(b, dict):
            kept.append(b)
            continue
        btype = b.get('type')
        if btype == 'molecule' and not _molecule_mentioned(b, raw_ctx, norm_ctx):
            continue
        if btype == 'diagram' and not _diagram_mentioned(b, norm_ctx):
            continue
        kept.append(b)
    visual = lambda items: any(isinstance(b, dict) and b.get('type') in ('molecule', 'diagram') for b in items)
    # "Show me a picture of it" names nothing: never answer a request for a picture without one.
    if _ASKS_FOR_VISUAL.search(question or '') and visual(blocks) and not visual(kept):
        return blocks
    return kept or blocks


# General guidance ("primer GC should be 40-60%") is not a claim about the learner's own sequence.
_GUIDANCE = re.compile(r'\b(?:should|ideal(?:ly)?|typical(?:ly)?|usual(?:ly)?|general(?:ly)?|optimal|recommend\w*|target|aim|between|range|under|below|above|within|less than|more than|greater than|at least|at most|average\w*|common(?:ly)?|concern|threshold|genome|each|per|stack\w*|contribut\w*|penalt\w*)\b|[<>≤≥]|\d\s*(?:-|to)\s*\d+(?:\.\d+)?\s*(?:%|°)', re.I)


def _claims(pattern: str, prose: str):
    """Matches of pattern, skipping sentences that give general guidance instead of a result."""
    for m in re.finditer(pattern, prose, re.I):
        start = max(prose.rfind('\n', 0, m.start()), prose.rfind('. ', 0, m.start())) + 1
        end = re.search(r'\.\s|\n|$', prose[m.end():])
        if not _GUIDANCE.search(prose[start:m.end() + end.start()]):
            yield m


def tool_contradiction_issue(blocks: list) -> str | None:
    """Detect prose numbers/structures contradicting BioEZ's own calculated sequence/rna_fold/primers cards."""
    if any(isinstance(b, dict) and b.get('type') in ('error', 'clarification') for b in blocks):
        return None
    prose = '\n'.join(b.get('text', '') for b in blocks if isinstance(b, dict) and b.get('type') == 'markdown' and isinstance(b.get('text'), str))
    if not prose.strip():
        return None
    norm_prose = prose.replace('\u2212', '-').replace('\u2013', '-').replace('\u2014', '-')

    # 1. Sequence blocks (Biopython).
    seq_blocks = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'sequence' and b.get('kind') in ('dna', 'rna')]
    if seq_blocks:
        gcs, lengths, valid_rc = [], [], set()
        summaries = []
        for sb in seq_blocks:
            facts = dict(sb.get('facts') or [])
            if isinstance(sb.get('length'), int):
                lengths.append(sb['length'])
            m_gc = re.search(r'(\d+(?:\.\d+)?)%', facts.get('GC content', ''))
            if m_gc:
                gcs.append(float(m_gc.group(1)))
            if sb.get('reverse_complement'):
                valid_rc.add(sb['reverse_complement'].upper())
            if sb.get('sequence'):
                valid_rc.add(sb['sequence'].upper())
            parts = [f"length={sb.get('length')} nt"]
            for k in ('GC content', 'Base counts', 'Molecular weight (single strand)', 'Frame +1 translation'):
                if k in facts:
                    parts.append(f"{k}={facts[k]}")
            for k in ('reverse_complement', 'transcript', 'translation'):
                if sb.get(k):
                    parts.append(f"{k}={sb[k]}")
            summaries.append(f"Sequence ({sb.get('label') or sb.get('kind')}): " + '; '.join(parts))
        bad = []
        if gcs:
            for m in _claims(r'GC(?:\s+content|\s*%|\s*percentage)?[^.\n]{0,35}?(\d+(?:\.\d+)?)\s*%', norm_prose):
                val = float(m.group(1))
                if all(abs(val - g) > 1.0 for g in gcs):
                    bad.append(f"prose stated GC {val}% vs calculated {', '.join(f'{g:.1f}%' for g in gcs)}")
                    break
        if len(set(lengths)) == 1:
            true_len = lengths[0]
            for m in _claims(r'(?:length|fragment|sequence\s+(?:is|has|of)|coding\s+fragment)[^.\n]{0,25}?\b(\d{2,4})\s*(?:-|\s)?(?:nt|bp|bases?|nucleotides?)\b|\b(\d{2,4})-(?:nt|bp|base)\s+(?:coding\s+)?(?:fragment|sequence)\b|\(\s*(\d{2,4})\s*(?:nt|bp|bases?|nucleotides?)\s*\)', norm_prose):
                val = int(m.group(1) or m.group(2) or m.group(3))
                if val != true_len and abs(val - true_len) <= 10:
                    bad.append(f"prose stated length {val} nt vs calculated {true_len} nt")
                    break
        if valid_rc:
            for m in _claims(r'reverse\s+complement[^.\n]{0,50}?([ACGTU]{15,})', norm_prose):
                cand = m.group(1).upper()
                if cand not in valid_rc:
                    bad.append(f"prose reverse complement '{cand}' differs from calculated reverse complement")
                    break
        if bad:
            return ('Your prose contradicts BioEZ\'s locally calculated Biopython sequence card (' + '; '.join(bad) + '). '
                    'Rewrite the prose so every number and sequence agrees exactly with these calculated values (keep the same sequence block): '
                    + ' | '.join(summaries))

    # 2. RNA fold blocks (ViennaRNA).
    rna_blocks = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'rna_fold' and isinstance(b.get('mfe'), (int, float))]
    if rna_blocks:
        rb = rna_blocks[0]
        true_mfe = float(rb['mfe'])
        true_struct = rb.get('structure', '')
        true_pairs = rb.get('pairs')
        seq = rb.get('sequence', '')
        true_gc = round(100.0 * sum(1 for c in seq if c in 'GC') / len(seq), 1) if seq else None
        bad = []
        for m in _claims(r'(?:MFE|free\s+energy|ΔG|delta\s*G)[^.\n]{0,35}?(-?\d+(?:\.\d+)?)\s*kcal/mol', norm_prose):
            val = float(m.group(1))
            if abs(val - true_mfe) > 0.5:
                bad.append(f"prose stated MFE {val} kcal/mol vs ViennaRNA {true_mfe:.2f} kcal/mol")
                break
        if true_struct:
            for m in re.finditer(r'(?<![A-Za-z0-9])([().]{10,})(?![A-Za-z0-9])', norm_prose):
                cand = m.group(1)
                if '(' in cand and ')' in cand and cand != true_struct and cand not in true_struct:
                    bad.append(f"prose dot-bracket '{cand}' differs from ViennaRNA '{true_struct}'")
                    break
        if true_gc is not None:
            for m in _claims(r'GC(?:\s+content|\s*%)?[^.\n]{0,30}?(\d+(?:\.\d+)?)\s*%', norm_prose):
                val = float(m.group(1))
                if abs(val - true_gc) > 1.5:
                    bad.append(f"prose stated GC {val}% vs actual {true_gc:.1f}%")
                    break
        if bad:
            return (f"Your prose contradicts BioEZ's locally calculated ViennaRNA rna_fold card ({'; '.join(bad)}). "
                    f"Rewrite the prose so every metric and structure agrees with ViennaRNA (keep the same rna_fold block): "
                    f"length={len(seq)} nt; GC={true_gc}%; structure={true_struct}; pairs={true_pairs}; MFE={true_mfe:.2f} kcal/mol.")

    # 3. Primers blocks (primer3).
    primer_blocks = [b for b in blocks if isinstance(b, dict) and b.get('type') == 'primers' and isinstance(b.get('primers'), list)]
    if primer_blocks:
        pb = primer_blocks[0]
        plist = pb['primers']
        pair = pb.get('pair') if isinstance(pb.get('pair'), dict) else pb
        true_gcs = [float(p['gc']) for p in plist if isinstance(p.get('gc'), (int, float))]
        true_tms = [float(p['tm']) for p in plist if isinstance(p.get('tm'), (int, float))]
        tm_diff = pair.get('tm_difference') if isinstance(pair, dict) else None
        cross_dg = pair.get('cross_dimer_dg') if isinstance(pair, dict) else None
        bad = []
        if isinstance(tm_diff, (int, float)):
            for m in _claims(r'(?:Tm\s+difference|Δ\s*Tm|delta\s*Tm)[^.\n]{0,30}?(\d+(?:\.\d+)?)\s*°?\s*C', norm_prose):
                val = float(m.group(1))
                if abs(val - float(tm_diff)) > 0.35:
                    bad.append(f"prose stated Tm difference {val} °C vs primer3 {float(tm_diff):.1f} °C")
                    break
        if isinstance(cross_dg, (int, float)):
            for m in _claims(r'(?:cross-?dimer|heterodimer)[^.\n]{0,40}?(-?\d+(?:\.\d+)?)\s*kcal/mol', norm_prose):
                val = float(m.group(1))
                if abs(val - float(cross_dg)) > 1.0:
                    bad.append(f"prose stated cross-dimer {val} kcal/mol vs primer3 {float(cross_dg):.2f} kcal/mol")
                    break
        if true_gcs:
            for m in _claims(r'(?:forward|reverse|primer)[^.\n]{0,35}?GC(?:\s+content)?[^.\n]{0,20}?(\d+(?:\.\d+)?)\s*%', norm_prose):
                val = float(m.group(1))
                if all(abs(val - g) > 1.2 for g in true_gcs):
                    bad.append(f"prose stated primer GC {val}% vs primer3 {', '.join(f'{g:.1f}%' for g in true_gcs)}")
                    break
        if true_tms:
            names = '|'.join(['forward', 'reverse', 'primer', *(re.escape(str(p['name'])) for p in plist if p.get('name'))])
            for m in _claims(rf'(?:{names})[^.\n]{{0,35}}?Tm[^.\n]{{0,15}}?(\d{{2}}(?:\.\d+)?)\s*°?\s*C', norm_prose):
                val = float(m.group(1))
                if all(abs(val - t) > 0.6 for t in true_tms):
                    bad.append(f"prose stated primer Tm {val} °C vs primer3 {', '.join(f'{t:.1f} °C' for t in true_tms)}")
                    break
        if bad:
            details = '; '.join(
                f"{p.get('name')}: len={p.get('length')} nt, GC={p.get('gc')}%, Tm={p.get('tm')} °C, hairpin={p.get('hairpin_dg')} kcal/mol, self_dimer={p.get('self_dimer_dg')} kcal/mol"
                for p in plist
            )
            return (f"Your prose contradicts BioEZ's locally calculated primer3 card ({'; '.join(bad)}). "
                    f"Rewrite the prose and diagnosis so every number matches primer3 exactly (keep the same primers block): "
                    f"{details}; tm_difference={tm_diff} °C; cross_dimer_dg={cross_dg} kcal/mol.")
    return None


def error_block(text):
    return {'id':str(uuid4()), 'type':'error', 'text':clean_prose(text)}

def restored_block(block):
    try:
        if not isinstance(block,dict):
            raise ValueError('Invalid saved block.')
        if block.get('type') in ('markdown','error') and not isinstance(block.get('text'),str):
            raise ValueError('Invalid saved text.')
        if block.get('type')=='reaction' and block.get('arrow') not in (None,'forward','equilibrium','no_reaction'):
            block={**block,'arrow':'forward'}
        return clean_prose(block)
    except (KeyError,TypeError,ValueError,RuntimeError):
        return error_block('This saved diagram could not be displayed. Other parts of your chat are still available.')

def context_content(value):
    if isinstance(value,list):
        return [context_content(v) for v in value]
    if isinstance(value,dict):
        return {k:context_content(v) for k,v in value.items() if k not in ('svg','svg_changes','encoding','id','name_source','atom_charges','validation_notes','references')}
    return value

def create_app(directory: Path, token: str, credentials=None, provider_factory=Provider):
    background_tasks: set[asyncio.Task] = set()

    def spawn_background(coro):
        bg = asyncio.create_task(coro)
        background_tasks.add(bg)
        bg.add_done_callback(background_tasks.discard)
        return bg

    @asynccontextmanager
    async def lifespan(_app):
        # Prewarm the biology worker asynchronously after server bind so boot never blocks.
        spawn_background(asyncio.to_thread(prewarm))
        try:
            yield
        finally:
            pending = list(background_tasks)
            for bg in pending:
                bg.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            if cloud:
                await cloud.close()
            await close_shared_client()

    app = FastAPI(docs_url=None,redoc_url=None,openapi_url=None,lifespan=lifespan)
    store, vault = Store(directory), credentials or Credentials(directory)
    # Before anyone signs in. Accounts have their own settings and keys once backup is available.
    base_store, base_vault = store, vault
    settings_store = store
    cloud = None
    account_stores, account_vaults = {}, {}
    request_store = ContextVar('request_store')

    async def pin_store():
        # A quiz still being written when someone switches account is saved to the account that asked for it.
        request_store.set(store)

    @app.post('/history/session')
    async def history_session(payload: dict):
        # Each account has its own chats and study data. When a backup service is set, each also has its own AI service
        # and keys, so one person's key never reaches another's backup; a token switches the backup itself on.
        nonlocal cloud, store, settings_store, vault
        if app.state.busy:
            raise HTTPException(409,'Finish the current answer before switching accounts.')
        from .cloud_history import CloudHistory, ENDPOINT, account_folder_name
        previous, cloud = cloud, None
        if previous:
            await previous.close()
        store, settings_store, vault = base_store, base_store, base_vault
        if payload.get('subject'):
            folder = account_folder_name(payload['subject'])
            home = directory / 'accounts' / folder
            if folder not in account_stores:
                account_store = Store(home)
                move_history(base_store, account_store)
                account_stores[folder] = account_store
            store = account_stores[folder]
            if ENDPOINT:
                account_vault = account_vaults.setdefault(folder, Credentials(home) if credentials is None else type(credentials)())
                move_services(base_store, base_vault, store, account_vault)
                settings_store, vault = store, account_vault
                if payload.get('token'):
                    # Session-only keys are never saved anywhere, and evaluation runs borrow another profile's keys.
                    cred_override = (not getattr(sys, 'frozen', False)) and bool(os.environ.get('BIOEZ_CREDENTIALS_FILE'))
                    sync_keys = not (os.environ.get('BIOEZ_SESSION_ONLY') == '1' or cred_override)
                    cloud = CloudHistory(store, vault, payload['token'], sync_keys, mark_key)
        key_reads.clear()
        app.state.store, app.state.vault, app.state.cloud = store, vault, cloud
        return {'ok':True}

    catalog = Catalog(Path(directory)/'model-catalog.json')
    app.state.store, app.state.vault, app.state.busy = store, vault, False
    app.state.cloud = None
    app.state.background_tasks = background_tasks
    key_reads={}
    biology_slots=asyncio.Semaphore(2)

    async def native_work(operation,payload,timeout=25,wait=5):
        try:
            await asyncio.wait_for(biology_slots.acquire(),wait)
        except asyncio.TimeoutError as exc:
            raise ProcessingError('Other structures are still being processed. Wait a moment, then try this view again.') from exc
        try:
            return await process_biology(operation,payload,timeout=timeout)
        finally:
            biology_slots.release()

    # Names of accounts that have a stored key (never the keys themselves), so the settings
    # dialog can mark services as "Key saved" without reading each saved key.
    def key_marked(name):
        return name in (settings_store.config(3) or [])
    def mark_key(name,present):
        marked=set(settings_store.config(3) or [])
        if (name in marked)!=present:
            settings_store.save_config(sorted(marked|{name} if present else marked-{name}),3)

    def key_saved(name):
        if cloud:
            cloud.key_changed(name)

    STORE_TIMEOUT='Saved keys could not be read in time. Enter your key for this session.'

    async def read_key(name):
        # Reading saved keys runs off the event loop. Keep health,
        # cancellation and the rest of the chat responsive while that happens.
        task=key_reads.get(name)
        if task is None or task.done():
            task=key_reads[name]=asyncio.create_task(asyncio.to_thread(vault.get,name))
        try:
            value = await asyncio.wait_for(asyncio.shield(task),3)
            if value:
                mark_key(name,True)
            # A later successful read means the store is unlocked again.
            if vault.warning==STORE_TIMEOUT:
                vault.warning=''
            return value
        except asyncio.TimeoutError:
            vault.warning=STORE_TIMEOUT
            return None

    @app.middleware('http')
    async def authenticate(request: Request, call_next):
        auth = request.headers.get('authorization','')
        if not secrets.compare_digest(auth.encode(), f'Bearer {token}'.encode()):
            return JSONResponse({'detail':'Unauthorized'}, status_code=401)
        return await call_next(request)

    @app.get('/health')
    async def health():
        # Read the actual schema; SELECT 1 alone would miss a damaged/missing DB.
        try:
            store.db.execute('SELECT id FROM settings LIMIT 1').fetchall()
            store.db.execute('SELECT id FROM conversations LIMIT 1').fetchall()
        except Exception:
            return JSONResponse({'ok':False,'checks':{'database':False}},status_code=503)
        return {'ok':True,'checks':{'database':True}}

    async def get_config_key():
        config = settings_store.config()
        if not config:
            raise HTTPException(400,'Choose an API provider and model in Settings first.')
        if keyless(config):
            return config,''
        key = await read_key(account(config))
        if not key:
            raise HTTPException(400,'Enter an API key in Settings first.')
        return config,key

    class CitationRequest(BaseModel):
        citation: str = Field(min_length=15,max_length=600)

    @app.post('/references/resolve')
    async def resolve_citation(payload: CitationRequest):
        from .citations import resolve
        return await resolve(payload.citation)

    @app.get('/config')
    async def config_get():
        config = settings_store.config()
        local = bool(config and keyless(config))
        has_key = bool(config and not local and await read_key(account(config)))
        # Which services already have a stored key, so the settings dialog can show it per card.
        hosted_endpoints = ('https://integrate.api.nvidia.com/v1','https://openrouter.ai/api/v1','https://models.github.ai/inference')
        accounts = {'gemini':'gemini:','openai':'openai:','anthropic':'anthropic:','nvidia':'compatible:https://integrate.api.nvidia.com/v1','openrouter':'compatible:https://openrouter.ai/api/v1','github':'compatible:https://models.github.ai/inference'}
        if config and config['provider']=='compatible' and config.get('endpoint') not in hosted_endpoints:
            accounts['compatible'] = account(config)
        # Local and keyless modes never read saved keys.
        saved_keys = {} if local else {name:bool(config and value==account(config) and has_key) or key_marked(value) for name,value in accounts.items()}
        vision=settings_store.config(2)
        vision_key=bool(vision and (keyless(vision) or await read_key('vision:'+account(vision))))
        vision_accounts={**accounts,'compatible':account(vision)} if vision and vision['provider']=='compatible' and vision.get('endpoint') not in hosted_endpoints else accounts
        vision_saved_keys={name:bool(vision and value==account(vision) and vision_key and not keyless(vision)) or key_marked('vision:'+value) for name,value in vision_accounts.items()}
        capability=Provider(vision,'').image_support() if vision and vision_key else Provider(config,'').image_support() if config else 'unknown'
        return {'config':config,'has_key':has_key,'ready':local or has_key,'warning':'' if local else vault.warning,'saved_keys':saved_keys,'image_support':capability,'vision_config':vision,'vision_has_key':vision_key,'vision_saved_keys':vision_saved_keys}

    async def save_settings(config, slot, prefix, missing_url):
        # Chat model (slot 1) and Image reader (slot 2, keys under 'vision:') save the same way.
        data = config.model_dump(exclude={'api_key'})
        if config.provider == 'compatible' and not config.endpoint:
            raise HTTPException(400,missing_url)
        if data['model']=='auto':
            # Automatic: try the strongest listed models and keep the best that answers.
            key=config.api_key or ('' if keyless(data) else await read_key(prefix+account(data)))
            try:
                best,backups=await autopick.pick(data,key,provider_factory)
            except ProviderError as exc:
                raise HTTPException(400,str(exc)) from exc
            if not best:
                # A sign-in hands its key over only once, so keep it. A key that is already saved stays as it is:
                # when nothing answers, there is no telling whether the new one is any good.
                name=prefix+account(data)
                saved=bool(config.api_key) and not key_marked(name) and not await read_key(name)
                if saved:
                    vault.set(name,config.api_key)
                    key_saved(name)
                    mark_key(name,True)
                raise HTTPException(400,('Your key is saved, but none' if saved else 'None')+' of the models this key lists answered just now. Try again in a minute, or choose a model yourself.')
            data.update(model=best,fallbacks=backups)
        if config.api_key and not keyless(data):
            vault.set(prefix+account(data),config.api_key)
            key_saved(prefix+account(data))
            mark_key(prefix+account(data),True)
        settings_store.save_config(data,slot)
        return await config_get()

    def forget_key(name):
        try:
            vault.delete(name)
            key_saved(name)
            mark_key(name,False)
        except RuntimeError as exc:
            raise HTTPException(503,str(exc)) from exc

    @app.put('/config')
    async def config_put(config: ProviderConfig):
        return await save_settings(config,1,'','A compatible API requires a base URL.')

    @app.put('/config/vision')
    async def vision_put(config: ProviderConfig):
        return await save_settings(config,2,'vision:','An image-reading API requires a base URL.')

    @app.delete('/config/vision')
    async def vision_delete():
        config=settings_store.config(2)
        if config:
            forget_key('vision:'+account(config))
        settings_store.db.execute('DELETE FROM settings WHERE id=2')
        settings_store.db.commit()
        return await config_get()

    async def vision_provider():
        config=settings_store.config(2)
        if not config:
            raise ProviderError('Configure the Image reader first.')
        key='' if keyless(config) else await read_key('vision:'+account(config))
        if not key and not keyless(config):
            raise ProviderError('Enter the image-reading API key in Model & API.')
        return provider_factory(config,key)

    @app.post('/config/vision/test')
    async def vision_test():
        try:
            provider=await vision_provider()
            # Exercise image transport, not merely a text-only ping.
            import base64
            from io import BytesIO
            from PIL import Image
            sample=BytesIO()
            Image.new('RGB',(128,128),'white').save(sample,format='PNG')
            image=base64.b64encode(sample.getvalue()).decode()
            await interpret_images([{'role':'user','content':{'text':'Describe whether this image contains a readable structure.','images':[{'mime':'image/png','data':image}]}}],provider)
            return {'ok':True}
        except ProviderError as exc:
            raise HTTPException(502,str(exc)) from exc

    @app.delete('/credentials')
    async def credentials_delete():
        config = settings_store.config()
        if config:
            forget_key(account(config))
        return await config_get()

    @app.post('/config/models')
    async def available_models(request: GeminiModelsRequest):
        config = {'provider':request.provider,'endpoint':request.endpoint,'auth_mode':request.auth_mode,'model':''}
        no_key = keyless(config)
        key = '' if no_key else request.api_key or await read_key(('vision:' if request.credential_slot=='vision' else '')+account(config))
        if not key and not no_key:
            raise HTTPException(400,'Enter the API or gateway key first, then load models.')
        try:
            # What each model can do is extra detail from models.dev; without it the list is as the service gave it.
            return {'models':await catalog.describe(await provider_factory(config,key).models(),request.provider,request.endpoint or '')}
        except (ProviderError,ProcessingError) as exc:
            raise HTTPException(502,str(exc)) from exc

    @app.post('/config/test')
    async def connection_test():
        config,key = await get_config_key()
        try:
            # Exercise the same schema and validation as chat, not a weaker plain-text ping.
            chunks = []
            async for chunk in provider_factory(config,key).stream([{'role':'user','content':'Say hello in one short markdown block.'}]):
                chunks.append(chunk)
                if sum(map(len,chunks)) > 200000:
                    raise ProviderError('The provider test response exceeded the size limit.')
            blocks,failed = await native_work('answer',''.join(chunks))
            if failed:
                raise ProviderError('The provider connected but did not produce a valid BioEZ answer. Try a different text model.')
            return {'ok':True}
        except (ProviderError,ProcessingError) as exc:
            raise HTTPException(502,str(exc)) from exc

    @app.get('/conversations')
    async def conversations():
        return await cloud.listing() if cloud else store.conversations()

    @app.post('/protein/structure')
    async def protein_structure(payload: dict):
        from .bio_tools import protein_structure as fetch_structure
        pdb=payload.get('pdb') if isinstance(payload,dict) else None
        if not isinstance(pdb,str):
            raise HTTPException(400,'Use a four-character PDB ID.')
        try:
            return await fetch_structure(pdb)
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc
        except Exception as exc:
            raise HTTPException(502,'The RCSB PDB could not be reached; check your connection and retry.') from exc

    async def restore_many(blocks):
        return [restored_block(block) for block in blocks]

    @app.get('/conversations/search')
    async def conversation_search(q: str = ''):
        if len(q)>200:
            raise HTTPException(400,'Search is limited to 200 characters.')
        return store.search(q.strip()) if q.strip() else []

    @app.post('/conversations/{cid}/rewind')
    async def conversation_rewind(cid: str, payload: ConversationRewind):
        if app.state.busy:
            raise HTTPException(409,'Stop the current answer before retrying.')
        if not store.exists(cid):
            raise HTTPException(404,'Conversation not found.')
        try:
            store.rewind_to(cid,payload.before_message_id)
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc
        return {'id':cid,'messages':store.messages(cid)}

    @app.post('/conversations/{cid}/suggest')
    async def conversation_suggest(cid: str, payload: SuggestRequest):
        """One next question for the chosen mode or command, about this conversation's topic."""
        if not store.exists(cid):
            raise HTTPException(404,'Conversation not found.')
        config,key=await get_config_key()
        recent=[]
        for message in store.messages(cid)[-4:]:
            content=message['content']
            text=content.get('text','') if isinstance(content,dict) else ' '.join(b.get('text') or b.get('caption') or b.get('label') or '' for b in content if isinstance(b,dict))
            recent.append(('Learner: ' if message['role']=='user' else 'Tutor: ')+text[:1200])
        style={'concise':'a quick factual question','balanced':'a "why" or "how" question that needs an explanation'}[payload.mode]
        task=f'a request for the /{payload.command} command ({COMMANDS[payload.command].split(".")[0]})' if payload.command in COMMANDS else style
        try:
            reply=await ask_plain(config,key,'Conversation so far:\n'+'\n'.join(recent)+f'\n\nWrite the single most useful next message the learner could send: {task}, about the same topic. Under 12 words, no quotes, no command prefix. Reply with the message only.')
        except (ProviderError,TimeoutError) as exc:
            raise HTTPException(502,str(exc)) from exc
        return {'question':clean_next_question(reply)}

    @app.get('/conversations/{cid}')
    async def conversation(cid: str):
        if cloud:
            await cloud.hydrate(cid)
        if not store.exists(cid):
            raise HTTPException(404,'Conversation not found.')
        messages=store.messages(cid)
        restored=iter(await restore_many([block for message in messages if message['role']=='assistant' for block in message['content']]))
        for message in messages:
            if message.get('response_style')=='mechanism':
                message['response_style']='balanced'
            if message['role']=='user' and isinstance(message.get('content'),dict) and message['content'].get('command') in ('synthesis','nomenclature','lab','spectra'):
                message['content']={**message['content'],'command':None}
            if message['role']=='assistant':
                message['content']=[next(restored) for block in message['content']]
        return {'id':cid,'messages':messages}

    @app.patch('/conversations/{cid}')
    async def conversation_update(cid: str, payload: ConversationUpdate):
        if cloud and not store.exists(cid):
            await cloud.hydrate(cid)
        if not store.exists(cid):
            raise HTTPException(404,'Conversation not found.')
        title = payload.title.strip()
        if not title:
            raise HTTPException(400,'Enter a conversation name.')
        store.update_conversation(cid, title, payload.pinned, payload.archived)
        return {'ok':True}

    @app.delete('/conversations/{cid}')
    async def conversation_delete(cid: str):
        if app.state.busy:
            raise HTTPException(409,'Stop the current answer before deleting a conversation.')
        if cloud and not store.exists(cid):
            cloud.forget(cid)
        else:
            store.delete(cid)
        return {'ok':True}

    def chat_title(reply):
        """A 2-3 word sidebar name from the model's reply, or '' when it is unusable."""
        line=(reply or '').strip().splitlines()[0] if (reply or '').strip() else ''
        words=re.sub(r'[^\w\s()+-]','',line).split()[:3]
        return ' '.join(w if any(c.isupper() or c.isdigit() for c in w) else w[:1].upper()+w[1:] for w in words) if len(words)>=2 else ''

    GENERIC=re.compile(r'^(none|n/?a|(general |basic |intro(ductory)? )?(biology|chem)( (chat|help|question|questions|tutor|tutoring|session|conversation|basics|discussion))?|(biology )?(chat|greeting|greetings|hello|hi|conversation|new chat|untitled)( chat)?)$',re.I)
    casual_titles=set()  # chats named from small talk, renamed at their first biology question
    def generic_title(title):
        """Names that say nothing about the chat's topic."""
        return not title or bool(GENERIC.match(title.strip()))

    def decisions():
        if getattr(sys, 'frozen', False):
            return True
        return os.environ.get('BIOEZ_MODEL_DECISIONS')!='0'

    async def ask_plain(config,key,instruction):
        """The model's raw reply to a short decision request (no answer formatting)."""
        chunks=[]
        async with asyncio.timeout(45):
            async for chunk in provider_factory(config,key).stream([{'role':'user','content':{'text':instruction,'images':[]}}],system='Reply exactly as instructed, with nothing else.'):
                chunks.append(chunk)
        return ''.join(chunks)

    @app.post('/chat')
    async def chat(payload: ChatRequest, request: Request):
        config,key = await get_config_key()
        chat_store, chat_settings_store = store, settings_store
        if app.state.busy:
            raise HTTPException(409,'An answer is already being generated.')
        if payload.conversation_id and not chat_store.exists(payload.conversation_id):
            raise HTTPException(404,'Conversation not found.')
        history = chat_store.messages(payload.conversation_id)[-24:] if payload.conversation_id else []
        # Coalesce consecutive turns after cancellation or a failed response.
        messages = []
        for item in history:
            content = item['content']
            if item['role'] == 'assistant':
                content = [b for b in content if b.get('type') != 'error']
                if not content:
                    continue
                content = json.dumps({'blocks':context_content(content)})
            elif not isinstance(content,dict):
                content = {'text':str(content),'images':[]}
            if messages and messages[-1]['role'] == item['role'] and (item['role']=='assistant' or not (content.get('images') or messages[-1]['content'].get('images'))):
                if item['role']=='user':
                    messages[-1]['content']['text'] += '\n\n' + content.get('text','')
                    messages[-1]['content']['images'].extend(content.get('images',[]))
                else: messages[-1]['content'] += '\n\n' + content
            else:
                messages.append({'role':item['role'],'content':content})
        current = {'command':payload.command,'text':payload.text.strip(),'images':[image.model_dump() for image in payload.images]}
        if messages and messages[-1]['role']=='user' and not (current['images'] or messages[-1]['content'].get('images')):
            messages[-1]['content']['text'] += '\n\n' + current['text']
            messages[-1]['content']['images'].extend(current['images'])
        else:
            messages.append({'role':'user','content':current})
        if sum(len(json.dumps(m['content'])) for m in messages)>34_000_000:
            raise HTTPException(400,'This conversation is too long. Start a new conversation.')

        async def events():
            nonlocal messages
            def event(kind,**values):
                return json.dumps({'type':kind,**values})+'\n'
            task = None
            cid = payload.conversation_id
            acquired = False
            try:
                if app.state.busy:
                    yield event('error',message='An answer is already being generated.')
                    return
                app.state.busy = True
                acquired = True
                cid = payload.conversation_id or chat_store.create(payload.text.strip() or 'Image question')
                user_id = chat_store.add(cid,'user',current)
                yield event('start',conversation_id=cid,user_id=user_id)
                pending_observations=[]
                command,question = payload.command,payload.text
                if command:
                    prefix,remainder=split_command(question)
                    if prefix==command:question=remainder
                quick = None
                if not payload.images and command in (None,'calc'):
                    from .local_tools import answer as local_answer
                    local=await asyncio.to_thread(local_answer,question)
                    if local:quick={'id':str(uuid4()),'type':'markdown','text':local}
                if quick:
                    blocks = [quick]
                else:
                    image_turns=[m for m in messages if m['role']=='user' and isinstance(m['content'],dict) and m['content'].get('images')]
                    if image_turns and (chat_settings_store.config(2) or all(m['content'].get('image_observations') for m in image_turns)):
                        yield event('status',message='Reading your images…')
                        async def read_images():
                            try:
                                reader=await vision_provider() if any(not m['content'].get('image_observations') for m in image_turns) else None
                                return await interpret_images(messages,reader)
                            except ProviderError as exc:
                                raise ProviderError('Image reader: '+str(exc)) from exc
                        task=asyncio.create_task(read_images())
                        while not task.done():
                            await asyncio.wait({task},timeout=0.25)
                            if await request.is_disconnected():
                                task.cancel()
                                return
                        messages=await task
                        # Keep observations beside the original image for follow-up turns, but only
                        # after an answer succeeds, so Retry can re-read with a different image reader.
                        def keep_observations():
                            with chat_store.db:
                                for previous in history:
                                    if previous['role']=='user' and isinstance(previous['content'],dict) and previous['content'].get('image_observations'):
                                        chat_store.db.execute('UPDATE messages SET content=? WHERE id=?',(json.dumps(previous['content']),previous['id']))
                                chat_store.db.execute('UPDATE messages SET content=? WHERE id=?',(json.dumps(current),user_id))
                        pending_observations.append(keep_observations)
                    notices=collections.deque()
                    deltas=collections.deque()
                    wake=asyncio.Event()
                    async def collect(msgs, emit_deltas=False):
                        chunks,size = [],0
                        if command:
                            # Restate the command's contract beside the question itself; small models
                            # follow the user turn more reliably than the system prompt.
                            last=next((i for i in range(len(msgs)-1,-1,-1) if msgs[i]['role']=='user' and isinstance(msgs[i]['content'],dict)),None)
                            if last is not None:
                                content=msgs[last]['content']
                                text=content.get('text','')
                                if text.lstrip().startswith('/'+command):
                                    msgs=[*msgs[:last],{**msgs[last],'content':{**content,'text':split_command(text)[1]+'\n\n'+COMMANDS[command]}},*msgs[last+1:]]
                        def switched(stalled,next_model):
                            # A stalled model hands over to the next working backup; the one that
                            # answers becomes the saved choice so later questions start there.
                            if stalled:
                                notices.append(f'{stalled.split("/")[-1]} is not responding; trying {next_model.split("/")[-1]}…')
                            else:
                                saved=chat_settings_store.config(1) or config
                                chat_settings_store.save_config({**saved,'model':next_model,'fallbacks':[m for m in [saved['model'],*saved.get('fallbacks',[])] if m!=next_model][:4]},1)
                                notices.append(f'Answered by {next_model.split("/")[-1]}; it is now your model.')
                            wake.set()
                        extractor = StreamProseExtractor() if emit_deltas else None
                        async for chunk in autopick.stream_with_fallback(config,key,provider_factory,msgs,answer_system(build_system(),payload.response_style,payload.level)+(('\n'+COMMANDS[command]) if command else ''),switched):
                            size += len(chunk)
                            if size > 200000:
                                raise ProviderError('The answer exceeded the size limit. Try a narrower question.')
                            chunks.append(chunk)
                            if extractor is not None:
                                piece = extractor.feed(chunk)
                                if piece:
                                    deltas.append(piece)
                                    wake.set()
                        if extractor is not None:
                            tail = extractor.finish()
                            if tail:
                                deltas.append(tail)
                                wake.set()
                        raw=''.join(chunks)
                        # Opt-in evaluation capture: only synthetic test prompts/answers, never in packaged builds.
                        # Never record config, HTTP headers, or provider credentials.
                        capture='' if getattr(sys, 'frozen', False) else os.environ.get('BIOEZ_EVAL_CAPTURE')
                        if capture:
                            destination=Path(capture)
                            destination.mkdir(parents=True,exist_ok=True)
                            (destination/(str(uuid4())+'.json')).write_text(json.dumps({'question':payload.text,'mode':payload.response_style,'answer':raw}),encoding='utf8')
                        return raw
                    # Careful mode: biology block failures get up to MAX_REPAIRS focused
                    # repair rounds. Style-only problems get one. The best attempt wins:
                    # valid beats broken; between broken attempts, more valid parts wins
                    # (ties go to the newer attempt).
                    def better(new,old):
                        if new[1]!=old[1]:
                            return not new[1]
                        if new[1]:
                            return sum(b['type']!='error' for b in new[0])>=sum(b['type']!='error' for b in old[0])
                        return True
                    best=None;raws=[]
                    for attempt in range(1+MAX_REPAIRS):
                        yield event('status',message=f'Checking the drawings carefully (round {attempt} of {MAX_REPAIRS})…' if attempt else 'Generating your answer…')
                        deltas.clear()
                        wake.clear()
                        task = asyncio.create_task(collect(messages, emit_deltas=(attempt == 0)))
                        waited_since = asyncio.get_running_loop().time()
                        next_update = waited_since + 15
                        while not task.done():
                            wake_waiter = asyncio.create_task(wake.wait())
                            try:
                                _, pending = await asyncio.wait({task, wake_waiter}, timeout=0.25, return_when=asyncio.FIRST_COMPLETED)
                            finally:
                                if not wake_waiter.done():
                                    wake_waiter.cancel()
                                    try:
                                        await wake_waiter
                                    except asyncio.CancelledError:
                                        pass
                            wake.clear()
                            while notices:
                                yield event('status',message=notices.popleft())
                            if deltas:
                                combined = clean_prose(''.join(deltas))
                                deltas.clear()
                                if combined:
                                    yield event('draft_delta',delta=combined)
                            now = asyncio.get_running_loop().time()
                            if now >= next_update and not task.done():
                                yield event('status',message=f'Waiting for the provider to finish… {int(now-waited_since)} seconds. You can cancel.')
                                next_update = now + 15
                            if await request.is_disconnected():
                                task.cancel()
                                return
                        raw = await task
                        while notices:
                            yield event('status',message=notices.popleft())
                        if deltas:
                            combined = clean_prose(''.join(deltas))
                            deltas.clear()
                            if combined:
                                yield event('draft_delta',delta=combined)
                        yield event('status',message='Validating structures and formatting…')
                        processing = task = asyncio.create_task(native_work('answer', raw, timeout=60, wait=60))
                        while not processing.done():
                            await asyncio.wait({processing},timeout=0.1)
                            if await request.is_disconnected():
                                processing.cancel()
                                await asyncio.gather(processing,return_exceptions=True)
                                return
                        try:
                            blocks,failed = await processing
                        except ProcessingError as exc:
                            # Keep the explanation readable even if the drawings could not be processed.
                            prose = readable_fallback(raw)
                            blocks = ([{'id':str(uuid4()),'type':'markdown','text':prose}] if prose else [])+[error_block(str(exc))]
                            failed = True
                        blocks = filter_unmentioned_cards(blocks, question)
                        style_or_cmd = command_issue(command,blocks) if command else style_issue(blocks,payload.response_style,question)
                        tool_issue = tool_contradiction_issue(blocks) if not failed else None
                        issue = style_or_cmd or tool_issue
                        raws.append(raw)
                        outcome=(blocks,failed,raw)
                        if best is None or better(outcome,best):
                            best=outcome
                        # Stop when valid, or when a valid answer is in hand and its one style/tool
                        # repair has been tried, or after the last repair round.
                        if (not failed and not issue) or (not best[1] and attempt) or attempt==MAX_REPAIRS:
                            break
                        # Repair with this round's specific problems.
                        messages = [*messages,{'role':'assistant','content':raw},{'role':'user','content':'Repair the answer JSON, biology, and selected answer mode. Return the complete answer with valid blocks. Answer only this current learner question (earlier turns are context, not the task): '+json.dumps(question)+'. Do not switch back to an earlier topic. Do not mention validation, previous answers, internal retries, or the repair request. Validation issues: '+json.dumps([b['text'] for b in blocks if b['type']=='error']+([issue] if issue else []))}]
                    blocks,failed,raw=best
                    blocks = filter_unmentioned_cards(blocks, question)
                    if attempt and failed and all(block['type']=='error' for block in blocks):
                        recovered = task = asyncio.create_task(native_work('partial',[raws[0],raws[-1]]))
                        recovered = await recovered
                        if recovered:
                            blocks=recovered
                        else:
                            prose = readable_fallback(raws[0]) or readable_fallback(raws[-1])
                            if prose:
                                blocks = [{'id':str(uuid4()),'type':'markdown','text':prose},error_block('Structure diagrams were unavailable for this answer. Please try again.')]
                    if attempt:
                        remaining_style=command_issue(command,blocks) if command else style_issue(blocks,payload.response_style,question)
                        if remaining_style:
                            blocks.append(error_block('The model did not fully follow the selected answer mode. Retry this answer for the requested explanation style.'))
                # Predictive follow-ups (model-proposed first, then built from the answer),
                # kept beside the answer rather than inside its blocks.
                follow_ups=[]
                if any(block['type'] not in ('error','clarification') for block in blocks):
                    try:
                        proposed=decode_answer(raw).get('follow_ups') if not quick else None
                    except (ValueError,TypeError,AttributeError,NameError):
                        proposed=None
                    follow_ups=suggest_followups(blocks,proposed)
                # Validation messages are written for the model. When the answer still has
                # content, the learner gets one plain note instead of the technical text.
                technical=[block for block in blocks if block['type']=='error' and not block['text'].startswith(('Structure diagrams were unavailable','The model did not fully follow'))]
                if technical and command in ('calc','stepbystep','practice') and any(block['type']=='markdown' for block in blocks):
                    # These answers stand on their text; an optional drawing that failed is left out quietly.
                    blocks=[block for block in blocks if block not in technical]
                    technical=[]
                if technical and any(block['type'] not in ('error','clarification') for block in blocks):
                    blocks=[block for block in blocks if block not in technical]+[error_block('Part of this answer could not be drawn and checked, so it is left out. Retry for a complete answer.')]
                blocks=move_references(clean_prose(blocks))
                follow_ups=clean_prose(follow_ups)
                mid = chat_store.add(cid,'assistant',blocks,response_style=payload.response_style,follow_ups=follow_ups)
                if any(block['type']!='error' for block in blocks):
                    for keep in pending_observations:
                        keep()
                for block in blocks:
                    yield event('block',block=block)
                yield event('done',message_id=mid,response_style=payload.response_style,follow_ups=follow_ups)
                title_prompt = None
                if decisions() and any(block['type']!='error' for block in blocks) and not await request.is_disconnected():
                    asked=chat_store.questions(cid)
                    chat=next((c for c in chat_store.conversations() if c['id']==cid),{})
                    old_title=chat.get('title','')
                    asked_texts=[(m['content'].get('text','') if isinstance(m['content'],dict) else str(m['content']))[:160] for m in chat_store.messages(cid) if m['role']=='user']
                    # Until the chat has a real topic name (it still shows the first question, or a generic
                    # name such as "Biology Chat"), try again after every question; then every 5 questions.
                    unnamed=not chat_store.renamed(cid) and (cid in casual_titles or old_title.strip()==(asked_texts[0].strip()[:80] if asked_texts else '') or generic_title(old_title))
                    if asked==1 or unnamed or asked%5==0:
                        title_prompt=('Name this biology chat in 2 or 3 words, Title Case, no quotes or punctuation, naming its biology topic (a biology topic or concept). If there is no biology topic yet (a greeting or small talk), reply CASUAL: followed by a 2 or 3 word Title Case name for what was said, such as CASUAL: Friendly Greeting. Cover the whole chat but lean toward the latest questions'
                                +(f'; the current name is "{old_title}", so give a clearly different name that shows where the chat has moved' if asked>1 else '')+'.\n'
                                +(f'Earlier questions:\n'+'\n'.join(asked_texts[:-5])[-1200:]+'\n' if len(asked_texts)>5 else '')
                                +'Latest questions:\n'+'\n'.join(asked_texts[-5:]))
                if acquired:
                    app.state.busy = False
                    acquired = False
                if title_prompt:
                    async def _run_auto_title(target_store=chat_store, target_cid=cid, target_config=config, target_key=key, prompt_text=title_prompt):
                        try:
                            reply=((await ask_plain(target_config,target_key,prompt_text)) or '').strip()
                            # A casual name is polished now but replaced once the chat has a biology topic.
                            casual=bool(re.match(r'casual\s*:',reply,re.I))
                            title=chat_title(re.sub(r'^casual\s*:\s*','',reply,flags=re.I))
                            if title and (casual or not generic_title(title)):
                                if target_store.exists(target_cid):
                                    target_store.auto_title(target_cid,title)
                                    (casual_titles.add if casual else casual_titles.discard)(target_cid)
                        except (asyncio.CancelledError, Exception):
                            pass
                    spawn_background(_run_auto_title())
            except (ProviderError,ProcessingError) as exc:
                block = error_block(str(exc))
                mid = chat_store.add(cid,'assistant',[block],response_style=payload.response_style) if cid is not None else None
                yield event('block',block=block)
                yield event('done',**({'message_id':mid} if mid is not None else {}))
            except asyncio.CancelledError:
                raise
            except Exception:
                import logging
                logging.getLogger('bioez').exception('Local answer processing failed')
                block = error_block('The local service could not complete this answer. Please retry.')
                if cid is not None:
                    chat_store.add(cid,'assistant',[block],response_style=payload.response_style)
                yield event('block',block=block)
                yield event('done')
            finally:
                if task and not task.done():
                    task.cancel()
                if acquired:
                    app.state.busy = False
        return StreamingResponse(events(),media_type='application/x-ndjson',headers={'Cache-Control':'no-store'})

    async def call_study_model(messages, system):
        config, key = await get_config_key()
        provider = provider_factory(config, key)
        chunks, size = [], 0
        try:
            async with asyncio.timeout(90):
                async for chunk in provider.stream(messages, system=system):
                    size += len(chunk)
                    if size > 200000:
                        raise ProviderError('The model response exceeded the size limit.')
                    chunks.append(chunk)
        except TimeoutError as exc:
            raise ProviderError('The provider timed out while generating study content.') from exc
        return ''.join(chunks)

    @app.get('/study/export')
    async def study_export():
        return {
            'tutor_sessions': export_tutor_data(store.db),
            'study': export_study_data(store.db),
            'mastery': export_mastery_data(store.db),
        }

    @app.delete('/study/data')
    async def study_clear_all():
        clear_tutor_data(store.db)
        clear_study_data(store.db)
        clear_mastery_data(store.db)
        return {'ok': True}

    app.include_router(create_tutor_router(request_store.get, call_study_model), dependencies=[Depends(pin_store)])
    app.include_router(create_study_router(request_store.get, call_study_model), dependencies=[Depends(pin_store)])
    app.include_router(create_mastery_router(request_store.get), dependencies=[Depends(pin_store)])

    return app
