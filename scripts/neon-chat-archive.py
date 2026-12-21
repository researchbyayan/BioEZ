"""Operator backup and restore for a single BioEZ desktop history.

NEON_CLI selects an authenticated CLI. The Postgres client (node-postgres)
must be installed in the operator environment. Neither is shipped to users.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile

PROJECT = 'purple-salad-74275833'
BRANCH = 'production'
TABLE = 'bioez_backup.chat_index'
COLUMNS = 'id,title,updated,pinned,archived,named'


def cli(*args):
    return subprocess.run([os.environ.get('NEON_CLI', 'neon'), *args],
                          capture_output=True, check=True).stdout


def sql(query, values=()):
    # Pass the connection string through stdin, never argv or logs.
    program = """
const {Client}=require('pg');
(async()=>{
  const {connectionString,text,values}=JSON.parse(require('fs').readFileSync(0,'utf8'));
  const db=new Client({connectionString});
  await db.connect();
  try { const result=await db.query(text,values); process.stdout.write(JSON.stringify(result.rows)); }
  finally { await db.end(); }
})().catch(()=>{process.exitCode=1});
"""
    payload = dict(connectionString=cli('connection-string', BRANCH, '--project-id', PROJECT).decode().strip(),
                   text=query, values=values)
    result = subprocess.run(['node','-e',program],input=json.dumps(payload).encode(),capture_output=True,check=True)
    return json.loads(result.stdout)


def object_file(action, key, path):
    cli('buckets','object',action,'uploads/'+key,'--file',str(path),
        '--project-id',PROJECT,'--branch',BRANCH)


def archive(source, namespace):
    sql('CREATE SCHEMA IF NOT EXISTS bioez_backup')
    sql(f'CREATE TABLE IF NOT EXISTS {TABLE} (namespace text, id text, title text NOT NULL, updated text NOT NULL, pinned boolean NOT NULL, archived boolean NOT NULL, digest text NOT NULL, PRIMARY KEY(namespace,id))')
    with sqlite3.connect(source.resolve(strict=True).as_uri()+'?mode=ro',uri=True) as db, tempfile.TemporaryDirectory() as temp:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        for chat in db.execute(f'SELECT {COLUMNS} FROM conversations'):
            messages=[dict(m) for m in db.execute('SELECT id,conversation_id,role,content,created,response_style,follow_ups FROM messages WHERE conversation_id=? ORDER BY rowid',(chat['id'],))]
            data=json.dumps(dict(version=1,conversation=dict(chat),messages=messages),ensure_ascii=False,separators=(',',':')).encode()
            digest=hashlib.sha256(data).hexdigest()
            path=Path(temp)/'chat.gz'
            path.write_bytes(gzip.compress(data,compresslevel=9,mtime=0))
            object_file('put',f'chat-backups/{namespace}/{digest}.gz',path)
            sql(f"""INSERT INTO {TABLE} VALUES ($1,$2,$3,$4,$5,$6,$7)
                ON CONFLICT(namespace,id) DO UPDATE SET title=excluded.title,updated=excluded.updated,pinned=excluded.pinned,archived=excluded.archived,digest=excluded.digest
                WHERE {TABLE}.updated <= excluded.updated""",
                [namespace,chat['id'],chat['title'],chat['updated'],bool(chat['pinned']),bool(chat['archived']),digest])
            print('Backed up',chat['id'],path.stat().st_size,'bytes')


def restore(namespace,cid,output):
    rows=sql(f'SELECT digest FROM {TABLE} WHERE namespace=$1 AND id=$2',[namespace,cid])
    if not rows:
        raise ValueError('Unknown conversation')
    digest=rows[0]['digest']
    with tempfile.TemporaryDirectory() as temp:
        path=Path(temp)/'chat.gz'
        object_file('get',f'chat-backups/{namespace}/{digest}.gz',path)
        data=gzip.decompress(path.read_bytes())
        if hashlib.sha256(data).hexdigest()!=digest:
            raise ValueError('Backup checksum mismatch')
        with output.open('xb') as target:
            target.write(data)


if __name__=='__main__':
    from uuid import UUID
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('namespace',type=UUID)
    cmds=parser.add_subparsers(dest='action',required=True)
    cmds.add_parser('backup').add_argument('source',type=Path)
    cmds.add_parser('list')
    get=cmds.add_parser('restore')
    get.add_argument('chat_id')
    get.add_argument('output',type=Path)
    args=parser.parse_args()
    ns=str(args.namespace)
    if args.action=='backup':
        archive(args.source,ns)
    elif args.action=='list':
        print(json.dumps(sql(f'SELECT id,title,updated,pinned,archived FROM {TABLE} WHERE namespace=$1 ORDER BY updated DESC',[ns])))
    else:
        restore(ns,args.chat_id,args.output)
