import json
import sqlite3
import time

import httpx
import pytest

from bioez import cloud_history
from bioez.providers import ProviderError
from web import accounts, publik, sessions as sessions_module
from web.net import PublicOnlyTransport, is_public
from web.seal import Seal
from web.server import create_web_app
from web.sessions import Sessions, web_provider
from web.trial import Trial, read_settings
from web.tests.fakes import PASSWORD, Backup, FakeProvider, FakePublik, fake_auth, serve

PROFILE = {'name': 'Ana', 'birth_year': 2000, 'country': 'Canada', 'level': 'undergraduate', 'consent_version': '2026-12-23', 'consent_at': '2026-12-27T00:00:00Z', 'updates_opt_in': False}
CONFIG = {'provider': 'openai', 'model': 'pretend-model', 'endpoint': ''}


@pytest.fixture
def web(monkeypatch, tmp_path):
    people = FakePublik()
    backup = Backup(people)
    cloud, auth, frames = serve(backup.app), serve(fake_auth()), serve(people.app)
    monkeypatch.setattr(publik, 'ORIGIN', frames.address)
    monkeypatch.setenv('PUBLIK_APP_TOKEN', 'pat_pretend')
    monkeypatch.setattr(cloud_history, 'ENDPOINT', cloud.address + '/')
    monkeypatch.setattr(accounts, 'AUTH_URL', auth.address)
    (tmp_path / 'web.html').write_text('<title>BioEZ</title>')
    (tmp_path / 'assets').mkdir()
    (tmp_path / 'assets' / 'a.js').write_text('1')

    class Web:
        def __init__(self):
            self.backup, self.people, self.start = backup, people, self.start_server
            self.clients = []
            self.start_server()

        def start_server(self):
            self.app = create_web_app('http://127.0.0.1/bioez', tmp_path, Sessions(FakeProvider), seal=Seal('pretend ' * 5))
            self.server = serve(self.app)

        def restart(self):
            self.server.finish()
            self.start_server()
            for client in self.clients:
                client.base_url = self.server.address + '/bioez/api/'

        def browser(self, email=None, profile=True):
            client = httpx.Client(base_url=self.server.address + '/bioez/api/', headers={'x-bioez': '1'}, timeout=30)
            self.clients.append(client)
            if email:
                assert client.post('sign-in', json={'email': email, 'password': PASSWORD, 'mode': 'login'}).json() == {'ok': True}
                if profile:
                    assert client.put('profile', json=PROFILE).json() == {'ok': True}
            return client
    made = Web()
    yield made
    for client in made.clients:
        client.close()
    for server in (made.server, cloud, auth, frames):
        server.finish()


def ask(client, text='How does the heart work?'):
    with client.stream('POST', 'backend/chat', json={'text': text, 'images': [], 'conversation_id': None}) as response:
        assert response.status_code == 200, response.read()
        return [(time.monotonic(), json.loads(line)) for line in response.iter_lines() if line.strip()]


def test_nothing_is_available_before_signing_in(web):
    client = web.browser()
    assert client.get('account').json()['method'] is None
    for method, path in (('GET', 'backend/conversations'), ('GET', 'backend/config'), ('POST', 'backend/chat'), ('GET', 'profile'), ('POST', 'delete-chats')):
        assert client.request(method, path, **({'json': {}} if method == 'POST' else {})).status_code == 401, path
    assert not web.app.state.sessions.open_sessions


def test_a_made_up_or_ended_session_is_refused(web):
    client = web.browser()
    client.cookies.set('bioez_session', 'bzd_' + 'a' * 43)
    assert client.get('backend/conversations').status_code == 401
    assert client.get('account').json()['expired'] is True


def test_the_session_cookie_cannot_be_read_by_the_page(web):
    client = web.browser()
    response = client.post('sign-in', json={'email': 'a@example.com', 'password': PASSWORD})
    cookies = response.headers.get_list('set-cookie')
    assert len(cookies) == 2 and all('HttpOnly' in c and 'SameSite=lax' in c and 'Path=/bioez' in c for c in cookies)
    assert 'bzd_' not in response.text


def test_the_wrong_password_is_explained_and_attempts_are_limited(web):
    client = web.browser()
    answer = client.post('sign-in', json={'email': 'a@example.com', 'password': 'not-the-password'}).json()
    assert answer['ok'] is False and answer['code'] == 'PASSWORD_UNAVAILABLE_OR_WRONG'
    codes = [client.post('sign-in', json={'email': 'a@example.com', 'password': 'not-the-password'}).status_code for _ in range(13)]
    assert codes[-1] == 429


def test_another_site_cannot_act_for_a_visitor(web):
    client = web.browser('a@example.com')
    del client.headers['x-bioez']
    assert client.post('sign-out').status_code == 403
    assert client.delete('backend/credentials').status_code == 403
    assert client.post('backend/chat', json={'text': 'hi', 'images': []}).status_code == 403


