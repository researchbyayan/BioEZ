"""One running copy of BioEZ's backend per signed-in browser.

A browser is treated as one more computer of the account: it has its own token from the backup service, works
from a temporary local copy, and everything it saves goes to the account's online backup. Copies are found by
that token alone, never by an account name the browser sends, so one person can never open another's.
"""
from __future__ import annotations

import asyncio
import hashlib
import secrets
import shutil
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import httpx

from bioez import cloud_history
from bioez.app import create_app
from bioez.providers import Provider
from bioez.storage import Credentials

from . import publik
from .net import PublicOnlyTransport
from .trial import CONFIG, MAX_GUESTS

BACKUP_POLICY = '2026-12-23'  # the first policy that describes the online copy; the same date as the desktop app
IDLE_SECONDS = 20 * 60
MAX_SESSIONS = 25
FLUSH_SECONDS = 12


class SignedOut(Exception):
    pass


class Busy(Exception):
    pass


class MemoryKeys(Credentials):
    """Keys stay in memory here; the online backup holds the encrypted copy."""
    def __init__(self, directory=None):
        super().__init__(None)
        self.warning = ''


def web_provider(config, key):
    return Provider(config, key, transport=PublicOnlyTransport())


class Session:
    def __init__(self, token, provider_factory=web_provider):
        self.token = token
        self.directory = Path(tempfile.mkdtemp(prefix='bioez-web-'))
        self.secret, self.subject = secrets.token_hex(32), str(uuid4())
        if token.startswith('pk_'):  # tells the backend this is a Publik account, whose key never goes into the backup
            self.subject = 'publik-' + hashlib.sha256(token.encode()).hexdigest()[:32]
        self.counter = publik.Counter()
        self.app = create_app(self.directory, self.secret, MemoryKeys(), provider_factory)
        self.first_store = self.app.state.store  # from before the account's own one opens
        self.used, self.active, self.profile, self.backing_up = time.monotonic(), 0, None, False
        self._service_matched = False
        self._ready_lock = asyncio.Lock()
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://bioez', timeout=None,
                                        headers={'Authorization': 'Bearer ' + self.secret})

    async def open(self, profile):
        self.profile = profile
        await self.start_backup(wait=False)
        if not self.backing_up:
            (await self.client.post('/history/session', json={'subject': self.subject, 'token': ''})).raise_for_status()
            await self.match_service()

    async def ensure_ready(self):
        """Wait for initial cloud settings/keys sync once before backend requests, without stalling /api/account."""
        if not self.backing_up and self._service_matched:
            return
        async with self._ready_lock:
            if self.backing_up and self.cloud and not self.cloud.first_pull.is_set():
                try:
                    # Saved keys and the chosen service arrive with the first download; without it the app would ask for a key again.
                    await asyncio.wait_for(self.cloud.first_pull.wait(), 8)
                except asyncio.TimeoutError:
                    pass
            if not self._service_matched:
                await self.match_service()

    async def match_service(self):
        """Someone signed in with Publik uses Publik's AI; their chosen Publik model is kept."""
        if not self.token.startswith('pk_'):
            self._service_matched = True
            return
        now = (await self.client.get('/config')).json().get('config') or {}
        model = now['model'] if now.get('endpoint') == publik.AI_URL else publik.MODEL
        (await self.client.put('/config', json={'provider': 'compatible', 'endpoint': publik.AI_URL, 'model': model, 'api_key': self.token})).raise_for_status()
        self._service_matched = True

    async def start_backup(self, wait: bool = True):
        if self.backing_up or (self.profile or {}).get('consent_version', '') < BACKUP_POLICY:
            return
        (await self.client.post('/history/session', json={'subject': self.subject, 'token': self.token})).raise_for_status()
        self.backing_up = True
        if wait:
            try:
                # Saved keys and the chosen service arrive with the first download; without it the app would ask for a key again.
                await asyncio.wait_for(self.cloud.first_pull.wait(), 8)
            except asyncio.TimeoutError:
                pass

    async def stop_backup(self):
        (await self.client.post('/history/session', json={'subject': self.subject, 'token': ''})).raise_for_status()
        self.backing_up = False

    @property
    def cloud(self):
        return self.app.state.cloud

    def unsaved(self) -> int:
        cloud = self.cloud
        if not cloud or cloud.signed_out:
            return 0
        # Anything the backup refused (too large) stays queued for good, so it is not waited for.
        waiting = [(row[0], row[2]) for row in cloud.db.execute('SELECT id,op,revision FROM sync_queue')]
        waiting += list(cloud.db.execute('SELECT kind,id,revision FROM item_queue'))
        return sum(tuple(row) not in cloud.refused for row in waiting) + cloud.db.execute('SELECT COUNT(*) FROM key_queue').fetchone()[0]

    async def flush(self, limit=FLUSH_SECONDS) -> bool:
        until = time.monotonic() + limit
        while self.unsaved():
            if time.monotonic() > until:
                return False
            self.cloud.wake.set()
            await asyncio.sleep(0.1)
        return True

    async def close(self):
        bg_tasks = list(getattr(self.app.state, 'background_tasks', ()))
        for bg in bg_tasks:
            bg.cancel()
        if bg_tasks:
            await asyncio.gather(*bg_tasks, return_exceptions=True)
        if self.cloud:
            await self.cloud.close()
        await self.client.aclose()
        for store in (self.app.state.store, self.first_store):
            try:
                store.db.close()
            except Exception:
                pass
        shutil.rmtree(self.directory, ignore_errors=True)


