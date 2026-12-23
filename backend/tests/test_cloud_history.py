"""The online backup, against a small stand-in for the service in cloud/history."""
import asyncio
import gzip
import json
from types import SimpleNamespace

import httpx
import pytest
from test_app import FakeProvider, MemoryVault

import bioez.cloud_history as cloud_history
from bioez.app import create_app

A = '11111111-1111-4111-8111-111111111111'
B = '22222222-2222-4222-8222-222222222222'


class Vault(MemoryVault):
    def names(self):
        return sorted(self.values)


class Service:
    """Keeps each token's data apart, like the real service."""
    def __init__(self):
        self.accounts, self.revision, self.status = {}, 0, None

    def of(self, token):
        return self.accounts.setdefault(token, {'chats': {}, 'items': {}, 'keys': {}})

    def put_item(self, account, kind, item_id, data):
        self.revision += 1
        account['items'][kind, item_id] = (self.revision, data)

    def __call__(self, request):
        if self.status:
            return httpx.Response(self.status)
        account = self.of(request.headers['authorization'])
        route, query = request.url.path.strip('/'), request.url.params
        body = json.loads(request.content) if request.content else None
        if route == 'keys':
            if request.method == 'GET':
                return httpx.Response(200, json=account['keys'])
            if request.method == 'PUT':
                account['keys'][body['name']] = body['secret']
            else:
                account['keys'].pop(query['name'], None)
        elif route == 'items':
            if request.method == 'GET':
                since = int(query['since'])
                rows = sorted((r, k, i, d) for (k, i), (r, d) in account['items'].items() if r > since)
                return httpx.Response(200, json={'items': [{'kind': k, 'id': i, 'data': d} for _, k, i, d in rows], 'cursor': rows[-1][0] if rows else since, 'more': False})
            for item in body['items']:
                self.put_item(account, item['kind'], item['id'], item['data'])
        elif 'id' not in query:
            return httpx.Response(200, json=[{k: c['conversation'][k] for k in ('id', 'title', 'updated', 'pinned', 'archived')} for c in account['chats'].values()])
        elif request.method == 'GET':
            chat = account['chats'].get(query['id'])
            return httpx.Response(200, content=gzip.compress(json.dumps(chat).encode()), headers={'ETag': '"x"'}) if chat else httpx.Response(404)
        elif request.method == 'PUT':
            if ('deleted_chats', query['id']) in account['items']:
                return httpx.Response(410)
            account['chats'][query['id']] = body
            return httpx.Response(204, headers={'ETag': '"x"'})
        else:
            if account['chats'].pop(query['id'], None):
                self.put_item(account, 'deleted_chats', query['id'], {})
        return httpx.Response(204)


@pytest.fixture
def service(monkeypatch):
    fake = Service()
    names = {**vars(httpx), 'AsyncClient': lambda **options: httpx.AsyncClient(transport=httpx.MockTransport(fake), **options)}
    monkeypatch.setattr(cloud_history, 'httpx', SimpleNamespace(**names))
    monkeypatch.setattr(cloud_history, 'ENDPOINT', 'http://backup/')
    monkeypatch.setattr(cloud_history, 'BASE_BACKOFF', 0.02)
    monkeypatch.setattr(cloud_history, 'REFRESH_SECONDS', -1)
    return fake


class Computer:
    def __init__(self, folder):
        self.app = create_app(folder, 'test-token', Vault(), FakeProvider)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test', headers={'Authorization': 'Bearer test-token'})

    async def sign_in(self, subject=None, token=''):
        response = await self.http.post('/history/session', json={'subject': subject, 'token': token} if subject else {})
        assert response.status_code == 200

    async def get(self, path):
        return (await self.http.get(path)).json()

    async def configure(self, key):
        assert (await self.http.put('/config', json={'provider': 'openai', 'model': 'test', 'api_key': key})).status_code == 200

    def chat(self, title):
        store = self.app.state.store
        cid = store.create(title)
        store.add(cid, 'user', {'text': title})
        return cid


@pytest.fixture
async def computers(tmp_path, service):
    made = [Computer(tmp_path / 'one'), Computer(tmp_path / 'two')]
    yield made
    for computer in made:
        await computer.sign_in()
        await computer.http.aclose()


