import asyncio
import base64
import gzip
import io
import json
import os
import re
from uuid import UUID

import httpx
from fastapi import HTTPException
from PIL import Image
from .storage import Store

# The cloud history service (cloud/history) URL, from the environment; empty means chats stay on this computer.
ENDPOINT = (os.environ.get('BIOEZ_CLOUD_HISTORY_URL', '').strip().rstrip('/') + '/') if os.environ.get('BIOEZ_CLOUD_HISTORY_URL', '').strip() else ''
FIELDS = 'id,title,updated,pinned,archived,named'
MAX_IMAGE_EDGE = 1600
WEBP_QUALITY = 85
BASE_BACKOFF = 3.0
MAX_BACKOFF = 60.0
PUBLIK_SUBJECT_RE = re.compile(r'^publik-[a-f0-9]{32}$')


def _account_folder_name(subject: str) -> str:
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


class CloudHistory:
    """Account-local working copy with a persistent queue, backoff, ETag caching, and WebP-only cloud uploads."""
    def __init__(self, directory, subject, token):
        folder = directory / 'accounts' / _account_folder_name(subject)
        folder.mkdir(parents=True, exist_ok=True)
        self.store = Store(folder)
        self.client = httpx.AsyncClient(
            headers={'Authorization': 'Bearer ' + token, 'Cache-Control': 'no-store'},
            timeout=45,
            follow_redirects=False,
        )
        self.etags = {}
        self.db = self.store.db
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS sync_queue(id TEXT PRIMARY KEY, op TEXT, revision INTEGER);
          CREATE TRIGGER IF NOT EXISTS queue_chat_update AFTER UPDATE ON conversations BEGIN
            INSERT INTO sync_queue VALUES(NEW.id,'put',1) ON CONFLICT(id) DO UPDATE SET op='put',revision=revision+1;
          END;
          CREATE TRIGGER IF NOT EXISTS queue_chat_delete AFTER DELETE ON conversations BEGIN
            INSERT INTO sync_queue VALUES(OLD.id,'delete',1) ON CONFLICT(id) DO UPDATE SET op='delete',revision=revision+1;
          END;
        """)
        self.worker = asyncio.create_task(self.sync())

    async def close(self):
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)
        await self.client.aclose()
        self.db.close()

    async def sync(self):
        delay = BASE_BACKOFF
        while True:
            failed_response = None
            failed = False
            for cid, op, revision in self.db.execute('SELECT * FROM sync_queue').fetchall():
                try:
                    params = {'id': cid}
                    if op == 'delete':
                        response = await self.client.delete(ENDPOINT, params=params)
                        self.etags.pop(cid, None)
                    else:
                        row = self.db.execute('SELECT ' + FIELDS + ' FROM conversations WHERE id=?', (cid,)).fetchone()
                        if not row:
                            with self.db:
                                self.db.execute('DELETE FROM sync_queue WHERE id=? AND revision=?', (cid, revision))
                            continue
                        chat = dict(zip(FIELDS.split(','), row))
                        messages = _compress_images(self.store.messages(cid))
                        response = await self.client.put(ENDPOINT, params=params, json={'conversation': chat, 'messages': messages})
                    if response.status_code == 429 or response.status_code >= 500:
                        failed_response = response
                        failed = True
                        break
                    response.raise_for_status()
                    etag = response.headers.get('ETag')
                    if etag:
                        self.etags[cid] = etag
                    with self.db:
                        self.db.execute('DELETE FROM sync_queue WHERE id=? AND revision=?', (cid, revision))
                except httpx.HTTPError:
                    failed = True
                    break
            delay = _retry_delay(failed_response, delay) if failed else BASE_BACKOFF
            await asyncio.sleep(delay)

    async def listing(self):
        try:
            response = await self.client.get(ENDPOINT)
            response.raise_for_status()
            items = {item['id']:item for item in response.json()}
        except httpx.HTTPError:
            return self.store.conversations()
        local = {item['id']:item for item in self.store.conversations()}
        for cid, op in self.db.execute('SELECT id,op FROM sync_queue'):
            if op=='delete':
                items.pop(cid,None)
            elif cid in local:
                items[cid]=local[cid]
        return sorted(items.values(), key=lambda item:item['updated'],reverse=True)

    async def hydrate(self,cid):
        if self.db.execute('SELECT 1 FROM sync_queue WHERE id=?',(cid,)).fetchone():
            return
        headers = {'If-None-Match': self.etags[cid]} if cid in self.etags else {}
        try:
            response=await self.client.get(ENDPOINT,params={'id':cid},headers=headers)
            if response.status_code==304 and self.store.exists(cid):
                return
            if response.status_code==404:
                raise HTTPException(404,'Conversation not found.')
            response.raise_for_status()
        except httpx.HTTPError:
            if self.store.exists(cid):
                return
            raise HTTPException(503,'Sign in again or reconnect to restore this conversation.')
        etag = response.headers.get('ETag')
        if etag:
            self.etags[cid] = etag
        archive=json.loads(gzip.decompress(response.content))
        chat=archive['conversation']
        if chat['id']!=cid:
            raise HTTPException(502,'Backup identity mismatch.')
        if self.db.execute('SELECT 1 FROM sync_queue WHERE id=?',(cid,)).fetchone():
            return
        with self.db:
            self.db.execute('DELETE FROM message_search WHERE conversation_id=?',(cid,))
            self.db.execute('DELETE FROM messages WHERE conversation_id=?',(cid,))
            self.db.execute('INSERT OR REPLACE INTO conversations ('+FIELDS+') VALUES (?,?,?,?,?,?)',tuple(chat[k] for k in FIELDS.split(',')))
            for m in archive['messages']:
                self.db.execute('INSERT INTO messages VALUES (?,?,?,?,?,?,?)',(m['id'],cid,m['role'],json.dumps(m['content']),chat['updated'],m.get('response_style'),json.dumps(m['follow_ups']) if m.get('follow_ups') else None))
                self.db.execute('INSERT INTO message_search VALUES (?,?,?)',(m['id'],cid,self.store.searchable(m['content'])))
