"""BioEZ in a browser: serves the app's own screens and gives each signed-in browser its own backend."""
from __future__ import annotations

import asyncio
import base64
import collections
import hashlib
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlencode, urlparse

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware

from bioez import cloud_history
from bioez.providers import ProviderError, close_shared_client

from . import accounts, publik
from .sessions import Busy, Sessions, SignedOut
from .trial import BUSY, Trial

BASE = '/bioez'
API = BASE + '/api/'
BACKEND = API + 'backend'
# Exactly what the screens use. Switching accounts and health checks stay inside the server.
ALLOWED = re.compile(r'^/(?:config(?:/(?:vision(?:/test)?|models|test))?|credentials|references/resolve|protein/structure|conversations(?:/[^/]+(?:/(?:rewind|suggest))?)?|chat|study/.+|tutor/.+|mastery(?:/.+)?)$')
# What someone may use before signing in: chats, diagrams and quizzes that need no AI. Everything else asks them to sign in.
GUEST = re.compile(r'^(?:(?:GET|POST|PATCH|DELETE) /conversations(?:/[^/]+(?:/rewind)?)?|POST /(?:chat|protein/structure|references/resolve)|GET /(?:config|study/.+|tutor/.+)|(?:GET|POST|DELETE) /mastery(?:/.+)?)$')
MAX_BODY = 24 * 1024 * 1024
COOKIE_DAYS = 90
OPENROUTER = 'https://openrouter.ai/api/v1'
TRY_AGAIN = 'BioEZ could not reach your account. Try again in a minute.'
_DATA_IMAGE_URL = re.compile(r'^data:(image/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)$')


def _normalize_trial_messages(raw_messages, system):
    """Validate and convert OpenAI-style multimodal messages into Provider.stream format."""
    if not isinstance(raw_messages, list) or not 1 <= len(raw_messages) <= 32:
        raise HTTPException(400, 'That request could not be read.')
    if system is not None and (not isinstance(system, str) or len(system) > 200_000):
        raise HTTPException(400, 'That request could not be read.')
    sys_parts = [system] if system else []
    normalized = []
    for item in raw_messages:
        if not isinstance(item, dict):
            raise HTTPException(400, 'That request could not be read.')
        role = item.get('role')
        if role not in ('system', 'user', 'assistant'):
            raise HTTPException(400, 'That request could not be read.')
        content = item.get('content')
        if role == 'system':
            if isinstance(content, str) and content:
                sys_parts.append(content)
            elif isinstance(content, list):
                sys_parts.extend(str(p.get('text') or '') for p in content if isinstance(p, dict) and p.get('type') == 'text' and p.get('text'))
            continue
        if isinstance(content, str):
            normalized.append({'role': role, 'content': content})
        elif isinstance(content, dict):
            text = str(content.get('text') or '')
            raw_images = content.get('images') or []
            if not isinstance(raw_images, list) or len(raw_images) > 8:
                raise HTTPException(400, 'Too many images attached.')
            images = []
            for img in raw_images:
                if not isinstance(img, dict):
                    raise HTTPException(400, 'That request could not be read.')
                mime = str(img.get('mime') or '').strip().lower()
                data = re.sub(r'\s+', '', str(img.get('data') or ''))
                if not mime.startswith('image/') or not data or not re.fullmatch(r'[A-Za-z0-9+/=]+', data):
                    raise HTTPException(400, 'Unsupported image attachment.')
                images.append({'mime': mime, 'data': data})
            normalized.append({'role': role, 'content': {'text': text, 'images': images} if images else text})
        elif isinstance(content, list):
            texts, images = [], []
            for part in content:
                if not isinstance(part, dict):
                    raise HTTPException(400, 'That request could not be read.')
                ptype = part.get('type')
                if ptype == 'text':
                    texts.append(str(part.get('text') or ''))
                elif ptype == 'image_url':
                    if len(images) >= 8:
                        raise HTTPException(400, 'Too many images attached.')
                    img_obj = part.get('image_url')
                    url = img_obj.get('url') if isinstance(img_obj, dict) else img_obj if isinstance(img_obj, str) else ''
                    match = _DATA_IMAGE_URL.fullmatch(url.strip()) if isinstance(url, str) else None
                    if not match:
                        raise HTTPException(400, 'Unsupported image attachment.')
                    images.append({'mime': match.group(1).lower(), 'data': re.sub(r'\s+', '', match.group(2))})
            text = '\n'.join(t for t in texts if t)
            normalized.append({'role': role, 'content': {'text': text, 'images': images} if images else text})
        else:
            raise HTTPException(400, 'That request could not be read.')
    if not normalized:
        raise HTTPException(400, 'That request could not be read.')
    merged_system = '\n\n'.join(p for p in sys_parts if p) if sys_parts else None
    return normalized, merged_system


