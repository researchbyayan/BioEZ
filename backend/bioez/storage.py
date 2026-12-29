import json
import os
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone

class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(directory / 'bioez.sqlite3')
        journal_mode = self.db.execute('PRAGMA journal_mode=WAL').fetchone()
        self.db.execute('PRAGMA synchronous=NORMAL' if journal_mode and str(journal_mode[0]).lower() == 'wal' else 'PRAGMA synchronous=FULL')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id);
        ''')
        with self.db:
            if 'pinned' not in {row[1] for row in self.db.execute('PRAGMA table_info(conversations)')}:
                self.db.execute('ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0')
            if 'archived' not in {row[1] for row in self.db.execute('PRAGMA table_info(conversations)')}:
                self.db.execute('ALTER TABLE conversations ADD COLUMN archived INTEGER NOT NULL DEFAULT 0')
            if 'named' not in {row[1] for row in self.db.execute('PRAGMA table_info(conversations)')}:
                # 1 once the learner renames a chat; automatic titles never replace their name.
                self.db.execute('ALTER TABLE conversations ADD COLUMN named INTEGER NOT NULL DEFAULT 0')
            if 'response_style' not in {row[1] for row in self.db.execute('PRAGMA table_info(messages)')}:
                self.db.execute('ALTER TABLE messages ADD COLUMN response_style TEXT')
            if 'follow_ups' not in {row[1] for row in self.db.execute('PRAGMA table_info(messages)')}:
                self.db.execute('ALTER TABLE messages ADD COLUMN follow_ups TEXT')
            self.db.execute('CREATE TABLE IF NOT EXISTS message_search (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, text TEXT NOT NULL)')
            self.db.execute('CREATE INDEX IF NOT EXISTS message_search_conversation ON message_search(conversation_id)')
            for mid,cid,content in self.db.execute('SELECT id,conversation_id,content FROM messages WHERE id NOT IN (SELECT id FROM message_search)'):
                self.db.execute('INSERT INTO message_search VALUES (?,?,?)',(mid,cid,self.searchable(json.loads(content))))
            self._has_fts = self._init_fts()
        from .tutor import ensure_tutor_schema
        from .study import ensure_study_schema
        from .mastery import ensure_mastery_schema
        ensure_tutor_schema(self.db)
        ensure_study_schema(self.db)
        ensure_mastery_schema(self.db)
    @staticmethod
    def searchable(content):
        if isinstance(content,str):
            return content
        if isinstance(content,list):
            return '\n'.join(Store.searchable(item) for item in content)
        if isinstance(content,dict):
            # Index biology and prose, never SVG markup or image base64.
            return '\n'.join(Store.searchable(value) for key,value in content.items() if key in {'text','label','smiles','caption','question','reagents','conditions','steps','reactants','products'})
        return ''
    def config(self, slot=1):
        row = self.db.execute('SELECT value FROM settings WHERE id=?', (slot,)).fetchone()
        return json.loads(row[0]) if row else None
    def save_config(self, config, slot=1):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (slot,json.dumps(config)))
    def create(self, title):
        cid = str(uuid4())
        with self.db:
            self.db.execute('INSERT INTO conversations (id,title,updated) VALUES (?,?,?)', (cid, title[:80], self.now()))
        return cid
    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()
    def exists(self, cid):
        return self.db.execute('SELECT 1 FROM conversations WHERE id=?', (cid,)).fetchone() is not None
    def add(self, cid, role, content, response_style=None, follow_ups=None):
        mid = str(uuid4())
        with self.db:
            self.db.execute('INSERT INTO messages (id,conversation_id,role,content,created,response_style,follow_ups) VALUES (?,?,?,?,?,?,?)', (mid, cid, role, json.dumps(content), self.now(),response_style,json.dumps(follow_ups) if follow_ups else None))
            self.db.execute('INSERT INTO message_search VALUES (?,?,?)',(mid,cid,self.searchable(content)))
            self.db.execute('UPDATE conversations SET updated=? WHERE id=?', (self.now(), cid))
        return mid
    def messages(self, cid):
        def style(value):
            return 'balanced' if value == 'mechanism' else value
        return [dict(id=r[0], role=r[1], content=json.loads(r[2]),**({'response_style':style(r[3])} if r[3] else {}),**({'follow_ups':json.loads(r[4])} if r[4] else {})) for r in self.db.execute('SELECT id,role,content,response_style,follow_ups FROM messages WHERE conversation_id=? ORDER BY rowid', (cid,))]
    def conversations(self):
        return [dict(id=r[0],title=r[1],updated=r[2],pinned=bool(r[3]),archived=bool(r[4])) for r in self.db.execute('SELECT id,title,updated,pinned,archived FROM conversations ORDER BY pinned DESC,updated DESC')]
    def update_conversation(self, cid, title, pinned, archived=None):
        with self.db:
            self.db.execute('UPDATE conversations SET named=1 WHERE id=? AND title!=?', (cid, title))
            self.db.execute('UPDATE conversations SET title=?,pinned=? WHERE id=?', (title, int(pinned), cid))
            if archived is not None:
                self.db.execute('UPDATE conversations SET archived=? WHERE id=?',(int(archived),cid))
    def auto_title(self, cid, title):
        """Set a generated title unless the learner has renamed the chat."""
        with self.db:
            self.db.execute('UPDATE conversations SET title=? WHERE id=? AND named=0', (title[:80], cid))
    def renamed(self, cid):
        """True once the learner has given the chat their own name."""
        row=self.db.execute('SELECT named FROM conversations WHERE id=?', (cid,)).fetchone()
        return bool(row and row[0])
    def questions(self, cid):
        return self.db.execute('SELECT COUNT(*) FROM messages WHERE conversation_id=? AND role=?', (cid,'user')).fetchone()[0]
    def _init_fts(self) -> bool:
        """Create and auto-backfill the FTS5 trigram index on message_search."""
        try:
            existed = self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='messages_fts'").fetchone() is not None
            self.db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, content='message_search', content_rowid='rowid', tokenize='trigram')")
            self.db.execute('''
                CREATE TRIGGER IF NOT EXISTS message_search_ai AFTER INSERT ON message_search BEGIN
                    INSERT INTO messages_fts(rowid, text) VALUES (new.rowid, new.text);
                END
            ''')
            self.db.execute('''
                CREATE TRIGGER IF NOT EXISTS message_search_ad AFTER DELETE ON message_search BEGIN
                    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
                END
            ''')
            self.db.execute('''
                CREATE TRIGGER IF NOT EXISTS message_search_au AFTER UPDATE ON message_search BEGIN
                    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
                    INSERT INTO messages_fts(rowid, text) VALUES (new.rowid, new.text);
                END
            ''')
            if not existed:
                self.db.execute("INSERT INTO messages_fts(messages_fts) VALUES('rebuild')")
            return True
        except sqlite3.Error:
            return False

    def search(self, query):
        needle = query.casefold()
        snippets = {}
        used_fts = False
        if self._has_fts and len(needle) >= 3 and query.lower() == needle:
            try:
                escaped = query.replace('"', '""')
                for cid, text in self.db.execute(
                    'SELECT ms.conversation_id, ms.text FROM messages_fts f JOIN message_search ms ON ms.rowid = f.rowid WHERE messages_fts MATCH ? ORDER BY ms.rowid',
                    (f'"{escaped}"',),
                ):
                    if cid in snippets:
                        continue
                    position = text.casefold().find(needle)
                    if position >= 0:
                        start = max(0, position - 55)
                        snippets[cid] = ('…' if start else '') + text[start:start + 180] + ('…' if len(text) > start + 180 else '')
                used_fts = True
            except sqlite3.Error:
                snippets.clear()
        if used_fts and query.isascii() and len(snippets) <= 500:
            if snippets:
                marks = ','.join('?' for _ in snippets)
                rows = self.db.execute(
                    f'SELECT id,title,updated,pinned,archived FROM conversations WHERE id IN ({marks}) OR instr(lower(title), ?)>0 ORDER BY pinned DESC,updated DESC LIMIT 50',
                    (*snippets.keys(), needle),
                )
            else:
                rows = self.db.execute(
                    'SELECT id,title,updated,pinned,archived FROM conversations WHERE instr(lower(title), ?)>0 ORDER BY pinned DESC,updated DESC LIMIT 50',
                    (needle,),
                )
            return [
                dict(id=r[0], title=r[1], updated=r[2], pinned=bool(r[3]), archived=bool(r[4]), snippet=snippets.get(r[0]) or r[1])
                for r in rows
            ]
        results = []
        for chat in self.conversations():
            if used_fts:
                snippet = snippets.get(chat['id'])
            else:
                snippet = None
                for (text,) in self.db.execute('SELECT text FROM message_search WHERE conversation_id=?', (chat['id'],)):
                    position = text.casefold().find(needle)
                    if position >= 0:
                        start = max(0, position - 55)
                        snippet = ('…' if start else '') + text[start:start + 180] + ('…' if len(text) > start + 180 else '')
                        break
            if needle in chat['title'].casefold() or snippet is not None:
                results.append({**chat, 'snippet': snippet or chat['title']})
            if len(results) >= 50:
                break
        return results
    def rewind_to(self, cid, message_id):
        """Remove a question and everything after it, so Retry and Edit continue the same chat."""
        history=self.messages(cid)
        index=next((i for i,message in enumerate(history) if message['id']==message_id and message['role']=='user'),None)
        if index is None:
            raise ValueError('That question was not found in this conversation.')
        with self.db:
            for message in history[index:]:
                self.db.execute('DELETE FROM message_search WHERE id=?',(message['id'],))
                self.db.execute('DELETE FROM messages WHERE id=?',(message['id'],))
    def delete(self, cid):
        with self.db:
            self.db.execute('DELETE FROM message_search WHERE conversation_id=?', (cid,))
            self.db.execute('DELETE FROM messages WHERE conversation_id=?', (cid,))
            self.db.execute('DELETE FROM conversations WHERE id=?', (cid,))
            if self._has_fts:
                try:
                    # Merge tombstones so PRAGMA secure_delete=ON zeroes deleted text in FTS segments without VACUUM.
                    self.db.execute("INSERT INTO messages_fts(messages_fts) VALUES('optimize')")
                except sqlite3.Error:
                    pass
        try:
            self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        except sqlite3.Error:
            pass

CLAIMED_SLOT = 4

def move_services(source, source_vault, target, target_vault):
    """Hand the AI service and keys saved before accounts had their own to the first account that signs in."""
    for name in source_vault.names() if hasattr(source_vault, 'names') else []:
        secret = source_vault.get(name)
        if secret and not target_vault.get(name):
            target_vault.set(name, secret)
        source_vault.delete(name)
    with source.db:
        for slot in (1, 2, 3):
            value = source.config(slot)
            if value is not None:
                if target.config(slot) is None:
                    target.save_config(value, slot)
                source.db.execute('DELETE FROM settings WHERE id=?', (slot,))

def move_history(source, target):
    """Hand the chats and study data saved before accounts were separate to one account, once.

    The first account to open BioEZ after the update gets them. Rows are copied and counted before the
    originals are removed, so an interruption leaves the originals in place and the next start finishes.
    """
    if source.config(CLAIMED_SLOT):
        return
    tables = [row[0] for row in source.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='settings' AND name!='messages_fts' AND name NOT LIKE 'messages_fts_%'")]
    known = {row[0] for row in target.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    tables = [table for table in tables if table in known]
    with target.db:
        for table in tables:
            columns = ','.join(row[1] for row in source.db.execute(f'PRAGMA table_info({table})'))
            marks = ','.join('?' for _ in columns.split(','))
            for row in source.db.execute(f'SELECT {columns} FROM {table} ORDER BY rowid'):
                target.db.execute(f'INSERT OR IGNORE INTO {table} ({columns}) VALUES ({marks})', row)
    for table in tables:
        moved = {row[0] for row in target.db.execute(f'SELECT id FROM {table}')}
        if any(row[0] not in moved for row in source.db.execute(f'SELECT id FROM {table}')):
            raise RuntimeError('Saved chats could not be moved to this account. They were left where they are.')
    with source.db:
        for table in tables:
            source.db.execute(f'DELETE FROM {table}')
        source.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (CLAIMED_SLOT, json.dumps({'claimed': True})))

class Credentials:
    """API keys in a private file in BioEZ's data folder, readable only by this user account.

    The operating-system keychain is deliberately not used: on unsigned builds macOS asked for a
    keychain password that need not match the login password. Keys never enter SQLite or chats.
    """
    def __init__(self, directory=None):
        self.session = {}
        self.warning = ''
        self.path = Path(directory) / 'credentials.json' if directory else None
        # Evaluation runs use an isolated profile but may reuse the keys the app already saved.
        if not getattr(sys, 'frozen', False) and os.environ.get('BIOEZ_CREDENTIALS_FILE'):
            self.path = Path(os.environ['BIOEZ_CREDENTIALS_FILE'])
        if os.environ.get('BIOEZ_SESSION_ONLY') == '1':
            self.path = None
            self.warning = 'Session-only credentials are enabled. API keys will not be saved on this device.'
        elif not self.path:
            self.warning = 'No data folder is available. API keys will be kept for this session only.'
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf8'))
            return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(data, dict) else {}
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            self.warning = 'Saved API keys could not be read. Re-enter your key.'
            return {}
    def _save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name('.credentials.json.tmp')
        # Created with owner-only permissions before any key is written, then swapped in atomically.
        handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(handle, 'w', encoding='utf8') as file:
                json.dump(data, file)
                file.flush()
                os.fsync(file.fileno())
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        os.chmod(temporary, 0o600)
        os.replace(temporary, self.path)
    def names(self):
        return sorted({*self.session, *(self._load() if self.path else {})})
    def get(self, account):
        if account in self.session:
            return self.session[account]
        if self.path:
            secret = self._load().get(account)
            if secret:
                return self.session.setdefault(account, secret)
        return None
    def set(self, account, secret):
        self.session[account] = secret
        if not self.path:
            return
        try:
            data = self._load()
            data[account] = secret
            self._save(data)
        except OSError:
            self.warning = 'This API key could not be saved on this device. It is kept for this session only.'
    def delete(self, account):
        self.session.pop(account, None)
        if not self.path:
            return
        data = self._load()
        if account in data:
            del data[account]
            try:
                self._save(data)
            except OSError as exc:
                raise RuntimeError('The saved API key could not be deleted. Check BioEZ’s data folder permissions.') from exc