class Sessions:
    def __init__(self, provider_factory=web_provider):
        self.open_sessions: dict[str, Session] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.provider_factory = provider_factory
        self.http = httpx.AsyncClient(timeout=httpx.Timeout(20, connect=6), follow_redirects=False)

    @staticmethod
    def name(token):
        return hashlib.sha256(token.encode()).hexdigest()

    async def backup(self, method, path, token, **options):
        return await self.http.request(method, cloud_history.ENDPOINT + path, headers={'Authorization': 'Bearer ' + token, 'Cache-Control': 'no-store'}, **options)

    async def register(self, token) -> str:
        """Swap a 15-minute sign-in token for this browser's own token."""
        response = await self.backup('POST', 'session', token)
        response.raise_for_status()
        return response.json()['token']

    async def get(self, token) -> Session:
        name = self.name(token)
        async with self.locks.setdefault(name, asyncio.Lock()):
            session = self.open_sessions.get(name)
            if session is None:
                response = await self.backup('GET', 'profile', token)
                if response.status_code == 401:
                    self.locks.pop(name, None)
                    raise SignedOut
                if response.status_code not in (200, 404):
                    raise httpx.HTTPStatusError('backup', request=response.request, response=response)
                await self.make_room()
                session = Session(token, self.provider_factory)
                try:
                    await session.open(response.json() if response.status_code == 200 else None)
                except BaseException:
                    await session.close()
                    raise
                self.open_sessions[name] = session
            if session.cloud and session.cloud.signed_out:
                await self.drop(token)
                raise SignedOut
            session.used = time.monotonic()
            return session

    async def guest(self, trial, person) -> Session:
        """A copy for someone trying BioEZ without an account. Nothing in it is saved online."""
        token = 'guest:' + person.name
        name = self.name(token)
        async with self.locks.setdefault(name, asyncio.Lock()):
            session = self.open_sessions.get(name)
            if session is None:
                guests = [item for item in self.open_sessions.values() if item.token.startswith('guest:')]
                if len(guests) >= MAX_GUESTS:
                    oldest = min(guests, key=lambda item: item.used)
                    if time.monotonic() - oldest.used < 60 or not await self._retire(oldest):
                        self.locks.pop(name, None)
                        raise Busy
                await self.make_room()
                session = Session(token, trial.provider_for(person))
                try:
                    await session.open(None)
                    (await session.client.put('/config', json=CONFIG)).raise_for_status()
                except BaseException:
                    await session.close()
                    raise
                self.open_sessions[name] = session
            session.used = time.monotonic()
            return session

    async def drop(self, token):
        name = self.name(token)
        session = self.open_sessions.pop(name, None)
        self.locks.pop(name, None)
        if session:
            await session.close()

    async def _retire(self, session) -> bool:
        """Close a copy nobody is using, once everything in it is saved online."""
        if session.active or session.app.state.busy or not await session.flush():
            return False
        if session.active or session.app.state.busy or session.unsaved():
            return False
        await self.drop(session.token)
        return True

    async def make_room(self):
        if len(self.open_sessions) < MAX_SESSIONS:
            return
        for session in sorted(self.open_sessions.values(), key=lambda item: item.used):
            if time.monotonic() - session.used > 60 and await self._retire(session):
                return
        raise Busy

    async def tidy(self):
        while True:
            await asyncio.sleep(60)
            for session in list(self.open_sessions.values()):
                if time.monotonic() - session.used > IDLE_SECONDS:
                    try:
                        await self._retire(session)
                    except Exception:
                        pass  # tried again next minute

    async def close(self):
        sessions = list(self.open_sessions.values())
        await asyncio.gather(*(session.flush(20) for session in sessions), return_exceptions=True)
        await asyncio.gather(*(session.close() for session in sessions), return_exceptions=True)
        self.open_sessions.clear()
        await self.http.aclose()
