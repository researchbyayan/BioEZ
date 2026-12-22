"""Guide Me tutor mode: step-by-step Socratic tutoring with backend-enforced gating.

Architecture:
- Steps for a learner's question are planned once (title, question, progressive hints,
  and canonical answer) and stored in SQLite (`tutor_sessions` in Store.db).
- Canonical step answers stay strictly in the backend until a step is revealed.
- Reply classification and response phrasing come from the configured LLM alongside a
  JSON control block (`class`, `action`, `step`, `total_steps`, `state`).
- All progression rules are enforced in Python:
  * Wrong-try counting is per step in the backend (`MAX_WRONG_TRIES = 3`).
  * `unclear`, `off_topic`, and `asks_for_help` never increment `wrong_tries`.
  * `wrong` and `partly_right` increment `wrong_tries`; reaching 3 automatically reveals
    the canonical answer.
  * Before reveal (`wrong_tries < 3` without explicit Show solution), the backend strips
    control JSON, blocks premature `reveal` actions, and replaces replies that leak the
    canonical answer with a safe hint.
  * Each step is scored once: 1.0 unaided, 0.5 with help/prior attempt, 0.0 if revealed.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .providers import ProviderError

MAX_WRONG_TRIES = 3

TutorClass = Literal[
    'wrong',
    'partly_right',
    'right',
    'unclear',
    'off_topic',
    'asks_for_help',
]
TutorAction = Literal[
    'plan',
    'hint',
    'check_question',
    'advance',
    'reveal',
    'redirect',
    'go_back',
    'complete',
]
TutorState = Literal['active', 'revealed', 'completed']
TutorNavAction = Literal['hint', 'show_solution', 'go_back', 'next', 'reset']
LearnerLevel = Literal['school', 'undergraduate', 'graduate']

VALID_CLASSES: tuple[str, ...] = (
    'wrong',
    'partly_right',
    'right',
    'unclear',
    'off_topic',
    'asks_for_help',
)
VALID_ACTIONS: tuple[str, ...] = (
    'plan',
    'hint',
    'check_question',
    'advance',
    'reveal',
    'redirect',
    'go_back',
    'complete',
)
VALID_STATES: tuple[str, ...] = ('active', 'revealed', 'completed')

NON_PENALTY_CLASSES = frozenset({'unclear', 'off_topic', 'asks_for_help'})
WRONG_COUNT_CLASSES = frozenset({'wrong', 'partly_right'})

_CLASS_ALIASES: dict[str, TutorClass] = {
    'wrong': 'wrong',
    'incorrect': 'wrong',
    'false': 'wrong',
    'mistake': 'wrong',
    'error': 'wrong',
    'partly_right': 'partly_right',
    'partly right': 'partly_right',
    'partly-right': 'partly_right',
    'partially_right': 'partly_right',
    'partially right': 'partly_right',
    'partially_correct': 'partly_right',
    'partially correct': 'partly_right',
    'partial': 'partly_right',
    'incomplete': 'partly_right',
    'right': 'right',
    'correct': 'right',
    'accurate': 'right',
    'solved': 'right',
    'unclear': 'unclear',
    'ambiguous': 'unclear',
    'vague': 'unclear',
    'confused': 'unclear',
    'off_topic': 'off_topic',
    'off-topic': 'off_topic',
    'off topic': 'off_topic',
    'offtopic': 'off_topic',
    'irrelevant': 'off_topic',
    'unrelated': 'off_topic',
    'asks_for_help': 'asks_for_help',
    'asks for help': 'asks_for_help',
    'asks-for-help': 'asks_for_help',
    'ask_for_help': 'asks_for_help',
    'help': 'asks_for_help',
    'hint': 'asks_for_help',
    'stuck': 'asks_for_help',
    'dont know': 'asks_for_help',
    "don't know": 'asks_for_help',
}

_ACTION_ALIASES: dict[str, TutorAction] = {
    'plan': 'plan',
    'hint': 'hint',
    'give_hint': 'hint',
    'check_question': 'check_question',
    'check': 'check_question',
    'probe': 'check_question',
    'question': 'check_question',
    'follow_up': 'check_question',
    'followup': 'check_question',
    'advance': 'advance',
    'next': 'advance',
    'next_step': 'advance',
    'reveal': 'reveal',
    'show_solution': 'reveal',
    'solution': 'reveal',
    'redirect': 'redirect',
    'clarify': 'redirect',
    'refocus': 'redirect',
    'go_back': 'go_back',
    'back': 'go_back',
    'complete': 'complete',
    'finish': 'complete',
    'done': 'complete',
}

_STATE_ALIASES: dict[str, TutorState] = {
    'active': 'active',
    'in_progress': 'active',
    'awaiting_reply': 'active',
    'working': 'active',
    'revealed': 'revealed',
    'solution_shown': 'revealed',
    'completed': 'completed',
    'complete': 'completed',
    'done': 'completed',
    'finished': 'completed',
}

# Stopwords excluded from answer-leak token comparison.
_STOPWORDS = frozenset({
    'a', 'an', 'and', 'are', 'as', 'at', 'be', 'because', 'been', 'being',
    'between', 'both', 'but', 'by', 'can', 'could', 'do', 'does', 'during',
    'each', 'for', 'from', 'has', 'have', 'how', 'in', 'into', 'is', 'it',
    'its', 'more', 'most', 'not', 'of', 'on', 'one', 'only', 'or', 'other',
    'out', 'over', 'so', 'some', 'such', 'than', 'that', 'the', 'their',
    'them', 'then', 'there', 'these', 'they', 'this', 'through', 'to', 'two',
    'under', 'up', 'use', 'used', 'using', 'very', 'was', 'we', 'were',
    'what', 'when', 'where', 'which', 'while', 'who', 'why', 'will', 'with',
    'would', 'you', 'your',
})

# Keep custom prompts distinct from providers.SYSTEM so Gemini/NVIDIA do not
# force the standard chat answer schema.
TUTOR_PLAN_SYSTEM_PROMPT = (
    'You are BioEZ Guide Me, a biology study planner that turns a learner question '
    'into a short, structured sequence of guided reasoning steps. '
    'Return ONLY a single valid JSON object with no surrounding prose or markdown fences. '
    'Never use em dashes.'
)

TUTOR_TURN_SYSTEM_PROMPT = (
    'You are BioEZ Guide Me, a patient Socratic biology tutor. '
    'Your job is to classify the learner reply for the current step and respond with '
    'encouraging, concise guidance. Never lecture at length and never use em dashes.\n\n'
    'Classification rubric (choose exactly one):\n'
    '- "right": the learner captures the core biology required by the current step.\n'
    '- "partly_right": the learner has part of the concept right but misses a key mechanism, term, or link.\n'
    '- "wrong": the learner states an incorrect biological fact, direction, or conclusion.\n'
    '- "unclear": the reply is too vague, fragmented, or ambiguous to judge.\n'
    '- "off_topic": the reply is unrelated to the current biology step.\n'
    '- "asks_for_help": the learner explicitly asks for a hint, says they are stuck, or asks for the answer.\n\n'
    'Pedagogical rules:\n'
    '1. First output a JSON control block inside a ```tutor-control code fence with exact keys:\n'
    '   {"class": "<rubric>", "action": "<hint|check_question|advance|reveal|redirect|complete>", '
    '"step": <1-based integer>, "total_steps": <integer>, "state": "<active|revealed|completed>"}\n'
    '2. After the closing fence, write 1 to 3 concise sentences of Markdown feedback for the learner.\n'
    '3. STRICT REVEAL RULE: Unless the turn prompt explicitly says REVEAL_ALLOWED=true, '
    'NEVER reveal, quote, or paraphrase away the canonical answer for the current step. '
    'Instead, give a targeted hint or ask one focused check question.\n'
    '4. For "partly_right", briefly affirm the accurate piece and ask a targeted check question for the missing piece.\n'
    '5. For "wrong" or "asks_for_help", give a helpful conceptual nudge without giving away the answer.\n'
    '6. For "unclear" or "off_topic", gently steer the learner back to the current step question.'
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(text: str) -> str:
    """Clean stray em dashes and excessive blank lines."""
    cleaned = text.replace('\u2014', ' - ').replace('  -  ', ' - ')
    return re.sub(r'\n{3,}', '\n\n', cleaned).strip()


def normalize_class(value: Any, default: TutorClass = 'unclear') -> TutorClass:
    if not isinstance(value, str):
        return default
    key = re.sub(r'\s+', ' ', value.strip().lower())
    if key in _CLASS_ALIASES:
        return _CLASS_ALIASES[key]
    underscored = key.replace('-', '_').replace(' ', '_')
    if underscored in _CLASS_ALIASES:
        return _CLASS_ALIASES[underscored]
    return default


def normalize_action(value: Any, default: TutorAction = 'hint') -> TutorAction:
    if not isinstance(value, str):
        return default
    key = re.sub(r'\s+', '_', value.strip().lower().replace('-', '_'))
    return _ACTION_ALIASES.get(key, default)


def normalize_state(value: Any, default: TutorState = 'active') -> TutorState:
    if not isinstance(value, str):
        return default
    key = re.sub(r'\s+', '_', value.strip().lower().replace('-', '_'))
    return _STATE_ALIASES.get(key, default)


def _extract_balanced_json(text: str, start: int) -> tuple[dict[str, Any] | None, int]:
    """Extract a balanced JSON object starting at index `start`, returning (obj, end_index)."""
    if start < 0 or start >= len(text) or text[start] != '{':
        return None, start
    depth = 0
    in_string = False
    escaped = False
    for idx in range(start, len(text)):
        ch = text[idx]
        if in_string:
            if escaped:
                escaped = False
            elif ch == '\\':
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                snippet = text[start:idx + 1]
                try:
                    parsed = json.loads(snippet)
                except json.JSONDecodeError:
                    return None, start
                if isinstance(parsed, dict):
                    return parsed, idx + 1
                return None, start
    return None, start


def _is_control_dict(obj: dict[str, Any]) -> bool:
    control_keys = {'class', 'classification', 'action', 'step', 'total_steps', 'state'}
    return len(control_keys.intersection(obj.keys())) >= 2


def parse_tutor_response(
    raw_text: str,
    *,
    default_step: int = 1,
    default_total_steps: int = 1,
) -> tuple[dict[str, Any], str]:
    """Extract the JSON control block and return (control_dict, stripped_visible_markdown).

    Handles fenced ```tutor-control / ```json blocks, XML-like <tutor_control> tags,
    leading/trailing raw JSON objects, and single-JSON responses containing a `reply` key.
    """
    text = (raw_text or '').strip()
    raw_control: dict[str, Any] | None = None
    visible = text

    # 1. Fenced block: ```tutor-control {...}``` or ```json {...}```
    fence_pattern = re.compile(
        r'```(?:tutor[-_]?control|control|json)?\s*\n?\s*(\{[\s\S]*?\})\s*\n?```',
        re.IGNORECASE,
    )
    for match in fence_pattern.finditer(text):
        try:
            candidate = json.loads(match.group(1))
        except json.JSONDecodeError:
            continue
        if isinstance(candidate, dict) and _is_control_dict(candidate):
            raw_control = candidate
            visible = (text[:match.start()] + '\n' + text[match.end():]).strip()
            break

    # 2. Tag form: <tutor_control>{...}</tutor_control>
    if raw_control is None:
        tag_pattern = re.compile(
            r'<(?:tutor[-_]?control|control)>\s*(\{[\s\S]*?\})\s*</(?:tutor[-_]?control|control)>',
            re.IGNORECASE,
        )
        match = tag_pattern.search(text)
        if match:
            try:
                candidate = json.loads(match.group(1))
            except json.JSONDecodeError:
                candidate = None
            if isinstance(candidate, dict) and _is_control_dict(candidate):
                raw_control = candidate
                visible = (text[:match.start()] + '\n' + text[match.end():]).strip()

    # 3. Raw balanced JSON object anywhere in the output (leading, trailing, or standalone)
    if raw_control is None:
        search_pos = 0
        while True:
            brace_idx = text.find('{', search_pos)
            if brace_idx == -1:
                break
            candidate, end_idx = _extract_balanced_json(text, brace_idx)
            if candidate is not None and _is_control_dict(candidate):
                raw_control = candidate
                before = text[:brace_idx].strip()
                after = text[end_idx:].strip()
                combined = '\n\n'.join(part for part in (before, after) if part).strip()
                if not combined:
                    # Model returned a single JSON object containing reply text inside it.
                    for key in ('reply', 'message', 'feedback', 'text', 'response'):
                        if isinstance(candidate.get(key), str) and candidate[key].strip():
                            combined = candidate[key].strip()
                            break
                visible = combined
                break
            search_pos = brace_idx + 1

    # Strip any residual empty fences left behind after removal.
    visible = re.sub(r'```(?:tutor[-_]?control|control|json)?\s*```', '', visible, flags=re.IGNORECASE)
    visible = _clean_text(visible)

    raw_control = raw_control or {}
    cls = normalize_class(raw_control.get('class', raw_control.get('classification')), 'unclear')
    action = normalize_action(raw_control.get('action'), 'hint')
    state = normalize_state(raw_control.get('state'), 'active')

    try:
        step = int(raw_control.get('step', default_step))
    except (TypeError, ValueError):
        step = default_step
    try:
        total_steps = int(raw_control.get('total_steps', default_total_steps))
    except (TypeError, ValueError):
        total_steps = default_total_steps

    control = {
        'class': cls,
        'action': action,
        'step': max(1, step),
        'total_steps': max(1, total_steps),
        'state': state,
    }
    return control, visible


def _normalize_for_leak(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', (text or '').lower()).strip()


def _significant_tokens(text: str) -> list[str]:
    raw_tokens = re.findall(r'[A-Za-z0-9]+', (text or '').lower())
    result: list[str] = []
    for tok in raw_tokens:
        if tok in _STOPWORDS:
            continue
        # Keep short domain tokens with digits or biology abbreviations (atp, dna, rna, co2, ph, nadh).
        if len(tok) >= 3 or any(ch.isdigit() for ch in tok):
            if tok not in result:
                result.append(tok)
    return result


def reply_leaks_answer(reply: str, answer: str) -> bool:
    """Return True if `reply` quotes or closely reproduces the hidden canonical `answer`."""
    norm_reply = _normalize_for_leak(reply)
    norm_answer = _normalize_for_leak(answer)
    if not norm_reply or not norm_answer:
        return False

    # Direct phrase containment for multi-char answers (whole-word bounded for short answers).
    if len(norm_answer) >= 5 and norm_answer in norm_reply:
        return True
    if 2 <= len(norm_answer) < 5:
        if re.search(rf'\b{re.escape(norm_answer)}\b', norm_reply):
            return True

    answer_tokens = _significant_tokens(answer)
    if not answer_tokens:
        return False

    reply_token_set = set(_significant_tokens(reply))
    matched = sum(1 for tok in answer_tokens if tok in reply_token_set)

    # Single-term canonical answer (e.g. "mitochondria", "ATP", "helicase")
    if len(answer_tokens) == 1:
        return matched == 1

    # Short 2-token canonical answer (e.g. "oxidative phosphorylation", "hydrogen bonds")
    if len(answer_tokens) == 2:
        return matched == 2

    # Longer canonical answers: flag if >= 70% of significant tokens appear in the reply
    # or if an explicit spoiler cue appears alongside >= 50% of the answer's tokens.
    ratio = matched / len(answer_tokens)
    if ratio >= 0.7:
        return True
    if ratio >= 0.5 and re.search(
        r'\b(?:the\s+(?:full\s+|correct\s+)?answer\s+is|solution\s+is|answer\s*:)\b',
        reply,
        re.IGNORECASE,
    ):
        return True
    return False


def build_safe_hint_reply(step_data: dict[str, Any], wrong_tries: int, classification: TutorClass) -> str:
    """Deterministic fallback hint built from planned hints, guaranteed not to include step answer."""
    hints = [h.strip() for h in step_data.get('hints', []) if isinstance(h, str) and h.strip()]
    answer = step_data.get('answer', '')
    safe_hints = [h for h in hints if not reply_leaks_answer(h, answer)]
    hint_text = ''
    if safe_hints:
        idx = min(max(wrong_tries - 1, 0), len(safe_hints) - 1)
        hint_text = safe_hints[idx]

    question = step_data.get('question', '').strip()
    if classification == 'partly_right':
        lead = 'You are on the right track, though one key piece is still missing.'
    elif classification == 'off_topic':
        lead = 'Let us stay focused on the current biology step.'
    elif classification == 'unclear':
        lead = 'Could you expand on your reasoning a little more?'
    elif classification == 'asks_for_help':
        lead = 'Here is a nudge to help you work it out.'
    else:
        lead = 'Not quite yet - let us approach this step from another angle.'

    parts = [lead]
    if hint_text:
        parts.append(f'**Hint:** {hint_text}')
    if question:
        parts.append(f'Give it another try: {question}')
    return _clean_text('\n\n'.join(parts))


def build_plan_prompt(question: str, level: LearnerLevel = 'undergraduate') -> str:
    return (
        f'Learner level: {level}\n'
        f'Learner question: {question.strip()}\n\n'
        'Break this biology question into 2 to 5 clear, progressive reasoning steps '
        '(prefer 3 or 4 steps for typical questions). '
        'Each step should build on the previous one so the learner can reason their way to the full answer.\n\n'
        'Return ONLY JSON matching this exact shape:\n'
        '{\n'
        '  "topic": "Short 2-5 word biology topic",\n'
        '  "intro": "1-2 welcoming sentences framing the step-by-step path without giving away answers.",\n'
        '  "steps": [\n'
        '    {\n'
        '      "title": "Short step title",\n'
        '      "question": "Clear check question for the learner to answer in this step",\n'
        '      "hints": ["Gentle first hint", "More specific second hint"],\n'
        '      "answer": "Concise canonical answer for this step"\n'
        '    }\n'
        '  ]\n'
        '}'
    )


def build_turn_prompt(
    session: dict[str, Any],
    student_reply: str,
    level: LearnerLevel = 'undergraduate',
) -> str:
    step_idx = max(0, min(session['current_step'] - 1, len(session['steps']) - 1))
    step_data = session['steps'][step_idx]
    step_num = step_idx + 1
    total = len(session['steps'])
    wrong_tries = int(step_data.get('wrong_tries', 0))
    reveal_allowed = wrong_tries + 1 >= MAX_WRONG_TRIES

    recent_turns = session.get('turns', [])[-6:]
    transcript = '\n'.join(
        f"{'Learner' if t['role'] == 'user' else 'Tutor'}: {t['text']}"
        for t in recent_turns
    )
    hints_block = '\n'.join(f'- {h}' for h in step_data.get('hints', [])) or '- Break the step down conceptually.'

    return (
        f'Learner level: {level}\n'
        f'Original question: {session["question"]}\n'
        f'Current step: {step_num} of {total}\n'
        f'Step title: {step_data["title"]}\n'
        f'Step question: {step_data["question"]}\n'
        f'Canonical answer (FOR GRADING ONLY; DO NOT REVEAL unless REVEAL_ALLOWED=true): {step_data["answer"]}\n'
        f'Planned hints:\n{hints_block}\n'
        f'Wrong tries already recorded on this step: {wrong_tries} of {MAX_WRONG_TRIES}\n'
        f'REVEAL_ALLOWED={"true" if reveal_allowed else "false"}\n'
        + (f'\nRecent exchange:\n{transcript}\n' if transcript else '')
        + f'\nLatest learner reply: {student_reply.strip()}\n\n'
        'Emit the ```tutor-control JSON block first, then your concise Markdown feedback.'
    )


def _parse_plan_json(raw: str, question: str) -> dict[str, Any]:
    """Parse and validate the model's step-plan JSON."""
    text = (raw or '').strip()
    fence = re.search(r'```(?:json)?\s*\n?(\{[\s\S]*?\})\s*\n?```', text, re.IGNORECASE)
    candidate_str = fence.group(1) if fence else text
    parsed: dict[str, Any] | None = None
    try:
        obj = json.loads(candidate_str)
        if isinstance(obj, dict):
            parsed = obj
    except json.JSONDecodeError:
        brace = text.find('{')
        if brace != -1:
            parsed, _ = _extract_balanced_json(text, brace)
    if not isinstance(parsed, dict):
        raise ValueError('Model did not return valid JSON for the tutoring plan.')

    raw_steps = parsed.get('steps')
    if not isinstance(raw_steps, list) or len(raw_steps) < 1:
        raise ValueError('Tutoring plan must include at least one step.')

    steps: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_steps[:8], start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get('title') or f'Step {idx}').strip()[:120]
        step_q = str(item.get('question') or '').strip()[:600]
        answer = str(item.get('answer') or '').strip()[:1200]
        if not step_q or not answer:
            continue
        raw_hints = item.get('hints')
        if isinstance(raw_hints, list):
            hints = [str(h).strip()[:400] for h in raw_hints if isinstance(h, str) and str(h).strip()][:4]
        elif isinstance(raw_hints, str) and raw_hints.strip():
            hints = [raw_hints.strip()[:400]]
        else:
            hints = []
        if not hints:
            hints = [f'Think carefully about the key biological process behind "{title}".']
        steps.append({
            'index': len(steps) + 1,
            'title': _clean_text(title),
            'question': _clean_text(step_q),
            'hints': [_clean_text(h) for h in hints],
            'answer': _clean_text(answer),
            'wrong_tries': 0,
            'hints_used': 0,
            'solved': False,
            'revealed': False,
            'score': None,
        })

    if not steps:
        raise ValueError('Tutoring plan did not contain valid steps with questions and answers.')

    topic = _clean_text(str(parsed.get('topic') or question.strip()[:60]))[:80] or 'Biology Study'
    intro = _clean_text(str(parsed.get('intro') or 'Let us work through this question one step at a time.'))[:500]
    return {'topic': topic, 'intro': intro, 'steps': steps}