class Limiter:
    """A small cap on sign-in attempts and emails, kept in memory (one server process)."""
    def __init__(self, count, seconds):
        self.count, self.seconds, self.seen = count, seconds, {}

    def check(self, *names):
        now = time.monotonic()
        if len(self.seen) > 5000:
            self.seen = {k: v for k, v in self.seen.items() if v and now - v[-1] < self.seconds}
        for name in names:
            times = self.seen.setdefault(name, collections.deque())
            while times and now - times[0] > self.seconds:
                times.popleft()
            if len(times) >= self.count:
                raise HTTPException(429, 'Too many attempts. Wait a few minutes, then try again.')
            times.append(now)


def encode(value) -> str:
    return base64.urlsafe_b64encode(json.dumps(value).encode()).decode()


def decode(value) -> dict:
    try:
        result = json.loads(base64.urlsafe_b64decode(value or ''))
        return result if isinstance(result, dict) else {}
    except ValueError:
        return {}


def create_web_app(public_url: str, files: Path, sessions: Sessions | None = None, auth_client=None, google_ready=True, trial: Trial | None = None, seal=None) -> FastAPI:
    if not cloud_history.ENDPOINT:
        raise RuntimeError('BIOEZ_CLOUD_HISTORY_URL is required: the web version keeps chats in the online backup only.')
    public_url = public_url.rstrip('/')
    origin = '{0.scheme}://{0.netloc}'.format(urlparse(public_url))
    secure = origin.startswith('https://')
    sessions = sessions or Sessions()
    auth = auth_client or accounts.new_client()
    limiter = Limiter(12, 300)
    publik_ready = bool(seal and publik.app_token().startswith('pat_'))

    @asynccontextmanager
    async def lifespan(_app):
        tidy = asyncio.create_task(sessions.tidy())
        yield
        tidy.cancel()
        await sessions.close()
        await auth.aclose()
        await close_shared_client()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(
        GZipMiddleware,
        minimum_size=1024,
        exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, 'application/x-ndjson', 'text/event-stream'),
    )
    app.state.sessions = sessions

    def keep(response, name, value, days=COOKIE_DAYS, seconds=None):
        response.set_cookie(name, value, max_age=seconds or days * 86400, path=BASE, secure=secure, httponly=True, samesite='lax')

    def forget(response, *names):
        for name in names:
            response.delete_cookie(name, path=BASE, secure=secure, httponly=True, samesite='lax')

    def publik_of(request):
        """The Publik sign-in of this browser, which only this server can read."""
        return seal.open('session', request.cookies.get('bioez_publik_session')) if publik_ready else {}

    def token_of(request):
        publik_key = publik_of(request).get('key')
        if publik_key:
            return publik_key
        token = request.cookies.get('bioez_session', '')
        return token if re.fullmatch(r'bzd_[A-Za-z0-9_-]{20,100}', token) else ''

    async def session_of(request):
        token = token_of(request)
        if not token:
            raise HTTPException(401, 'Sign in to continue.')
        try:
            session = await sessions.get(token)
            if token.startswith('pk_'):
                session.counter.count(sessions.http, publik_of(request))
            return session
        except SignedOut:
            raise HTTPException(401, 'Your session expired. Sign in again.') from None
        except Busy:
            raise HTTPException(503, 'BioEZ is full right now. Try again in a few minutes.') from None
        except httpx.HTTPError:
            raise HTTPException(503, TRY_AGAIN) from None

    def visitor(request):
        return 'from:' + (request.headers.get('x-forwarded-for', '').split(',')[0].strip() or (request.client.host if request.client else ''))

    async def body_of(request) -> dict:
        try:
            value = await request.json()
        except ValueError:
            value = None
        if not isinstance(value, dict):
            raise HTTPException(400, 'That request could not be read.')
        return value

    async def signed_in(response, identity):
        """Give this browser its own token, as a new computer would get."""
        token = await sessions.register(identity['token'])
        keep(response, 'bioez_session', token)
        if identity['had_publik']:
            forget(response, 'bioez_publik_session')
        keep(response, 'bioez_who', encode({k: identity[k] for k in ('method', 'name', 'email', 'key')}))
        return token

    def home(problem=''):
        return RedirectResponse(public_url + '/' + ('?' + urlencode({'signin': problem}) if problem else ''), 303)

    @app.middleware('http')
    async def guard(request: Request, call_next):
        # Another site can make a browser send its cookies, but it cannot add this header without permission it never gets.
        if request.method not in ('GET', 'HEAD') and request.headers.get('x-bioez') != '1':
            return JSONResponse({'detail': 'Refused.'}, 403)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        response.headers['X-Frame-Options'] = 'DENY'
        if secure:
            response.headers['Strict-Transport-Security'] = 'max-age=31536000'
        if request.url.path.startswith(API) and 'no-store' not in response.headers.get('Cache-Control', ''):
            response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get(BASE + '/healthz')
    async def health():
        return {'ok': True}

    def signed_out_account(request, **more):
        if not trial:
            return JSONResponse({'method': None, 'google_ready': google_ready, 'publik_ready': publik_ready, **more})
        guest = trial.guest(request.cookies.get('bioez_trial'))
        started = sessions.name('guest:' + guest.name) in sessions.open_sessions
        response = JSONResponse({'method': None, 'google_ready': google_ready, 'publik_ready': publik_ready, 'trial': {'left': trial.left(guest), 'started': started}, **more})
        keep(response, 'bioez_trial', trial.cookie(guest))
        return response

    @app.get(API + 'account')
    async def account(request: Request):
        if not token_of(request):
            return signed_out_account(request)
        try:
            session = await session_of(request)
        except HTTPException as exc:
            if exc.status_code != 401:
                raise
            response = signed_out_account(request, expired=True)
            forget(response, 'bioez_session', 'bioez_publik_session', 'bioez_who')
            return response
        who, profile = decode(request.cookies.get('bioez_who')), session.profile
        method = 'publik' if session.token.startswith('pk_') else 'google' if who.get('method') == 'google' else 'email'
        return {'method': method, 'account_key': who.get('key', ''), 'google_ready': google_ready, 'publik_ready': publik_ready,
                'profile_complete': bool(profile), 'name': (profile or {}).get('name') or who.get('name'), 'email': who.get('email')}

    @app.post(API + 'sign-in')
    async def sign_in(request: Request):
        details = await body_of(request)
        limiter.check(visitor(request), 'email:' + str(details.get('email', '')).strip().lower()[:254])
        try:
            identity = await accounts.email_sign_in(auth, details.get('email'), details.get('password'), details.get('mode') == 'signup')
            response = JSONResponse({'ok': True})
            await signed_in(response, {**identity, 'had_publik': 'bioez_publik_session' in request.cookies})
            return response
        except accounts.SignInError as exc:
            return {'ok': False, 'message': str(exc), 'code': exc.code}
        except httpx.HTTPError:
            return {'ok': False, 'message': TRY_AGAIN}

    @app.post(API + 'reset-password')
    @app.post(API + 'verify-email')
    async def send_email(request: Request):
        details = await body_of(request)
        limiter.check(visitor(request), 'email:' + str(details.get('email', '')).strip().lower()[:254])
        send = accounts.reset_password if request.url.path.endswith('reset-password') else accounts.resend_confirmation
        try:
            return {'ok': True, 'message': await send(auth, details.get('email'))}
        except accounts.SignInError as exc:
            return {'ok': False, 'message': str(exc)}
        except httpx.HTTPError:
            return {'ok': False, 'message': TRY_AGAIN}

    @app.get(API + 'google')
    async def google(request: Request):
        try:
            limiter.check(visitor(request))
            url, challenge = await accounts.start_google(auth, public_url + '/api/google/finish')
        except HTTPException as exc:
            return home(exc.detail)
        except accounts.SignInError as exc:
            return home(str(exc))
        except httpx.HTTPError:
            return home(TRY_AGAIN)
        response = RedirectResponse(url, 303)
        keep(response, 'bioez_google', encode({'challenge': challenge}), seconds=600)
        return response

    @app.get(API + 'google/finish')
    async def google_finish(request: Request, neon_auth_session_verifier: str = ''):
        challenge = decode(request.cookies.get('bioez_google')).get('challenge')
        response = home()
        try:
            if not challenge or not neon_auth_session_verifier:
                raise accounts.SignInError('Google sign-in did not finish. Try again.')
            identity = await accounts.finish_google(auth, neon_auth_session_verifier, challenge, origin)
            await signed_in(response, {**identity, 'had_publik': 'bioez_publik_session' in request.cookies})
        except accounts.SignInError as exc:
            response = home(str(exc))
        except httpx.HTTPError:
            response = home(TRY_AGAIN)
        forget(response, 'bioez_google')
        return response

    @app.post(API + 'publik/start')
    async def publik_start(request: Request):
        """The address of Publik's own sign-in frame. The key it belongs to stays encrypted in a cookie."""
        if not publik_ready:
            return {'ok': False, 'message': 'Publik sign-in is not set up here yet. Use Google or your email address instead.'}
        limiter.check(visitor(request))
        try:
            pending = seal.open('publik', request.cookies.get('bioez_publik'))
            found = await publik.wallet(sessions.http, pending['key']) if pending else None
            if not found:
                pending = await publik.install(sessions.http)
                found = await publik.wallet(sessions.http, pending['key'])
            claimed = bool(found) and found['claim_state'] == 'claimed'
            url = None if claimed or not found else publik.frame_url(found)
            if not claimed and not url:
                raise publik.PublikError(publik.UNREACHABLE)
        except (publik.PublikError, httpx.HTTPError):
            return {'ok': False, 'message': publik.UNREACHABLE}
        response = JSONResponse({'ok': True, 'url': url})
        keep(response, 'bioez_publik', seal.close('publik', pending), seconds=3600)
        return response

    @app.post(API + 'publik/finish')
    async def publik_finish(request: Request):
        pending = seal.open('publik', request.cookies.get('bioez_publik')) if publik_ready else {}
        try:
            found = await publik.wallet(sessions.http, pending['key']) if pending else None
        except (publik.PublikError, httpx.HTTPError):
            return {'ok': False, 'message': publik.UNREACHABLE}
        if not found or found['claim_state'] != 'claimed':
            return {'ok': False, 'code': 'CANCELLED', 'message': 'Publik sign-in did not finish. Try again.'}
        response = JSONResponse({'ok': True})
        forget(response, 'bioez_publik', 'bioez_session')
        keep(response, 'bioez_publik_session', seal.close('session', pending))
        keep(response, 'bioez_who', encode({'method': 'publik', 'name': publik.handle_of(found), 'email': None, 'key': publik.subject(found, pending['key'])}))
        return response

    async def publik_session(request):
        session = await session_of(request)
        if not session.token.startswith('pk_'):
            raise HTTPException(400, 'Sign in with Publik first.')
        return session

    @app.get(API + 'publik/status')
    async def publik_status(request: Request):
        session = await session_of(request)
        mine = session.token.startswith('pk_')
        status = {'base_url': publik.AI_URL, 'choice': 'publik' if mine else 'own_key', 'signed_in': mine, 'used_percent': None, 'plan': None}
        if mine:
            try:
                status.update(publik.usage(await publik.wallet(sessions.http, session.token) or {}))
            except (publik.PublikError, httpx.HTTPError):
                pass
        return status

    @app.post(API + 'publik/plan')
    async def publik_plan(request: Request):
        session = await publik_session(request)
        try:
            url = publik.frame_url(await publik.wallet(sessions.http, session.token) or {}, plans=True)
        except (publik.PublikError, httpx.HTTPError):
            url = None
        if not url:
            raise HTTPException(503, publik.UNREACHABLE)
        return {'url': url}

    @app.post(API + 'publik/use')
    async def publik_use(request: Request):
        session = await publik_session(request)
        await session.ensure_ready()
        await session.match_service()
        return (await session.client.get('/config')).json()

    @app.post(API + 'sign-out')
    async def sign_out(request: Request):
        token = token_of(request)
        if token:
            session = sessions.open_sessions.get(sessions.name(token))
            if session:
                if session.app.state.busy:
                    raise HTTPException(409, 'Finish the current answer before signing out.')
                if not await session.flush():
                    raise HTTPException(503, 'Your latest changes are still being saved. Try again in a moment.')
                await sessions.drop(token)
            try:
                await sessions.backup('DELETE', 'session', token)
            except httpx.HTTPError:
                pass
        response = JSONResponse({'ok': True})
        forget(response, 'bioez_session', 'bioez_publik_session', 'bioez_who')
        return response

    @app.get(API + 'profile')
    async def profile_get(request: Request):
        return (await session_of(request)).profile

    @app.put(API + 'profile')
    async def profile_put(request: Request):
        session, value = await session_of(request), await body_of(request)
        year, this_year = value.get('birth_year'), time.gmtime().tm_year
        if not isinstance(year, int) or not 1900 <= year <= this_year:
            return {'ok': False, 'message': f'Enter a valid 4-digit birth year (1900–{this_year}).'}
        if this_year - year < 13:
            return {'ok': False, 'blocked': True, 'message': 'BioEZ is for ages 13 and older. Nothing has been saved.'}
        # The backup service checks the rest and keeps only the fields it knows.
        try:
            saved = await sessions.backup('PUT', 'profile', session.token, json=value)
            if saved.status_code == 400:
                return {'ok': False, 'message': 'Fill in every required field, then try again.'}
            saved.raise_for_status()
            current = await sessions.backup('GET', 'profile', session.token)
            current.raise_for_status()
        except httpx.HTTPError:
            return {'ok': False, 'message': 'Your profile could not be saved. Try again in a minute.'}
        session.profile = current.json()
        await session.start_backup(wait=True)
        await session.match_service()
        return {'ok': True}

    @app.post(API + 'delete-chats')
    async def delete_chats(request: Request):
        session = await session_of(request)
        await session.ensure_ready()
        if session.app.state.busy:
            raise HTTPException(409, 'Finish the current answer first.')
        try:
            (await sessions.backup('DELETE', 'chats', session.token)).raise_for_status()
        except httpx.HTTPError:
            raise HTTPException(503, 'Your chats could not be deleted. Try again.') from None
        for chat in (await session.client.get('/conversations')).json():
            await session.client.delete('/conversations/' + chat['id'])
        return {'ok': True}

    @app.post(API + 'delete-account')
    async def delete_account(request: Request):
        session = await session_of(request)
        if (await body_of(request)).get('confirm') != 'DELETE':
            return JSONResponse({'ok': False, 'message': 'Type DELETE to confirm account deletion.'})
        if session.app.state.busy:
            raise HTTPException(409, 'Finish the current answer first.')
        # Stop saving first, so nothing is sent while the online copy is being deleted.
        await session.stop_backup()
        try:
            (await sessions.backup('DELETE', 'account', session.token)).raise_for_status()
        except httpx.HTTPError:
            await session.start_backup()
            return JSONResponse({'ok': False, 'message': 'Your account data could not be deleted. Try again.'})
        await sessions.drop(session.token)
        response = JSONResponse({'ok': True})
        forget(response, 'bioez_session', 'bioez_publik_session', 'bioez_who')
        return response

    @app.get(API + 'openrouter')
    async def openrouter(request: Request):
        await session_of(request)
        verifier, state = secrets.token_urlsafe(48), secrets.token_urlsafe(16)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        callback = public_url + '/api/openrouter/finish?' + urlencode({'state': state})
        response = RedirectResponse('https://openrouter.ai/auth?' + urlencode({'callback_url': callback, 'code_challenge': challenge, 'code_challenge_method': 'S256'}), 303)
        keep(response, 'bioez_openrouter', encode({'verifier': verifier, 'state': state}), seconds=600)
        return response

    @app.get(API + 'openrouter/finish')
    async def openrouter_finish(request: Request, code: str = '', state: str = ''):
        started, outcome = decode(request.cookies.get('bioez_openrouter')), 'failed'
        if code and started.get('state') and secrets.compare_digest(str(started['state']).encode(), state.encode()):
            session = await session_of(request)
            try:
                answer = await auth.post(OPENROUTER + '/auth/keys', json={'code': code, 'code_verifier': started.get('verifier'), 'code_challenge_method': 'S256'})
                key = answer.json().get('key') if answer.status_code == 200 else None
                if isinstance(key, str) and key:
                    saved = await session.client.put('/config', json={'provider': 'compatible', 'endpoint': OPENROUTER, 'model': 'auto', 'api_key': key})
                    outcome = 'connected' if saved.status_code == 200 else 'choose-model'
            except (httpx.HTTPError, ValueError, AttributeError):
                pass
        response = RedirectResponse(public_url + '/?' + urlencode({'openrouter': outcome}), 303)
        forget(response, 'bioez_openrouter')
        return response

    @app.get(API + 'trial/status')
    async def trial_status(request: Request):
        if not trial:
            return {'available': False}
        guest = trial.guest(request.headers.get('x-trial-token'))
        return {'available': True, 'left': trial.left(guest), 'uses': trial.uses, 'day': guest.day, 'token': trial.cookie(guest)}

    @app.post(API + 'trial/complete')
    async def trial_complete(request: Request):
        if not trial:
            raise HTTPException(404, 'Not found.')
        length = request.headers.get('content-length', '')
        if length.isdigit() and int(length) > MAX_BODY:
            raise HTTPException(413, 'These images are too large to send together. Attach fewer, or smaller ones.')
        details = await body_of(request)
        messages, system = _normalize_trial_messages(details.get('messages'), details.get('system'))
        guest = trial.guest(request.headers.get('x-trial-token'))
        if guest.asking:
            raise HTTPException(409, 'An answer is already being generated.')
        address = visitor(request)
        refusal = trial.refusal(guest, address)
        if refusal:
            return JSONResponse(
                {'detail': refusal, 'left': trial.left(guest), 'day': guest.day, 'token': trial.cookie(guest)},
                status_code=402,
            )
        trial.begin(guest)

        async def generate():
            try:
                async for chunk in trial.stream(guest, messages, system):
                    yield json.dumps({'delta': chunk}) + '\n'
            except ProviderError as exc:
                trial.finish(guest, '')
                yield json.dumps({'error': str(exc), 'left': trial.left(guest), 'day': guest.day, 'token': trial.cookie(guest)}) + '\n'
            except Exception:
                trial.finish(guest, '')
                yield json.dumps({'error': BUSY, 'left': trial.left(guest), 'day': guest.day, 'token': trial.cookie(guest)}) + '\n'
            else:
                trial.finish(guest, address)
                yield json.dumps({'done': True, 'left': trial.left(guest), 'day': guest.day, 'token': trial.cookie(guest)}) + '\n'
            finally:
                if guest.asking:
                    trial.finish(guest, '')

        return StreamingResponse(
            generate(),
            media_type='application/x-ndjson',
            headers={'Cache-Control': 'no-store, no-transform', 'X-Accel-Buffering': 'no'},
        )

    @app.api_route(API + '{rest:path}', methods=['GET', 'POST', 'PUT', 'PATCH', 'DELETE'])
    async def unknown(rest: str):
        raise HTTPException(404, 'Not found.')

    @app.get(BASE)
    async def slash():
        return RedirectResponse(public_url + '/', 308)

    @app.get('/')
    async def root():
        return RedirectResponse(public_url + '/', 307)

    files = files.resolve()

    @app.get(BASE + '/{path:path}')
    async def static(path: str):
        target = (files / path).resolve()
        if path and target.is_relative_to(files) and target.is_file():
            hashed = path.startswith('assets/')
            return FileResponse(target, headers={'Cache-Control': 'public, max-age=31536000, immutable' if hashed else 'public, max-age=3600'})
        if '.' in path.rsplit('/', 1)[-1]:
            raise HTTPException(404, 'Not found.')
        return FileResponse(files / 'web.html', headers={'Cache-Control': 'no-cache'})

    async def backend(scope, receive, send):
        """Pass a request to this browser's own backend as it is, so answers stream word by word."""
        request = Request(scope)
        path = scope['path'][len(BACKEND):]
        try:
            if scope['method'] != 'GET':
                if request.headers.get('x-bioez') != '1':
                    raise HTTPException(403, 'Refused.')
                length = request.headers.get('content-length', '0' if scope['method'] == 'DELETE' else '')
                if not length.isdigit():
                    raise HTTPException(411, 'That request could not be read.')
                if int(length) > MAX_BODY:
                    raise HTTPException(413, 'These images are too large to send together. Attach fewer, or smaller ones.')
            if '..' in path or not ALLOWED.match(path):
                raise HTTPException(404, 'Not found.')
            guest = None if token_of(request) or not trial else trial.guest(request.cookies.get('bioez_trial'))
            asking = guest and path == '/chat'
            if guest:
                if not GUEST.match(scope['method'] + ' ' + path):
                    raise HTTPException(403, 'Sign in and connect your own AI service to use this.')
                if asking and guest.asking:
                    raise HTTPException(409, 'An answer is already being generated.')
                refusal = asking and trial.refusal(guest, visitor(request))
                if refusal:
                    raise HTTPException(402, refusal)
                if asking:
                    trial.begin(guest)
                try:
                    session = await sessions.guest(trial, guest)
                except BaseException as exc:
                    if asking:
                        trial.finish(guest, '')
                    if isinstance(exc, Busy):
                        raise HTTPException(503, 'BioEZ is full right now. Try again in a few minutes.') from None
                    raise
            else:
                session = await session_of(request)
                await session.ensure_ready()
        except HTTPException as exc:
            await JSONResponse({'detail': exc.detail}, exc.status_code, {'Cache-Control': 'no-store'})(scope, receive, send)
            return
        kept = [(k, v) for k, v in scope['headers'] if k in (b'content-type', b'content-length', b'accept')]
        inner = {**scope, 'path': path, 'raw_path': path.encode(), 'root_path': '', 'state': {}, 'headers': [*kept, (b'host', b'bioez'), (b'authorization', b'Bearer ' + session.secret.encode())]}

        async def reply(message):
            if message['type'] == 'http.response.start':
                # x-accel-buffering and no-transform ask proxies to pass each word on at once.
                message = {**message, 'headers': [*message.get('headers', []), (b'cache-control', b'no-store, no-transform'), (b'x-accel-buffering', b'no'), (b'x-content-type-options', b'nosniff')]}
            elif asking and guest.asking and not message.get('more_body'):
                trial.finish(guest, visitor(request))  # before the last byte, so the next question sees the new count
            await send(message)
        session.active += 1
        try:
            await session.app(inner, receive, reply)
        finally:
            session.active -= 1
            if asking and guest.asking:
                trial.finish(guest, visitor(request))
            session.used = time.monotonic()

    inner_app = app.build_middleware_stack

    def with_backend():
        stack = inner_app()

        async def entry(scope, receive, send):
            if scope['type'] == 'http' and scope['path'].startswith(BACKEND + '/'):
                return await backend(scope, receive, send)
            return await stack(scope, receive, send)
        return entry
    app.build_middleware_stack = with_backend
    return app


def main():
    import uvicorn
    port = int(os.environ.get('PORT', '10000'))
    public_url = os.environ.get('BIOEZ_WEB_URL') or f'http://127.0.0.1:{port}{BASE}'
    files = Path(os.environ.get('BIOEZ_WEB_FILES') or Path(__file__).resolve().parents[1] / 'dist-web')
    secret, seal = os.environ.get('BIOEZ_WEB_SECRET', ''), None
    if secret:  # Publik sign-in needs it; without it the button is not shown
        from .seal import Seal
        seal = Seal(secret)
    # One process: sessions are kept in memory. No access log: addresses can contain search words.
    uvicorn.run(create_web_app(public_url, files, google_ready=os.environ.get('BIOEZ_WEB_GOOGLE') == '1', trial=Trial.from_environment(), seal=seal), host=os.environ.get('HOST', '0.0.0.0'), port=port, log_level='warning', access_log=False, timeout_graceful_shutdown=25)


if __name__ == '__main__':
    main()