def test_people_never_see_each_others_chats_or_keys(web):
    ana, ben = web.browser('ana@example.com'), web.browser('ben@example.com')
    ana.put('backend/config', json={**CONFIG, 'api_key': 'key-of-ana'}).raise_for_status()
    ben.put('backend/config', json={**CONFIG, 'api_key': 'key-of-ben'}).raise_for_status()
    FakeProvider.keys_seen.clear()
    ask(ana, 'A private question from Ana')
    chat = ana.get('backend/conversations').json()[0]
    assert ben.get('backend/conversations').json() == []
    assert ben.get('backend/conversations/' + chat['id']).status_code == 404
    assert ben.get('backend/conversations/search?q=private').json() == []
    assert set(FakeProvider.keys_seen) == {'key-of-ana'}
    # The account name shown in the browser is only a label: changing it opens nothing.
    ben.cookies.set('bioez_who', ana.cookies['bioez_who'])
    assert ben.get('backend/conversations').json() == []
    assert 'key-of' not in ana.get('backend/config').text


def test_answers_arrive_word_by_word_and_are_kept(web):
    client = web.browser('a@example.com')
    client.put('backend/config', json={**CONFIG, 'api_key': 'k'}).raise_for_status()
    events = ask(client)
    kinds = [event['type'] for _, event in events]
    assert kinds[0] == 'start' and kinds[-1] == 'done' and 'block' in kinds
    assert events[-1][0] - events[0][0] > 0.3  # not held back and delivered at once
    saved = client.get('backend/conversations/' + events[0][1]['conversation_id']).json()
    assert [m['role'] for m in saved['messages']] == ['user', 'assistant']


def test_a_restart_loses_nothing_and_keeps_people_signed_in(web):
    client = web.browser('a@example.com')
    client.put('backend/config', json={**CONFIG, 'api_key': 'saved-key'}).raise_for_status()
    ask(client)
    client.post('backend/study/flashcards', json={'topic': 'Heart', 'front': 'Chambers?', 'back': 'Four'}).raise_for_status()
    before = client.get('backend/conversations').json()
    web.restart()
    assert client.get('account').json()['name'] == 'Ana'
    assert [c['id'] for c in client.get('backend/conversations').json()] == [c['id'] for c in before]
    assert client.get('backend/study/flashcards').json()['total_count'] == 1
    config = client.get('backend/config').json()
    assert config['has_key'] and config['config']['model'] == 'pretend-model'
    assert client.get('backend/conversations/' + before[0]['id']).json()['messages']


def test_two_browsers_of_one_account_share_chats_but_not_sessions(web):
    one = web.browser('a@example.com')
    one.put('backend/config', json={**CONFIG, 'api_key': 'k'}).raise_for_status()
    ask(one)
    until = time.monotonic() + 10
    while not any(space['chats'] for space in web.backup.accounts.values()) and time.monotonic() < until:
        time.sleep(0.1)
    two = web.browser('a@example.com', profile=False)
    assert len(two.get('backend/conversations').json()) == 1
    assert one.post('sign-out').json() == {'ok': True}
    assert one.get('backend/conversations').status_code == 401
    assert two.get('backend/conversations').status_code == 200


def test_signing_out_removes_the_working_copy(web):
    client = web.browser('a@example.com')
    client.get('backend/conversations')
    session = next(iter(web.app.state.sessions.open_sessions.values()))
    assert session.directory.exists()
    client.post('sign-out').raise_for_status()
    assert not session.directory.exists() and not web.app.state.sessions.open_sessions
    assert session.token not in web.backup.devices


@pytest.mark.asyncio
async def test_a_closed_copy_leaves_no_database_open():
    # Windows cannot delete an open file, and elsewhere an open one would quietly pile up.
    session = sessions_module.Session('token')
    await session.open(None)
    stores = [session.first_store, session.app.state.store]
    assert stores[0] is not stores[1]
    await session.close()
    for store in stores:
        with pytest.raises(sqlite3.ProgrammingError, match='closed'):
            store.db.execute('SELECT 1')
    assert not session.directory.exists()


def test_nothing_is_backed_up_before_the_policy_is_accepted(web):
    client = web.browser('a@example.com', profile=False)
    assert client.get('profile').json() is None
    client.post('backend/study/flashcards', json={'topic': 'Heart', 'front': 'Chambers?', 'back': 'Four'}).raise_for_status()
    assert all(not space['items'] for space in web.backup.accounts.values())
    young = client.put('profile', json={**PROFILE, 'birth_year': time.gmtime().tm_year - 10}).json()
    assert young['blocked'] is True and all(not space['profile'] for space in web.backup.accounts.values())
    assert client.put('profile', json=PROFILE).json() == {'ok': True}
    assert client.get('backend/study/flashcards').json()['total_count'] == 1


def test_an_unreachable_backup_never_looks_like_an_empty_account(web):
    client = web.browser('a@example.com')
    web.restart()
    web.backup.down = True
    assert client.get('account').status_code == 503
    assert client.get('backend/conversations').status_code == 503
    web.backup.down = False
    assert client.get('backend/conversations').status_code == 200


def test_deleting_the_account_removes_the_online_copy(web):
    client = web.browser('a@example.com')
    assert client.post('delete-account', json={'confirm': 'no'}).json()['ok'] is False
    assert web.backup.accounts
    assert client.post('delete-account', json={'confirm': 'DELETE'}).json() == {'ok': True}
    assert not web.backup.accounts and not web.app.state.sessions.open_sessions


