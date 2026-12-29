"""Provider-neutral JSON recovery, without evaluating model-authored code."""
import json
import re
from .models import Answer


def gemini_answer_schema():
    """Translate Pydantic's discriminated union into Gemini's supported JSON subset."""
    schema = Answer.model_json_schema()
    definitions = schema.get('$defs', {})
    ignored = {'$defs', 'title', 'default', 'discriminator', 'minLength', 'maxLength'}

    def convert(value):
        if isinstance(value, list):
            return [convert(item) for item in value]
        if not isinstance(value, dict):
            return value
        if '$ref' in value:
            return convert(definitions[value['$ref'].rsplit('/', 1)[-1]])
        result = {}
        for key, item in value.items():
            if key in ignored:
                continue
            if key == 'const':
                result['enum'] = [item]
            else:
                result['anyOf' if key == 'oneOf' else key] = convert(item)
        return result

    return convert(schema)


def _merge_trailing_metadata(data, text, start):
    """Merge top-level references/follow_ups emitted as trailing JSON objects after root }."""
    if not isinstance(data, dict):
        return data
    decoder = json.JSONDecoder()
    pos = start
    n = len(text)
    while pos < n:
        bare = re.match(r'\s*,\s*"(?:follow_ups|references)"\s*:', text[pos:])
        if bare:
            q_idx = text.find('"', pos)
            wrapped = '{' + text[q_idx:]
            try:
                extra, wend = decoder.raw_decode(wrapped, 0)
                pos = q_idx + (wend - 1)
            except ValueError:
                extra = None
            if isinstance(extra, dict) and 'blocks' not in extra:
                if isinstance(extra.get('follow_ups'), list):
                    existing = data.setdefault('follow_ups', [])
                    if isinstance(existing, list):
                        existing.extend(extra['follow_ups'])
                if isinstance(extra.get('references'), list):
                    existing_refs = data.setdefault('references', [])
                    if isinstance(existing_refs, list):
                        existing_refs.extend(extra['references'])
                continue
        match = re.search(r'\{', text[pos:])
        if not match:
            break
        idx = pos + match.start()
        try:
            extra, end = decoder.raw_decode(text, idx)
        except ValueError:
            pos = idx + 1
            continue
        pos = end
        if not isinstance(extra, dict):
            continue
        if 'blocks' in extra:
            continue
        if isinstance(extra.get('follow_ups'), list):
            existing = data.setdefault('follow_ups', [])
            if isinstance(existing, list):
                existing.extend(extra['follow_ups'])
        if isinstance(extra.get('references'), list):
            existing_refs = data.setdefault('references', [])
            if isinstance(existing_refs, list):
                existing_refs.extend(extra['references'])
    return data


def _normalize_followups_and_blocks(data):
    """Promote misplaced follow_ups/references blocks and object-shaped follow_ups to top-level lists."""
    if not isinstance(data, dict) or not isinstance(data.get('blocks'), list):
        return data
    raw_fups = list(data.get('follow_ups') or []) if isinstance(data.get('follow_ups'), list) else []
    raw_refs = list(data.get('references') or []) if isinstance(data.get('references'), list) else []
    kept_blocks = []
    for item in data['blocks']:
        if isinstance(item, dict):
            btype = item.get('type')
            if btype == 'follow_ups' or (not btype and 'follow_ups' in item):
                if isinstance(item.get('question'), str) and item['question'].strip():
                    raw_fups.append(item['question'].strip())
                for key in ('follow_ups', 'questions', 'items', 'content'):
                    if isinstance(item.get(key), list):
                        raw_fups.extend(item[key])
                continue
            if btype == 'references' or (not btype and 'references' in item):
                for key in ('references', 'items', 'content'):
                    if isinstance(item.get(key), list):
                        raw_refs.extend(item[key])
                if isinstance(item.get('title'), str) and item['title'].strip():
                    raw_refs.append(item)
                continue
        kept_blocks.append(item)
    data['blocks'] = kept_blocks
    if raw_refs:
        data['references'] = raw_refs
    if raw_fups:
        cleaned = []
        seen = set()
        for entry in raw_fups:
            q = entry.get('question') if isinstance(entry, dict) else entry
            if isinstance(q, str) and q.strip():
                norm = q.strip().lower()
                if norm not in seen:
                    seen.add(norm)
                    cleaned.append(q.strip())
        if cleaned:
            data['follow_ups'] = cleaned
    return data


