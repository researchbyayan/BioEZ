import asyncio

import pytest
from test_app import client  # noqa: F401  (shared fixture)

from bioez.mastery import compute_topic_mastery, record_quiz_result
from bioez.storage import Store, move_history

A = {'subject': '11111111-1111-4111-8111-111111111111', 'token': 'x'}
B = {'subject': 'publik-' + 'b' * 32, 'token': 'y'}


async def switch(client, account):
    assert (await client.post('/history/session', json=account)).json() == {'ok': True}


async def titles(client):
    return [chat['title'] for chat in (await client.get('/conversations')).json()]


async def add_card(client, front):
    response = await client.post('/study/flashcards', json={'topic': 'Cells', 'front': front, 'back': 'b'})
    assert response.status_code == 200


async def cards(client):
    return [card['front'] for card in (await client.get('/study/flashcards')).json()['cards']]


async def test_each_account_has_its_own_chats_and_study_data(client):
    app = client._transport.app
    shared = app.state.store
    shared.create('Before accounts')
    await add_card(client, 'old card')
    config = (await client.get('/config')).json()

    await switch(client, A)
    # The first account after the update keeps the earlier data.
    assert await titles(client) == ['Before accounts'] and await cards(client) == ['old card']
    app.state.store.create('Only A')
    await add_card(client, 'card A')

    await switch(client, B)
    assert await titles(client) == [] and await cards(client) == []
    app.state.store.create('Only B')
    assert (await client.get('/config')).json() == config

    await switch(client, {})
    assert await titles(client) == [] and await cards(client) == []

    await switch(client, A)
    assert sorted(await titles(client)) == ['Before accounts', 'Only A']
    assert sorted(await cards(client)) == ['card A', 'old card']


def test_move_keeps_order_and_runs_once(tmp_path):
    old, first, second = Store(tmp_path / 'old'), Store(tmp_path / 'a'), Store(tmp_path / 'b')
    cid = old.create('Chat')
    for text in ('one', 'two', 'three'):
        old.add(cid, 'user', {'text': text})
    record_quiz_result(old.db, 'Cells', 'quiz', 3, 4)
    old.save_config({'model': 'm'})
    move_history(old, first)
    assert [m['content']['text'] for m in first.messages(cid)] == ['one', 'two', 'three']
    assert first.search('two') and compute_topic_mastery(first.db)['overall']['attempts'] == 1
    assert old.conversations() == [] and old.config() == {'model': 'm'} and first.config() is None
    old.create('Signed out later')
    move_history(old, second)
    assert second.conversations() == [] and len(old.conversations()) == 1


def test_failed_move_leaves_the_originals(tmp_path):
    old, target = Store(tmp_path / 'old'), Store(tmp_path / 'a')
    old.create('Chat')
    target.db.execute("CREATE TRIGGER refuse BEFORE INSERT ON conversations BEGIN SELECT RAISE(IGNORE); END")
    with pytest.raises(RuntimeError):
        move_history(old, target)
    assert len(old.conversations()) == 1
    target.db.execute('DROP TRIGGER refuse')
    move_history(old, target)
    assert len(target.conversations()) == 1 and old.conversations() == []


async def test_quiz_in_progress_stays_with_the_account_that_asked(client, monkeypatch):
    import bioez.study as study
    started, finish = asyncio.Event(), asyncio.Event()

    async def slow(*args, **kwargs):
        started.set()
        await finish.wait()
        return study.GeneratedFlashcardsPayload(topic='Cells', cards=[{'front': 'slow card', 'back': 'back', 'hint': ''}])

    monkeypatch.setattr(study, 'generate_flashcards_with_model', slow)
    await switch(client, A)
    request = asyncio.create_task(client.post('/study/flashcards/generate', json={'topic': 'Cells', 'count': 1}))
    await started.wait()
    await switch(client, B)
    finish.set()
    assert (await request).status_code == 200
    assert await cards(client) == []
    await switch(client, A)
    assert await cards(client) == ['slow card']
