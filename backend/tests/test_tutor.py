import json
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from bioez.providers import SYSTEM as CHAT_SYSTEM
from bioez.storage import Store
from bioez.tutor import (
    list_tutor_sessions,
    MAX_WRONG_TRIES,
    TUTOR_PLAN_SYSTEM_PROMPT,
    TUTOR_TURN_SYSTEM_PROMPT,
    clear_tutor_data,
    create_tutor_router,
    export_tutor_data,
    normalize_class,
    parse_tutor_response,
    reply_leaks_answer,
)


SAMPLE_PLAN = {
    'topic': 'Cellular Respiration',
    'intro': 'Let us trace how cells capture energy as ATP step by step.',
    'steps': [
        {
            'title': 'Glycolysis location',
            'question': 'Where in the cell does glycolysis take place?',
            'hints': [
                'Think about the fluid compartment surrounding the organelles.',
                'It happens outside the mitochondria before pyruvate enters them.',
            ],
            'answer': 'cytoplasm',
        },
        {
            'title': 'Electron carriers',
            'question': 'Which two reduced electron carriers deliver electrons to the electron transport chain?',
            'hints': [
                'Both are derived from B vitamins and carry high-energy electrons.',
                'One starts with N and the other starts with F.',
            ],
            'answer': 'NADH and FADH2',
        },
        {
            'title': 'Final electron acceptor',
            'question': 'What molecule acts as the final electron acceptor in aerobic respiration?',
            'hints': [
                'This gas is what you inhale continuously.',
                'When it accepts electrons and protons, it forms water.',
            ],
            'answer': 'oxygen',
        },
    ],
}


def make_tutor_app(tmp_path, responder):
    """Build a minimal FastAPI app mounting create_tutor_router with a swappable Store."""
    state = {'store': Store(tmp_path / 'account_a')}

    async def call_model(messages, system):
        return await responder(messages, system)

    app = FastAPI()
    app.include_router(create_tutor_router(lambda: state['store'], call_model))
    app.state.holder = state
    return app


def test_prompts_do_not_collide_with_chat_system_and_have_no_em_dashes():
    assert not TUTOR_PLAN_SYSTEM_PROMPT.startswith(CHAT_SYSTEM)
    assert not TUTOR_TURN_SYSTEM_PROMPT.startswith(CHAT_SYSTEM)
    assert '\u2014' not in TUTOR_PLAN_SYSTEM_PROMPT
    assert '\u2014' not in TUTOR_TURN_SYSTEM_PROMPT


def test_parse_tutor_response_handles_all_formats_and_classes():
    raw_fenced = (
        '```tutor-control\n'
        '{"class":"partly right","action":"check_question","step":2,"total_steps":4,"state":"active"}\n'
        '```\n'
        'Good start on NADH! What is the second electron carrier?'
    )
    control, visible = parse_tutor_response(raw_fenced)
    assert control == {
        'class': 'partly_right',
        'action': 'check_question',
        'step': 2,
        'total_steps': 4,
        'state': 'active',
    }
    assert visible == 'Good start on NADH! What is the second electron carrier?'
    assert 'tutor-control' not in visible
    assert 'partly right' not in visible

    raw_tag = (
        '<tutor_control>{"class":"off-topic","action":"redirect","step":1,"total_steps":3,"state":"active"}</tutor_control>\n'
        'Let us bring it back to glycolysis.'
    )
    control, visible = parse_tutor_response(raw_tag)
    assert control['class'] == 'off_topic'
    assert control['action'] == 'redirect'
    assert visible == 'Let us bring it back to glycolysis.'

    raw_leading = (
        '{"class":"asks for help","action":"hint","step":1,"total_steps":3,"state":"active"}\n\n'
        'Think about where enzymes float outside organelles.'
    )
    control, visible = parse_tutor_response(raw_leading)
    assert control['class'] == 'asks_for_help'
    assert visible == 'Think about where enzymes float outside organelles.'

    raw_single_json = json.dumps({
        'class': 'wrong',
        'action': 'hint',
        'step': 1,
        'total_steps': 3,
        'state': 'active',
        'reply': 'Try thinking outside the mitochondria.',
    })
    control, visible = parse_tutor_response(raw_single_json)
    assert control['class'] == 'wrong'
    assert visible == 'Try thinking outside the mitochondria.'

    # Plain prose with no control block falls back cleanly.
    control, visible = parse_tutor_response('Could you say more?', default_step=2, default_total_steps=4)
    assert control['class'] == 'unclear'
    assert control['step'] == 2 and control['total_steps'] == 4
    assert visible == 'Could you say more?'

    # All 6 canonical classes normalize accurately.
    for cls in ('wrong', 'partly_right', 'right', 'unclear', 'off_topic', 'asks_for_help'):
        assert normalize_class(cls) == cls