def _blocks_richness(blocks):
    """Score a candidate blocks list so duplicate 'blocks' keys keep the real answer over stubs."""
    if not isinstance(blocks, list):
        return (-1, -1, -1)
    md_chars = sum(len(b.get('text', '')) for b in blocks if isinstance(b, dict) and b.get('type') == 'markdown' and isinstance(b.get('text'), str))
    rich_blocks = sum(1 for b in blocks if isinstance(b, dict) and b.get('type') in ('markdown', 'protein', 'sequence', 'rna_fold', 'gene_map', 'primers', 'diagram', 'clarification'))
    return (1 if md_chars > 0 else 0, rich_blocks, md_chars + len(blocks))


def _keep_best_blocks(pairs):
    """object_pairs_hook that prevents a duplicate 'blocks' key from overwriting a richer answer."""
    out = {}
    for key, value in pairs:
        if key == 'blocks' and 'blocks' in out and isinstance(out['blocks'], list) and isinstance(value, list):
            if _blocks_richness(value) > _blocks_richness(out['blocks']):
                out[key] = value
            continue
        out[key] = value
    return out


_DECODED_CTRL_COLLISION = re.compile(r'[\t\x08\x0c\r][A-Za-z]|\n(?:eq|abla|otin|earrow|mid|leq|geq)(?![A-Za-z])')
_DECODED_MATH_N_COLLISION = re.compile(r'\n(?:u|e|eg|ot|i)(?![A-Za-z])')


def _has_latex_ctrl_collision(value):
    """True when decoded JSON strings contain control chars that could be eaten LaTeX commands."""
    if isinstance(value, str):
        if _DECODED_CTRL_COLLISION.search(value):
            return True
        if '$' in value and _DECODED_MATH_N_COLLISION.search(value):
            return True
        return False
    if isinstance(value, list):
        return any(_has_latex_ctrl_collision(item) for item in value)
    if isinstance(value, dict):
        return any(_has_latex_ctrl_collision(item) for item in value.values())
    return False


def decode_answer(text):
    """Accept a complete JSON answer, including harmless Markdown/prose wrappers."""
    raw = text.strip().lstrip('\ufeff')
    text = raw
    end_pos = len(text)
    try:
        data = json.loads(raw, object_pairs_hook=_keep_best_blocks)
        if '\\' in raw and _has_latex_ctrl_collision(data):
            fixed = latex_escapes(raw)
            if fixed != raw:
                text = fixed
                end_pos = len(text)
                data = json.loads(fixed, object_pairs_hook=_keep_best_blocks)
    except ValueError:
        # Some endpoints ignore JSON constraints and emit LaTeX with a single
        # backslash (\ce, \mathrm, ...). Repair only string escaping, never
        # missing braces/fields, truncated biology, or model-authored code.
        text = normalize_json_strings(raw)
        end_pos = len(text)
        try:
            data = json.loads(text, object_pairs_hook=_keep_best_blocks)
        except ValueError:
            data = None
        # Decode complete objects only. Never patch biology, use eval, or accept truncation.
        decoder = json.JSONDecoder(object_pairs_hook=_keep_best_blocks)
        for match in ([] if data is not None else list(re.finditer(r'[\[{]', text))[:128]):
            try:
                candidate, end = decoder.raw_decode(text, match.start())
            except ValueError:
                continue
            if isinstance(candidate, dict) and isinstance(candidate.get('blocks'), list):
                data = candidate
                end_pos = end
                break
            if isinstance(candidate, list) and candidate and all(isinstance(b, dict) and 'type' in b for b in candidate):
                data = {'blocks': candidate}
                end_pos = end
                break
        if data is None:
            raise ValueError('No complete answer JSON was found.')
    if isinstance(data, list) and data and all(isinstance(b, dict) and 'type' in b for b in data):
        return {'blocks': data}
    if isinstance(data, dict):
        if end_pos < len(text):
            data = _merge_trailing_metadata(data, text, end_pos)
        data = _normalize_followups_and_blocks(data)
    return data


# LaTeX commands whose first letter is also a JSON escape: "\\times" typed with one backslash is a
# legal tab followed by "imes", so the JSON parses and the formula is silently ruined.
_LATEX=re.compile(r'\\\\|\\(?:(b(?:eta|ar|inom|oldsymbol|f|egin|ullet|ig[lrg]?|ot|oxed|mod|ecause)|f(?:rac|orall|lat)|n(?:eq|abla|otin|earrow|mid|leq|geq)'
                    r'|r(?:ightarrow|ightleftharpoons|ightharpoonup|ight|ho|angle|m|ceil|floor)'
                    r'|t(?:imes|ext(?:bf|it|rm|sf|tt|normal|subscript|superscript)?|heta|au|o|an|anh|frac|herefore|riangle(?:q)?|ilde|op))(?![A-Za-z])|(n(?:u|e|eg|ot|i))(?![A-Za-z])|.)|(?<!\\)\$|"',re.S)


