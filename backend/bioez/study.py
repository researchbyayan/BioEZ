"""Flashcards, quizzes, spaced-repetition persistence, and rubric grading for BioEZ."""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .answer_format import latex_escapes, normalize_json_strings
from .answer_policy import prose as clean_prose
from .mastery import record_quiz_result
from .providers import ProviderError


class StudyError(Exception):
    """Base error for study generation or grading failures."""


class StudyGenerationError(StudyError):
    """Raised when the model fails to produce valid structured study items."""


class StudyGradingError(StudyError):
    """Raised when the model fails to grade a short-answer response."""


# ---------------------------------------------------------------------------
# SQLite schema & persistence helpers (shared Store.db)
# ---------------------------------------------------------------------------

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS flashcards (
    id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    front TEXT NOT NULL,
    back TEXT NOT NULL,
    hint TEXT NOT NULL DEFAULT '',
    conversation_id TEXT,
    due TEXT NOT NULL,
    fsrs_state TEXT NOT NULL,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    state INTEGER NOT NULL DEFAULT 0,
    last_review TEXT,
    created TEXT NOT NULL,
    updated TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS flashcards_due ON flashcards(due);
CREATE INDEX IF NOT EXISTS flashcards_topic ON flashcards(topic);

CREATE TABLE IF NOT EXISTS quizzes (
    id TEXT PRIMARY KEY,
    topic TEXT NOT NULL,
    title TEXT NOT NULL,
    conversation_id TEXT,
    questions TEXT NOT NULL,
    created TEXT NOT NULL,
    completed_at TEXT,
    last_score REAL
);
CREATE INDEX IF NOT EXISTS quizzes_created ON quizzes(created);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_study_schema(db: sqlite3.Connection) -> None:
    """Idempotently initialize the flashcards and quizzes tables."""
    db.executescript(SCHEMA_SQL)
    db.commit()


def default_fsrs_state(now: str | None = None) -> dict[str, Any]:
    """Initial serialized ts-fsrs Card state for a brand-new flashcard."""
    timestamp = now or utc_now_iso()
    return {
        'due': timestamp,
        'stability': 0.0,
        'difficulty': 0.0,
        'scheduled_days': 0,
        'learning_steps': 0,
        'reps': 0,
        'lapses': 0,
        'state': 0,
        'last_review': None,
    }


def _row_to_flashcard(row: tuple[Any, ...]) -> dict[str, Any]:
    try:
        fsrs_state = json.loads(row[7]) if row[7] else default_fsrs_state(row[6])
    except (TypeError, ValueError):
        fsrs_state = default_fsrs_state(row[6])
    return {
        'id': row[0],
        'topic': clean_prose(row[1]),
        'front': clean_prose(row[2]),
        'back': clean_prose(row[3]),
        'hint': clean_prose(row[4] or ''),
        'conversation_id': row[5],
        'due': row[6],
        'fsrs': fsrs_state,
        'reps': int(row[8] or 0),
        'lapses': int(row[9] or 0),
        'state': int(row[10] or 0),
        'last_review': row[11],
        'created': row[12],
        'updated': row[13],
    }


def _row_to_quiz(row: tuple[Any, ...]) -> dict[str, Any]:
    try:
        questions = json.loads(row[4]) if row[4] else []
    except (TypeError, ValueError):
        questions = []
    return {
        'id': row[0],
        'topic': clean_prose(row[1]),
        'title': clean_prose(row[2]),
        'conversation_id': row[3],
        'questions': clean_prose(questions),
        'created': row[5],
        'completed_at': row[6],
        'last_score': row[7],
    }


def save_flashcard(
    db: sqlite3.Connection,
    topic: str,
    front: str,
    back: str,
    hint: str = '',
    conversation_id: str | None = None,
    fsrs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    ensure_study_schema(db)
    cid = str(uuid4())
    now = utc_now_iso()
    state = dict(default_fsrs_state(now), **(fsrs or {}))
    due = str(state.get('due') or now)
    state['due'] = due
    db.execute(
        '''
        INSERT INTO flashcards
            (id, topic, front, back, hint, conversation_id, due, fsrs_state, reps, lapses, state, last_review, created, updated)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''',
        (
            cid,
            topic.strip() or 'General Biology',
            front.strip(),
            back.strip(),
            hint.strip(),
            conversation_id,
            due,
            json.dumps(state),
            int(state.get('reps', 0)),
            int(state.get('lapses', 0)),
            int(state.get('state', 0)),
            state.get('last_review'),
            now,
            now,
        ),
    )
    db.commit()
    return get_flashcard(db, cid)  # type: ignore[return-value]


def get_flashcard(db: sqlite3.Connection, card_id: str) -> dict[str, Any] | None:
    ensure_study_schema(db)
    row = db.execute(
        '''
        SELECT id, topic, front, back, hint, conversation_id, due, fsrs_state,
               reps, lapses, state, last_review, created, updated
        FROM flashcards WHERE id = ?
        ''',
        (card_id,),
    ).fetchone()
    return _row_to_flashcard(row) if row else None


def _parse_iso(value: str | None) -> datetime:
    if not value:
        return datetime.min.replace(tzinfo=timezone.utc)
    text = value.strip()
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def is_card_due(card: dict[str, Any], now: datetime | None = None) -> bool:
    ref = now or datetime.now(timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    return _parse_iso(card.get('due')) <= ref


def list_flashcards(
    db: sqlite3.Connection,
    due_only: bool = False,
    topic: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    ensure_study_schema(db)
    rows = db.execute(
        '''
        SELECT id, topic, front, back, hint, conversation_id, due, fsrs_state,
               reps, lapses, state, last_review, created, updated
        FROM flashcards
        ORDER BY due ASC, created ASC
        '''
    ).fetchall()
    all_cards = [_row_to_flashcard(r) for r in rows]
    topics = sorted({c['topic'] for c in all_cards}, key=str.casefold)
    filtered = all_cards
    if topic and topic.strip():
        needle = topic.strip().casefold()
        filtered = [c for c in filtered if c['topic'].casefold() == needle]
    ref = now or datetime.now(timezone.utc)
    due_cards = [c for c in filtered if is_card_due(c, ref)]
    cards = due_cards if due_only else filtered
    return {
        'cards': cards,
        'due_count': len(due_cards),
        'total_count': len(filtered),
        'topics': topics,
    }


def update_flashcard_fsrs(
    db: sqlite3.Connection,
    card_id: str,
    fsrs: dict[str, Any],
) -> dict[str, Any] | None:
    ensure_study_schema(db)
    existing = get_flashcard(db, card_id)
    if not existing:
        return None
    now = utc_now_iso()
    merged = dict(existing['fsrs'], **fsrs)
    due = str(merged.get('due') or now)
    merged['due'] = due
    reps = int(merged.get('reps', existing['reps']))
    lapses = int(merged.get('lapses', existing['lapses']))
    state = int(merged.get('state', existing['state']))
    last_review = merged.get('last_review') or now
    merged['last_review'] = last_review
    db.execute(
        '''
        UPDATE flashcards
        SET due = ?, fsrs_state = ?, reps = ?, lapses = ?, state = ?, last_review = ?, updated = ?
        WHERE id = ?
        ''',
        (due, json.dumps(merged), reps, lapses, state, last_review, now, card_id),
    )
    db.commit()
    return get_flashcard(db, card_id)


def delete_flashcard(db: sqlite3.Connection, card_id: str) -> bool:
    ensure_study_schema(db)
    cur = db.execute('DELETE FROM flashcards WHERE id = ?', (card_id,))
    db.commit()
    return cur.rowcount > 0


def save_quiz(
    db: sqlite3.Connection,
    topic: str,
    title: str,
    questions: list[dict[str, Any]],
    conversation_id: str | None = None,
) -> dict[str, Any]:
    ensure_study_schema(db)
    qid = str(uuid4())
    now = utc_now_iso()
    normalized_questions = []
    for idx, q in enumerate(questions):
        item = dict(q)
        if not item.get('id'):
            item['id'] = f'q-{idx + 1}-{uuid4().hex[:8]}'
        normalized_questions.append(item)
    db.execute(
        '''
        INSERT INTO quizzes (id, topic, title, conversation_id, questions, created, completed_at, last_score)
        VALUES (?, ?, ?, ?, ?, ?, NULL, NULL)
        ''',
        (
            qid,
            topic.strip() or 'General Biology',
            title.strip() or f'{topic.strip() or "Biology"} Quiz',
            conversation_id,
            json.dumps(normalized_questions),
            now,
        ),
    )
    db.commit()
    return get_quiz(db, qid)  # type: ignore[return-value]


def get_quiz(db: sqlite3.Connection, quiz_id: str) -> dict[str, Any] | None:
    ensure_study_schema(db)
    row = db.execute(
        '''
        SELECT id, topic, title, conversation_id, questions, created, completed_at, last_score
        FROM quizzes WHERE id = ?
        ''',
        (quiz_id,),
    ).fetchone()
    return _row_to_quiz(row) if row else None


def list_quizzes(db: sqlite3.Connection) -> list[dict[str, Any]]:
    ensure_study_schema(db)
    rows = db.execute(
        '''
        SELECT id, topic, title, conversation_id, questions, created, completed_at, last_score
        FROM quizzes ORDER BY created DESC
        '''
    ).fetchall()
    return [_row_to_quiz(r) for r in rows]


def delete_quiz(db: sqlite3.Connection, quiz_id: str) -> bool:
    ensure_study_schema(db)
    cur = db.execute('DELETE FROM quizzes WHERE id = ?', (quiz_id,))
    db.commit()
    return cur.rowcount > 0


def export_study_data(db: sqlite3.Connection) -> dict[str, Any]:
    """Export all flashcards and quizzes for account data export."""
    ensure_study_schema(db)
    return {
        'flashcards': list_flashcards(db)['cards'],
        'quizzes': list_quizzes(db),
    }


def clear_study_data(db: sqlite3.Connection) -> None:
    """Remove all flashcards and quizzes for account deletion."""
    ensure_study_schema(db)
    with db:
        db.execute('DELETE FROM flashcards')
        db.execute('DELETE FROM quizzes')


# ---------------------------------------------------------------------------
# Conversation context extraction
# ---------------------------------------------------------------------------

def _extract_block_text(block: Any) -> str:
    if not isinstance(block, dict):
        return ''
    btype = block.get('type')
    if btype == 'error':
        return ''
    parts: list[str] = []
    for key in ('text', 'caption', 'title', 'label', 'formula', 'iupac_name', 'reagents', 'conditions', 'function', 'question'):
        val = block.get(key)
        if isinstance(val, str) and val.strip():
            parts.append(val.strip())
    for seq_key in ('steps', 'contributors'):
        if isinstance(block.get(seq_key), list):
            for entry in block[seq_key]:
                if isinstance(entry, dict) and isinstance(entry.get('label'), str) and entry['label'].strip():
                    parts.append(entry['label'].strip())
    return '; '.join(parts)


def conversation_excerpt(store: Any, conversation_id: str, max_chars: int = 8000) -> tuple[str, str]:
    """Return (title, readable_transcript) for a stored conversation, excluding binary/SVG blobs."""
    if not store.exists(conversation_id):
        raise HTTPException(404, 'Conversation not found.')
    chat = next((c for c in store.conversations() if c['id'] == conversation_id), None)
    title = (chat.get('title') if chat else None) or 'Chat Study Session'
    lines: list[str] = []
    for msg in store.messages(conversation_id)[-24:]:
        role = 'Learner' if msg.get('role') == 'user' else 'Tutor'
        content = msg.get('content')
        if isinstance(content, str):
            text = content.strip()
        elif isinstance(content, dict):
            text = str(content.get('text', '')).strip()
        elif isinstance(content, list):
            text = '\n'.join(filter(None, (_extract_block_text(b) for b in content)))
        else:
            text = ''
        if text:
            lines.append(f'{role}: {text[:1500]}')
    transcript = '\n\n'.join(lines)
    if len(transcript) > max_chars:
        transcript = transcript[-max_chars:]
    return title, transcript


# ---------------------------------------------------------------------------
# Structured JSON schemas, prompts, and parser
# ---------------------------------------------------------------------------

class _StrictStudyModel(BaseModel):
    model_config = ConfigDict(extra='ignore')


class GeneratedFlashcard(_StrictStudyModel):
    front: str = Field(min_length=2, max_length=600)
    back: str = Field(min_length=2, max_length=1500)
    hint: str = Field(default='', max_length=400)

    @field_validator('front', 'back', 'hint', mode='before')
    @classmethod
    def _coerce_str(cls, v: Any) -> str:
        return '' if v is None else str(v).strip()


class GeneratedFlashcardsPayload(_StrictStudyModel):
    topic: str = Field(default='', max_length=120)
    cards: list[GeneratedFlashcard] = Field(min_length=1, max_length=30)


class GeneratedMcqQuestion(_StrictStudyModel):
    id: str = Field(default='')
    kind: Literal['mcq'] = 'mcq'
    prompt: str = Field(min_length=3, max_length=1000)
    options: list[str] = Field(min_length=3, max_length=6)
    correct_index: int = Field(ge=0)
    explanation: str = Field(default='', max_length=1500)

    @field_validator('options', mode='before')
    @classmethod
    def _clean_options(cls, value: Any) -> list[str]:
        if not isinstance(value, list):
            raise ValueError('options must be a list of strings')
        return [str(item).strip() for item in value if str(item).strip()]

    @model_validator(mode='after')
    def _valid_index(self) -> 'GeneratedMcqQuestion':
        if self.correct_index >= len(self.options):
            raise ValueError('correct_index must refer to a valid option index')
        return self


class GeneratedShortAnswerQuestion(_StrictStudyModel):
    id: str = Field(default='')
    kind: Literal['short_answer'] = 'short_answer'
    prompt: str = Field(min_length=3, max_length=1000)
    model_answer: str = Field(min_length=2, max_length=2000)
    rubric: list[str] = Field(min_length=1, max_length=8)
    explanation: str = Field(default='', max_length=1500)

    @field_validator('rubric', mode='before')
    @classmethod
    def _clean_rubric(cls, value: Any) -> list[str]:
        if isinstance(value, str) and value.strip():
            return [value.strip()]
        if not isinstance(value, list):
            raise ValueError('rubric must be a list of grading criteria')
        return [str(item).strip() for item in value if str(item).strip()]


class GeneratedQuizPayload(_StrictStudyModel):
    topic: str = Field(default='', max_length=120)
    title: str = Field(default='', max_length=160)
    questions: list[GeneratedMcqQuestion | GeneratedShortAnswerQuestion] = Field(min_length=1, max_length=25)


class RubricCriterionResult(_StrictStudyModel):
    criterion: str = Field(min_length=1, max_length=400)
    met: bool
    note: str = Field(default='', max_length=400)


class ShortAnswerGradePayload(_StrictStudyModel):
    correct: bool
    score: float = Field(ge=0.0, le=1.0)
    feedback: str = Field(min_length=1, max_length=1500)
    matched_criteria: list[str] = Field(default_factory=list, max_length=12)
    missed_criteria: list[str] = Field(default_factory=list, max_length=12)
    rubric_breakdown: list[RubricCriterionResult] = Field(default_factory=list, max_length=12)


# NOTE: These custom system prompts intentionally do NOT start with providers.SYSTEM
# so Gemini / NVIDIA do not force the chat answer blocks JSON schema.
FLASHCARD_SYSTEM_PROMPT = (
    'You are BioEZ Study Generator, a biology educator creating high-yield spaced-repetition flashcards. '
    'Return ONLY a single valid JSON object with no markdown prose outside the JSON. '
    'Required JSON schema:\n'
    '{\n'
    '  "topic": "Short concise biology topic name",\n'
    '  "cards": [\n'
    '    {"front": "Clear, focused question or concept prompt", "back": "Accurate, concise answer", "hint": "Optional short memory cue"}\n'
    '  ]\n'
    '}\n'
    'Keep each card atomic (one concept per card), scientifically accurate, and tailored to the requested level.'
)

QUIZ_SYSTEM_PROMPT = (
    'You are BioEZ Study Generator, a biology educator creating formative practice quizzes. '
    'Return ONLY a single valid JSON object with no markdown prose outside the JSON. '
    'Required JSON schema:\n'
    '{\n'
    '  "topic": "Short concise biology topic name",\n'
    '  "title": "Short quiz title",\n'
    '  "questions": [\n'
    '    {\n'
    '      "kind": "mcq",\n'
    '      "prompt": "Question text",\n'
    '      "options": ["Option A", "Option B", "Option C", "Option D"],\n'
    '      "correct_index": 0,\n'
    '      "explanation": "Why the correct option is right"\n'
    '    },\n'
    '    {\n'
    '      "kind": "short_answer",\n'
    '      "prompt": "Open-ended biology question requiring 1-3 sentences",\n'
    '      "model_answer": "Concise ideal answer",\n'
    '      "rubric": ["Key biological point 1", "Key biological point 2"],\n'
    '      "explanation": "Brief teaching takeaway"\n'
    '    }\n'
    '  ]\n'
    '}\n'
    'Every MCQ must have 4 distinct options and a valid 0-based correct_index. '
    'Every short_answer must include 2-4 concrete, testable rubric criteria.'
)

SHORT_ANSWER_GRADER_SYSTEM_PROMPT = (
    'You are BioEZ Rubric Grader, a fair and precise biology grader. '
    'Evaluate the learner answer strictly against the provided rubric criteria and model answer. '
    'Accept scientifically equivalent terminology and paraphrases. '
    'Return ONLY a single valid JSON object with no markdown prose outside the JSON:\n'
    '{\n'
    '  "correct": true,\n'
    '  "score": 0.85,\n'
    '  "feedback": "Concise, encouraging, specific feedback explaining what was right and what was missing",\n'
    '  "matched_criteria": ["Criteria clearly addressed"],\n'
    '  "missed_criteria": ["Criteria missing or inaccurate"],\n'
    '  "rubric_breakdown": [{"criterion": "Criterion text", "met": true, "note": "Brief reason"}]\n'
    '}\n'
    'Set score between 0.0 and 1.0 proportional to rubric criteria met; set correct=true when score >= 0.7.'
)


def extract_json_object(raw: str) -> dict[str, Any]:
    """Extract a single JSON object from raw model text, stripping code fences if present."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('Model returned an empty response.')
    text = latex_escapes(raw.strip().lstrip('\ufeff'))
    fence = re.match(r'^```(?:json)?\s*([\s\S]*?)\s*```$', text, re.I)
    if fence:
        text = fence.group(1).strip()
    for candidate_text in (text, normalize_json_strings(text)):
        try:
            parsed = json.loads(candidate_text)
            if isinstance(parsed, dict):
                return clean_prose(parsed)
        except ValueError:
            pass
    cleaned = normalize_json_strings(text)
    decoder = json.JSONDecoder()
    for match in list(re.finditer(r'\{', cleaned))[:64]:
        try:
            candidate, _ = decoder.raw_decode(cleaned, match.start())
        except ValueError:
            continue
        if isinstance(candidate, dict):
            return clean_prose(candidate)
    raise ValueError('No valid JSON object was found in the model response.')


async def _call_structured_json(
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    messages: list[dict[str, Any]],
    system: str,
    model_cls: type[BaseModel],
    error_cls: type[StudyError],
) -> Any:
    """Call the model for structured JSON, validate with Pydantic, and retry once on bad output."""
    last_error = 'Invalid structured response.'
    conversation = list(messages)
    for attempt in range(2):
        try:
            raw = await call_model(conversation, system)
        except HTTPException:
            raise
        except ProviderError as exc:
            raise error_cls(str(exc)) from exc
        except Exception as exc:
            raise error_cls(f'The model request failed: {exc}') from exc

        try:
            data = extract_json_object(raw)
            return model_cls.model_validate(data)
        except ValidationError as exc:
            details = '; '.join(
                f"{'.'.join(map(str, e['loc'])) or 'root'}: {e['msg']}"
                for e in exc.errors(include_input=False, include_url=False)[:6]
            )
            last_error = f'Validation failed: {details}'
        except ValueError as exc:
            last_error = str(exc)

        if attempt == 0:
            conversation = [
                *conversation,
                {'role': 'assistant', 'content': {'text': raw[:4000], 'images': []}},
                {
                    'role': 'user',
                    'content': {
                        'text': (
                            'Your previous response could not be parsed as the required JSON schema. '
                            f'Issue: {last_error}. '
                            'Return ONLY a single valid JSON object matching the exact schema.'
                        ),
                        'images': [],
                    },
                },
            ]
    raise error_cls(f'The model did not return valid structured JSON ({last_error}).')


# ---------------------------------------------------------------------------
# Generation & grading helpers
# ---------------------------------------------------------------------------

async def generate_flashcards_with_model(
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    *,
    topic: str | None = None,
    transcript: str | None = None,
    count: int = 6,
    level: str = 'undergraduate',
) -> GeneratedFlashcardsPayload:
    parts = [f'Create {count} biology flashcards at the {level} level.']
    if topic:
        parts.append(f'Topic: {topic}.')
    if transcript:
        parts.append('Base the flashcards directly on this study conversation:\n' + transcript)
    prompt = '\n\n'.join(parts)
    messages = [{'role': 'user', 'content': {'text': prompt, 'images': []}}]
    return await _call_structured_json(
        call_model,
        messages,
        FLASHCARD_SYSTEM_PROMPT,
        GeneratedFlashcardsPayload,
        StudyGenerationError,
    )


async def generate_quiz_with_model(
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    *,
    topic: str | None = None,
    transcript: str | None = None,
    count: int = 5,
    question_types: Literal['mixed', 'mcq', 'short_answer'] = 'mixed',
    level: str = 'undergraduate',
) -> GeneratedQuizPayload:
    if question_types == 'mcq':
        mix_note = f'All {count} questions MUST have kind="mcq" with 4 options.'
    elif question_types == 'short_answer':
        mix_note = f'All {count} questions MUST have kind="short_answer" with model_answer and rubric.'
    else:
        mcq_count = max(1, (count + 1) // 2)
        sa_count = max(1, count - mcq_count) if count > 1 else 0
        mix_note = (
            f'Include a mix of {mcq_count} multiple-choice (kind="mcq") and '
            f'{sa_count} short-answer (kind="short_answer") questions.'
        )
    parts = [f'Create a {count}-question biology quiz at the {level} level. {mix_note}']
    if topic:
        parts.append(f'Topic: {topic}.')
    if transcript:
        parts.append('Base the quiz questions directly on this study conversation:\n' + transcript)
    prompt = '\n\n'.join(parts)
    messages = [{'role': 'user', 'content': {'text': prompt, 'images': []}}]
    payload: GeneratedQuizPayload = await _call_structured_json(
        call_model,
        messages,
        QUIZ_SYSTEM_PROMPT,
        GeneratedQuizPayload,
        StudyGenerationError,
    )
    return payload


def grade_mcq(question: dict[str, Any], selected_index: int) -> dict[str, Any]:
    """Automatically grade a multiple-choice question."""
    options = question.get('options') or []
    correct_index = int(question.get('correct_index', 0))
    if not isinstance(selected_index, int) or selected_index < 0 or selected_index >= len(options):
        raise ValueError('Selected option index is out of range.')
    correct = selected_index == correct_index
    correct_option = options[correct_index] if 0 <= correct_index < len(options) else ''
    return {
        'question_id': question.get('id', ''),
        'kind': 'mcq',
        'correct': correct,
        'score': 1.0 if correct else 0.0,
        'selected_index': selected_index,
        'correct_index': correct_index,
        'correct_option': correct_option,
        'feedback': (
            question.get('explanation')
            or ('Correct!' if correct else f'The correct answer is: {correct_option}')
        ),
        'explanation': question.get('explanation', ''),
    }


def self_grade_short_answer(
    question: dict[str, Any],
    answer: str,
    rating: Literal['correct', 'partial', 'incorrect'],
) -> dict[str, Any]:
    """Apply learner self-rating when model grading is unavailable or bypassed."""
    score_map = {'correct': 1.0, 'partial': 0.5, 'incorrect': 0.0}
    score = score_map[rating]
    return {
        'question_id': question.get('id', ''),
        'kind': 'short_answer',
        'correct': rating == 'correct',
        'score': score,
        'answer': answer,
        'self_graded': True,
        'grading_failed': False,
        'feedback': f'Self-rated as {rating}. Compare your response with the model answer and rubric.',
        'model_answer': question.get('model_answer', ''),
        'rubric': question.get('rubric', []),
        'explanation': question.get('explanation', ''),
        'matched_criteria': question.get('rubric', []) if rating == 'correct' else [],
        'missed_criteria': question.get('rubric', []) if rating == 'incorrect' else [],
        'rubric_breakdown': [],
    }


async def grade_short_answer_with_model(
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
    question: dict[str, Any],
    answer: str,
) -> dict[str, Any]:
    """Grade a short-answer response against its rubric using structured JSON model output."""
    cleaned = (answer or '').strip()
    if not cleaned:
        return {
            'question_id': question.get('id', ''),
            'kind': 'short_answer',
            'correct': False,
            'score': 0.0,
            'answer': '',
            'self_graded': False,
            'grading_failed': False,
            'feedback': 'No answer was entered.',
            'model_answer': question.get('model_answer', ''),
            'rubric': question.get('rubric', []),
            'explanation': question.get('explanation', ''),
            'matched_criteria': [],
            'missed_criteria': list(question.get('rubric', [])),
            'rubric_breakdown': [
                {'criterion': c, 'met': False, 'note': 'Not addressed'}
                for c in question.get('rubric', [])
            ],
        }

    rubric = question.get('rubric') or []
    rubric_lines = '\n'.join(f'- {c}' for c in rubric)
    prompt = (
        f"Question:\n{question.get('prompt', '')}\n\n"
        f"Reference Model Answer:\n{question.get('model_answer', '')}\n\n"
        f"Grading Rubric:\n{rubric_lines}\n\n"
        f"Learner's Answer:\n{cleaned}\n\n"
        'Grade the learner answer against the rubric and return ONLY the JSON result.'
    )
    messages = [{'role': 'user', 'content': {'text': prompt, 'images': []}}]
    graded: ShortAnswerGradePayload = await _call_structured_json(
        call_model,
        messages,
        SHORT_ANSWER_GRADER_SYSTEM_PROMPT,
        ShortAnswerGradePayload,
        StudyGradingError,
    )
    score = round(max(0.0, min(1.0, float(graded.score))), 4)
    return {
        'question_id': question.get('id', ''),
        'kind': 'short_answer',
        'correct': bool(graded.correct),
        'score': score,
        'answer': cleaned,
        'self_graded': False,
        'grading_failed': False,
        'feedback': graded.feedback,
        'model_answer': question.get('model_answer', ''),
        'rubric': rubric,
        'explanation': question.get('explanation', ''),
        'matched_criteria': graded.matched_criteria,
        'missed_criteria': graded.missed_criteria,
        'rubric_breakdown': [item.model_dump() for item in graded.rubric_breakdown],
    }


# ---------------------------------------------------------------------------
# FastAPI Request Schemas & Router Factory
# ---------------------------------------------------------------------------

class GenerateFlashcardsRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=120)
    conversation_id: str | None = Field(default=None, max_length=100)
    count: int = Field(default=6, ge=1, le=20)
    level: Literal['school', 'undergraduate', 'graduate'] = 'undergraduate'

    @model_validator(mode='after')
    def _has_source(self) -> 'GenerateFlashcardsRequest':
        if not (self.topic and self.topic.strip()) and not (self.conversation_id and self.conversation_id.strip()):
            raise ValueError('Provide a topic or a conversation_id.')
        return self


class CreateFlashcardRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=120)
    front: str = Field(min_length=1, max_length=600)
    back: str = Field(min_length=1, max_length=1500)
    hint: str = Field(default='', max_length=400)
    conversation_id: str | None = Field(default=None, max_length=100)


class FsrsStatePayload(BaseModel):
    due: str = Field(min_length=8, max_length=64)
    stability: float = Field(ge=0.0)
    difficulty: float = Field(ge=0.0)
    scheduled_days: float = Field(ge=0.0)
    learning_steps: int = Field(default=0, ge=0)
    reps: int = Field(ge=0)
    lapses: int = Field(ge=0)
    state: int = Field(ge=0, le=3)
    last_review: str | None = Field(default=None, max_length=64)


class ReviewFlashcardRequest(BaseModel):
    rating: Literal['again', 'hard', 'good', 'easy']
    fsrs: FsrsStatePayload


class GenerateQuizRequest(BaseModel):
    topic: str | None = Field(default=None, max_length=120)
    conversation_id: str | None = Field(default=None, max_length=100)
    count: int = Field(default=5, ge=1, le=15)
    question_types: Literal['mixed', 'mcq', 'short_answer'] = 'mixed'
    level: Literal['school', 'undergraduate', 'graduate'] = 'undergraduate'

    @model_validator(mode='after')
    def _has_source(self) -> 'GenerateQuizRequest':
        if not (self.topic and self.topic.strip()) and not (self.conversation_id and self.conversation_id.strip()):
            raise ValueError('Provide a topic or a conversation_id.')
        return self


class GradeQuestionRequest(BaseModel):
    question_id: str = Field(min_length=1, max_length=100)
    selected_index: int | None = None
    answer: str | None = Field(default=None, max_length=4000)
    self_grade: Literal['correct', 'partial', 'incorrect'] | None = None


class QuizCompletionItem(BaseModel):
    question_id: str = Field(min_length=1, max_length=100)
    selected_index: int | None = None
    answer: str | None = Field(default=None, max_length=4000)
    correct: bool | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    self_grade: Literal['correct', 'partial', 'incorrect'] | None = None


class CompleteQuizRequest(BaseModel):
    results: list[QuizCompletionItem] = Field(min_length=1, max_length=50)


def create_study_router(
    get_store: Callable[[], Any],
    call_model: Callable[[list[dict[str, Any]], str], Awaitable[str]],
) -> APIRouter:
    """Create the FastAPI router for Feature 2 (flashcards, ts-fsrs persistence, quizzes)."""
    router = APIRouter(prefix='/study', tags=['study'])

    def _db() -> sqlite3.Connection:
        store = get_store()
        ensure_study_schema(store.db)
        return store.db

    @router.get('/flashcards')
    async def get_flashcards(due_only: bool = False, topic: str | None = None):
        return list_flashcards(_db(), due_only=due_only, topic=topic)

    @router.post('/flashcards')
    async def create_flashcard(payload: CreateFlashcardRequest):
        card = save_flashcard(
            _db(),
            topic=payload.topic,
            front=payload.front,
            back=payload.back,
            hint=payload.hint,
            conversation_id=payload.conversation_id,
        )
        return {'card': card}

    @router.post('/flashcards/generate')
    async def generate_flashcards(payload: GenerateFlashcardsRequest):
        store = get_store()
        ensure_study_schema(store.db)
        transcript = None
        derived_topic = (payload.topic or '').strip()
        if payload.conversation_id:
            chat_title, transcript = conversation_excerpt(store, payload.conversation_id)
            if not derived_topic:
                derived_topic = chat_title
        try:
            generated = await generate_flashcards_with_model(
                call_model,
                topic=derived_topic or None,
                transcript=transcript,
                count=payload.count,
                level=payload.level,
            )
        except StudyGenerationError as exc:
            raise HTTPException(502, str(exc)) from exc

        final_topic = derived_topic or generated.topic.strip() or 'General Biology'
        saved = [
            save_flashcard(
                store.db,
                topic=final_topic,
                front=card.front,
                back=card.back,
                hint=card.hint,
                conversation_id=payload.conversation_id,
            )
            for card in generated.cards[: payload.count]
        ]
        return {'topic': final_topic, 'cards': saved, 'count': len(saved)}

    @router.post('/flashcards/{card_id}/review')
    async def review_flashcard(card_id: str, payload: ReviewFlashcardRequest):
        db = _db()
        updated = update_flashcard_fsrs(db, card_id, payload.fsrs.model_dump())
        if not updated:
            raise HTTPException(404, 'Flashcard not found.')
        passed = payload.rating != 'again'
        result = record_quiz_result(
            db,
            topic=updated['topic'],
            source='flashcard',
            correct=1 if passed else 0,
            total=1,
            details={
                'card_id': card_id,
                'rating': payload.rating,
                'reps': updated['reps'],
                'lapses': updated['lapses'],
                'state': updated['state'],
                'due': updated['due'],
            },
        )
        return {'card': updated, 'result': result}

    @router.delete('/flashcards/{card_id}')
    async def remove_flashcard(card_id: str):
        if not delete_flashcard(_db(), card_id):
            raise HTTPException(404, 'Flashcard not found.')
        return {'ok': True}

    @router.get('/quizzes')
    async def get_quizzes():
        return {'quizzes': list_quizzes(_db())}

    @router.post('/quizzes/generate')
    async def generate_quiz(payload: GenerateQuizRequest):
        store = get_store()
        ensure_study_schema(store.db)
        transcript = None
        derived_topic = (payload.topic or '').strip()
        if payload.conversation_id:
            chat_title, transcript = conversation_excerpt(store, payload.conversation_id)
            if not derived_topic:
                derived_topic = chat_title
        try:
            generated = await generate_quiz_with_model(
                call_model,
                topic=derived_topic or None,
                transcript=transcript,
                count=payload.count,
                question_types=payload.question_types,
                level=payload.level,
            )
        except StudyGenerationError as exc:
            raise HTTPException(502, str(exc)) from exc

        final_topic = derived_topic or generated.topic.strip() or 'General Biology'
        title = generated.title.strip() or f'{final_topic} Quiz'
        questions = [q.model_dump() for q in generated.questions[: payload.count]]
        quiz = save_quiz(
            store.db,
            topic=final_topic,
            title=title,
            questions=questions,
            conversation_id=payload.conversation_id,
        )
        return {'quiz': quiz}

    @router.post('/quizzes/{quiz_id}/grade-question')
    async def grade_quiz_question(quiz_id: str, payload: GradeQuestionRequest):
        db = _db()
        quiz = get_quiz(db, quiz_id)
        if not quiz:
            raise HTTPException(404, 'Quiz not found.')
        question = next((q for q in quiz['questions'] if q.get('id') == payload.question_id), None)
        if not question:
            raise HTTPException(404, 'Question not found in this quiz.')

        if question.get('kind') == 'mcq':
            if payload.selected_index is None:
                raise HTTPException(400, 'Select an option index for a multiple-choice question.')
            try:
                return grade_mcq(question, payload.selected_index)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc

        answer_text = payload.answer or ''
        if payload.self_grade is not None:
            return self_grade_short_answer(question, answer_text, payload.self_grade)

        try:
            return await grade_short_answer_with_model(call_model, question, answer_text)
        except (StudyGradingError, HTTPException) as exc:
            # Graceful fallback: let the learner inspect the rubric/model answer and self-rate.
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            return {
                'question_id': question.get('id', ''),
                'kind': 'short_answer',
                'correct': False,
                'score': 0.0,
                'answer': answer_text,
                'self_graded': False,
                'grading_failed': True,
                'error': str(detail),
                'feedback': 'Automatic grading is unavailable right now. Review the rubric below and rate your answer.',
                'model_answer': question.get('model_answer', ''),
                'rubric': question.get('rubric', []),
                'explanation': question.get('explanation', ''),
                'matched_criteria': [],
                'missed_criteria': [],
                'rubric_breakdown': [],
            }

    @router.post('/quizzes/{quiz_id}/complete')
    async def complete_quiz(quiz_id: str, payload: CompleteQuizRequest):
        db = _db()
        quiz = get_quiz(db, quiz_id)
        if not quiz:
            raise HTTPException(404, 'Quiz not found.')
        by_id = {q.get('id'): q for q in quiz['questions']}
        graded_items: list[dict[str, Any]] = []
        for item in payload.results:
            question = by_id.get(item.question_id)
            if not question:
                raise HTTPException(400, f'Unknown question ID: {item.question_id}')
            if question.get('kind') == 'mcq':
                if item.selected_index is not None:
                    try:
                        graded_items.append(grade_mcq(question, item.selected_index))
                    except ValueError as exc:
                        raise HTTPException(400, str(exc)) from exc
                else:
                    is_correct = bool(item.correct)
                    graded_items.append({
                        'question_id': item.question_id,
                        'kind': 'mcq',
                        'correct': is_correct,
                        'score': 1.0 if is_correct else 0.0,
                    })
            else:
                if item.self_grade is not None:
                    graded_items.append(self_grade_short_answer(question, item.answer or '', item.self_grade))
                elif item.score is not None or item.correct is not None:
                    item_score = (
                        round(max(0.0, min(1.0, float(item.score))), 4)
                        if item.score is not None
                        else (1.0 if item.correct else 0.0)
                    )
                    item_correct = bool(item.correct) if item.correct is not None else item_score >= 0.7
                    graded_items.append({
                        'question_id': item.question_id,
                        'kind': 'short_answer',
                        'correct': item_correct,
                        'score': item_score,
                        'answer': item.answer or '',
                    })
                else:
                    try:
                        graded_items.append(await grade_short_answer_with_model(call_model, question, item.answer or ''))
                    except (StudyGradingError, HTTPException):
                        graded_items.append({
                            'question_id': item.question_id,
                            'kind': 'short_answer',
                            'correct': False,
                            'score': 0.0,
                            'answer': item.answer or '',
                            'grading_failed': True,
                        })

        total = len(graded_items)
        correct_count = sum(1 for r in graded_items if r.get('correct'))
        # Preserve exact correct/total when items are binary, and support partial credit smoothly.
        avg_score = round(sum(float(r.get('score', 0.0)) for r in graded_items) / total, 4) if total > 0 else 0.0
        now = utc_now_iso()
        db.execute(
            'UPDATE quizzes SET completed_at = ?, last_score = ? WHERE id = ?',
            (now, avg_score, quiz_id),
        )
        db.commit()
        quiz_result = record_quiz_result(
            db,
            topic=quiz['topic'],
            source='quiz',
            correct=correct_count,
            total=total,
            score=avg_score,
            details={
                'quiz_id': quiz_id,
                'title': quiz['title'],
                'items': [
                    {
                        'question_id': r.get('question_id'),
                        'kind': r.get('kind'),
                        'correct': bool(r.get('correct')),
                        'score': float(r.get('score', 0.0)),
                    }
                    for r in graded_items
                ],
            },
        )
        return {
            'quiz_id': quiz_id,
            'topic': quiz['topic'],
            'total': total,
            'correct': correct_count,
            'score': avg_score,
            'results': graded_items,
            'quiz_result': quiz_result,
        }

    @router.delete('/quizzes/{quiz_id}')
    async def remove_quiz(quiz_id: str):
        if not delete_quiz(_db(), quiz_id):
            raise HTTPException(404, 'Quiz not found.')
        return {'ok': True}

    return router
