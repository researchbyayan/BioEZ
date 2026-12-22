from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from bioez.mastery import (
    clear_mastery_data,
    compute_topic_mastery,
    create_mastery_router,
    ensure_mastery_schema,
    export_mastery_data,
    mastery_tier,
    normalize_topic,
    record_quiz_result,
)
from bioez.storage import Store


def test_schema_creation_matches_canonical_contract(tmp_path):
    store = Store(tmp_path)
    ensure_mastery_schema(store.db)
    ensure_mastery_schema(store.db)  # idempotent

    columns = {
        row[1]: (row[2].upper(), bool(row[3]), bool(row[5]))
        for row in store.db.execute('PRAGMA table_info(quiz_results)').fetchall()
    }
    assert set(columns.keys()) == {'id', 'topic', 'source', 'score', 'total', 'correct', 'details', 'created'}
    assert columns['id'][2] is True  # PRIMARY KEY
    assert columns['topic'][0] == 'TEXT' and columns['topic'][1] is True
    assert columns['source'][0] == 'TEXT' and columns['source'][1] is True
    assert columns['score'][0] == 'REAL' and columns['score'][1] is True
    assert columns['total'][0] == 'INTEGER' and columns['total'][1] is True
    assert columns['correct'][0] == 'INTEGER' and columns['correct'][1] is True
    assert columns['details'][0] == 'TEXT' and columns['details'][1] is False
    assert columns['created'][0] == 'TEXT' and columns['created'][1] is True


def test_empty_state_summary(tmp_path):
    store = Store(tmp_path)
    summary = compute_topic_mastery(store.db)

    assert summary['topics'] == []
    assert summary['recent'] == []
    assert summary['overall'] == {
        'mastery': 0.0,
        'tier': 'just_started',
        'tier_label': 'Just started',
        'topics_count': 0,
        'mastered_count': 0,
        'attempts': 0,
        'total_questions': 0,
        'total_correct': 0,
        'accuracy': 0.0,
        'last_practiced': None,
    }


def test_record_all_three_sources_and_validation(tmp_path):
    store = Store(tmp_path)

    r1 = record_quiz_result(store.db, 'Mitosis', 'flashcard', 4, 5, {'deck': 'cell-cycle'})
    r2 = record_quiz_result(store.db, 'Mitosis', 'quiz', 3, 4, {'mode': 'mcq'})
    r3 = record_quiz_result(store.db, 'Human Skeleton', 'diagram_quiz', 5, 5, {'diagram': 'skeleton'})

    assert r1['source'] == 'flashcard' and r1['score'] == pytest.approx(0.8) and r1['percent'] == 80.0
    assert r2['source'] == 'quiz' and r2['score'] == pytest.approx(0.75)
    assert r3['source'] == 'diagram_quiz' and r3['score'] == pytest.approx(1.0) and r3['details'] == {'diagram': 'skeleton'}

    with pytest.raises(ValueError):
        record_quiz_result(store.db, '   ', 'quiz', 1, 1)
    with pytest.raises(ValueError):
        record_quiz_result(store.db, 'Mitosis', 'unknown_source', 1, 1)
    with pytest.raises(ValueError):
        record_quiz_result(store.db, 'Mitosis', 'quiz', 2, 1)
    with pytest.raises(ValueError):
        record_quiz_result(store.db, 'Mitosis', 'quiz', -1, 3)
    with pytest.raises(ValueError):
        record_quiz_result(store.db, 'Mitosis', 'quiz', 0, 0)
    with pytest.raises(ValueError):
        record_quiz_result(store.db, 'Mitosis', 'quiz', True, 2)  # type: ignore[arg-type]