def test_deleting_all_chats(web):
    client = web.browser('a@example.com')
    client.put('backend/config', json={**CONFIG, 'api_key': 'k'}).raise_for_status()
    ask(client)
    assert client.post('delete-chats').json() == {'ok': True}
    assert client.get('backend/conversations').json() == []


def test_google_sign_in(web):
    client = web.browser()
    start = client.get('google')
    assert start.status_code == 303 and start.headers['location'].startswith('https://accounts.example/start')
    assert client.get('google/finish', params={'neon_auth_session_verifier': 'v1'}).status_code == 303
    assert client.get('account').json()['method'] == 'google'
    stranger = web.browser()
    assert 'signin=' in stranger.get('google/finish', params={'neon_auth_session_verifier': 'v1'}).headers['location']
    assert stranger.get('account').json()['method'] is None


def test_an_openrouter_reply_that_was_not_asked_for_is_ignored(web):
    client = web.browser('a@example.com')
    start = client.get('openrouter')
    assert start.headers['location'].startswith('https://openrouter.ai/auth?')
    assert client.get('openrouter/finish', params={'code': 'x', 'state': 'made-up'}).headers['location'].endswith('openrouter=failed')


def test_only_the_routes_the_app_uses_are_open(web):
    client = web.browser('a@example.com')
    assert client.post('backend/history/session', json={'subject': 'x'}).status_code == 404
    assert client.get('backend/health').status_code == 404
    assert client.get('backend/conversations/%2e%2e/health').status_code == 404
    assert client.post('backend/chat', content=bytes(25 * 1024 * 1024)).status_code == 413


def test_files_outside_the_site_are_never_served(web):
    client = httpx.Client(base_url=web.server.address)
    assert client.get('/bioez/').text == '<title>BioEZ</title>'
    assert client.get('/bioez/assets/a.js').status_code == 200
    assert client.get('/bioez/%2e%2e/%2e%2e/etc/passwd').text in ('<title>BioEZ</title>', '{"detail":"Not found."}')
    assert client.get('/bioez/missing.js').status_code == 404


@pytest.mark.parametrize('address,public', [
    ('8.8.8.8', True), ('2606:4700:4700::1111', True), ('127.0.0.1', False), ('10.0.0.5', False), ('192.168.1.1', False), ('169.254.169.254', False),
    ('100.64.0.1', False), ('0.0.0.0', False), ('::1', False), ('fd00::1', False), ('::ffff:10.0.0.1', False), ('64:ff9b::a00:1', False), ('224.0.0.1', False)])
def test_which_addresses_are_public(address, public):
    assert is_public(address) is public


async def test_the_server_never_calls_its_own_network():
    reached = []

    async def record(request):
        reached.append((request.url.host, request.headers['host'], request.extensions.get('sni_hostname')))
        return httpx.Response(200)

    async def names(host, _port):
        return {'api.example.com': ['93.184.216.34'], 'inside.example.com': ['10.0.0.5'], 'mixed.example.com': ['93.184.216.34', '127.0.0.1']}.get(host, [host])
    async with httpx.AsyncClient(transport=PublicOnlyTransport(httpx.MockTransport(record), names)) as client:
        await client.get('https://api.example.com/v1')
        for url in ('https://inside.example.com', 'https://mixed.example.com', 'http://api.example.com', 'https://127.0.0.1', 'https://169.254.169.254/latest'):
            with pytest.raises(httpx.ConnectError):
                await client.get(url)
    assert reached == [('93.184.216.34', 'api.example.com', 'api.example.com')]


async def test_services_on_the_visitors_own_computer_are_refused():
    for config in ({'provider': 'ollama', 'model': 'llama', 'endpoint': 'http://127.0.0.1:11434/v1'},
                   {'provider': 'compatible', 'model': 'x', 'endpoint': 'https://localhost:8443/v1', 'auth_mode': 'api_key'}):
        with pytest.raises(ProviderError):
            async for _ in web_provider(config, 'k').stream([{'role': 'user', 'content': 'hi'}]):
                pass


async def test_a_full_server_says_so_instead_of_dropping_work(monkeypatch):
    monkeypatch.setattr(sessions_module, 'MAX_SESSIONS', 0)
    pool = Sessions(FakeProvider)
    with pytest.raises(sessions_module.Busy):
        await pool.make_room()
    await pool.close()


# Free questions before signing in.

class TrialAnswers:
    """Stands in for OpenRouter: remembers what was asked of which model."""
    asked, broken = [], set()

    def __init__(self, config, key, transport=None):
        self.model, self.key = config['model'], key

    async def stream(self, messages, system=None):
        TrialAnswers.asked.append((self.model, self.key))
        if self.model in TrialAnswers.broken:
            raise ProviderError('busy')
        yield json.dumps({'blocks': [{'type': 'markdown', 'text': '**The heart** pumps blood around the body.'}]})