def latex_escapes(text):
    """Double the backslash of LaTeX commands that JSON would read as control characters."""
    math=False
    def fix(match):
        nonlocal math
        token=match.group(0)
        if token=='"':
            math=False
        elif token=='$':
            math=not math
        # Short names such as "\\nu" could be a line break before a word, so they need open math.
        elif match.group(1) or (match.group(2) and math):
            return '\\'+token
        return token
    return _LATEX.sub(fix,text)


def normalize_json_strings(text):
    """Escape invalid JSON string characters while preserving the exact text."""
    text=latex_escapes(text)
    output=[]
    inside=False
    index=0
    while index<len(text):
        char=text[index]
        if char=='"':
            inside=not inside
        elif inside and char=='\\' and index+1<len(text):
            following=text[index+1]
            valid=following in '"\\/bfnrt' or (following=='u' and bool(re.fullmatch(r'[0-9a-fA-F]{4}',text[index+2:index+6])))
            output.append(('\\' if valid else '\\\\')+following)
            index+=2
            continue
        elif inside and ord(char)<32:
            output.append(json.dumps(char)[1:-1])
            index+=1
            continue
        output.append(char)
        index+=1
    return ''.join(output)


def biology_markdown(text):
    """Render standalone mhchem macros while preserving math and code spans."""
    code_only = r'(```[\s\S]*?```|`[^`\n]*`)'
    code_parts = re.split(code_only, text)
    for index in range(0, len(code_parts), 2):
        # Repair mismatched display math \[...\) and stray extra backslashes before \) or \].
        chunk = re.sub(r'\\\[((?:(?!\\+[\])]|\\\[)[\s\S])+?)\\+\)', r'\\[\1\\]', code_parts[index])
        chunk = re.sub(r'\\\(((?:(?!\\+\)|\\\()[\s\S])+?)\\{2,}\)', r'\\(\1\\)', chunk)
        chunk = re.sub(r'\\\[((?:(?!\\+\]|\\\[)[\s\S])+?)\\{2,}\]', r'\\[\1\\]', chunk)
        # Repair a stray single backslash immediately before closing $$ (e.g. $$... \$$).
        chunk = re.sub(r'(\$\$[\s\S]+?)(?<!\\)\\(\$\$)', r'\1\2', chunk)
        code_parts[index] = chunk
    text = ''.join(code_parts)
    protected = r'(```[\s\S]*?```|`[^`\n]*`|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\)|\$\$[\s\S]*?\$\$|(?<!\\)\$(?:\\.|[^$\\])*(?<!\\)\$)'
    parts = re.split(protected, text)
    for index in range(0, len(parts), 2):
        parts[index] = re.sub(r'\\ce\{(?:[^{}]|\{[^{}]*\})*\}', lambda match: '$' + match.group(0) + '$', parts[index])
        # Recover literal escaped paragraph separators, not commands such as \nu.
        parts[index] = re.sub(r'(?<!\\)\\n(?=\\n|[ \t#*\d]|$)', '\n', parts[index])
        # Clean stray doubled backslashes placed right before a newline in plain prose.
        parts[index] = re.sub(r'\\\\(?=[ \t]*\n)', '', parts[index])
    return ''.join(parts)


def readable_fallback(text):
    """Keep prose after one failed repair, but never dump malformed JSON into chat."""
    text = text.strip()
    if len(text) < 30 or text.startswith(('{', '[', '`', '"')) or re.search(r'"(?:blocks|type)"\s*:', text):
        return None
    return text[:60000]


def complete_blocks(text):
    """Recover independently complete blocks, never inventing delimiters or fields.

    Called only after the one allowed repair fails. The caller must show a visible
    incomplete-answer notice; this is not acceptance of a truncated full answer.
    """
    text=normalize_json_strings(text)
    decoder=json.JSONDecoder()
    blocks=[]
    consumed=0
    for match in list(re.finditer(r'\{',text))[:128]:
        if match.start()<consumed:
            continue
        try:
            value,end=decoder.raw_decode(text,match.start())
        except ValueError:
            continue
        if isinstance(value,dict) and value.get('type') in ('markdown','molecule','clarification','sequence','rna_fold','gene_map','primers','protein','diagram'):
            blocks.append(value)
            consumed=end
    return blocks
