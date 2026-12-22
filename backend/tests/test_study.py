import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from bioez.providers import SYSTEM as CHAT_SYSTEM, ProviderError
from bioez.storage import Store
from bioez.study import (
    FLASHCARD_SYSTEM_PROMPT,
    QUIZ_SYSTEM_PROMPT,
    SHORT_ANSWER_GRADER_SYSTEM_PROMPT,
    clear_study_data,
    create_study_router,
    ensure_study_schema,
    export_study_data,
    extract_json_object,
    grade_mcq,
    list_flashcards,
    save_flashcard,
)


class MockModel:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    async def __call__(self, messages, system):
        self.calls.append({'messages': messages, 'system': system})
        if not self.responses:
            raise AssertionError('Unexpected extra model call')
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item if isinstance(item, str) else json.dumps(item)


def make_test_app(store_ref, model):
    app = FastAPI()
    app.include_router(create_study_router(lambda: store_ref['store'], model))
    return app


def test_prompts_do_not_start_with_chat_system():
    # Ensures Gemini/NVIDIA do not apply the chat answer blocks JSON schema to study calls.
    for prompt in (FLASHCARD_SYSTEM_PROMPT, QUIZ_SYSTEM_PROMPT, SHORT_ANSWER_GRADER_SYSTEM_PROMPT):
        assert not prompt.startswith(CHAT_SYSTEM)


def test_extract_json_object_handles_fences_and_latex():
    fenced = '```json\n{"topic": "Glycolysis", "cards": [{"front": "ATP net?", "back": "2 ATP"}]}\n```'
    assert extract_json_object(fenced)['topic'] == 'Glycolysis'

    with_prose = 'Here is the JSON:\n{"correct": true, "score": 1.0, "feedback": "Great \\alpha explanation"}'
    parsed = extract_json_object(with_prose)
    assert parsed['correct'] is True
    assert parsed['score'] == 1.0

    with pytest.raises(ValueError):
        extract_json_object('not json at all')


def test_grade_mcq_helper():
    q = {
        'id': 'q1',
        'kind': 'mcq',
        'prompt': 'Which organelle produces most cellular ATP?',
        'options': ['Golgi apparatus', 'Mitochondrion', 'Lysosome', 'Peroxisome'],
        'correct_index': 1,
        'explanation': 'Oxidative phosphorylation occurs across the inner mitochondrial membrane.',
    }
    right = grade_mcq(q, 1)
    assert right['correct'] is True
    assert right['score'] == 1.0
    assert right['correct_option'] == 'Mitochondrion'

    wrong = grade_mcq(q, 0)
    assert wrong['correct'] is False
    assert wrong['score'] == 0.0
    assert wrong['correct_index'] == 1

    with pytest.raises(ValueError):
        grade_mcq(q, 5)


async def test_generate_flashcards_from_topic_and_retry_once(tmp_path):
    store = Store(tmp_path)
    model = MockModel([
        'Oops, invalid non-JSON text',
        {
            'topic': 'Cellular Respiration',
            'cards': [
                {'front': 'Where does glycolysis occur?', 'back': 'In the cytoplasm (cytosol).', 'hint': 'Outside mitochondria'},
                {'front': 'Final electron acceptor in aerobic respiration?', 'back': 'Molecular oxygen (O2).', 'hint': 'Forms water'},
            ],
        },
    ])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        res = await client.post('/study/flashcards/generate', json={'topic': 'Cellular Respiration', 'count': 2})
        assert res.status_code == 200
        data = res.json()
        assert data['topic'] == 'Cellular Respiration'
        assert data['count'] == 2
        assert len(data['cards']) == 2
        assert data['cards'][0]['front'] == 'Where does glycolysis occur?'
        assert data['cards'][0]['fsrs']['reps'] == 0
        # Retried once after invalid JSON on attempt 1
        assert len(model.calls) == 2

        listed = (await client.get('/study/flashcards')).json()
        assert listed['total_count'] == 2
        assert listed['due_count'] == 2
        assert listed['topics'] == ['Cellular Respiration']