# ---------------------------------------------------------------------------
# SQLite schema & persistence helpers (always pass Store.db from get_store())
# ---------------------------------------------------------------------------

def ensure_tutor_schema(db) -> None:
    db.executescript('''
    CREATE TABLE IF NOT EXISTS tutor_sessions (
        id TEXT PRIMARY KEY,
        conversation_id TEXT,
        question TEXT NOT NULL,
        topic TEXT NOT NULL,
        level TEXT NOT NULL DEFAULT 'undergraduate',
        current_step INTEGER NOT NULL DEFAULT 1,
        total_steps INTEGER NOT NULL DEFAULT 1,
        state TEXT NOT NULL DEFAULT 'active',
        steps_json TEXT NOT NULL,
        turns_json TEXT NOT NULL,
        last_control_json TEXT,
        created TEXT NOT NULL,
        updated TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS tutor_sessions_conversation ON tutor_sessions(conversation_id);
    CREATE INDEX IF NOT EXISTS tutor_sessions_updated ON tutor_sessions(updated DESC);
    ''')
    db.commit()


def _row_to_internal(row) -> dict[str, Any]:
    return {
        'id': row[0],
        'conversation_id': row[1],
        'question': row[2],
        'topic': row[3],
        'level': row[4],
        'current_step': int(row[5]),
        'total_steps': int(row[6]),
        'state': row[7],
        'steps': json.loads(row[8]),
        'turns': json.loads(row[9]),
        'control': json.loads(row[10]) if row[10] else None,
        'created': row[11],
        'updated': row[12],
    }