TRIAL = {'TRIAL_API_KEY': 'pretend-very-secret', 'TRIAL_CHAT_MODELS': 'a/big:free, b/backup:free, c/paid', 'TRIAL_IMAGE_MODELS': 'd/eyes:free', 'TRIAL_USES': '2', 'TRIAL_DAILY_MAX': '50'}
PICTURE = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='


@pytest.fixture
def free(web, tmp_path):
    TrialAnswers.asked, TrialAnswers.broken = [], set()

    def start(**changes):
        web.server.finish()
        web.trial = Trial({**TRIAL, **changes}, TrialAnswers)
        web.app = create_web_app('http://127.0.0.1/bioez', tmp_path, Sessions(FakeProvider), trial=web.trial)
        web.server = serve(web.app)
        for client in web.clients:
            client.base_url = web.server.address + '/bioez/api/'
    web.free = start
    start()
    return web


def left(client):
    return client.get('account').json()['trial']['left']


def test_a_guest_gets_a_few_answers_and_is_then_asked_to_sign_in(free):
    client = free.browser()
    assert client.get('account').json()['trial'] == {'left': 2, 'started': False}
    assert not free.app.state.sessions.open_sessions, 'looking around costs no working copy'
    for remaining in (1, 0):
        events = [event for _, event in ask(client)]
        assert any(event['type'] == 'block' and 'heart' in event['block'].get('text', '') for event in events), events
        assert left(client) == remaining
    refused = client.post('backend/chat', json={'text': 'And the lungs?', 'images': [], 'conversation_id': None})
    assert refused.status_code == 402 and 'Sign in' in refused.json()['detail']
    assert len(client.get('backend/conversations').json()) == 2, 'their chats stay readable'
    assert not free.backup.accounts, 'nothing of a guest is saved online'


def test_the_key_never_leaves_the_trial(free):
    client = free.browser()
    left(client)
    ask(client)
    assert {key for _, key in TrialAnswers.asked} == {'pretend-very-secret'}
    session = next(iter(free.app.state.sessions.open_sessions.values()))
    seen = client.get('backend/config').text + client.get('account').text + client.cookies['bioez_trial'] + str(vars(session.app.state.vault))
    assert 'very-secret' not in seen
    for method, path in (('PUT', 'backend/config'), ('POST', 'backend/config/test'), ('DELETE', 'backend/credentials'), ('POST', 'backend/study/flashcards/generate'), ('POST', 'backend/tutor/sessions'), ('PUT', 'backend/config/vision')):
        assert client.request(method, path, **({} if method == 'DELETE' else {'json': {}})).status_code == 403, path
    assert client.get('profile').status_code == 401


def test_only_free_models_are_used_with_a_backup_and_pictures_go_to_the_picture_model(free):
    client = free.browser()
    left(client)
    TrialAnswers.broken = {'a/big:free'}
    ask(client)
    assert [model for model, _ in TrialAnswers.asked][:2] == ['a/big:free', 'b/backup:free']
    assert len(TrialAnswers.asked) <= 4, 'one question asks for one repair at most'
    TrialAnswers.asked = []
    picture = {'text': 'What is this?', 'images': [{'name': 'a.png', 'mime': 'image/png', 'data': PICTURE}], 'conversation_id': None}
    client.post('backend/chat', json=picture).raise_for_status()
    assert {model for model, _ in TrialAnswers.asked} == {'d/eyes:free'}


def test_a_failed_answer_is_not_counted(free):
    client = free.browser()
    left(client)
    TrialAnswers.broken = {'a/big:free', 'b/backup:free'}
    assert any(event['type'] == 'error' or event.get('block', {}).get('type') == 'error' for _, event in ask(client))
    assert left(client) == 2


def test_used_questions_survive_a_restart_and_cannot_be_edited(free):
    client = free.browser()
    left(client)
    ask(client)
    assert left(client) == 1
    free.free()
    assert left(client) == 1
    name, _, day, sign = client.cookies['bioez_trial'].split('.')
    forged = httpx.Client(base_url=client.base_url, headers={'x-bioez': '1'}, cookies={'bioez_trial': f'{name}.0.{day}.{sign}'})
    forged.get('account')
    assert free.trial.guests[name].used == 1
    forged.close()


def test_clearing_cookies_does_not_give_endless_questions(free):
    free.free(TRIAL_USES='1')
    codes = []
    for _ in range(5):
        client = free.browser()
        left(client)
        codes.append(client.post('backend/chat', json={'text': 'How does the heart work?', 'images': [], 'conversation_id': None}).status_code)
    assert codes == [200, 200, 200, 200, 402]


def test_the_day_has_a_limit_and_a_new_day_starts_again(free):
    free.free(TRIAL_DAILY_MAX='1')
    client = free.browser()
    left(client)
    ask(client)
    refused = client.post('backend/chat', json={'text': 'And the lungs?', 'images': [], 'conversation_id': None})
    assert refused.status_code == 402 and 'Today' in refused.json()['detail']
    free.trial.day = 'yesterday'
    ask(client)


def test_signing_in_ends_the_trial(free):
    client = free.browser()
    left(client)
    ask(client)
    assert client.post('sign-in', json={'email': 'a@example.com', 'password': PASSWORD, 'mode': 'login'}).json() == {'ok': True}
    assert 'trial' not in client.get('account').json()
    assert client.get('backend/conversations').json() == [] and client.get('backend/config').json()['config'] is None


