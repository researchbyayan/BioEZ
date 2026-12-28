"""Pretend sign-in, backup and AI services, so the web version can be tested without anybody's real account.

Run `python -m web.tests.fakes` for a complete local copy on http://127.0.0.1:4310/bioez/.
Any email signs in with the password "practice-password".
"""
import asyncio
import base64
import gzip
import json
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response

PASSWORD = 'practice-password'


class Backup:
    """The parts of cloud/history that BioEZ uses, kept in memory."""
    def __init__(self, publik=None):
        self.devices, self.accounts, self.down, self.publik = {}, {}, False, publik
        self.app = app = FastAPI()

        def space(owner):
            return self.accounts.setdefault(owner, {'profile': None, 'keys': {}, 'items': [], 'chats': {}})

        @app.middleware('http')
        async def who(request: Request, call_next):
            token = request.headers.get('authorization', '')[7:]
            request.state.fresh = token.count('.') == 2
            owner = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '=='))['sub'] if request.state.fresh else self.devices.get(token) or (self.publik and self.publik.people.get(token))
            if self.down:
                return JSONResponse({}, 503)
            if not owner:
                return JSONResponse({}, 401)
            request.state.owner, request.state.token, request.state.space = owner, token, space(owner)
            return await call_next(request)

        @app.post('/session')
        async def add(request: Request):
            if not request.state.fresh:
                return JSONResponse({}, 403)
            token = 'bzd_' + secrets.token_urlsafe(32)
            self.devices[token] = request.state.owner
            return {'token': token, 'expires': (time.time() + 7776000) * 1000}

        @app.delete('/session')
        async def end(request: Request):
            self.devices.pop(request.state.token, None)
            return Response(status_code=204)

        @app.get('/profile')
        async def profile(request: Request):
            return request.state.space['profile'] or JSONResponse({}, 404)

        @app.put('/profile')
        async def save_profile(request: Request):
            request.state.space['profile'] = await request.json()
            return Response(status_code=204)

        @app.get('/keys')
        async def keys(request: Request):
            return request.state.space['keys']

        @app.put('/keys')
        async def save_key(request: Request):
            value = await request.json()
            request.state.space['keys'][value['name']] = value['secret']
            return Response(status_code=204)

        @app.delete('/keys')
        async def drop_key(request: Request, name: str):
            request.state.space['keys'].pop(name, None)
            return Response(status_code=204)

        @app.get('/items')
        async def items(request: Request, since: int = 0):
            held = request.state.space['items']
            return {'items': held[since:], 'cursor': len(held), 'more': False}

        @app.put('/items')
        async def save_items(request: Request):
            request.state.space['items'] += (await request.json())['items']
            return Response(status_code=204)

        @app.delete('/chats')
        async def drop_chats(request: Request):
            request.state.space['chats'].clear()
            return Response(status_code=204)

        @app.delete('/account')
        async def drop_account(request: Request):
            self.accounts.pop(request.state.owner, None)
            self.devices = {t: o for t, o in self.devices.items() if o != request.state.owner}
            return Response(status_code=204)

        @app.get('/')
        async def chats(request: Request, id: str = ''):
            held = request.state.space['chats']
            if not id:
                return [{k: chat['conversation'][k] for k in ('id', 'title', 'updated', 'pinned', 'archived')} for chat in held.values()]
            if id not in held:
                return JSONResponse({}, 404)
            return Response(gzip.compress(json.dumps(held[id]).encode()), headers={'ETag': '"1"'})

        @app.put('/')
        async def save_chat(request: Request, id: str):
            request.state.space['chats'][id] = await request.json()
            return Response(status_code=204, headers={'ETag': '"1"'})

        @app.delete('/')
        async def drop_chat(request: Request, id: str):
            request.state.space['chats'].pop(id, None)
            return Response(status_code=204)


class FakePublik:
    """Publik's installs, wallet, sign-in frame and usage counting. Pressing the frame's button signs in as a new person."""
    def __init__(self):
        self.people, self.keys, self.installs, self.events = {}, {}, [], []
        self.app = app = FastAPI()

        @app.post('/api/v1/installs')
        async def install(request: Request):
            value = await request.json()
            if value['app_token'] != 'pat_pretend' or value['os'] != 'web':
                return JSONResponse({'error': {'type': 'invalid_app_token'}}, 401)
            key, code = 'pk_' + secrets.token_hex(8), secrets.token_hex(6)
            self.keys[code] = key
            self.installs.append(value)
            return JSONResponse({'key': key}, 201)

        @app.get('/api/v1/wallet')
        async def wallet(request: Request):
            key = request.headers.get('authorization', '')[7:]
            code = next((code for code, held in self.keys.items() if held == key), None)
            if not code:
                return JSONResponse({'error': {'type': 'install_revoked'}}, 401)
            here = str(request.base_url).rstrip('/')
            if key not in self.people:
                return {'claim_state': 'unclaimed', 'embed_url': f'{here}/embed/claim/{code}'}
            return {'claim_state': 'claimed', 'account': {'handle': 'person-' + code}, 'balance_micros': 1234567, 'used_percent': 25, 'plan': {'kind': 'plan', 'label': 'Starter'}, 'plan_embed_url': f'{here}/embed/plan/{code}'}

        @app.post('/api/v1/telemetry')
        async def telemetry(request: Request):
            self.events.append(await request.json())
            return {}

        @app.get('/embed/{kind}/{code}')
        async def frame(kind: str, code: str):
            return HTMLResponse(f"""<!doctype html><title>Pretend Publik</title><h1>Pretend Publik {kind}</h1><button id="go">Continue</button>
<script>document.getElementById('go').onclick=async()=>{{await fetch('/claim/{code}',{{method:'POST'}});parent.postMessage({{source:'publik',type:'done',signed_in:true}},'*')}}</script>""")

        @app.post('/claim/{code}')
        async def claim(code: str):
            self.people[self.keys[code]] = 'publik:person-' + code
            return {}