def test_reply_leaks_answer_detection():
    assert reply_leaks_answer('Actually it happens in the cytoplasm!', 'cytoplasm')
    assert reply_leaks_answer('The carriers are NADH and FADH2.', 'NADH and FADH2')
    assert reply_leaks_answer('Oxygen accepts electrons at the end.', 'oxygen')
    assert not reply_leaks_answer('Think about the fluid surrounding organelles.', 'cytoplasm')
    assert not reply_leaks_answer('Consider two B-vitamin derived electron carriers.', 'NADH and FADH2')


@pytest.mark.asyncio
async def test_backend_enforces_three_wrong_tries_and_blocks_premature_leaks(tmp_path):
    replies = [
        # First plan call returns invalid JSON to verify single retry succeeds.
        'not json at all',
        json.dumps(SAMPLE_PLAN),
        # Wrong try #1: model misbehaves by trying to reveal and leaking "cytoplasm"!
        '```tutor-control\n{"class":"wrong","action":"reveal","step":1,"total_steps":3,"state":"revealed"}\n```\n'
        'The answer is cytoplasm because glycolysis occurs in the cytoplasm.',
        # Non-penalty: unclear (must NOT increment wrong_tries and must NOT reveal)
        '```tutor-control\n{"class":"unclear","action":"reveal","step":1,"total_steps":3,"state":"revealed"}\n```\n'
        'It is the cytoplasm.',
        # Non-penalty: off_topic (must NOT increment wrong_tries)
        '```tutor-control\n{"class":"off_topic","action":"redirect","step":1,"total_steps":3,"state":"active"}\n```\n'
        'Let us stay on cellular respiration.',
        # Non-penalty: asks_for_help (must NOT increment wrong_tries and must NOT leak)
        '```tutor-control\n{"class":"asks_for_help","action":"reveal","step":1,"total_steps":3,"state":"revealed"}\n```\n'
        'Sure, the answer is cytoplasm.',
        # Wrong try #2 (partly_right counts toward wrong tries, still < 3, leak blocked)
        '```tutor-control\n{"class":"partly_right","action":"check_question","step":1,"total_steps":3,"state":"active"}\n```\n'
        'Close, it is the cytoplasm.',
        # Wrong try #3 -> backend unlocks reveal!
        '```tutor-control\n{"class":"wrong","action":"hint","step":1,"total_steps":3,"state":"active"}\n```\n'
        'Not quite.',
    ]
    calls = []

    async def fake_model(messages, system):
        calls.append((messages, system))
        return replies.pop(0)

    app = make_tutor_app(tmp_path, fake_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        # Start session
        started = await client.post('/tutor/sessions', json={'question': 'How does cellular respiration work?'})
        assert started.status_code == 200
        # Verify retry message roles strictly alternate (user -> assistant -> user) for Anthropic compatibility.
        assert len(calls) == 2
        assert [m['role'] for m in calls[0][0]] == ['user']
        assert [m['role'] for m in calls[1][0]] == ['user', 'assistant', 'user']
        assert calls[1][0][1]['content']['text'] == 'not json at all'
        data = started.json()
        sid = data['session']['id']
        assert data['session']['step'] == 1
        assert data['session']['total_steps'] == 3
        assert data['session']['state'] == 'active'
        # Canonical answers MUST NOT be exposed before reveal.
        assert all(step['answer'] is None for step in data['session']['steps'])
        assert 'cytoplasm' not in data['reply'].lower()

        # Wrong try #1: premature reveal & leaked answer must be stripped/replaced!
        r1 = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'In the nucleus'})).json()
        assert r1['control']['class'] == 'wrong'
        assert r1['control']['action'] != 'reveal'
        assert r1['control']['state'] == 'active'
        assert r1['session']['wrong_tries'] == 1
        assert r1['session']['steps'][0]['answer'] is None
        assert 'cytoplasm' not in r1['reply'].lower()

        # Unclear reply does NOT increment wrong_tries and still blocks leak.
        r_unclear = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'uhhh maybe?'})).json()
        assert r_unclear['control']['class'] == 'unclear'
        assert r_unclear['session']['wrong_tries'] == 1
        assert r_unclear['session']['steps'][0]['answer'] is None
        assert 'cytoplasm' not in r_unclear['reply'].lower()

        # Off-topic reply does NOT increment wrong_tries.
        r_off = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'What is the weather?'})).json()
        assert r_off['control']['class'] == 'off_topic'
        assert r_off['session']['wrong_tries'] == 1
        assert r_off['session']['steps'][0]['answer'] is None

        # Asks-for-help reply does NOT increment wrong_tries and blocks reveal/leak.
        r_help = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'Just tell me the answer'})).json()
        assert r_help['control']['class'] == 'asks_for_help'
        assert r_help['control']['action'] == 'hint'
        assert r_help['session']['wrong_tries'] == 1
        assert r_help['session']['hints_used'] == 1
        assert r_help['session']['steps'][0]['answer'] is None
        assert 'cytoplasm' not in r_help['reply'].lower()

        # Wrong try #2 (partly_right): wrong_tries becomes 2, still gated!
        r2 = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'Inside the cell fluid'})).json()
        assert r2['control']['class'] == 'partly_right'
        assert r2['session']['wrong_tries'] == 2
        assert r2['session']['state'] == 'active'
        assert r2['session']['steps'][0]['answer'] is None
        assert 'cytoplasm' not in r2['reply'].lower()

        # Wrong try #3: backend reaches MAX_WRONG_TRIES (3) and reveals Step 1 solution!
        r3 = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'In the ribosome'})).json()
        assert r3['session']['wrong_tries'] == MAX_WRONG_TRIES
        assert r3['control']['action'] == 'reveal'
        assert r3['control']['state'] == 'revealed'
        assert r3['session']['state'] == 'revealed'
        assert r3['session']['can_advance'] is True
        assert r3['session']['steps'][0]['revealed'] is True
        assert r3['session']['steps'][0]['answer'] == 'cytoplasm'
        assert r3['session']['steps'][0]['score'] == 0.0
        # Future steps remain hidden.
        assert r3['session']['steps'][1]['answer'] is None
        assert r3['session']['steps'][2]['answer'] is None
        assert 'cytoplasm' in r3['reply'].lower()