def test_trial_settings_come_from_an_uploaded_file(tmp_path):
    (tmp_path / 'trial.env').write_text('# note\nTRIAL_API_KEY=abc\nTRIAL_CHAT_MODELS=a/b:free\n')
    settings = read_settings({'TRIAL_ENV_FILE': str(tmp_path / 'trial.env'), 'TRIAL_USES': '3'})
    assert (settings['TRIAL_API_KEY'], settings['TRIAL_CHAT_MODELS'], settings['TRIAL_USES']) == ('abc', 'a/b:free', '3')
    with pytest.raises(RuntimeError):
        Trial({'TRIAL_API_KEY': 'abc', 'TRIAL_CHAT_MODELS': 'a/paid-model'})


def test_trial_bank_cycles_keys_and_routes_images(free):
    bank = {
        'TRIAL_API_KEY': '',
        'TRIAL_CHAT_MODELS': '',
        'TRIAL_IMAGE_MODELS': '',
        'TRIAL_CHAT_1': 'https://integrate.api.nvidia.com/v1|nvidia/nemotron-3|key-one',
        'TRIAL_CHAT_2': 'https://integrate.api.nvidia.com/v1|deepseek-ai/deepseek|key-two',
        'TRIAL_IMAGE_1': 'https://integrate.api.nvidia.com/v1|meta/vision|key-img',
        'TRIAL_USES': '5',
    }
    free.free(**bank)
    client = free.browser()
    left(client)
    TrialAnswers.broken = {'nvidia/nemotron-3'}
    ask(client)
    assert [pair for pair in TrialAnswers.asked if pair[1] in ('key-one', 'key-two')][:2] == [
        ('nvidia/nemotron-3', 'key-one'),
        ('deepseek-ai/deepseek', 'key-two'),
    ]
    TrialAnswers.asked = []
    picture = {'text': 'What is this?', 'images': [{'name': 'a.png', 'mime': 'image/png', 'data': PICTURE}], 'conversation_id': None}
    client.post('backend/chat', json=picture).raise_for_status()
    assert set(TrialAnswers.asked) == {('meta/vision', 'key-img')}


def test_reads_model_heading_and_numbered_nvidia_keys(tmp_path):
    env_file = tmp_path / 'trial.env'
    env_file.write_text(
        'TRIAL_API_KEY=\n'
        'TRIAL_API_URL=https://openrouter.ai/api/v1\n'
        'TRIAL_USES=5\n'
        '\n'
        'nvidia/nemotron-3-ultra-550b-a55b\n'
        '1. nvapi-fake-1\n'
        '2. nvapi-fake-2\n'
        '\n'
        'qwen/qwen4-35b-a3b\n'
        '1. nvapi-fake-3\n'
    )
    settings = read_settings({'TRIAL_ENV_FILE': str(env_file)})
    trial = Trial(settings, TrialAnswers)
    assert len(trial.chat_slots) == 3
    assert trial.chat_slots[0] == ('https://integrate.api.nvidia.com/v1', 'nvidia/nemotron-3-ultra-550b-a55b', 'nvapi-fake-1')
    assert trial.chat_slots[1] == ('https://integrate.api.nvidia.com/v1', 'qwen/qwen4-35b-a3b', 'nvapi-fake-3')


def test_openrouter_key_and_nvidia_keys_are_all_used(tmp_path):
    shared = 'sk-or' + '-fake-shared'  # in two parts, so the secret check does not take it for a real key
    env_file = tmp_path / 'trial.env'
    env_file.write_text(
        f'TRIAL_API_KEY={shared}\n'
        'TRIAL_API_URL=https://openrouter.ai/api/v1\n'
        'TRIAL_CHAT_MODELS=z-ai/glm-5.3:free\n'
        'TRIAL_IMAGE_MODELS=google/gemma-4-31b-it:free\n'
        '\n'
        'nvidia/nemotron-3-ultra-550b-a55b\n'
        '1. nvapi-fake-1\n'
    )
    trial = Trial(read_settings({'TRIAL_ENV_FILE': str(env_file)}), TrialAnswers)
    assert trial.chat_slots == [
        ('https://integrate.api.nvidia.com/v1', 'nvidia/nemotron-3-ultra-550b-a55b', 'nvapi-fake-1'),
        ('https://openrouter.ai/api/v1', 'z-ai/glm-5.3:free', shared),
    ]
    assert trial.image_slots == [('https://openrouter.ai/api/v1', 'google/gemma-4-31b-it:free', shared)]


def publik_browser(web, profile=True):
    client = web.browser()
    url = client.post('publik/start').json()['url']
    assert '/embed/claim/' in url
    assert client.post('publik/finish').json()['code'] == 'CANCELLED'  # not signed in on Publik's page yet
    httpx.post(url.replace('/embed/claim/', '/claim/'))
    assert client.post('publik/finish').json() == {'ok': True}
    if profile:
        assert client.put('profile', json=PROFILE).json() == {'ok': True}
    return client


