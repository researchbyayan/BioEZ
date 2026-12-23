import asyncio
import base64
import gzip
import io
import json
import os
import re
import sqlite3
import time
from datetime import datetime
from uuid import UUID

import httpx
from fastapi import HTTPException
from PIL import Image

# The cloud backup service (cloud/history). The desktop app sets its address; empty means everything stays on this computer.
ENDPOINT = (os.environ.get('BIOEZ_CLOUD_HISTORY_URL', '').strip().rstrip('/') + '/') if os.environ.get('BIOEZ_CLOUD_HISTORY_URL', '').strip() else ''
FIELDS = 'id,title,updated,pinned,archived,named'
MAX_IMAGE_EDGE = 1600
WEBP_QUALITY = 85
BASE_BACKOFF = 3.0
MAX_BACKOFF = 300.0
# Changes made on another computer are fetched when BioEZ opens and then at most this often, and only while it is
# being used: checking on a timer would keep the database awake all day.
REFRESH_SECONDS = 600
STUDY_TABLES = ('flashcards', 'quizzes', 'quiz_results', 'tutor_sessions')
# Slots 1 and 2 of settings: the chosen AI service and image reader.
SETTING_IDS = (1, 2)
PUBLIK_SUBJECT_RE = re.compile(r'^publik-[a-f0-9]{32}$')


def account_folder_name(subject: str) -> str:
    if PUBLIK_SUBJECT_RE.match(subject or ''):
        return subject
    return str(UUID(subject))


def _to_webp_bytes(raw: bytes) -> bytes:
    with Image.open(io.BytesIO(raw)) as img:
        img.load()
        if max(img.size) > MAX_IMAGE_EDGE:
            img.thumbnail((MAX_IMAGE_EDGE, MAX_IMAGE_EDGE), Image.Resampling.LANCZOS)
        if img.mode not in ('RGB', 'RGBA'):
            img = img.convert('RGBA' if 'A' in img.mode else 'RGB')
        out = io.BytesIO()
        img.save(out, format='WEBP', quality=WEBP_QUALITY, method=4)
        return out.getvalue()


def _compress_images(value):
    """Ensure only compressed WebP images are uploaded to cloud history."""
    if isinstance(value, list):
        return [_compress_images(item) for item in value]
    if isinstance(value, dict):
        result = {}
        mime = value.get('mime') or value.get('media_type')
        data = value.get('data')
        if isinstance(mime, str) and mime.startswith('image/') and isinstance(data, str) and mime != 'image/webp':
            try:
                compressed = _to_webp_bytes(base64.b64decode(data))
                encoded = base64.b64encode(compressed).decode('ascii')
                for k, v in value.items():
                    if k in ('mime', 'media_type'):
                        result[k] = 'image/webp'
                    elif k == 'data':
                        result[k] = encoded
                    elif k == 'dataUrl' and isinstance(v, str) and v.startswith('data:image/'):
                        result[k] = 'data:image/webp;base64,' + encoded
                    else:
                        result[k] = _compress_images(v)
                return result
            except Exception:
                pass
        for k, v in value.items():
            if isinstance(v, str) and v.startswith('data:image/') and not v.startswith('data:image/webp;base64,') and ';base64,' in v:
                try:
                    raw = base64.b64decode(v.split(';base64,', 1)[1])
                    result[k] = 'data:image/webp;base64,' + base64.b64encode(_to_webp_bytes(raw)).decode('ascii')
                    continue
                except Exception:
                    pass
            result[k] = _compress_images(v)
        return result
    return value


def _retry_delay(response, current: float) -> float:
    retry_after = response.headers.get('Retry-After') if response is not None else None
    if retry_after:
        try:
            return min(MAX_BACKOFF, max(BASE_BACKOFF, float(retry_after)))
        except ValueError:
            pass
    return min(MAX_BACKOFF, max(BASE_BACKOFF, current * 2))


SCHEMA = """
  CREATE TABLE IF NOT EXISTS sync_queue(id TEXT PRIMARY KEY, op TEXT, revision INTEGER);
  CREATE TABLE IF NOT EXISTS item_queue(kind TEXT, id TEXT, revision INTEGER, PRIMARY KEY(kind,id));
  CREATE TABLE IF NOT EXISTS key_queue(name TEXT PRIMARY KEY, revision INTEGER);
  CREATE TABLE IF NOT EXISTS sync_state(id INTEGER PRIMARY KEY CHECK(id=1), applying INTEGER, cursor INTEGER, seeded INTEGER);
  INSERT OR IGNORE INTO sync_state VALUES(1,0,0,0);
  UPDATE sync_state SET applying=0;
  CREATE TRIGGER IF NOT EXISTS queue_chat_update AFTER UPDATE ON conversations BEGIN
    INSERT INTO sync_queue VALUES(NEW.id,'put',1) ON CONFLICT(id) DO UPDATE SET op='put',revision=revision+1;
  END;
  CREATE TRIGGER IF NOT EXISTS queue_chat_delete AFTER DELETE ON conversations BEGIN
    INSERT INTO sync_queue VALUES(OLD.id,'delete',1) ON CONFLICT(id) DO UPDATE SET op='delete',revision=revision+1;
  END;
"""