async def test_generate_flashcards_failure_after_retry_returns_502(tmp_path):
    store = Store(tmp_path)
    model = MockModel(['bad json 1', 'still bad json 2'])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        res = await client.post('/study/flashcards/generate', json={'topic': 'Mitosis', 'count': 3})
        assert res.status_code == 502
        assert len(model.calls) == 2


async def test_generate_flashcards_from_conversation_strips_svg_and_images(tmp_path):
    store = Store(tmp_path)
    cid = store.create('DNA Replication')
    store.add(cid, 'user', {'text': 'How does DNA polymerase III work?', 'images': [{'name': 'gel.png', 'mime': 'image/png', 'data': 'SECRET_BASE64_BLOB'}]})
    store.add(cid, 'assistant', [
        {'id': 'b1', 'type': 'markdown', 'text': 'DNA polymerase III synthesizes DNA in the 5-prime to 3-prime direction.'},
        {'id': 'b2', 'type': 'molecule', 'label': 'Deoxyadenosine', 'smiles': 'Nc1ncnc2c1ncn2C1CC(O)C(CO)O1', 'svg': '<svg>PRIVATE_SVG_DATA</svg>'},
    ])

    model = MockModel([
        {
            'topic': 'DNA Replication',
            'cards': [
                {'front': 'In what direction does DNA polymerase III synthesize?', 'back': '5′ to 3′ direction.', 'hint': 'Adds to 3′-OH'},
            ],
        },
    ])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        res = await client.post('/study/flashcards/generate', json={'conversation_id': cid, 'count': 1})
        assert res.status_code == 200
        body = res.json()
        assert body['topic'] == 'DNA Replication'
        assert body['cards'][0]['conversation_id'] == cid
        sent_prompt = model.calls[0]['messages'][0]['content']['text']
        assert 'DNA polymerase III' in sent_prompt
        assert 'SECRET_BASE64_BLOB' not in sent_prompt
        assert 'PRIVATE_SVG_DATA' not in sent_prompt

        missing = await client.post('/study/flashcards/generate', json={'conversation_id': 'nonexistent-id', 'count': 2})
        assert missing.status_code == 404


async def test_flashcard_fsrs_review_persistence_due_filtering_and_quiz_results(tmp_path):
    store = Store(tmp_path)
    model = MockModel([])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        created = (await client.post('/study/flashcards', json={
            'topic': 'Enzyme Kinetics',
            'front': 'What is Km?',
            'back': 'Substrate concentration at half Vmax.',
            'hint': 'Michaelis constant',
        })).json()['card']
        card_id = created['id']

        future_due = (datetime.now(timezone.utc) + timedelta(days=4)).isoformat()
        now_iso = datetime.now(timezone.utc).isoformat()
        review_res = await client.post(f'/study/flashcards/{card_id}/review', json={
            'rating': 'good',
            'fsrs': {
                'due': future_due,
                'stability': 4.1,
                'difficulty': 4.8,
                'scheduled_days': 4,
                'learning_steps': 0,
                'reps': 1,
                'lapses': 0,
                'state': 2,
                'last_review': now_iso,
            },
        })
        assert review_res.status_code == 200
        reviewed = review_res.json()
        assert reviewed['card']['reps'] == 1
        assert reviewed['card']['state'] == 2
        assert reviewed['card']['due'] == future_due
        assert reviewed['result']['source'] == 'flashcard'
        assert reviewed['result']['topic'] == 'Enzyme Kinetics'
        assert reviewed['result']['correct'] == 1
        assert reviewed['result']['total'] == 1
        assert reviewed['result']['score'] == 1.0

        # Card scheduled 4 days in the future is no longer due now.
        due_list = (await client.get('/study/flashcards', params={'due_only': 'true'})).json()
        assert due_list['due_count'] == 0
        assert due_list['cards'] == []
        assert due_list['total_count'] == 1

        # An 'again' review brings due back to now and records 0/1 in quiz_results.
        again_due = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
        again_res = await client.post(f'/study/flashcards/{card_id}/review', json={
            'rating': 'again',
            'fsrs': {
                'due': again_due,
                'stability': 0.5,
                'difficulty': 6.2,
                'scheduled_days': 0,
                'learning_steps': 0,
                'reps': 2,
                'lapses': 1,
                'state': 3,
                'last_review': now_iso,
            },
        })
        assert again_res.status_code == 200
        assert again_res.json()['result']['correct'] == 0
        assert again_res.json()['result']['score'] == 0.0
        assert (await client.get('/study/flashcards', params={'due_only': 'true'})).json()['due_count'] == 1

        # Verify shared quiz_results table rows directly
        rows = store.db.execute(
            'SELECT topic, source, score, total, correct FROM quiz_results ORDER BY rowid'
        ).fetchall()
        assert rows == [
            ('Enzyme Kinetics', 'flashcard', 1.0, 1, 1),
            ('Enzyme Kinetics', 'flashcard', 0.0, 1, 0),
        ]

        # Delete card
        assert (await client.delete(f'/study/flashcards/{card_id}')).status_code == 200
        assert (await client.delete(f'/study/flashcards/{card_id}')).status_code == 404