def test_publik_sign_in_answers_without_a_key(web):
    client = publik_browser(web)
    account = client.get('account').json()
    assert account['method'] == 'publik' and account['account_key'].startswith('publik-') and account['profile_complete']
    config = client.get('backend/config').json()
    assert config['ready'] and config['config']['endpoint'] == publik.AI_URL and config['config']['model'] == publik.MODEL
    assert ask(client)
    assert FakeProvider.keys_seen[-1] in web.people.people
    status = client.get('publik/status').json()
    assert (status['choice'], status['used_percent'], status['plan']) == ('publik', 25, 'Starter')
    assert '/embed/plan/' in client.post('publik/plan').json()['url']
    assert [event['event'] for event in web.people.events] == ['app_opened']


def test_publik_key_never_reaches_the_browser_or_the_backup(web):
    client = publik_browser(web)
    ask(client)
    client.get('backend/config')
    keys = list(web.people.people)
    seen = json.dumps([dict(client.cookies), client.get('account').json(), client.get('backend/config').json(), client.post('publik/use').json(), client.get('publik/status').json()])
    web.server.finish()
    assert keys and not any(key in seen for key in keys)
    assert not any(key in json.dumps(web.backup.accounts) for key in keys)
    web.start_server()


def test_publik_sign_in_survives_a_restart_and_ends_on_sign_out(web):
    client = publik_browser(web)
    assert client.put('backend/config', json={'provider': 'compatible', 'endpoint': publik.AI_URL, 'model': 'publik-smart'}).status_code == 200
    ask(client)
    web.restart()
    assert client.get('account').json()['method'] == 'publik'
    assert client.get('backend/config').json()['config']['model'] == 'publik-smart'
    assert len(client.get('backend/conversations').json()) == 1
    assert client.post('sign-out').json() == {'ok': True}
    assert client.get('account').json()['method'] is None


def test_a_changed_or_borrowed_publik_cookie_is_refused(web):
    client, other = publik_browser(web), web.browser()
    sealed = client.cookies['bioez_publik_session']
    for name, value in (('bioez_publik_session', sealed[:-6] + 'AAAAAA'), ('bioez_session', 'pk_guessed'), ('bioez_publik', sealed)):
        other.cookies.clear()
        other.cookies.set(name, value)
        assert other.get('account').json()['method'] is None, name
        assert other.post('publik/finish').json()['ok'] is False, name


def test_google_or_email_replaces_a_publik_sign_in(web):
    client = publik_browser(web)
    assert client.post('sign-in', json={'email': 'a@example.com', 'password': PASSWORD, 'mode': 'login'}).json() == {'ok': True}
    assert client.get('account').json()['method'] == 'email'
    assert client.get('publik/status').json()['choice'] == 'own_key'
    assert client.post('publik/use').status_code == 400


def test_trial_dead_model_cooldown_and_nvapi_fallback_priority():
    import asyncio
    seen = []

    class FlakyProvider:
        def __init__(self, config, key, transport=None):
            self.config = config
            self.key = key

        async def stream(self, messages, system=None):
            model = self.config['model']
            seen.append(model)
            if model == 'broken/model-404':
                raise ProviderError('The model or endpoint was not found (404).')
            yield 'Cells divide by mitosis.'

    async def collect(coro):
        return ''.join([c async for c in coro])

    trial = Trial(
        {
            'TRIAL_CHAT_1': 'https://integrate.api.nvidia.com/v1|broken/model-404|k1',
            'TRIAL_CHAT_2': 'https://integrate.api.nvidia.com/v1|working/model|k2',
            'TRIAL_USES': '5',
            'TRIAL_DAILY_MAX': '50',
        },
        provider=FlakyProvider,
    )
    g1 = trial.guest('')
    trial.begin(g1)
    assert asyncio.run(collect(trial.stream(g1, [{'role': 'user', 'content': 'Hi'}], 'You are BioEZ.'))) == 'Cells divide by mitosis.'
    assert seen == ['broken/model-404', 'working/model']

    seen.clear()
    g2 = trial.guest('')
    trial.begin(g2)
    assert asyncio.run(collect(trial.stream(g2, [{'role': 'user', 'content': 'Hi again'}], 'You are BioEZ.'))) == 'Cells divide by mitosis.'
    assert seen == ['working/model']

    nv_trial = Trial(
        {
            'TRIAL_CHAT_1': 'https://integrate.api.nvidia.com/v1|nvidia/nemotron-3-ultra-550b-a55b|nvapi-fake-1',
            'TRIAL_USES': '5',
        },
        provider=FlakyProvider,
    )
    ordered = nv_trial._next_slots(pictures=False)
    assert ordered[0][1] == 'nvidia/nemotron-3.5-lightning-30b-a3b'
    assert ordered[0][2] == 'nvapi-fake-1'