async def until(check):
    for _ in range(150):
        value = check()
        if asyncio.iscoroutine(value):
            value = await value
        if value:
            return value
        await asyncio.sleep(0.02)
    raise AssertionError('The backup did not catch up.')


async def test_everything_follows_the_account_to_another_computer(computers, service):
    one, two = computers
    # Saved before anyone signed in.
    await one.configure('KEY-A')
    cid = one.chat('Mitosis')
    await one.http.post('/study/flashcards', json={'topic': 'Cells', 'front': 'f', 'back': 'b'})
    await one.sign_in(A, 'a')
    account = service.of('Bearer a')
    await until(lambda: account['chats'] and account['keys'] and any(k == 'flashcards' for k, _ in account['items']) and ('settings', '1') in account['items'])

    await two.sign_in(A, 'a')
    assert [chat['title'] for chat in await two.get('/conversations')] == ['Mitosis']
    assert (await two.get(f'/conversations/{cid}'))['messages'][0]['content']['text'] == 'Mitosis'
    config = await two.get('/config')
    assert config['has_key'] and config['config']['model'] == 'test' and two.app.state.vault.get('openai:') == 'KEY-A'
    assert (await two.get('/study/flashcards'))['cards'][0]['front'] == 'f'

    # Deleting on one computer deletes on the other.
    await two.http.delete(f'/conversations/{cid}')
    await two.http.delete('/credentials')
    await until(lambda: not account['chats'] and not account['keys'])

    async def gone():
        return not await one.get('/conversations') and not one.app.state.store.exists(cid) and not one.app.state.vault.get('openai:')
    await until(gone)


async def test_accounts_on_one_computer_never_mix(computers, service):
    one, _ = computers
    await one.configure('KEY-A')
    await one.sign_in(A, 'a')
    one.chat('Only A')
    await until(lambda: service.of('Bearer a')['chats'] and service.of('Bearer a')['keys'])
    await one.sign_in(B, 'b')
    assert await one.get('/conversations') == [] and not (await one.get('/config'))['has_key']
    await one.configure('KEY-B')
    await until(lambda: service.of('Bearer b')['keys'])
    assert service.of('Bearer b')['keys'] == {'openai:': 'KEY-B'} and not service.of('Bearer b')['chats']
    assert service.of('Bearer a')['keys'] == {'openai:': 'KEY-A'}
    await one.sign_in(A, 'a')
    assert one.app.state.vault.get('openai:') == 'KEY-A'


async def test_nothing_is_sent_until_the_backup_is_switched_on(computers, service):
    one, _ = computers
    await one.sign_in(A)
    one.chat('Private')
    await one.configure('KEY-A')
    await asyncio.sleep(0.1)
    assert service.accounts == {}
    await one.sign_in(A, 'a')
    await until(lambda: service.of('Bearer a')['chats'] and service.of('Bearer a')['keys'])


async def test_offline_changes_wait_and_a_newer_backup_key_wins(computers, service):
    one, two = computers
    service.of('Bearer a')['keys']['openai:'] = 'NEWER'
    await one.configure('OLDER')
    service.status = 500
    await one.sign_in(A, 'a')
    one.chat('Offline')
    assert [chat['title'] for chat in await one.get('/conversations')] == ['Offline']
    service.status = None
    await until(lambda: service.of('Bearer a')['chats'])
    assert one.app.state.vault.get('openai:') == 'NEWER' and service.of('Bearer a')['keys'] == {'openai:': 'NEWER'}
    # A Publik key stays on its computer.
    await one.configure('pk_private')
    await asyncio.sleep(0.15)
    assert 'pk_private' not in json.dumps(service.of('Bearer a')['keys'])


async def test_ended_access_keeps_the_local_copy(computers, service):
    one, _ = computers
    await one.sign_in(A, 'a')
    one.chat('Mine')
    await until(lambda: service.of('Bearer a')['chats'])
    service.status = 401
    one.chat('After')
    await asyncio.sleep(0.1)
    assert len(await one.get('/conversations')) == 2