async def test_quiz_generation_mcq_short_answer_rubric_grading_and_completion(tmp_path):
    store = Store(tmp_path)
    model = MockModel([
        # 1. Generate mixed quiz
        {
            'topic': 'Photosynthesis',
            'title': 'Light & Calvin Cycle Check',
            'questions': [
                {
                    'kind': 'mcq',
                    'prompt': 'Where do the light-dependent reactions take place?',
                    'options': ['Stroma', 'Thylakoid membrane', 'Cytoplasm', 'Mitochondrial matrix'],
                    'correct_index': 1,
                    'explanation': 'Photosystems I and II are embedded in the thylakoid membrane.',
                },
                {
                    'kind': 'short_answer',
                    'prompt': 'Explain the role of RuBisCO in the Calvin cycle.',
                    'model_answer': 'RuBisCO catalyzes carbon fixation by attaching CO2 to ribulose-1,5-bisphosphate (RuBP), forming an unstable 6-carbon intermediate that splits into two 3-PGA molecules.',
                    'rubric': [
                        'Identifies carbon fixation / attaching CO2 to RuBP',
                        'Mentions formation of 3-PGA (3-phosphoglycerate)',
                    ],
                    'explanation': 'Carbon fixation is the first step of the Calvin cycle.',
                },
            ],
        },
        # 2. Grade short answer against rubric
        {
            'correct': True,
            'score': 0.9,
            'feedback': 'Accurate explanation of CO2 fixation onto RuBP producing 3-PGA.',
            'matched_criteria': [
                'Identifies carbon fixation / attaching CO2 to RuBP',
                'Mentions formation of 3-PGA (3-phosphoglycerate)',
            ],
            'missed_criteria': [],
            'rubric_breakdown': [
                {'criterion': 'Identifies carbon fixation / attaching CO2 to RuBP', 'met': True, 'note': 'Clearly stated'},
                {'criterion': 'Mentions formation of 3-PGA (3-phosphoglycerate)', 'met': True, 'note': 'Mentioned 3-PGA'},
            ],
        },
    ])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        gen = await client.post('/study/quizzes/generate', json={
            'topic': 'Photosynthesis',
            'count': 2,
            'question_types': 'mixed',
        })
        assert gen.status_code == 200
        quiz = gen.json()['quiz']
        qid = quiz['id']
        assert quiz['topic'] == 'Photosynthesis'
        assert len(quiz['questions']) == 2
        mcq_q, sa_q = quiz['questions']
        assert mcq_q['kind'] == 'mcq'
        assert sa_q['kind'] == 'short_answer'

        # Grade MCQ automatically (no extra model call)
        mcq_grade = (await client.post(f'/study/quizzes/{qid}/grade-question', json={
            'question_id': mcq_q['id'],
            'selected_index': 1,
        })).json()
        assert mcq_grade['correct'] is True
        assert mcq_grade['score'] == 1.0
        assert len(model.calls) == 1

        # Grade short answer via model against rubric
        sa_grade = (await client.post(f'/study/quizzes/{qid}/grade-question', json={
            'question_id': sa_q['id'],
            'answer': 'RuBisCO fixes CO2 onto RuBP to produce two molecules of 3-PGA.',
        })).json()
        assert sa_grade['correct'] is True
        assert sa_grade['score'] == 0.9
        assert sa_grade['grading_failed'] is False
        assert len(sa_grade['matched_criteria']) == 2
        assert len(model.calls) == 2

        # Complete quiz and verify quiz_results persistence
        completed = (await client.post(f'/study/quizzes/{qid}/complete', json={
            'results': [
                {'question_id': mcq_q['id'], 'selected_index': 1},
                {'question_id': sa_q['id'], 'answer': 'RuBisCO fixes CO2 onto RuBP to produce 3-PGA.', 'correct': True, 'score': 0.9},
            ],
        })).json()
        assert completed['total'] == 2
        assert completed['correct'] == 2
        assert completed['score'] == 0.95
        assert completed['quiz_result']['source'] == 'quiz'
        assert completed['quiz_result']['topic'] == 'Photosynthesis'

        quizzes = (await client.get('/study/quizzes')).json()['quizzes']
        assert len(quizzes) == 1
        assert quizzes[0]['last_score'] == 0.95
        assert quizzes[0]['completed_at'] is not None