def test_gzip_static_assets_cache_headers_and_unbuffered_ndjson_streaming(web, tmp_path):
    (tmp_path / 'assets' / 'big.js').write_text('console.log("bioez");\n' * 200)
    raw_client = httpx.Client(base_url=web.server.address, headers={'Accept-Encoding': 'gzip'})
    try:
        asset = raw_client.get('/bioez/assets/big.js')
        assert asset.status_code == 200
        assert asset.headers.get('content-encoding') == 'gzip'
        assert asset.headers.get('cache-control') == 'public, max-age=31536000, immutable'
        page = raw_client.get('/bioez/')
        assert page.status_code == 200
        assert page.headers.get('cache-control') == 'no-cache'
    finally:
        raw_client.close()

    client = web.browser('stream@example.com')
    client.put('backend/config', json={**CONFIG, 'api_key': 'k'}).raise_for_status()
    with client.stream('POST', 'backend/chat', headers={'Accept-Encoding': 'gzip'}, json={'text': 'Explain the heart', 'images': [], 'conversation_id': None}) as resp:
        assert resp.status_code == 200
        assert 'gzip' not in (resp.headers.get('content-encoding') or '').lower()
        events = [(time.monotonic(), json.loads(line)) for line in resp.iter_lines() if line.strip()]
    kinds = [e['type'] for _, e in events]
    assert 'draft_delta' in kinds
    first_delta = next(t for t, e in events if e['type'] == 'draft_delta')
    first_block = next(t for t, e in events if e['type'] == 'block')
    assert first_delta < first_block


async def test_gzip_middleware_directly_skips_ndjson_and_sse_while_compressing_json(tmp_path, monkeypatch):
    from fastapi.responses import JSONResponse, StreamingResponse
    monkeypatch.setattr(cloud_history, 'ENDPOINT', 'http://backup.invalid/')
    (tmp_path / 'web.html').write_text('<title>BioEZ</title>')
    app = create_web_app('http://127.0.0.1/bioez', tmp_path, Sessions(FakeProvider))

    async def ndjson_body():
        for i in range(40):
            yield (json.dumps({'i': i, 'text': 'bioez streaming chunk ' * 4}) + '\n').encode()

    async def sse_body():
        for i in range(40):
            yield (f'data: {i} ' + ('bioez sse chunk ' * 4) + '\n\n').encode()

    @app.get('/_test/ndjson')
    async def _ndjson():
        return StreamingResponse(ndjson_body(), media_type='application/x-ndjson')

    @app.get('/_test/sse')
    async def _sse():
        return StreamingResponse(sse_body(), media_type='text/event-stream')

    @app.get('/_test/json')
    async def _json():
        return JSONResponse({'payload': 'bioez compressible payload ' * 100})

    # Insert test routes ahead of the catch-all static route so they go through the full FastAPI + GZipMiddleware stack.
    app.router.routes = app.router.routes[-3:] + app.router.routes[:-3]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test', headers={'Accept-Encoding': 'gzip'}) as client:
        r_ndjson = await client.get('/_test/ndjson')
        assert r_ndjson.status_code == 200
        assert r_ndjson.headers.get('content-type', '').startswith('application/x-ndjson')
        assert 'gzip' not in (r_ndjson.headers.get('content-encoding') or '').lower()
        assert len(r_ndjson.content) > 2048

        r_sse = await client.get('/_test/sse')
        assert r_sse.status_code == 200
        assert r_sse.headers.get('content-type', '').startswith('text/event-stream')
        assert 'gzip' not in (r_sse.headers.get('content-encoding') or '').lower()
        assert len(r_sse.content) > 2048

        r_json = await client.get('/_test/json')
        assert r_json.status_code == 200
        assert r_json.headers.get('content-encoding') == 'gzip'
        assert r_json.json()['payload'].startswith('bioez compressible payload')


def test_trial_daily_utc_rollover_cookie_and_legacy_reset(monkeypatch):
    import web.trial as trial_mod
    current_day = ['2026-12-28']
    monkeypatch.setattr(trial_mod.time, 'strftime', lambda fmt, _t=None: current_day[0])

    trial = Trial({**TRIAL, 'TRIAL_USES': '5'}, TrialAnswers)
    guest = trial.guest('')
    assert guest.day == '2026-12-28' and trial.left(guest) == 5

    # Exhaust all 5 daily questions on day 1.
    for _ in range(5):
        trial.begin(guest)
        guest.answer = 'ok'
        trial.finish(guest, 'from:1.2.3.4')
    assert trial.left(guest) == 0
    assert 'come back tomorrow' in trial.refusal(guest, 'from:1.2.3.4')
    assert '\u2014' not in trial.refusal(guest, 'from:1.2.3.4')
    day1_cookie = trial.cookie(guest)
    parts = day1_cookie.split('.')
    assert len(parts) == 4 and parts[1] == '5' and parts[2] == '2026-12-28'

    # Same day on a fresh Trial instance still keeps 0 left.
    same_day_trial = Trial({**TRIAL, 'TRIAL_USES': '5'}, TrialAnswers)
    assert same_day_trial.left(same_day_trial.guest(day1_cookie)) == 0

    # Roll over to the next UTC calendar day: in-memory guest resets from 0 -> 5!
    current_day[0] = '2026-12-29'
    assert trial.left(guest) == 5 and guest.day == '2026-12-29' and guest.used == 0
    assert trial.refusal(guest, 'from:1.2.3.4') == ''

    # Fresh Trial instance given yesterday's exhausted 4-part cookie also resets from 0 -> 5!
    next_day_trial = Trial({**TRIAL, 'TRIAL_USES': '5'}, TrialAnswers)
    restored = next_day_trial.guest(day1_cookie)
    assert restored.name == guest.name and restored.day == '2026-12-29' and next_day_trial.left(restored) == 5

    # Legacy 3-part cookie preserves guest name and resets daily count to 5.
    legacy_name = '0123456789abcdef0123456789abcdef'
    legacy_payload = f'{legacy_name}.5'
    legacy_cookie = legacy_payload + '.' + next_day_trial._sign(legacy_payload)
    migrated = next_day_trial.guest(legacy_cookie)
    assert migrated.name == legacy_name and migrated.day == '2026-12-29' and next_day_trial.left(migrated) == 5
    assert len(next_day_trial.cookie(migrated).split('.')) == 4