def fake_auth():
    app = FastAPI()

    @app.post('/sign-in/email')
    @app.post('/sign-up/email')
    async def sign_in(request: Request):
        value = await request.json()
        if value['password'] != PASSWORD:
            return JSONResponse({'code': 'INVALID_EMAIL_OR_PASSWORD'}, 401)
        response = JSONResponse({'user': {'email': value['email'], 'name': value['email'].split('@')[0].title()}})
        response.set_cookie('session', base64.urlsafe_b64encode(value['email'].encode()).decode().rstrip('='))
        return response

    @app.get('/token')
    async def token(request: Request):
        email = base64.urlsafe_b64decode(request.cookies['session'] + '==').decode()
        payload = json.dumps({'sub': str(uuid5(NAMESPACE_URL, email)), 'email': email, 'exp': time.time() + 900}).encode()
        return {'token': 'e30.' + base64.urlsafe_b64encode(payload).decode().rstrip('=') + '.sig'}

    @app.post('/sign-in/social')
    async def social(request: Request):
        value = await request.json()
        response = JSONResponse({'url': 'https://accounts.example/start?back=' + value['callbackURL']})
        response.set_cookie('challenge', 'c1')
        return response

    @app.get('/get-session')
    async def finish(request: Request, neon_auth_session_verifier: str):
        if request.cookies.get('challenge') != 'c1' or neon_auth_session_verifier != 'v1':
            return JSONResponse({}, 401)
        response = JSONResponse({})
        response.set_cookie('session', base64.urlsafe_b64encode(b'google@example.com').decode().rstrip('='))
        return response
    return app


class FakeProvider:
    """Answers in small pieces with a pause between them, like a real service."""
    keys_seen = []

    def __init__(self, config, key):
        self.config, self.key = config, key
        FakeProvider.keys_seen.append(key)

    def image_support(self):
        return 'supported'

    async def models(self):
        return [{'id': 'pretend-model', 'label': 'Pretend Model'}]

    async def stream(self, messages, *_args, **_options):
        said = messages[-1]['content']
        said = said.get('text', '') if isinstance(said, dict) else str(said)
        text = json.dumps({'blocks': [
            {'type': 'markdown', 'text': f'**The heart is a pump.** You asked: {said[:80]} It has four chambers, and valves keep blood moving one way.'},
            {'type': 'diagram', 'name': 'organ-heart', 'caption': 'The human heart.'}]})
        for start in range(0, len(text), 40):
            await asyncio.sleep(0.05)
            yield text[start:start + 40]


def serve(app, port=0):
    sock = socket.socket()
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(('127.0.0.1', port))
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', access_log=False, timeout_graceful_shutdown=2))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [sock]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.02)
    server.address = f'http://127.0.0.1:{sock.getsockname()[1]}'
    server.finish = lambda: (setattr(server, 'should_exit', True), thread.join(30))
    return server


if __name__ == '__main__':
    people = FakePublik()
    backup, auth = Backup(people), serve(fake_auth())
    os.environ['BIOEZ_CLOUD_HISTORY_URL'] = serve(backup.app).address
    os.environ['BIOEZ_NEON_AUTH_BASE_URL'] = auth.address
    os.environ['PUBLIK_APP_TOKEN'] = 'pat_pretend'
    from web import publik
    from web.seal import Seal
    from web.server import create_web_app
    publik.ORIGIN = serve(people.app).address
    from web.sessions import Sessions
    port = int(os.environ.get('PORT', '4310'))
    page = f'http://127.0.0.1:{port}/bioez'
    from web.trial import Trial

    class FreeModel(FakeProvider):
        def __init__(self, config, key, transport=None):
            super().__init__(config, key)

    trial = Trial({'TRIAL_API_KEY': 'pretend', 'TRIAL_CHAT_MODELS': 'pretend/chat:free', 'TRIAL_IMAGE_MODELS': 'pretend/eyes:free', 'TRIAL_USES': os.environ.get('TRIAL_USES')}, FreeModel) if os.environ.get('TRIAL_USES') else None
    uvicorn.run(create_web_app(page, Path(__file__).resolve().parents[2] / 'dist-web', Sessions(FakeProvider), trial=trial, seal=Seal('practice ' * 5)), host='127.0.0.1', port=port, log_level='warning')
