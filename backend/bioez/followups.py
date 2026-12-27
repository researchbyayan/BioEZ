"""Predictive follow-up questions shown under the latest answer.

The model may propose some ("follow_ups" beside "blocks"); otherwise they are built from
what the answer showed, so small models still get useful, specific next steps.
"""
import re
from .molecules import lookup_molecule


def _name(item):
    return (item.get('name') or item.get('label') or item.get('iupac_name') or '').strip()


def _clean(text):
    text = re.sub(r'\s+', ' ', str(text)).strip()
    if not 6 <= len(text) <= 120 or re.search(r'[<>{}$\\]', text):
        return None
    return text if text.endswith('?') else text.rstrip('.') + '?'


def suggest_followups(blocks, proposed=None, limit=3):
    options = []
    for item in proposed if isinstance(proposed, list) else []:
        cleaned = _clean(item)
        if cleaned and cleaned.lower() not in {o.lower() for o in options}:
            options.append(cleaned)
    local = []
    for block in blocks:
        kind = block.get('type')
        name = _name(block)
        if kind == 'molecule' and name and (block.get('svg') or lookup_molecule(name=name)):
            local += [f'What role does {name} play in cells?', f'How is {name} synthesized or broken down?']
    for item in local:
        cleaned = _clean(item)
        if cleaned and len(options) < limit and cleaned.lower() not in {o.lower() for o in options}:
            options.append(cleaned)
    return options[:limit]


def clean_next_question(reply):
    """A composer hint is a short message, never a serialized answer block."""
    import json
    if not isinstance(reply, str):
        return ''
    text = reply.strip()
    if text.startswith(('"', '{', '[')):
        try:
            value = json.loads(text)
        except (ValueError, TypeError):
            return ''
        if isinstance(value, dict) and set(value) == {'question'}:
            value = value['question']
        if not isinstance(value, str):
            return ''
        text = value.strip()
    text = re.sub(r'^/\w+\s*', '', text.strip("\"'"))
    if len(text.splitlines()) != 1 or not 6 <= len(text) <= 140 or len(text.split()) > 24 or re.search(r'[{}<>`$\\]', text) or text.startswith('['):
        return ''
    return text