def test_topic_normalization_and_display_label_preservation(tmp_path):
    store = Store(tmp_path)
    t0 = datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc)

    record_quiz_result(store.db, 'Cell Membrane', 'flashcard', 2, 2, created=t0.isoformat())
    record_quiz_result(store.db, '  cell   membrane  ', 'quiz', 3, 4, created=(t0 + timedelta(hours=1)).isoformat())
    record_quiz_result(store.db, 'cell membrane', 'diagram_quiz', 4, 4, created=(t0 + timedelta(hours=2)).isoformat())

    assert normalize_topic('  Cell   Membrane ') == 'cell membrane'
    summary = compute_topic_mastery(store.db)

    assert len(summary['topics']) == 1
    topic = summary['topics'][0]
    assert topic['key'] == 'cell membrane'
    # Preserves capitalized label even though later entries were all lowercase
    assert topic['topic'] == 'Cell Membrane'
    assert topic['attempts'] == 3
    assert topic['total_questions'] == 10
    assert topic['total_correct'] == 9
    assert set(topic['sources'].keys()) == {'flashcard', 'quiz', 'diagram_quiz'}


def test_just_started_below_three_answers_and_tier_thresholds(tmp_path):
    assert mastery_tier(100.0, 0) == ('just_started', 'Just started')
    assert mastery_tier(100.0, 1) == ('just_started', 'Just started')
    assert mastery_tier(100.0, 2) == ('just_started', 'Just started')
    assert mastery_tier(90.0, 3) == ('mastered', 'Mastered')
    assert mastery_tier(85.0, 5) == ('mastered', 'Mastered')
    assert mastery_tier(70.0, 5) == ('proficient', 'Proficient')
    assert mastery_tier(45.0, 5) == ('developing', 'Developing')
    assert mastery_tier(44.9, 5) == ('novice', 'Novice')

    store = Store(tmp_path)
    record_quiz_result(store.db, 'Photosynthesis', 'flashcard', 2, 2)
    record_quiz_result(store.db, 'Enzyme Kinetics', 'quiz', 1, 5)
    record_quiz_result(store.db, 'DNA Replication', 'quiz', 3, 5)
    record_quiz_result(store.db, 'Cellular Respiration', 'quiz', 4, 5)
    record_quiz_result(store.db, 'Human Skeleton', 'diagram_quiz', 5, 5)

    summary = compute_topic_mastery(store.db)
    by_key = {item['key']: item for item in summary['topics']}

    assert by_key['photosynthesis']['tier'] == 'just_started'
    assert by_key['photosynthesis']['tier_label'] == 'Just started'
    assert by_key['enzyme kinetics']['tier'] == 'novice'
    assert by_key['dna replication']['tier'] == 'developing'
    assert by_key['cellular respiration']['tier'] == 'proficient'
    assert by_key['human skeleton']['tier'] == 'mastered'
    assert summary['overall']['mastered_count'] == 1

    # Sorted weakest first
    masteries = [item['mastery'] for item in summary['topics']]
    assert masteries == sorted(masteries)


def test_recency_weighting_favors_recent_performance(tmp_path):
    store = Store(tmp_path)
    old = datetime(2026, 4, 1, 12, 0, tzinfo=timezone.utc)
    recent = old + timedelta(days=14)

    # Improving topic: poor 2 weeks ago, perfect today
    record_quiz_result(store.db, 'Improving Topic', 'quiz', 0, 5, created=old.isoformat())
    record_quiz_result(store.db, 'Improving Topic', 'quiz', 5, 5, created=recent.isoformat())

    # Declining topic: perfect 2 weeks ago, poor today
    record_quiz_result(store.db, 'Declining Topic', 'quiz', 5, 5, created=old.isoformat())
    record_quiz_result(store.db, 'Declining Topic', 'quiz', 0, 5, created=recent.isoformat())

    summary = compute_topic_mastery(store.db)
    by_key = {item['key']: item for item in summary['topics']}

    # Same raw accuracy (50%), very different recency-weighted mastery
    assert by_key['improving topic']['accuracy'] == 50.0
    assert by_key['declining topic']['accuracy'] == 50.0
    assert by_key['improving topic']['mastery'] > 70.0
    assert by_key['declining topic']['mastery'] < 30.0
    assert by_key['improving topic']['mastery'] > by_key['declining topic']['mastery']