def _save_session(db, session: dict[str, Any]) -> None:
    ensure_tutor_schema(db)
    session['updated'] = _now()
    db.execute(
        '''
        INSERT OR REPLACE INTO tutor_sessions (
            id, conversation_id, question, topic, level,
            current_step, total_steps, state,
            steps_json, turns_json, last_control_json, created, updated
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        (
            session['id'],
            session.get('conversation_id'),
            session['question'],
            session['topic'],
            session.get('level', 'undergraduate'),
            int(session['current_step']),
            len(session['steps']),
            session['state'],
            json.dumps(session['steps']),
            json.dumps(session['turns']),
            json.dumps(session['control']) if session.get('control') else None,
            session['created'],
            session['updated'],
        ),
    )
    db.commit()


def _load_session(db, session_id: str) -> dict[str, Any] | None:
    ensure_tutor_schema(db)
    row = db.execute(
        '''
        SELECT id, conversation_id, question, topic, level,
               current_step, total_steps, state,
               steps_json, turns_json, last_control_json, created, updated
        FROM tutor_sessions WHERE id = ?
        ''',
        (session_id,),
    ).fetchone()
    return _row_to_internal(row) if row else None


def compute_session_score(steps: list[dict[str, Any]]) -> float:
    """Average score across all steps (0.0 to 1.0), counting unscored steps as 0."""
    if not steps:
        return 0.0
    total = sum(float(step['score']) for step in steps if step.get('score') is not None)
    return round(total / len(steps), 4)


def public_session(session: dict[str, Any]) -> dict[str, Any]:
    """Serialize a tutor session for the UI, NEVER exposing unrevealed step answers."""
    steps = session['steps']
    total_steps = len(steps)
    current_step = max(1, min(int(session['current_step']), total_steps))
    cur = steps[current_step - 1]
    public_steps = []
    for idx, step in enumerate(steps, start=1):
        revealed = bool(step.get('revealed'))
        public_steps.append({
            'index': idx,
            'title': step['title'],
            'question': step['question'],
            'wrong_tries': int(step.get('wrong_tries', 0)),
            'max_wrong_tries': MAX_WRONG_TRIES,
            'hints_used': int(step.get('hints_used', 0)),
            'hints_available': len(step.get('hints', [])),
            'solved': bool(step.get('solved')),
            'revealed': revealed,
            'score': step.get('score'),
            # Canonical answer stays strictly hidden until revealed.
            'answer': step['answer'] if revealed else None,
        })

    can_advance = (
        current_step < total_steps
        and session['state'] != 'completed'
        and (bool(cur.get('revealed')) or bool(cur.get('solved')))
    )
    return {
        'id': session['id'],
        'conversation_id': session.get('conversation_id'),
        'question': session['question'],
        'topic': session['topic'],
        'level': session.get('level', 'undergraduate'),
        'step': current_step,
        'total_steps': total_steps,
        'state': session['state'],
        'wrong_tries': int(cur.get('wrong_tries', 0)),
        'max_wrong_tries': MAX_WRONG_TRIES,
        'hints_used': int(cur.get('hints_used', 0)),
        'can_go_back': current_step > 1,
        'can_advance': can_advance,
        'score': compute_session_score(steps),
        'steps': public_steps,
        'turns': session.get('turns', []),
        'control': session.get('control'),
        'created': session['created'],
        'updated': session['updated'],
    }


def list_tutor_sessions(db, conversation_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    ensure_tutor_schema(db)
    if conversation_id:
        rows = db.execute(
            '''
            SELECT id, conversation_id, question, topic, level,
                   current_step, total_steps, state,
                   steps_json, turns_json, last_control_json, created, updated
            FROM tutor_sessions
            WHERE conversation_id = ?
            ORDER BY updated DESC LIMIT ?
            ''',
            (conversation_id, limit),
        ).fetchall()
    else:
        rows = db.execute(
            '''
            SELECT id, conversation_id, question, topic, level,
                   current_step, total_steps, state,
                   steps_json, turns_json, last_control_json, created, updated
            FROM tutor_sessions
            ORDER BY updated DESC LIMIT ?
            ''',
            (limit,),
        ).fetchall()
    return [public_session(_row_to_internal(row)) for row in rows]


def export_tutor_data(db) -> list[dict[str, Any]]:
    """Export all saved Guide Me sessions for user data export."""
    ensure_tutor_schema(db)
    rows = db.execute(
        '''
        SELECT id, conversation_id, question, topic, level,
               current_step, total_steps, state,
               steps_json, turns_json, last_control_json, created, updated
        FROM tutor_sessions ORDER BY created ASC
        '''
    ).fetchall()
    return [public_session(_row_to_internal(row)) for row in rows]


def clear_tutor_data(db) -> None:
    """Remove all saved Guide Me sessions (used on account deletion)."""
    ensure_tutor_schema(db)
    db.execute('DELETE FROM tutor_sessions')
    db.commit()


# ---------------------------------------------------------------------------
# Core Guide Me turn operations (usable from router OR directly from /chat)
# ---------------------------------------------------------------------------

def _record_step_score_once(step_data: dict[str, Any], value: float) -> None:
    """Score each step once: 1.0 unaided, 0.5 with help, 0.0 if revealed."""
    if step_data.get('score') is None:
        step_data['score'] = value


def _step_prompt_markdown(step_data: dict[str, Any], step_num: int, total_steps: int, intro: str = '') -> str:
    header = f'**Step {step_num} of {total_steps}: {step_data["title"]}**'
    parts = [intro, header, step_data['question']] if intro else [header, step_data['question']]
    return _clean_text('\n\n'.join(part for part in parts if part))


async def start_tutor_session(
    db,
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    *,
    question: str,
    conversation_id: str | None = None,
    level: LearnerLevel = 'undergraduate',
) -> dict[str, Any]:
    """Plan steps once via the model, persist session, and present Step 1."""
    clean_question = question.strip()
    if not clean_question:
        raise ValueError('Enter a biology question to start Guide me mode.')

    prompt = build_plan_prompt(clean_question, level)
    plan: dict[str, Any] | None = None
    last_error: Exception | None = None
    previous_raw = ''
    for attempt in range(2):
        messages: list[dict[str, Any]] = [{'role': 'user', 'content': {'text': prompt, 'images': []}}]
        if attempt == 1:
            messages.append({
                'role': 'assistant',
                'content': {'text': (previous_raw or '(empty)')[:4000], 'images': []},
            })
            messages.append({
                'role': 'user',
                'content': {
                    'text': 'Your previous output was not valid JSON matching the schema. Return ONLY the JSON object.',
                    'images': [],
                },
            })
        raw = await call_model(messages, TUTOR_PLAN_SYSTEM_PROMPT)
        previous_raw = raw
        try:
            plan = _parse_plan_json(raw, clean_question)
            break
        except ValueError as exc:
            last_error = exc

    if plan is None:
        raise ProviderError(str(last_error or 'Could not create a step-by-step plan for this question.'))

    now = _now()
    first_step = plan['steps'][0]
    total_steps = len(plan['steps'])
    control: dict[str, Any] = {
        'class': 'asks_for_help',
        'action': 'plan',
        'step': 1,
        'total_steps': total_steps,
        'state': 'active',
    }
    reply = _step_prompt_markdown(first_step, 1, total_steps, intro=plan['intro'])

    session: dict[str, Any] = {
        'id': str(uuid4()),
        'conversation_id': conversation_id,
        'question': clean_question,
        'topic': plan['topic'],
        'level': level,
        'current_step': 1,
        'total_steps': total_steps,
        'state': 'active',
        'steps': plan['steps'],
        'turns': [
            {
                'id': str(uuid4()),
                'role': 'tutor',
                'text': reply,
                'control': control,
                'created': now,
            }
        ],
        'control': control,
        'created': now,
        'updated': now,
    }
    _save_session(db, session)
    return {'session': public_session(session), 'reply': reply, 'control': control}


async def handle_tutor_reply(
    db,
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    *,
    session_id: str,
    student_reply: str,
) -> dict[str, Any]:
    """Evaluate a learner reply with strict backend enforcement of wrong tries and reveal gating."""
    session = _load_session(db, session_id)
    if session is None:
        raise KeyError('Tutor session not found.')

    text = student_reply.strip()
    if not text:
        raise ValueError('Enter your answer before sending.')

    # If the learner replies after a step solution was revealed, move smoothly to the next step.
    if session['state'] == 'revealed' and session['current_step'] < len(session['steps']):
        return handle_tutor_action(db, session_id=session_id, action='next')
    if session['state'] == 'completed':
        raise ValueError('This Guide me session is already complete. Start a new question or go back to review a step.')

    steps = session['steps']
    total_steps = len(steps)
    step_idx = max(0, min(session['current_step'] - 1, total_steps - 1))
    step_data = steps[step_idx]
    step_num = step_idx + 1

    now = _now()
    session['turns'].append({
        'id': str(uuid4()),
        'role': 'user',
        'text': text,
        'control': None,
        'created': now,
    })

    turn_prompt = build_turn_prompt(session, text, level=session.get('level', 'undergraduate'))
    raw = await call_model(
        [{'role': 'user', 'content': {'text': turn_prompt, 'images': []}}],
        TUTOR_TURN_SYSTEM_PROMPT,
    )
    parsed_control, visible = parse_tutor_response(
        raw,
        default_step=step_num,
        default_total_steps=total_steps,
    )

    classification: TutorClass = parsed_control['class']
    model_action: TutorAction = parsed_control['action']

    # --- Backend state machine & enforcement ---
    final_action: TutorAction
    final_state: TutorState
    final_step = step_num
    final_reply = visible

    if classification == 'right':
        step_data['solved'] = True
        unaided = int(step_data.get('wrong_tries', 0)) == 0 and int(step_data.get('hints_used', 0)) == 0
        _record_step_score_once(step_data, 1.0 if unaided else 0.5)

        if step_num < total_steps:
            next_idx = step_idx + 1
            session['current_step'] = next_idx + 1
            session['state'] = 'active'
            final_step = next_idx + 1
            final_action = 'advance'
            final_state = 'active'
            next_step = steps[next_idx]
            praise = final_reply or 'Correct!'
            # Never leak the NEXT step's answer in the transition feedback.
            if reply_leaks_answer(praise, next_step['answer']):
                praise = 'Correct! You nailed that step.'
            final_reply = _clean_text(
                f'{praise}\n\n{_step_prompt_markdown(next_step, final_step, total_steps)}'
            )
        else:
            session['state'] = 'completed'
            final_action = 'complete'
            final_state = 'completed'
            final_score_pct = round(compute_session_score(steps) * 100)
            praise = final_reply or 'Great work - you worked through every step!'
            final_reply = _clean_text(
                f'{praise}\n\n**Session complete!** Final score: {final_score_pct}%.'
            )

    elif classification in WRONG_COUNT_CLASSES:
        step_data['wrong_tries'] = int(step_data.get('wrong_tries', 0)) + 1
        tries = step_data['wrong_tries']

        if tries >= MAX_WRONG_TRIES:
            # Backend unlocks the canonical answer after 3 wrong tries.
            step_data['revealed'] = True
            _record_step_score_once(step_data, 0.0)
            final_action = 'reveal'
            if step_num >= total_steps:
                session['state'] = 'completed'
                final_state = 'completed'
            else:
                session['state'] = 'revealed'
                final_state = 'revealed'

            answer_section = f'**Solution for Step {step_num}:** {step_data["answer"]}'
            if final_reply and reply_leaks_answer(final_reply, step_data['answer']):
                body = final_reply
            elif final_reply:
                body = f'{final_reply}\n\n{answer_section}'
            else:
                body = f'After {MAX_WRONG_TRIES} tries, here is the solution for this step.\n\n{answer_section}'

            if final_state == 'revealed':
                body += '\n\nClick **Next step** when you are ready to continue.'
            else:
                final_score_pct = round(compute_session_score(steps) * 100)
                body += f'\n\n**Session complete!** Final score: {final_score_pct}%.'
            final_reply = _clean_text(body)
        else:
            # STRICT GATING: wrong_tries < 3 -> NEVER reveal canonical answer.
            session['state'] = 'active'
            final_state = 'active'
            if model_action in ('reveal', 'advance', 'complete'):
                final_action = 'check_question' if classification == 'partly_right' else 'hint'
            else:
                final_action = model_action

            if not final_reply or model_action == 'reveal' or reply_leaks_answer(final_reply, step_data['answer']):
                final_reply = build_safe_hint_reply(step_data, tries, classification)

    else:
        # Unclear, off_topic, asks_for_help: NEVER increment wrong_tries, NEVER reveal!
        session['state'] = 'active'
        final_state = 'active'
        if classification == 'asks_for_help':
            step_data['hints_used'] = int(step_data.get('hints_used', 0)) + 1
            final_action = 'hint'
        else:
            final_action = 'redirect' if model_action in ('reveal', 'advance', 'complete') else model_action

        if not final_reply or model_action == 'reveal' or reply_leaks_answer(final_reply, step_data['answer']):
            hint_level = int(step_data.get('hints_used', 0)) if classification == 'asks_for_help' else int(step_data.get('wrong_tries', 0))
            final_reply = build_safe_hint_reply(step_data, hint_level, classification)

    control: dict[str, Any] = {
        'class': classification,
        'action': final_action,
        'step': final_step,
        'total_steps': total_steps,
        'state': final_state,
    }
    session['control'] = control
    session['turns'].append({
        'id': str(uuid4()),
        'role': 'tutor',
        'text': final_reply,
        'control': control,
        'created': _now(),
    })
    _save_session(db, session)
    return {'session': public_session(session), 'reply': final_reply, 'control': control}


def handle_tutor_action(
    db,
    *,
    session_id: str,
    action: TutorNavAction,
) -> dict[str, Any]:
    """Execute deterministic backend step navigation: hint, show_solution, go_back, next, reset."""
    session = _load_session(db, session_id)
    if session is None:
        raise KeyError('Tutor session not found.')

    steps = session['steps']
    total_steps = len(steps)
    step_idx = max(0, min(session['current_step'] - 1, total_steps - 1))
    step_data = steps[step_idx]
    step_num = step_idx + 1

    if action == 'hint':
        if session['state'] == 'completed':
            raise ValueError('This session is already complete.')
        if step_data.get('revealed'):
            reply = 'The solution for this step is already shown above. Click **Next step** to continue.'
        else:
            step_data['hints_used'] = int(step_data.get('hints_used', 0)) + 1
            hints = [h for h in step_data.get('hints', []) if isinstance(h, str) and h.strip() and not reply_leaks_answer(h, step_data['answer'])]
            hint_idx = min(step_data['hints_used'] - 1, len(hints) - 1) if hints else -1
            if hint_idx >= 0:
                reply = _clean_text(f'**Hint {step_data["hints_used"]}:** {hints[hint_idx]}')
            else:
                reply = build_safe_hint_reply(step_data, step_data['hints_used'], 'asks_for_help')
        control = {
            'class': 'asks_for_help',
            'action': 'hint',
            'step': step_num,
            'total_steps': total_steps,
            'state': session['state'],
        }

    elif action == 'show_solution':
        step_data['revealed'] = True
        _record_step_score_once(step_data, 0.0)
        if step_num >= total_steps:
            session['state'] = 'completed'
            final_score_pct = round(compute_session_score(steps) * 100)
            reply = _clean_text(
                f'**Solution for Step {step_num}:** {step_data["answer"]}\n\n'
                f'**Session complete!** Final score: {final_score_pct}%.'
            )
        else:
            session['state'] = 'revealed'
            reply = _clean_text(
                f'**Solution for Step {step_num}:** {step_data["answer"]}\n\n'
                'Click **Next step** when you are ready to move on.'
            )
        control = {
            'class': 'asks_for_help',
            'action': 'reveal',
            'step': step_num,
            'total_steps': total_steps,
            'state': session['state'],
        }

    elif action == 'next':
        if step_num >= total_steps:
            raise ValueError('Already on the final step.')
        if not (step_data.get('revealed') or step_data.get('solved')):
            raise ValueError('Solve this step or view its solution before moving to the next step.')
        next_idx = step_idx + 1
        next_step = steps[next_idx]
        session['current_step'] = next_idx + 1
        session['state'] = 'revealed' if next_step.get('revealed') else 'active'
        reply = _step_prompt_markdown(next_step, next_idx + 1, total_steps)
        control = {
            'class': 'right' if step_data.get('solved') else 'asks_for_help',
            'action': 'advance',
            'step': next_idx + 1,
            'total_steps': total_steps,
            'state': session['state'],
        }

    elif action == 'go_back':
        if step_num <= 1:
            raise ValueError('Already on the first step.')
        prev_idx = step_idx - 1
        prev_step = steps[prev_idx]
        session['current_step'] = prev_idx + 1
        session['state'] = 'revealed' if prev_step.get('revealed') else 'active'
        reply = _step_prompt_markdown(prev_step, prev_idx + 1, total_steps)
        if prev_step.get('revealed'):
            reply = _clean_text(f'{reply}\n\n**Solution:** {prev_step["answer"]}')
        control = {
            'class': 'asks_for_help',
            'action': 'go_back',
            'step': prev_idx + 1,
            'total_steps': total_steps,
            'state': session['state'],
        }

    elif action == 'reset':
        for step in steps:
            step['wrong_tries'] = 0
            step['hints_used'] = 0
            step['solved'] = False
            step['revealed'] = False
            step['score'] = None
        session['current_step'] = 1
        session['state'] = 'active'
        first = steps[0]
        reply = _step_prompt_markdown(first, 1, total_steps, intro='Restarted from the beginning.')
        control = {
            'class': 'asks_for_help',
            'action': 'plan',
            'step': 1,
            'total_steps': total_steps,
            'state': 'active',
        }
        session['turns'] = []

    else:
        raise ValueError(f'Unsupported tutor action: {action}')

    session['control'] = control
    session['turns'].append({
        'id': str(uuid4()),
        'role': 'tutor',
        'text': reply,
        'control': control,
        'created': _now(),
    })
    _save_session(db, session)
    return {'session': public_session(session), 'reply': reply, 'control': control}


# ---------------------------------------------------------------------------
# FastAPI router factory (plugs cleanly into create_app in backend/bioez/app.py)
# ---------------------------------------------------------------------------

class TutorStartRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = Field(default=None, max_length=100)
    level: LearnerLevel = 'undergraduate'


class TutorReplyRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)


class TutorActionRequest(BaseModel):
    action: TutorNavAction


def create_tutor_router(
    get_store: Callable[[], Any],
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
) -> APIRouter:
    """Create the FastAPI router for Guide Me tutor mode.

    `get_store()` is invoked per request so account swaps via `/history/session`
    always read/write the active SQLite database.
    """
    router = APIRouter(prefix='/tutor', tags=['tutor'])

    @router.get('/sessions')
    async def tutor_list(conversation_id: str | None = None):
        return list_tutor_sessions(get_store().db, conversation_id=conversation_id)

    @router.post('/sessions')
    async def tutor_start(payload: TutorStartRequest):
        try:
            return await start_tutor_session(
                get_store().db,
                call_model,
                question=payload.question,
                conversation_id=payload.conversation_id,
                level=payload.level,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc

    @router.post('/sessions/{session_id}/reply')
    async def tutor_reply(session_id: str, payload: TutorReplyRequest):
        try:
            return await handle_tutor_reply(
                get_store().db,
                call_model,
                session_id=session_id,
                student_reply=payload.text,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from exc

    @router.post('/sessions/{session_id}/action')
    async def tutor_action(session_id: str, payload: TutorActionRequest):
        try:
            return handle_tutor_action(
                get_store().db,
                session_id=session_id,
                action=payload.action,
            )
        except KeyError as exc:
            raise HTTPException(404, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    return router
