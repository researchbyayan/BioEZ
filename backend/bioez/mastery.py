import json
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

QuizSource = Literal['flashcard', 'quiz', 'diagram_quiz']

VALID_SOURCES: tuple[str, ...] = ('flashcard', 'quiz', 'diagram_quiz')
MIN_ANSWERS_FOR_TIER = 3
ATTEMPT_DECAY = 0.65
TIME_HALF_LIFE_DAYS = 14.0
TIME_DECAY_FLOOR = 0.15
VOLUME_FULL_ANSWERS = 5

TIER_LABELS: dict[str, str] = {
    'just_started': 'Just started',
    'novice': 'Novice',
    'developing': 'Developing',
    'proficient': 'Proficient',
    'mastered': 'Mastered',
}


class QuizResultCreate(BaseModel):
    topic: str = Field(min_length=1, max_length=200)
    source: QuizSource
    correct: int = Field(ge=0)
    total: int = Field(ge=1, le=10000)
    details: dict[str, Any] | None = None


def _conn(db: Any) -> sqlite3.Connection:
    return db.db if hasattr(db, 'db') else db


def clean_topic_label(topic: str) -> str:
    return ' '.join(topic.strip().split())


def normalize_topic(topic: str) -> str:
    return clean_topic_label(topic).casefold()


def pick_display_label(labels: list[str]) -> str:
    """Choose the best display label from chronological labels for a topic.

    Prefers the most recent label that has explicit capitalization over an
    all-lowercase variant so 'Cell Membrane' is not downgraded to 'cell membrane'.
    """
    cleaned = [clean_topic_label(label) for label in labels if clean_topic_label(label)]
    if not cleaned:
        return ''
    for label in reversed(cleaned):
        if any(ch.isupper() for ch in label):
            return label
    return cleaned[-1]


def mastery_tier(mastery_score: float, total_questions: int) -> tuple[str, str]:
    """Map a 0..100 mastery score and answer count to (tier_key, display_label)."""
    if total_questions < MIN_ANSWERS_FOR_TIER:
        return 'just_started', TIER_LABELS['just_started']
    if mastery_score >= 85.0:
        return 'mastered', TIER_LABELS['mastered']
    if mastery_score >= 70.0:
        return 'proficient', TIER_LABELS['proficient']
    if mastery_score >= 45.0:
        return 'developing', TIER_LABELS['developing']
    return 'novice', TIER_LABELS['novice']