@pytest.mark.asyncio
async def test_navigation_hint_show_solution_go_back_next_reset_and_scoring(tmp_path):
    replies = [
        json.dumps(SAMPLE_PLAN),
        # Step 1 answered right unaided -> score 1.0, advance to Step 2
        '```tutor-control\n{"class":"right","action":"advance","step":1,"total_steps":3,"state":"active"}\n```\n'
        'Spot on! Glycolysis runs in the cytoplasm.',
        # Step 2 answered right after using Hint -> score 0.5, advance to Step 3
        '```tutor-control\n{"class":"right","action":"advance","step":2,"total_steps":3,"state":"active"}\n```\n'
        'Exactly right, both carriers feed the chain.',
    ]

    async def fake_model(messages, system):
        return replies.pop(0)

    app = make_tutor_app(tmp_path, fake_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        started = (await client.post('/tutor/sessions', json={'question': 'Cellular respiration', 'conversation_id': 'conv-1'})).json()
        sid = started['session']['id']

        # Go back on step 1 fails with 400
        assert (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'go_back'})).status_code == 400
        # Next before solving/revealing fails with 400
        assert (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'next'})).status_code == 400

        # Step 1 right unaided -> score 1.0, advances to Step 2 of 3
        r1 = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'cytoplasm'})).json()
        assert r1['control']['class'] == 'right'
        assert r1['control']['action'] == 'advance'
        assert r1['control']['step'] == 2
        assert r1['session']['step'] == 2
        assert r1['session']['can_go_back'] is True
        assert r1['session']['steps'][0]['score'] == 1.0

        # Go back to Step 1 and verify score stays 1.0 ("Score each step once")
        back = (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'go_back'})).json()
        assert back['control']['action'] == 'go_back'
        assert back['session']['step'] == 1
        assert back['session']['steps'][0]['score'] == 1.0

        # Step 1 was solved, so `next` moves back to Step 2 cleanly
        fwd = (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'next'})).json()
        assert fwd['session']['step'] == 2

        # Ask for a Hint on Step 2 (does NOT increment wrong_tries; never leaks answer)
        hint = (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'hint'})).json()
        assert hint['control']['action'] == 'hint'
        assert hint['session']['hints_used'] == 1
        assert hint['session']['wrong_tries'] == 0
        assert hint['session']['steps'][1]['answer'] is None
        assert 'fadh2' not in hint['reply'].lower()

        # Solve Step 2 with help -> score 0.5, advances to Step 3
        r2 = (await client.post(f'/tutor/sessions/{sid}/reply', json={'text': 'NADH and FADH2'})).json()
        assert r2['session']['step'] == 3
        assert r2['session']['steps'][1]['score'] == 0.5

        # Explicit Show solution on final Step 3 -> score 0.0, session completes!
        shown = (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'show_solution'})).json()
        assert shown['control']['action'] == 'reveal'
        assert shown['control']['state'] == 'completed'
        assert shown['session']['state'] == 'completed'
        assert shown['session']['steps'][2]['revealed'] is True
        assert shown['session']['steps'][2]['answer'] == 'oxygen'
        assert shown['session']['steps'][2]['score'] == 0.0
        # Overall score = (1.0 + 0.5 + 0.0) / 3 = 0.5
        assert shown['session']['score'] == 0.5

        # Reset returns session cleanly to Step 1 with hidden answers
        reset = (await client.post(f'/tutor/sessions/{sid}/action', json={'action': 'reset'})).json()
        assert reset['session']['step'] == 1
        assert reset['session']['state'] == 'active'
        assert reset['session']['score'] == 0.0
        assert all(s['answer'] is None for s in reset['session']['steps'])