def test_source_filter_clear_delete_and_export(tmp_path):
    store = Store(tmp_path)
    r1 = record_quiz_result(store.db, 'Cell Membrane', 'flashcard', 4, 5)
    r2 = record_quiz_result(store.db, 'Cell Membrane', 'diagram_quiz', 2, 5)
    record_quiz_result(store.db, 'Heart Anatomy', 'diagram_quiz', 5, 5)

    diagram_only = compute_topic_mastery(store.db, source='diagram_quiz')
    assert diagram_only['overall']['attempts'] == 2
    assert {t['key'] for t in diagram_only['topics']} == {'cell membrane', 'heart anatomy'}
    assert all(item['source'] == 'diagram_quiz' for item in diagram_only['recent'])

    exported = export_mastery_data(store.db)
    assert len(exported['results']) == 3
    assert exported['summary']['overall']['attempts'] == 3

    deleted_topic = clear_mastery_data(store.db, topic='  cell membrane ')
    assert deleted_topic == 2
    remaining = compute_topic_mastery(store.db)
    assert [t['key'] for t in remaining['topics']] == ['heart anatomy']
    assert r2['id'] not in {item['id'] for item in remaining['recent']}

    assert clear_mastery_data(store.db) == 1
    assert compute_topic_mastery(store.db)['overall']['attempts'] == 0


async def test_fastapi_mastery_endpoints_and_store_swap(tmp_path):
    store_a = Store(tmp_path / 'account_a')
    store_b = Store(tmp_path / 'account_b')
    active_store = {'current': store_a}

    app = FastAPI()
    app.include_router(create_mastery_router(lambda: active_store['current']))

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        # Empty state
        res = await client.get('/mastery')
        assert res.status_code == 200
        assert res.json()['overall']['attempts'] == 0

        # Record results via POST
        post1 = await client.post(
            '/mastery/results',
            json={
                'topic': 'Photosynthesis',
                'source': 'quiz',
                'correct': 4,
                'total': 5,
                'details': {'difficulty': 'standard'},
            },
        )
        assert post1.status_code == 200
        created = post1.json()
        assert created['topic'] == 'Photosynthesis'
        assert created['score'] == pytest.approx(0.8)

        post2 = await client.post(
            '/mastery/results',
            json={
                'topic': 'photosynthesis',
                'source': 'diagram_quiz',
                'correct': 5,
                'total': 5,
            },
        )
        assert post2.status_code == 200

        # Validation error: correct > total
        bad = await client.post(
            '/mastery/results',
            json={'topic': 'Photosynthesis', 'source': 'quiz', 'correct': 6, 'total': 5},
        )
        assert bad.status_code == 400

        # Invalid source query param
        bad_src = await client.get('/mastery', params={'source': 'bogus'})
        assert bad_src.status_code == 400

        # Aggregated GET /mastery
        summary = (await client.get('/mastery')).json()
        assert summary['overall']['attempts'] == 2
        assert summary['overall']['topics_count'] == 1
        assert summary['topics'][0]['topic'] == 'Photosynthesis'
        assert set(summary['topics'][0]['sources'].keys()) == {'quiz', 'diagram_quiz'}

        # Filtered GET /mastery?source=diagram_quiz
        filtered = (await client.get('/mastery', params={'source': 'diagram_quiz'})).json()
        assert filtered['overall']['attempts'] == 1
        assert filtered['recent'][0]['source'] == 'diagram_quiz'

        # Swap store (simulating /history/session account change)
        active_store['current'] = store_b
        swapped = (await client.get('/mastery')).json()
        assert swapped['overall']['attempts'] == 0
        assert swapped['topics'] == []

        # Record in account B, verify account A untouched
        await client.post(
            '/mastery/results',
            json={'topic': 'Nephron', 'source': 'diagram_quiz', 'correct': 3, 'total': 4},
        )
        assert (await client.get('/mastery')).json()['topics'][0]['topic'] == 'Nephron'

        # Switch back to account A and test delete endpoints
        active_store['current'] = store_a
        del_all = await client.delete('/mastery/results')
        assert del_all.status_code == 200
        assert del_all.json() == {'ok': True, 'deleted': 2}
        assert (await client.get('/mastery')).json()['overall']['attempts'] == 0