def _parse_timestamp(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith('Z'):
        text = text[:-1] + '+00:00'
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _decode_details(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {'value': parsed}
    except (ValueError, TypeError):
        return None


def ensure_mastery_schema(db: Any) -> None:
    """Idempotently create the shared quiz_results table and indexes."""
    conn = _conn(db)
    conn.executescript(
        '''
        CREATE TABLE IF NOT EXISTS quiz_results (
            id TEXT PRIMARY KEY,
            topic TEXT NOT NULL,
            source TEXT NOT NULL,
            score REAL NOT NULL,
            total INTEGER NOT NULL,
            correct INTEGER NOT NULL,
            details TEXT,
            created TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS quiz_results_created ON quiz_results(created);
        CREATE INDEX IF NOT EXISTS quiz_results_topic ON quiz_results(topic);
        '''
    )
    conn.commit()


def record_quiz_result(
    db: Any,
    topic: str,
    source: str,
    correct: int,
    total: int,
    details: dict[str, Any] | None = None,
    *,
    score: float | None = None,
    created: str | None = None,
) -> dict[str, Any]:
    """Validate and insert one quiz/flashcard/diagram result into quiz_results."""
    if not isinstance(topic, str):
        raise ValueError('Topic must be a non-empty string.')
    label = clean_topic_label(topic)
    if not label:
        raise ValueError('Topic cannot be empty.')
    if len(label) > 200:
        raise ValueError('Topic must be 200 characters or fewer.')
    if source not in VALID_SOURCES:
        raise ValueError(f'Source must be one of: {", ".join(VALID_SOURCES)}.')
    if isinstance(total, bool) or not isinstance(total, int) or total < 1:
        raise ValueError('Total questions must be a positive integer.')
    if isinstance(correct, bool) or not isinstance(correct, int) or correct < 0 or correct > total:
        raise ValueError('Correct count must be an integer between 0 and total.')
    if details is not None and not isinstance(details, dict):
        raise ValueError('Details must be a JSON object or null.')

    conn = _conn(db)
    ensure_mastery_schema(conn)

    rid = str(uuid4())
    # Partial credit on short answers can make the score differ from correct / total.
    score = round(min(1.0, max(0.0, correct / total if score is None else float(score))), 6)
    timestamp = created or datetime.now(timezone.utc).isoformat()
    serialized_details = json.dumps(details) if details is not None else None

    conn.execute(
        'INSERT INTO quiz_results (id, topic, source, score, total, correct, details, created) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
        (rid, label, source, score, total, correct, serialized_details, timestamp),
    )
    conn.commit()

    return {
        'id': rid,
        'topic': label,
        'topic_key': normalize_topic(label),
        'source': source,
        'score': score,
        'percent': round(score * 100.0, 1),
        'total': total,
        'correct': correct,
        'details': details,
        'created': timestamp,
    }


def _score_group(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute recency-weighted and confidence-adjusted mastery metrics for ordered rows."""
    attempts = len(rows)
    total_questions = sum(row['total'] for row in rows)
    total_correct = sum(row['correct'] for row in rows)
    accuracy = round((total_correct / total_questions) * 100.0, 1) if total_questions > 0 else 0.0

    latest_dt = _parse_timestamp(rows[-1]['created']) if rows else None
    weighted_sum = 0.0
    weight_total = 0.0
    count = len(rows)

    for idx, row in enumerate(rows):
        age_steps = (count - 1) - idx
        step_weight = ATTEMPT_DECAY ** age_steps

        time_weight = 1.0
        row_dt = _parse_timestamp(row['created'])
        if latest_dt is not None and row_dt is not None:
            delta_days = max(0.0, (latest_dt - row_dt).total_seconds() / 86400.0)
            time_weight = max(TIME_DECAY_FLOOR, 0.5 ** (delta_days / TIME_HALF_LIFE_DAYS))

        size_weight = math.sqrt(max(1, row['total']))
        weight = step_weight * time_weight * size_weight
        weighted_sum += row['score'] * weight
        weight_total += weight

    weighted_ratio = (weighted_sum / weight_total) if weight_total > 0 else 0.0
    weighted_accuracy = round(min(100.0, max(0.0, weighted_ratio * 100.0)), 1)
    confidence = 0.70 + 0.30 * min(1.0, total_questions / VOLUME_FULL_ANSWERS)
    mastery = round(min(100.0, max(0.0, weighted_accuracy * confidence)), 1)
    tier, tier_label = mastery_tier(mastery, total_questions)

    return {
        'mastery': mastery,
        'weighted_accuracy': weighted_accuracy,
        'accuracy': accuracy,
        'tier': tier,
        'tier_label': tier_label,
        'attempts': attempts,
        'total_questions': total_questions,
        'total_correct': total_correct,
        'last_practiced': rows[-1]['created'] if rows else None,
    }


def _fetch_rows(conn: sqlite3.Connection, source: str | None = None) -> list[dict[str, Any]]:
    if source is not None:
        cursor = conn.execute(
            'SELECT id, topic, source, score, total, correct, details, created '
            'FROM quiz_results WHERE source = ? ORDER BY created ASC, rowid ASC',
            (source,),
        )
    else:
        cursor = conn.execute(
            'SELECT id, topic, source, score, total, correct, details, created '
            'FROM quiz_results ORDER BY created ASC, rowid ASC'
        )
    items: list[dict[str, Any]] = []
    for rid, topic, row_source, score, total, correct, details_raw, created in cursor.fetchall():
        label = clean_topic_label(str(topic or ''))
        if not label:
            continue
        safe_total = max(1, int(total))
        safe_correct = min(safe_total, max(0, int(correct)))
        try:
            safe_score = float(score)
        except (TypeError, ValueError):
            safe_score = safe_correct / safe_total
        safe_score = round(min(1.0, max(0.0, safe_score)), 6)
        items.append(
            {
                'id': str(rid),
                'topic': label,
                'topic_key': normalize_topic(label),
                'source': str(row_source),
                'score': safe_score,
                'percent': round(safe_score * 100.0, 1),
                'total': safe_total,
                'correct': safe_correct,
                'details': _decode_details(details_raw),
                'created': str(created),
            }
        )
    return items


def compute_topic_mastery(
    db: Any,
    *,
    source: str | None = None,
    recent_limit: int = 20,
) -> dict[str, Any]:
    """Aggregate quiz results into overall summary, per-topic mastery, and recent history."""
    if source is not None and source not in VALID_SOURCES:
        raise ValueError(f'Source must be one of: {", ".join(VALID_SOURCES)}.')
    if recent_limit < 0:
        raise ValueError('recent_limit must be non-negative.')

    conn = _conn(db)
    ensure_mastery_schema(conn)
    rows = _fetch_rows(conn, source=source)

    if not rows:
        return {
            'overall': {
                'mastery': 0.0,
                'tier': 'just_started',
                'tier_label': TIER_LABELS['just_started'],
                'topics_count': 0,
                'mastered_count': 0,
                'attempts': 0,
                'total_questions': 0,
                'total_correct': 0,
                'accuracy': 0.0,
                'last_practiced': None,
            },
            'topics': [],
            'recent': [],
        }

    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row['topic_key'], []).append(row)

    topics: list[dict[str, Any]] = []
    for key, topic_rows in grouped.items():
        stats = _score_group(topic_rows)
        display_label = pick_display_label([r['topic'] for r in topic_rows])

        by_source: dict[str, list[dict[str, Any]]] = {}
        for row in topic_rows:
            by_source.setdefault(row['source'], []).append(row)

        sources_summary: dict[str, dict[str, Any]] = {}
        for src_name, src_rows in by_source.items():
            src_stats = _score_group(src_rows)
            sources_summary[src_name] = {
                'attempts': src_stats['attempts'],
                'total_questions': src_stats['total_questions'],
                'total_correct': src_stats['total_correct'],
                'accuracy': src_stats['accuracy'],
                'mastery': src_stats['mastery'],
                'tier': src_stats['tier'],
                'tier_label': src_stats['tier_label'],
                'last_practiced': src_stats['last_practiced'],
            }

        topics.append(
            {
                'key': key,
                'topic': display_label,
                'mastery': stats['mastery'],
                'weighted_accuracy': stats['weighted_accuracy'],
                'accuracy': stats['accuracy'],
                'tier': stats['tier'],
                'tier_label': stats['tier_label'],
                'attempts': stats['attempts'],
                'total_questions': stats['total_questions'],
                'total_correct': stats['total_correct'],
                'last_practiced': stats['last_practiced'],
                'sources': sources_summary,
            }
        )

    # Sort weakest topics first so learners immediately see where to focus,
    # breaking ties by most recently practiced then alphabetically.
    topics.sort(key=lambda item: (item['mastery'], item['key']))

    total_questions = sum(row['total'] for row in rows)
    total_correct = sum(row['correct'] for row in rows)
    overall_accuracy = round((total_correct / total_questions) * 100.0, 1) if total_questions > 0 else 0.0
    overall_mastery = round(sum(t['mastery'] for t in topics) / len(topics), 1)
    overall_tier, overall_tier_label = mastery_tier(overall_mastery, total_questions)
    mastered_count = sum(1 for t in topics if t['tier'] == 'mastered')

    recent = list(reversed(rows[-recent_limit:])) if recent_limit > 0 else []

    return {
        'overall': {
            'mastery': overall_mastery,
            'tier': overall_tier,
            'tier_label': overall_tier_label,
            'topics_count': len(topics),
            'mastered_count': mastered_count,
            'attempts': len(rows),
            'total_questions': total_questions,
            'total_correct': total_correct,
            'accuracy': overall_accuracy,
            'last_practiced': rows[-1]['created'],
        },
        'topics': topics,
        'recent': recent,
    }


def clear_mastery_data(db: Any, *, topic: str | None = None) -> int:
    """Clear all mastery quiz results, or only those matching a normalized topic."""
    conn = _conn(db)
    ensure_mastery_schema(conn)
    if topic is None:
        cursor = conn.execute('DELETE FROM quiz_results')
        conn.commit()
        return cursor.rowcount
    target_key = normalize_topic(topic)
    if not target_key:
        return 0
    ids = [
        row_id
        for (row_id, row_topic) in conn.execute('SELECT id, topic FROM quiz_results').fetchall()
        if normalize_topic(str(row_topic or '')) == target_key
    ]
    if not ids:
        return 0
    placeholders = ','.join('?' for _ in ids)
    cursor = conn.execute(f'DELETE FROM quiz_results WHERE id IN ({placeholders})', ids)
    conn.commit()
    return cursor.rowcount


def export_mastery_data(db: Any) -> dict[str, Any]:
    """Export complete quiz history and mastery summary for account data export."""
    conn = _conn(db)
    ensure_mastery_schema(conn)
    rows = _fetch_rows(conn)
    return {
        'summary': compute_topic_mastery(conn, recent_limit=len(rows)),
        'results': list(reversed(rows)),
    }


def create_mastery_router(get_store: Callable[[], Any] | None = None) -> APIRouter:
    """Create a FastAPI APIRouter for mastery endpoints.

    Resolves the active Store via `get_store()` when provided, or dynamically from
    `request.app.state.store`, so `/history/session` account swaps are always respected.
    """
    api = APIRouter(tags=['mastery'])

    def resolve_db(request: Request) -> sqlite3.Connection:
        store = get_store() if get_store is not None else request.app.state.store
        return _conn(store)

    @api.get('/mastery')
    async def get_mastery(
        request: Request,
        source: str | None = None,
        limit: int = Query(20, ge=1, le=100),
    ):
        if source is not None and source not in VALID_SOURCES:
            raise HTTPException(400, f'Source must be one of: {", ".join(VALID_SOURCES)}.')
        try:
            return compute_topic_mastery(resolve_db(request), source=source, recent_limit=limit)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.post('/mastery/results')
    async def post_mastery_result(request: Request, payload: QuizResultCreate):
        try:
            return record_quiz_result(
                resolve_db(request),
                topic=payload.topic,
                source=payload.source,
                correct=payload.correct,
                total=payload.total,
                details=payload.details,
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc

    @api.delete('/mastery/results')
    async def delete_mastery_results(request: Request, topic: str | None = None):
        deleted = clear_mastery_data(resolve_db(request), topic=topic)
        return {'ok': True, 'deleted': deleted}

    return api


router = create_mastery_router()