def test_desktop_trial_endpoints_disabled_without_trial(web):
    client = web.browser()
    assert client.get('trial/status').json() == {'available': False}
    assert client.post('trial/complete', json={'messages': [{'role': 'user', 'content': 'Hi'}]}).status_code == 404


def test_desktop_trial_status_and_complete_endpoints(free):
    # With trial configured (TRIAL_USES=2 in `free` fixture).
    client = free.browser()
    st = client.get('trial/status').json()
    assert st['available'] is True and st['left'] == 2 and st['uses'] == 2
    assert len(st['token'].split('.')) == 4 and len(st['day']) == 10
    assert 'very-secret' not in json.dumps(st)
    token = st['token']

    # Stream 1st completion and verify NDJSON deltas + done metadata + decremented left.
    TrialAnswers.asked.clear()
    with client.stream(
        'POST',
        'trial/complete',
        headers={'x-trial-token': token, 'Accept-Encoding': 'gzip'},
        json={'messages': [{'role': 'user', 'content': 'How does the heart work?'}], 'system': 'You are BioEZ.'},
    ) as resp:
        assert resp.status_code == 200
        assert resp.headers.get('content-type', '').startswith('application/x-ndjson')
        assert 'gzip' not in (resp.headers.get('content-encoding') or '').lower()
        assert 'no-transform' in resp.headers.get('cache-control', '')
        lines = [json.loads(line) for line in resp.iter_lines() if line.strip()]
    assert any('delta' in line and 'heart' in line['delta'] for line in lines)
    assert lines[-1]['done'] is True and lines[-1]['left'] == 1 and lines[-1]['day'] == st['day']
    assert 'very-secret' not in json.dumps(lines)
    token = lines[-1]['token']

    # Provider failure emits error line and MUST NOT decrement left.
    TrialAnswers.broken = {'a/big:free', 'b/backup:free'}
    with client.stream(
        'POST',
        'trial/complete',
        headers={'x-trial-token': token},
        json={'messages': [{'role': 'user', 'content': 'Try failing'}], 'system': 'You are BioEZ.'},
    ) as resp:
        assert resp.status_code == 200
        err_lines = [json.loads(line) for line in resp.iter_lines() if line.strip()]
    assert 'error' in err_lines[-1] and err_lines[-1]['left'] == 1
    assert 'very-secret' not in json.dumps(err_lines)
    TrialAnswers.broken = set()

    # 2nd completion with OpenAI-style multimodal image_url payload routes to image slot and decrements to 0.
    TrialAnswers.asked.clear()
    multimodal = {
        'messages': [{
            'role': 'user',
            'content': [
                {'type': 'text', 'text': 'What organelle is this?'},
                {'type': 'image_url', 'image_url': {'url': f'data:image/png;base64,{PICTURE}'}},
            ],
        }],
        'system': 'You are BioEZ.',
    }
    with client.stream('POST', 'trial/complete', headers={'x-trial-token': token}, json=multimodal) as resp:
        assert resp.status_code == 200
        img_lines = [json.loads(line) for line in resp.iter_lines() if line.strip()]
    assert img_lines[-1]['done'] is True and img_lines[-1]['left'] == 0
    assert {model for model, _ in TrialAnswers.asked} == {'d/eyes:free'}
    token = img_lines[-1]['token']

    # 3rd completion is refused with HTTP 402 + daily reset message + left: 0.
    exhausted = client.post(
        'trial/complete',
        headers={'x-trial-token': token},
        json={'messages': [{'role': 'user', 'content': 'One more?'}], 'system': None},
    )
    assert exhausted.status_code == 402
    body = exhausted.json()
    assert body['left'] == 0 and body['day'] == st['day'] and 'come back tomorrow' in body['detail']
    assert 'very-secret' not in exhausted.text

    # Validation: empty messages or remote non-data image_url rejected with 400.
    assert client.post('trial/complete', headers={'x-trial-token': token}, json={'messages': []}).status_code == 400
    bad_img = {'messages': [{'role': 'user', 'content': [{'type': 'image_url', 'image_url': {'url': 'https://evil.example/a.png'}}]}]}
    assert client.post('trial/complete', headers={'x-trial-token': token}, json=bad_img).status_code == 400