def _item_triggers():
    """Queue every change to study data and the chosen AI service, except changes that came from the cloud."""
    for table in (*STUDY_TABLES, 'settings'):
        for event, row in (('INSERT', 'NEW'), ('UPDATE', 'NEW'), ('DELETE', 'OLD')):
            only = f' AND {row}.id IN {SETTING_IDS}' if table == 'settings' else ''
            yield f"""CREATE TRIGGER IF NOT EXISTS queue_{table}_{event.lower()} AFTER {event} ON {table}
              WHEN (SELECT applying FROM sync_state)=0{only} BEGIN
                INSERT INTO item_queue VALUES('{table}',{row}.id,1) ON CONFLICT(kind,id) DO UPDATE SET revision=revision+1;
              END;"""


def _same_time(a, b):
    try:
        return abs((datetime.fromisoformat(a.replace('Z', '+00:00')) - datetime.fromisoformat(b.replace('Z', '+00:00'))).total_seconds()) < 0.002
    except (AttributeError, TypeError, ValueError):
        return False


class CloudHistory:
    """Backs up one account's chats, study data, chosen service and keys.

    The copy on this computer is always the one BioEZ works from. Changes wait in queues inside that copy, so
    nothing is lost while offline, and the worker sends them when it can.
    """
    def __init__(self, store, vault, token, sync_keys=True, mark_key=lambda name, present: None):
        self.store, self.vault, self.sync_keys, self.mark_key = store, vault, sync_keys, mark_key
        self.db = store.db
        self.client = httpx.AsyncClient(
            headers={'Authorization': 'Bearer ' + token, 'Cache-Control': 'no-store'},
            timeout=httpx.Timeout(45, connect=6),
            follow_redirects=False,
        )
        self.etags, self.refused = {}, set()
        self.remote = None  # the account's chats in the cloud, once fetched
        self.signed_out = False
        self.pulled_at = 0.0
        self.first_pull, self.wake = asyncio.Event(), asyncio.Event()
        self.db.executescript(SCHEMA + ''.join(_item_triggers()))
        self._seed()
        self.worker = asyncio.create_task(self.sync())

    def _seed(self):
        """Queue what this account already had before backup was switched on, once."""
        if self.db.execute('SELECT seeded FROM sync_state').fetchone()[0]:
            return
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO sync_queue SELECT id,'put',1 FROM conversations WHERE id IN (SELECT conversation_id FROM messages)")
            for table in STUDY_TABLES:
                self.db.execute(f"INSERT OR IGNORE INTO item_queue SELECT '{table}',id,1 FROM {table}")
            # Revision 0: only fills a gap. A service or key already in the account's backup wins.
            self.db.execute(f"INSERT OR IGNORE INTO item_queue SELECT 'settings',id,0 FROM settings WHERE id IN {SETTING_IDS}")
            for name in self._key_names():
                self.db.execute('INSERT OR IGNORE INTO key_queue VALUES (?,0)', (name,))
            self.db.execute('UPDATE sync_state SET seeded=1')

    def _key_names(self):
        return self.vault.names() if self.sync_keys and hasattr(self.vault, 'names') else []

    async def close(self):
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        await self.client.aclose()

    def key_changed(self, name):
        if self.sync_keys:
            with self.db:
                self.db.execute('INSERT INTO key_queue VALUES (?,1) ON CONFLICT(name) DO UPDATE SET revision=revision+1', (name,))

    async def sync(self):
        delay = BASE_BACKOFF
        while not self.signed_out:
            response = None
            try:
                # What is new elsewhere first, so an older copy here never replaces it without being seen.
                if not self.pulled_at:
                    await self._pull()
                await self._push_chats()
                await self._push_items()
                await self._push_keys()
                failed = False
            except httpx.HTTPStatusError as exc:
                response, failed = exc.response, True
                self.signed_out = response.status_code == 401
            except (httpx.HTTPError, sqlite3.Error, ValueError, KeyError, TypeError, OSError, RuntimeError):
                failed = True
            finally:
                self.first_pull.set()
            delay = _retry_delay(response, delay) if failed else BASE_BACKOFF
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), delay)
            except asyncio.TimeoutError:
                pass

    async def _send(self, method, path='', **options):
        response = await self.client.request(method, ENDPOINT + path, **options)
        response.raise_for_status()
        return response

    @staticmethod
    def _permanent(exc):
        return 400 <= exc.response.status_code < 500 and exc.response.status_code not in (401, 408, 429)

    async def _pull(self):
        self.remote = {item['id']: item for item in (await self._send('GET')).json()}
        while True:
            cursor = self.db.execute('SELECT cursor FROM sync_state').fetchone()[0]
            page = (await self._send('GET', 'items', params={'since': cursor})).json()
            self._apply_items(page['items'], page['cursor'])
            if not page['more']:
                break
        # A chat missing from the backup without having been deleted is sent again.
        with self.db:
            for (cid,) in self.db.execute('SELECT id FROM conversations WHERE id IN (SELECT conversation_id FROM messages)').fetchall():
                if cid not in self.remote:
                    self.db.execute("INSERT OR IGNORE INTO sync_queue VALUES (?,'put',1)", (cid,))
        if self.sync_keys:
            self._apply_keys((await self._send('GET', 'keys')).json())
        self.pulled_at = time.monotonic()

    def _apply_items(self, items, cursor):
        for item in items:
            if item['kind'] == 'deleted_chats':
                if self.store.exists(item['id']):
                    self.store.delete(item['id'])
                with self.db:
                    self.db.execute('DELETE FROM sync_queue WHERE id=?', (item['id'],))
                self.remote.pop(item['id'], None)
        with self.db:
            self.db.execute('UPDATE sync_state SET applying=1')
            for item in items:
                kind, item_id, data = item['kind'], item['id'], item['data']
                if kind not in (*STUDY_TABLES, 'settings') or self.db.execute('SELECT 1 FROM item_queue WHERE kind=? AND id=? AND revision>0', (kind, item_id)).fetchone():
                    continue
                self.db.execute('DELETE FROM item_queue WHERE kind=? AND id=?', (kind, item_id))
                if data is None:
                    self.db.execute(f'DELETE FROM {kind} WHERE id=?', (item_id,))
                    continue
                columns = [row[1] for row in self.db.execute(f'PRAGMA table_info({kind})') if row[1] in data]
                self.db.execute(f'INSERT OR REPLACE INTO {kind} ({",".join(columns)}) VALUES ({",".join("?" * len(columns))})', [data[c] for c in columns])
            self.db.execute('UPDATE sync_state SET applying=0, cursor=?', (cursor,))

    def _apply_keys(self, keys):
        waiting = {row[0] for row in self.db.execute('SELECT name FROM key_queue WHERE revision>0')}
        unsent = {row[0] for row in self.db.execute('SELECT name FROM key_queue')}
        for name, secret in keys.items():
            if name not in waiting:
                if self.vault.get(name) != secret:
                    self.vault.set(name, secret)
                self.mark_key(name, True)
                with self.db:
                    self.db.execute('DELETE FROM key_queue WHERE name=?', (name,))
        for name in self._key_names():
            # Removed on another computer. Publik's key is never in the cloud, so it is left alone.
            if name not in keys and name not in unsent and not (self.vault.get(name) or '').startswith('pk_'):
                self.vault.delete(name)
                self.mark_key(name, False)

    async def _push_chats(self):
        for cid, op, revision in self.db.execute('SELECT * FROM sync_queue').fetchall():
            if (cid, revision) in self.refused:
                continue
            try:
                if op == 'delete':
                    await self._send('DELETE', params={'id': cid})
                    self.etags.pop(cid, None)
                    if self.remote is not None:
                        self.remote.pop(cid, None)
                else:
                    row = self.db.execute('SELECT ' + FIELDS + ' FROM conversations WHERE id=?', (cid,)).fetchone()
                    if row:
                        chat = dict(zip(FIELDS.split(','), row))
                        messages = await asyncio.to_thread(_compress_images, self.store.messages(cid))
                        response = await self._send('PUT', params={'id': cid}, json={'conversation': chat, 'messages': messages})
                        if response.headers.get('ETag'):
                            self.etags[cid] = response.headers['ETag']
                            if self.remote is not None:
                                self.remote[cid] = {'id': cid, 'title': chat['title'], 'updated': chat['updated'], 'pinned': bool(chat['pinned']), 'archived': bool(chat['archived'])}
                        else:
                            self.pulled_at = 0.0  # another computer saved a newer version
            except httpx.HTTPStatusError as exc:
                if not self._permanent(exc):
                    raise
                # Too large or not accepted: keep it here and carry on with the others.
                self.refused.add((cid, revision))
                continue
            with self.db:
                self.db.execute('DELETE FROM sync_queue WHERE id=? AND revision=?', (cid, revision))

    async def _push_items(self):
        waiting = [row for row in self.db.execute('SELECT kind,id,revision FROM item_queue').fetchall() if row not in self.refused]
        while waiting:
            batch, waiting = waiting[:50], waiting[50:]
            items = []
            for kind, item_id, _ in batch:
                cursor = self.db.execute(f'SELECT * FROM {kind} WHERE id=?', (item_id,))
                row = cursor.fetchone()
                items.append({'kind': kind, 'id': str(item_id), 'data': dict(zip([c[0] for c in cursor.description], row)) if row else None})
            try:
                await self._send('PUT', 'items', json={'items': items})
            except httpx.HTTPStatusError as exc:
                if not self._permanent(exc):
                    raise
                self.refused.update(batch)
                continue
            with self.db:
                self.db.executemany('DELETE FROM item_queue WHERE kind=? AND id=? AND revision=?', batch)

    async def _push_keys(self):
        for name, revision in self.db.execute('SELECT * FROM key_queue').fetchall():
            secret = self.vault.get(name)
            if secret and not secret.startswith('pk_'):
                await self._send('PUT', 'keys', json={'name': name, 'secret': secret})
            elif not secret:
                await self._send('DELETE', 'keys', params={'name': name})
            with self.db:
                self.db.execute('DELETE FROM key_queue WHERE name=? AND revision=?', (name, revision))

    def forget(self, cid):
        """Delete a chat that is only in the backup."""
        with self.db:
            self.db.execute("INSERT INTO sync_queue VALUES(?,'delete',1) ON CONFLICT(id) DO UPDATE SET op='delete',revision=revision+1", (cid,))

    async def listing(self):
        if self.remote is None and not self.signed_out:
            try:
                await asyncio.wait_for(self.first_pull.wait(), 5)
            except asyncio.TimeoutError:
                pass
        elif self.pulled_at and time.monotonic() - self.pulled_at > REFRESH_SECONDS:
            self.pulled_at = 0.0
            self.wake.set()
        local = {item['id']: item for item in self.store.conversations()}
        if self.remote is None or self.signed_out:
            return list(local.values())
        items = dict(self.remote)
        for cid, op in self.db.execute('SELECT id,op FROM sync_queue'):
            if op == 'delete':
                items.pop(cid, None)
            elif cid in local:
                items[cid] = local[cid]
        # Not backed up yet, for example a chat without a message.
        for cid, item in local.items():
            items.setdefault(cid, item)
        return sorted(sorted(items.values(), key=lambda item: item['updated'], reverse=True), key=lambda item: not item['pinned'])

    async def hydrate(self, cid):
        """Bring a chat up to date from the cloud before it is opened."""
        if self.signed_out or self.db.execute('SELECT 1 FROM sync_queue WHERE id=?', (cid,)).fetchone():
            return
        known = (self.remote or {}).get(cid)
        saved = self.db.execute('SELECT updated FROM conversations WHERE id=?', (cid,)).fetchone()
        if saved and (self.remote is None or not known or _same_time(saved[0], known['updated'])):
            return
        try:
            response = await self.client.get(ENDPOINT, params={'id': cid}, headers={'If-None-Match': self.etags[cid]} if cid in self.etags and saved else {})
            if response.status_code == 304:
                return
            if response.status_code == 404 and not saved:
                raise HTTPException(404, 'Conversation not found.')
            response.raise_for_status()
        except httpx.HTTPError as exc:
            if saved:
                return
            raise HTTPException(503, 'This chat is in your online backup. Connect to the internet, then open it again.') from exc
        archive = json.loads(gzip.decompress(response.content))
        chat = archive['conversation']
        if chat['id'] != cid:
            raise HTTPException(502, 'Backup identity mismatch.')
        if self.db.execute('SELECT 1 FROM sync_queue WHERE id=?', (cid,)).fetchone():
            return
        if response.headers.get('ETag'):
            self.etags[cid] = response.headers['ETag']
        with self.db:
            self.db.execute('DELETE FROM message_search WHERE conversation_id=?', (cid,))
            self.db.execute('DELETE FROM messages WHERE conversation_id=?', (cid,))
            self.db.execute('INSERT OR REPLACE INTO conversations (' + FIELDS + ') VALUES (?,?,?,?,?,?)', tuple(chat[k] for k in FIELDS.split(',')))
            for m in archive['messages']:
                self.db.execute('INSERT INTO messages (id,conversation_id,role,content,created,response_style,follow_ups) VALUES (?,?,?,?,?,?,?)', (m['id'], cid, m['role'], json.dumps(m['content']), chat['updated'], m.get('response_style'), json.dumps(m['follow_ups']) if m.get('follow_ups') else None))
                self.db.execute('INSERT INTO message_search VALUES (?,?,?)', (m['id'], cid, self.store.searchable(m['content'])))