@pytest.mark.asyncio
async def test_persistence_account_swap_export_and_clear(tmp_path):
    async def fake_model(messages, system):
        return json.dumps(SAMPLE_PLAN)

    app = make_tutor_app(tmp_path, fake_model)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test') as client:
        created = (await client.post('/tutor/sessions', json={'question': 'Explain glycolysis', 'conversation_id': 'c-42'})).json()
        sid = created['session']['id']

        # Reload via fresh Store pointing to same directory
        reopened = Store(tmp_path / 'account_a')
        [active] = list_tutor_sessions(reopened.db, 'c-42')
        assert active['id'] == sid
        assert all(step['answer'] is None for step in active['steps'])

        # Listing & fetching work on account A
        listed = (await client.get('/tutor/sessions', params={'conversation_id': 'c-42'})).json()
        assert len(listed) == 1 and listed[0]['id'] == sid

        # Export & clear helpers work cleanly
        exported = export_tutor_data(app.state.holder['store'].db)
        assert len(exported) == 1 and exported[0]['id'] == sid

        # Swapping store (as /history/session does) isolates account B from account A
        app.state.holder['store'] = Store(tmp_path / 'account_b')
        assert (await client.get('/tutor/sessions')).json() == []

        # Switch back and clear account A data
        app.state.holder['store'] = reopened
        clear_tutor_data(reopened.db)
        assert (await client.get('/tutor/sessions')).json() == []