async def test_short_answer_grading_failure_allows_learner_self_grade(tmp_path):
    store = Store(tmp_path)
    model = MockModel([
        {
            'topic': 'Genetics',
            'title': 'Mendelian Check',
            'questions': [
                {
                    'kind': 'short_answer',
                    'prompt': 'Define codominance with an example.',
                    'model_answer': 'Both alleles are fully expressed simultaneously in a heterozygote, such as AB blood type.',
                    'rubric': ['Both alleles fully expressed', 'Valid example like AB blood group'],
                    'explanation': 'Unlike incomplete dominance, neither allele is blended.',
                },
            ],
        },
        ProviderError('Rate limit reached'),
    ])
    app = make_test_app({'store': store}, model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        quiz = (await client.post('/study/quizzes/generate', json={
            'topic': 'Genetics',
            'count': 1,
            'question_types': 'short_answer',
        })).json()['quiz']
        qid = quiz['id']
        sa_id = quiz['questions'][0]['id']

        # When model fails, endpoint gracefully returns grading_failed=True plus rubric & model answer
        failed = (await client.post(f'/study/quizzes/{qid}/grade-question', json={
            'question_id': sa_id,
            'answer': 'Both alleles show up, like AB blood type.',
        })).json()
        assert failed['grading_failed'] is True
        assert 'Rate limit' in failed['error']
        assert len(failed['rubric']) == 2
        assert 'AB blood type' in failed['model_answer']

        # Learner self-rates as partial
        self_rated = (await client.post(f'/study/quizzes/{qid}/grade-question', json={
            'question_id': sa_id,
            'answer': 'Both alleles show up, like AB blood type.',
            'self_grade': 'partial',
        })).json()
        assert self_rated['self_graded'] is True
        assert self_rated['score'] == 0.5
        assert self_rated['correct'] is False


async def test_store_swap_isolation_export_and_clear(tmp_path):
    store_a = Store(tmp_path / 'acct_a')
    store_b = Store(tmp_path / 'acct_b')
    ref = {'store': store_a}
    app = make_test_app(ref, MockModel([]))

    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        await client.post('/study/flashcards', json={
            'topic': 'Cell Membrane',
            'front': 'Main lipid in bilayers?',
            'back': 'Phospholipids',
        })
        assert (await client.get('/study/flashcards')).json()['total_count'] == 1

        # Swap store like /history/session does
        ref['store'] = store_b
        assert (await client.get('/study/flashcards')).json()['total_count'] == 0

    exported_a = export_study_data(store_a.db)
    assert len(exported_a['flashcards']) == 1
    assert exported_a['flashcards'][0]['topic'] == 'Cell Membrane'

    clear_study_data(store_a.db)
    assert list_flashcards(store_a.db)['total_count'] == 0
