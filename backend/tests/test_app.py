import os
import asyncio
import json
import pytest
from httpx import ASGITransport, AsyncClient
from bioez.app import create_app, MAX_REPAIRS
from bioez.models import ProviderConfig
from bioez.storage import Credentials,Store

class MemoryVault:
    warning='Session only for tests.'
    def __init__(self):self.values={}
    def get(self,account):return self.values.get(account)
    def set(self,account,key):self.values[account]=key
    def delete(self,account):self.values.pop(account,None)

class FakeProvider:
    calls=0
    def __init__(self,*args):pass
    async def stream(self,messages,system=None):
        type(self).last_system=system
        type(self).calls+=1
        text=json.dumps({'blocks':[{'type':'markdown','text':'An alcohol.'},{'type':'molecule','label':'Ethanol','smiles':'CCO','formula':'C2H6O'}]})
        yield text[:20];yield text[20:]

@pytest.fixture
async def client(tmp_path):
    FakeProvider.calls=0
    app=create_app(tmp_path,'test-token',MemoryVault(),FakeProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        client.app_instance=app
        yield client

async def configure(client):
    response=await client.put('/config',json={'provider':'openai','model':'test','api_key':'SECRET'})
    assert response.status_code==200
    assert 'SECRET' not in response.text

async def test_conversation_names_and_pins_persist(client,tmp_path):
    store=client.app_instance.state.store
    first=store.create('First')
    second=store.create('Second')
    response=await client.patch('/conversations/'+first,json={'title':'  Organic revision  ','pinned':True})
    assert response.status_code==200
    restored=Store(tmp_path)
    chats=restored.conversations()
    assert chats[0]['id']==first
    assert chats[0]['title']=='Organic revision'
    assert chats[0]['pinned'] is True
    assert chats[1]['id']==second
    assert (await client.patch('/conversations/'+first,json={'title':' ','pinned':False})).status_code==400
    assert (await client.patch('/conversations/missing',json={'title':'Name','pinned':False})).status_code==404

async def test_search_archive_restore_and_rewind(client,tmp_path):
    store=client.app_instance.state.store
    cid=store.create('Study notes')
    user=store.add(cid,'user',{'text':'Explain aspirin','images':[{'name':'image.png','mime':'image/png','data':'private-image-marker'}]})
    store.add(cid,'assistant',[{'id':'a','type':'markdown','text':'Acetylsalicylic acid is an ester.'},{'id':'b','type':'molecule','label':'Aspirin','smiles':'CC(=O)Oc1ccccc1C(=O)O','svg':'private-svg-marker'}])
    followup=store.add(cid,'user',{'text':'Compare its acidity','images':[]})
    original=store.messages(cid)
    found=(await client.get('/conversations/search',params={'q':'acetylsalicylic'})).json()
    assert found[0]['id']==cid and 'Acetylsalicylic' in found[0]['snippet']
    assert (await client.get('/conversations/search',params={'q':'private-image-marker'})).json()==[]
    assert (await client.get('/conversations/search',params={'q':'private-svg-marker'})).json()==[]
    assert (await client.get('/conversations/search',params={'q':'%'})).json()==[]
    assert (await client.patch('/conversations/'+cid,json={'title':'Study notes','pinned':True,'archived':True})).status_code==200
    assert (await client.get('/conversations/search',params={'q':'ester'})).json()[0]['archived'] is True
    assert (await client.patch('/conversations/'+cid,json={'title':'Study notes','pinned':True})).status_code==200
    assert store.conversations()[0]['archived'] is True
    assert (await client.post('/conversations/'+cid+'/rewind',json={'before_message_id':'missing'})).status_code==400
    assert (await client.post('/conversations/'+cid+'/rewind',json={'before_message_id':original[1]['id']})).status_code==400
    rewound=(await client.post('/conversations/'+cid+'/rewind',json={'before_message_id':followup})).json()
    # Retry and Edit continue the same chat: the question and later messages are removed in place.
    assert rewound['id']==cid and rewound['messages']==original[:2]
    assert store.messages(cid)==original[:2] and len(store.conversations())==1
    assert (await client.patch('/conversations/'+cid,json={'title':'Study notes','pinned':True,'archived':False})).status_code==200
    assert Store(tmp_path).conversations()[0]['archived'] is False

async def test_response_styles(client):
    await configure(client)
    assert (await client.post('/chat',json={'text':'Explain ethanol','response_style':'concise'})).status_code==200
    assert 'Quick answer mode' in FakeProvider.last_system
    # The step-by-step tutor style was removed.
    assert (await client.post('/chat',json={'text':'Explain ethanol','response_style':'tutor'})).status_code==422
    assert (await client.post('/chat',json={'text':'Explain ethanol','response_style':'concise'})).status_code==200
    assert 'short, not curt' in FakeProvider.last_system
    assert (await client.post('/chat',json={'text':'Hello','response_style':'unsupported'})).status_code==422

def test_existing_conversation_database_migrates(tmp_path):
    import sqlite3
    db=sqlite3.connect(tmp_path/'bioez.sqlite3')
    db.execute('CREATE TABLE conversations (id TEXT PRIMARY KEY,title TEXT NOT NULL,updated TEXT NOT NULL)')
    db.execute('INSERT INTO conversations VALUES (?,?,?)',('old','Existing chat','2026-01-01'))
    db.commit()
    db.close()
    store=Store(tmp_path)
    assert store.conversations()[0]['title']=='Existing chat'
    assert store.conversations()[0]['pinned'] is False
    assert store.create('New chat')

async def test_auth_and_missing_configuration(client):
    assert (await client.get('/health',headers={'Authorization':''})).status_code==401
    assert (await client.post('/chat',json={'text':'Draw ethanol and explain it'})).status_code==400

async def test_chat_restore_delete_and_no_plaintext_secret(client,tmp_path):
    await configure(client)
    response=await client.post('/chat',json={'text':'Draw ethanol and explain it'})
    events=[json.loads(line) for line in response.text.splitlines()]
    assert [e['type'] for e in events if e['type'] not in ('status','draft_delta')]==['start','block','block','done']
    assert ''.join(e['delta'] for e in events if e['type']=='draft_delta')=='An alcohol.'
    assert any(e.get('message')=='Validating structures and formatting…' for e in events)
    cid=events[0]['conversation_id']
    restored=(await client.get('/conversations/'+cid)).json()
    assert restored['messages'][1]['content'][1]['svg']
    assert len((await client.get('/conversations')).json())==1
    assert b'SECRET' not in (tmp_path/'bioez.sqlite3').read_bytes()
    assert (await client.delete('/conversations/'+cid)).status_code==200
    assert (await client.get('/conversations/'+cid)).status_code==404
    await client.delete('/credentials')
    assert not (await client.get('/config')).json()['has_key']

async def test_image_question_is_validated_sent_and_restored(tmp_path):
    seen=[]
    class ImageProvider(FakeProvider):
        async def stream(self,messages,system=None):
            seen.append(messages)
            async for chunk in super().stream(messages,system):yield chunk
    app=create_app(tmp_path,'token',MemoryVault(),ImageProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as image_client:
        await configure(image_client)
        payload={'text':'What molecule is shown?','images':[{'name':'question.png','mime':'image/png','data':'aGVsbG8='}]}
        response=await image_client.post('/chat',json=payload)
        assert response.status_code==200
        cid=json.loads(response.text.splitlines()[0])['conversation_id']
        content=(await image_client.get('/conversations/'+cid)).json()['messages'][0]['content']
        assert content=={**payload,"command":None}
        assert seen[0][-1]['content']=={**payload,"command":None}
        assert (await image_client.post('/chat',json={'text':'','images':[]})).status_code==422
        assert (await image_client.post('/chat',json={'text':'look','images':[{'name':'x','mime':'image/png','data':'not base64!'}]})).status_code==422

async def test_repair_rounds_then_explicit_error(client,tmp_path):
    class BrokenProvider(FakeProvider):
        calls=0
        async def stream(self,*args,**kwargs):
            type(self).calls+=1
            yield '{"blocks":[{"type":"markdown","text":"Valid text"},{"type":"molecule"}]}'
    client.app_instance.state.busy=False
    # Build a fresh app with the broken provider using the same local data store.
    app=create_app(tmp_path/'repair','test-token',MemoryVault(),BrokenProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as other:
        await configure(other)
        events=[json.loads(line) for line in (await other.post('/chat',json={'text':'Draw ethanol and explain it'})).text.splitlines()]
        blocks=[e['block'] for e in events if e['type']=='block']
        assert [b['type'] for b in blocks]==['markdown','error']
        assert BrokenProvider.calls==1+MAX_REPAIRS  # careful mode: up to MAX_REPAIRS repair rounds

@pytest.mark.parametrize('endpoint',['http://remote.example/v1','https://user:pass@example.com','https://example.com?key=secret'])
def test_endpoint_rejects_insecure_or_embedded_credentials(endpoint):
    with pytest.raises(ValueError):ProviderConfig(provider='compatible',model='test',endpoint=endpoint)

def test_saved_keys_live_in_a_private_file_and_survive_restart(tmp_path):
    import stat
    vault=Credentials(tmp_path);vault.set('openai:','SECRET')
    path=tmp_path/'credentials.json'
    if os.name != 'nt':
        assert stat.S_IMODE(path.stat().st_mode)==0o600  # Windows uses ACLs, not POSIX mode bits.
    assert Credentials(tmp_path).get('openai:')=='SECRET'
    vault.delete('openai:')
    assert Credentials(tmp_path).get('openai:') is None
    assert not (tmp_path/'bioez.sqlite3').exists() or b'SECRET' not in (tmp_path/'bioez.sqlite3').read_bytes()

def test_unreadable_key_file_falls_back_without_crashing(tmp_path):
    (tmp_path/'credentials.json').write_text('not json')
    vault=Credentials(tmp_path)
    assert vault.get('openai:') is None and vault.warning
    vault.set('openai:','SECRET')
    assert Credentials(tmp_path).get('openai:')=='SECRET'

def test_history_survives_store_restart(tmp_path):
    store=Store(tmp_path);cid=store.create('Example');store.add(cid,'user','Hello');store.db.close()
    restored=Store(tmp_path)
    assert restored.messages(cid)[0]['content']=='Hello'

async def test_cancellation_closes_provider_and_releases_busy_flag(tmp_path):
    cancelled=asyncio.Event()
    class SlowProvider:
        def __init__(self,*args):pass
        async def stream(self,*args,**kwargs):
            try:
                await asyncio.sleep(30)
                yield 'unused'
            finally:
                cancelled.set()
    app=create_app(tmp_path,'token',MemoryVault(),SlowProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        endpoint=next(route.endpoint for route in app.routes if route.path=='/chat')
        class Disconnected:
            async def is_disconnected(self):return True
        from bioez.models import ChatRequest
        response=await endpoint(ChatRequest(text='Explain ethanol'),Disconnected())
        stream=response.body_iterator
        assert json.loads(await anext(stream))['type']=='start'
        assert json.loads(await anext(stream))['type']=='status'
        with pytest.raises(StopAsyncIteration):await anext(stream)
        await asyncio.wait_for(cancelled.wait(),1)
        assert not app.state.busy
        cid=app.state.store.conversations()[0]['id']
        assert len(app.state.store.messages(cid))==1

async def test_busy_chat_rejected_without_saving_duplicate_user(client):
    await configure(client)
    client.app_instance.state.busy=True
    assert (await client.post('/chat',json={'text':'Draw ethanol and explain it'})).status_code==409
    assert (await client.get('/conversations')).json()==[]

async def test_provider_failure_becomes_restorable_error(tmp_path):
    from bioez.providers import ProviderError
    class FailedProvider:
        def __init__(self,*args):pass
        async def stream(self,*args,**kwargs):
            raise ProviderError('Provider returned HTTP 429.')
            yield ''
    app=create_app(tmp_path,'token',MemoryVault(),FailedProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        events=[json.loads(line) for line in (await client.post('/chat',json={'text':'Draw ethanol and explain it'})).text.splitlines()]
        block=next(e['block'] for e in events if e['type']=='block')
        assert block['type']=='error' and '429' in block['text']
        assert events[-1]['type']=='done'
        assert not app.state.busy

async def test_bad_repair_retains_original_valid_blocks(tmp_path):
    class RepairProvider:
        calls=0
        def __init__(self,*args):pass
        async def stream(self,*args,**kwargs):
            type(self).calls+=1
            if self.calls==1:
                yield '{"blocks":[{"type":"markdown","text":"Keep this explanation"},{"type":"molecule"}]}'
            else:
                yield 'malformed'
    app=create_app(tmp_path,'token',MemoryVault(),RepairProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        events=[json.loads(line) for line in (await client.post('/chat',json={'text':'Draw ethanol and explain it'})).text.splitlines()]
        blocks=[event['block'] for event in events if event['type']=='block']
        assert blocks[0]['text']=='Keep this explanation'
        assert blocks[1]['type']=='error'
        assert RepairProvider.calls==1+MAX_REPAIRS  # careful mode: up to MAX_REPAIRS repair rounds

def test_explicit_session_only_never_writes_keys(monkeypatch,tmp_path):
    monkeypatch.setenv('BIOEZ_SESSION_ONLY','1')
    vault=Credentials(tmp_path);vault.set('test','SECRET')
    assert vault.get('test')=='SECRET'
    assert vault.warning.startswith('Session-only')
    assert not (tmp_path/'credentials.json').exists()

async def test_plain_prose_survives_a_failed_format_repair(tmp_path):
    prose='Benzene has six carbon atoms in a planar ring. Its two Kekulé contributors describe one delocalized aromatic structure.'
    class ProseProvider:
        calls=0
        def __init__(self,*args):pass
        async def stream(self,*args,**kwargs):
            type(self).calls+=1
            yield prose
    app=create_app(tmp_path,'token',MemoryVault(),ProseProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        events=[json.loads(line) for line in (await client.post('/chat',json={'text':'Benzene, and resonating structures.'})).text.splitlines()]
        blocks=[event['block'] for event in events if event['type']=='block']
        assert blocks[0]['type']=='markdown' and blocks[0]['text']==prose
        assert blocks[1]['type']=='error' and 'diagrams' in blocks[1]['text']
        assert ProseProvider.calls==1+MAX_REPAIRS  # careful mode: up to MAX_REPAIRS repair rounds
        cid=events[0]['conversation_id']
        assert (await client.get('/conversations/'+cid)).json()['messages'][1]['content']==blocks

async def test_discovery_uses_supplied_or_existing_gemini_key_only(tmp_path):
    seen=[]
    class DiscoveryProvider:
        def __init__(self,config,key):seen.append((config,key))
        async def models(self):return [{'id':'text-model','label':'Text model'}]
    vault=MemoryVault()
    app=create_app(tmp_path,'token',vault,DiscoveryProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        assert (await client.post('/config/models',json={})).status_code==400
        response=await client.post('/config/models',json={'api_key':'NEW-SECRET'})
        assert response.json()=={'models':[{'id':'text-model','label':'Text model'}]}
        assert vault.values=={}
        vault.set('gemini:','SAVED-SECRET')
        assert (await client.post('/config/models',json={})).status_code==200
        assert seen[-1][1]=='SAVED-SECRET'
        assert 'SECRET' not in response.text
        assert (await client.post('/config/models',json={},headers={'Authorization':''})).status_code==401

async def test_connection_checks_real_answer_format(tmp_path):
    seen=[]
    class PlainTextProvider:
        def __init__(self,*args):pass
        async def stream(self,messages,**kwargs):
            seen.append(kwargs)
            yield 'Hello'
    vault=MemoryVault();vault.set('gemini:','SECRET')
    store=Store(tmp_path);store.save_config({'provider':'gemini','model':'test','endpoint':''})
    app=create_app(tmp_path,'token',vault,PlainTextProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        response=await client.post('/config/test')
        assert response.status_code==502
        assert 'did not produce a valid BioEZ answer' in response.text
        assert seen==[{}]

async def test_local_chat_and_model_discovery_need_no_credentials(tmp_path):
    class NoSecrets:
        def get(self,*args):raise AssertionError('Local mode must not access credentials')
        def set(self,*args):raise AssertionError('Local mode must not save credentials')
    class LocalProvider(FakeProvider):
        def __init__(self,config,key):assert key==''
        async def models(self):return [{'id':'local:small','label':'local:small'}]
    app=create_app(tmp_path,'token',NoSecrets(),LocalProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        result=await client.put('/config',json={'provider':'ollama','model':'local:small'})
        assert result.status_code==200
        assert result.json()['ready'] and not result.json()['has_key']
        assert result.json()['warning']==''
        assert (await client.post('/config/models',json={'provider':'ollama'})).json()['models'][0]['id']=='local:small'
        assert (await client.post('/config/test')).status_code==200
        response=await client.post('/chat',json={'text':'Draw ethanol and explain it'})
        assert response.status_code==200
        assert 'Ethanol' in response.text and '<svg' in response.text

@pytest.mark.parametrize('model,endpoint',[
    ('large:cloud',''),('local','https://ollama.com/v1'),('local','http://127.0.0.1:11434/v1/evil'),
])
def test_local_provider_refuses_cloud_models_and_remote_endpoints(model,endpoint):
    with pytest.raises(ValueError):ProviderConfig(provider='ollama',model=model,endpoint=endpoint)

@pytest.mark.parametrize('endpoint',['https://gateway.example/v1','http://192.168.1.1/v1',''])
def test_keyless_gateway_cannot_target_remote_endpoints(endpoint):
    with pytest.raises(ValueError):ProviderConfig(provider='compatible',model='local',endpoint=endpoint,auth_mode='none')

async def test_keyless_gateway_config_and_discovery_without_vault(tmp_path):
    class NoSecrets:
        def get(self,*args):raise AssertionError('Keyless gateway must not access credentials')
        def set(self,*args):raise AssertionError('Keyless gateway must not save credentials')
    class Gateway(FakeProvider):
        def __init__(self,config,key):assert key=='' and config['endpoint']=='http://localhost:4000/v1'
        async def models(self):return [{'id':'chem-local','label':'chem-local'}]
    app=create_app(tmp_path,'token',NoSecrets(),Gateway)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        config={'provider':'compatible','model':'chem-local','endpoint':'http://localhost:4000/v1','auth_mode':'none'}
        result=await client.put('/config',json=config)
        assert result.status_code==200 and result.json()['ready'] and not result.json()['has_key']
        request={k:v for k,v in config.items() if k!='model'}
        assert (await client.post('/config/models',json=request)).status_code==200
        assert (await client.post('/config/test')).status_code==200

async def test_health_checks_database_and_fails_without_exposing_errors(client):
    response=await client.get('/health')
    assert response.json()['checks']['database'] is True
    client.app_instance.state.store.db.close()
    response=await client.get('/health')
    assert response.status_code==503
    assert response.json()=={'ok':False,'checks':{'database':False}}
    assert 'sqlite' not in response.text.lower()

async def test_saved_key_badges_survive_restart_and_store_warning_clears(tmp_path):
    # Keys saved for several services earlier must show as saved after a restart,
    # not only the active service whose key was read this session.
    vault=MemoryVault();vault.warning=''
    vault.values={'gemini:':'G','openai:':'O'}
    store=Store(tmp_path);store.save_config({'provider':'openai','model':'test','endpoint':''})
    app=create_app(tmp_path,'test-token',vault,FakeProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        reads=[]
        original=vault.get
        vault.get=lambda name:(reads.append(name),original(name))[1]
        # Gemini's key was saved in an earlier session; BioEZ remembers that by name only.
        app.state.store.save_config(['gemini:'],3)
        state=(await client.get('/config')).json()
        assert state['saved_keys']['gemini'] and state['saved_keys']['openai'] and not state['saved_keys']['anthropic']
        # Only the active key is read: one Keychain access, so at most one macOS prompt.
        assert reads==['openai:']
        # A timed-out key read leaves a warning; the next successful read clears it.
        vault.warning='Saved keys could not be read in time. Enter your key for this session.'
        assert (await client.get('/config')).json()['warning']==''

async def test_valid_first_answer_survives_a_broken_style_retry(tmp_path):
    class StyleThenBroken:
        calls=0
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            type(self).calls+=1
            if type(self).calls==1:
                # Valid, but far too long for concise mode, which triggers a style repair.
                yield json.dumps({'blocks':[{'type':'markdown','text':'Ethanol is an alcohol. '*120},{'type':'molecule','label':'Ethanol','smiles':'CCO','formula':'C2H6O'}]})
            else:
                # Same number of valid blocks as the first answer, plus one broken block.
                yield json.dumps({'blocks':[{'type':'markdown','text':'Short.'},{'type':'molecule','name':'Water'},{'type':'molecule'}]})
    app=create_app(tmp_path,'test-token',MemoryVault(),StyleThenBroken)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        await configure(client)
        response=await client.post('/chat',json={'text':'Explain ethanol','response_style':'concise'})
        blocks=[json.loads(line)['block'] for line in response.text.splitlines() if json.loads(line)['type']=='block']
    assert StyleThenBroken.calls==2
    assert any(block['type']=='molecule' and block['label']=='Ethanol' for block in blocks)
    assert not any('Water' in json.dumps(block) for block in blocks)

async def test_learner_level_shapes_the_instructions(client):
    await configure(client)
    await client.post('/chat',json={'text':'Explain ethanol','level':'school'})
    assert 'high school' in FakeProvider.last_system and 'define each technical term' in FakeProvider.last_system
    await client.post('/chat',json={'text':'Explain ethanol','level':'graduate'})
    assert 'graduate / professional' in FakeProvider.last_system
    await client.post('/chat',json={'text':'Explain ethanol'})
    assert 'university biology' in FakeProvider.last_system and 'undergraduate tutor' not in FakeProvider.last_system
    assert (await client.post('/chat',json={'text':'Explain ethanol','level':'expert'})).status_code==422

def test_followups_prefer_model_suggestions_then_fill_from_drawings():
    from bioez.followups import suggest_followups
    blocks=[{'type':'molecule','name':'D-Glucose'}]
    assert suggest_followups(blocks,['Why is ATP needed','<script>bad</script>'])==['Why is ATP needed?','What role does D-Glucose play in cells?','How is D-Glucose synthesized or broken down?']
    assert suggest_followups([{'type':'markdown','text':'Hi'}],None)==[]

async def test_chat_returns_and_stores_followups(client):
    await configure(client)
    events=[json.loads(line) for line in (await client.post('/chat',json={'text':'Draw ethanol and explain it'})).text.splitlines()]
    done=[e for e in events if e['type']=='done'][0]
    assert done['follow_ups'] and all(q.endswith('?') for q in done['follow_ups'])
    assert all(e['block']['type']!='followups' for e in events if e['type']=='block')
    saved=(await client.get('/conversations/'+events[0]['conversation_id'])).json()['messages'][-1]
    assert saved['follow_ups']==done['follow_ups']


def test_versus_command_is_split_from_question():
    from bioez.styles import split_command
    assert split_command('/versus phenol vs ethanol acidity')==('versus','phenol vs ethanol acidity')
    assert split_command('/other thing')==(None,'/other thing')
    assert split_command('/spectra ethanol')==(None,'/spectra ethanol')


def test_all_slash_commands_are_known():
    from bioez.styles import split_command, COMMANDS
    assert set(COMMANDS)=={'versus','stepbystep','practice','calc'}
    assert split_command('/calc 2 g NaOH in 250 mL, molarity?')==('calc','2 g NaOH in 250 mL, molarity?')


async def test_each_slash_command_reaches_the_model_and_passes_checks(tmp_path):
    answers={
        'versus':{'blocks':[{'type':'markdown','text':'| Property | DNA | RNA |\n|---|---|---|\n| Sugar | Deoxyribose | Ribose |\n\nDNA is more stable because it lacks the 2\'-OH group.'}]},
        'stepbystep':{'blocks':[{'type':'markdown','text':'1. Molar mass of NaOH is 40.00 g/mol.\n2. $n = 10 / 40.00 = 0.25$ mol.\n\n**Answer:** 0.25 mol'}]},
        'practice':{'blocks':[{'type':'clarification','question':'Which organelle synthesises most cellular ATP?','options':['Mitochondrion','Ribosome','Golgi apparatus','Lysosome']}]},
        'calc':{'blocks':[{'type':'markdown','text':'1. $[H^+] = 0.01$ M\n2. pH $= -\\log 0.01 = 2.00$'}]},
    }
    class CommandProvider(FakeProvider):
        async def stream(self,messages,system=None):
            type(self).last_system=system
            command=next(name for name in answers if f'/{name}' in system)
            yield json.dumps(answers[command])
    questions={'versus':'DNA vs RNA','stepbystep':'how many moles are in 10 g of NaOH','practice':'ATP synthesis','calc':'pH of 0.01 M HCl'}
    app=create_app(tmp_path,'test-token',MemoryVault(),CommandProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        await configure(client)
        for name,question in questions.items():
            response=await client.post('/chat',json={'text':f'/{name} {question}','command':name,'response_style':'balanced'})
            assert response.status_code==200
            assert f'/{name}' in CommandProvider.last_system
            assert '"type": "error"' not in response.text and '"type":"error"' not in response.text, (name,response.text[-600:])


def test_split_table_rows_are_joined_and_commands_checked():
    from bioez.app import prepare_answer
    from bioez.styles import command_issue
    import json
    blocks,failed=prepare_answer(json.dumps({'blocks':[{'type':'markdown','text':'| A | B |'},{'type':'markdown','text':'|---|---|'},{'type':'markdown','text':'| 1 | 2 |'}]}))
    assert not failed and len(blocks)==1 and blocks[0]['text'].count('\n')==2
    assert command_issue('stepbystep',[{'type':'markdown','text':'1. M = 40\n5. Calculate the resulting number of moles.'}])
    assert command_issue('stepbystep',[{'type':'markdown','text':'1. M = 40\n\n**Answer:** 0.25 mol'}]) is None


def test_rank_prefers_strong_chat_models():
    from bioez.autopick import rank
    ids=['nvidia/nemotron-3.5-bolt-e4b','nvidia/nv-embedqa-e5-v5','z-ai/glm-5.3','nvidia/nemotron-3-ultra-550b-a55b','meta/llama-3.2-11b-vision-instruct','google/diffusiongemma-26b-a4b-it']
    ranked=rank(ids)
    assert ranked[0]=='nvidia/nemotron-3-ultra-550b-a55b' and ranked[1]=='z-ai/glm-5.3'
    assert 'nvidia/nv-embedqa-e5-v5' not in ranked and 'google/diffusiongemma-26b-a4b-it' not in ranked


def test_automatic_on_openrouter_tries_free_models_only():
    from bioez.autopick import free_only
    ids=['anthropic/claude-opus-4.7','nvidia/nemotron-3-ultra-550b-a55b','nvidia/nemotron-3-ultra-550b-a55b:free','~z-ai/glm-latest:free','z-ai/glm-5.3:free','openrouter/free']
    assert free_only(ids)==['nvidia/nemotron-3-ultra-550b-a55b:free','z-ai/glm-5.3:free','openrouter/free']


async def test_a_new_key_survives_when_no_model_answers(tmp_path):
    class Silent:
        def __init__(self,config,key):self.config=config
        async def models(self):return [{'id':'z-ai/glm-5.3:free'}]
        async def stream(self,messages,system=None):
            raise RuntimeError('busy')
            yield ''
    app=create_app(tmp_path,'token',provider_factory=Silent)
    body={'provider':'compatible','endpoint':'https://openrouter.ai/api/v1','model':'auto'}
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        first=await client.put('/config',json={**body,'api_key':'FIRST-KEY'})
        assert first.status_code==400 and first.json()['detail'].startswith('Your key is saved')
        assert (await client.get('/config')).json()['saved_keys']['openrouter'] is True
        second=await client.put('/config',json={**body,'api_key':'MISTYPED'})
        assert second.status_code==400 and not second.json()['detail'].startswith('Your key')
    assert 'FIRST-KEY' in (tmp_path/'credentials.json').read_text()


async def test_autopick_and_fallback_skip_silent_models(monkeypatch):
    import asyncio
    from bioez import autopick
    monkeypatch.setattr(autopick,'STALL_SECONDS',0.2)
    monkeypatch.setattr(autopick,'PROBE_SECONDS',0.2)
    class Fake:
        def __init__(self,config,key):self.model=config['model']
        async def models(self):return [{'id':m} for m in ['nvidia/nemotron-3-ultra-550b-a55b','z-ai/glm-5.3','nvidia/nemotron-3.5-bolt-e4b']]
        async def stream(self,messages,system=None):
            if 'ultra' in self.model:
                await asyncio.sleep(5)
            yield 'ok from '+self.model
    best,backups=await autopick.pick({'provider':'compatible','model':'auto'},'k',Fake)
    assert best=='z-ai/glm-5.3' and backups==['nvidia/nemotron-3.5-bolt-e4b']
    switches=[]
    chunks=[c async for c in autopick.stream_with_fallback({'provider':'compatible','model':'nvidia/nemotron-3-ultra-550b-a55b','fallbacks':['z-ai/glm-5.3']},'k',Fake,[],'s',lambda a,b:switches.append((a,b)))]
    assert chunks==['ok from z-ai/glm-5.3'] and switches==[('nvidia/nemotron-3-ultra-550b-a55b','z-ai/glm-5.3'),(None,'z-ai/glm-5.3')]


async def test_chat_gets_a_short_title_unless_renamed(tmp_path,monkeypatch):
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS','1')
    class Provider:
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            text=messages[-1]['content']['text']
            if text.startswith('Name this biology chat'):
                yield '"water pH, explained."'
            elif text.startswith('A biology tutor answered'):
                yield '{"draw":"none"}'
            else:
                yield json.dumps({'blocks':[{'type':'markdown','text':'Pure water at 25 °C has pH 7.'}]})
    app=create_app(tmp_path,'t',MemoryVault(),Provider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer t'}) as client:
        await configure(client)
        lines=[json.loads(l) for l in (await client.post('/chat',json={'text':'What is the pH of water? give a reference'})).text.splitlines()]
        cid=lines[0]['conversation_id']
        if app.state.background_tasks:
            await asyncio.gather(*list(app.state.background_tasks))
        assert (await client.get('/conversations')).json()[0]['title']=='Water pH Explained'
        await client.patch(f'/conversations/{cid}',json={'title':'My water notes','pinned':False})
        app.state.store.auto_title(cid,'Something Else')
        assert (await client.get('/conversations')).json()[0]['title']=='My water notes'



async def test_generic_chat_names_are_retried_until_the_chat_has_a_topic(tmp_path,monkeypatch):
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS','1')
    class Provider:
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            text=messages[-1]['content']['text']
            if text.startswith('Name this biology chat'):
                yield 'Chloroform Oxidation' if 'chloroform' in text.lower() else 'Biology Chat'
            elif text.startswith('A biology tutor answered'):
                yield '{"draw":"none"}'
            else:
                yield json.dumps({'blocks':[{'type':'markdown','text':'Hello!'}]})
    app=create_app(tmp_path,'t',MemoryVault(),Provider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer t'}) as client:
        await configure(client)
        lines=[json.loads(l) for l in (await client.post('/chat',json={'text':'Hi bro'})).text.splitlines()]
        cid=lines[0]['conversation_id']
        if app.state.background_tasks:
            await asyncio.gather(*list(app.state.background_tasks))
        # "Biology Chat" says nothing, so the chat keeps its first question for now.
        assert (await client.get('/conversations')).json()[0]['title']=='Hi bro'
        await client.post('/chat',json={'text':'How does chloroform oxidise in air?','conversation_id':cid})
        if app.state.background_tasks:
            await asyncio.gather(*list(app.state.background_tasks))
        assert (await client.get('/conversations')).json()[0]['title']=='Chloroform Oxidation'


async def test_suggestion_follows_mode_and_command(tmp_path):
    seen=[]
    class Provider:
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            seen.append(messages[-1]['content']['text'])
            yield '"/versus Grignard vs organolithium reagents"'
    app=create_app(tmp_path,'t',MemoryVault(),Provider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer t'}) as client:
        await configure(client)
        store=app.state.store
        cid=store.create('Grignard')
        store.add(cid,'user',{'text':'Grignard reaction?','images':[]})
        store.add(cid,'assistant',[{'id':'a','type':'markdown','text':'A Grignard reagent attacks carbonyls.'}])
        answer=(await client.post(f'/conversations/{cid}/suggest',json={'mode':'concise','command':'versus'})).json()
    assert answer['question']=='Grignard vs organolithium reagents'
    assert '/versus' in seen[-1] and 'Grignard reagent attacks' in seen[-1]

@pytest.mark.parametrize('text',['{"blocks":[{"type":"reaction","caption":"Grignard"}]}','{"blocks":[','["What next?"]','<b>What next?</b>','```json\n{}\n```','x'*141])
def test_next_question_rejects_serialized_answers(text):
    from bioez.followups import clean_next_question
    assert clean_next_question(text)==''


def test_next_question_preserves_claude_command_and_plain_question_behavior():
    from bioez.followups import clean_next_question
    assert clean_next_question('"/versus Grignard vs organolithium reagents"')=='Grignard vs organolithium reagents'
    assert clean_next_question('{"question":"Why does acetone react?"}')=='Why does acetone react?'
    assert clean_next_question('Why is [NH4+] acidic?')=='Why is [NH4+] acidic?'


@pytest.mark.parametrize('selected',[None,'practice'])
async def test_command_contract_requires_explicit_selection(tmp_path,monkeypatch,selected):
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS','0')
    seen=[]
    class Provider:
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            seen.append(system)
            block={'type':'clarification','question':'Which statement describes entropy?','options':['A','B','C','D']} if '/practice. Do not answer' in system else {'type':'markdown','text':'Entropy describes the number of accessible microscopic states.'}
            yield json.dumps({'blocks':[block]})
    app=create_app(tmp_path,'t',MemoryVault(),Provider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer t'}) as client:
        await configure(client)
        response=await client.post('/chat',json={'text':'/practice entropy','command':selected})
        assert response.status_code==200
    assert bool(any('/practice. Do not answer' in system for system in seen))==bool(selected)

async def test_general_question_reaches_provider_with_inclusive_policy(client):
    await configure(client)
    await client.post('/chat',json={'text':'how many bones in human body'})
    assert FakeProvider.calls>=1
    assert 'never refuse merely because a question is not biology' in FakeProvider.last_system
    assert 'Never use an em dash' in FakeProvider.last_system

async def test_retry_keeps_latest_question_after_topic_change(tmp_path):
    class Capture:
        calls=[]
        def __init__(self,*args):pass
        async def stream(self,messages,system=None):
            self.calls.append(json.loads(json.dumps(messages)))
            # First response forces one style repair, which must retain the current question.
            prose=' '.join(['Long']*150) if len(self.calls)==1 else 'Fruit juice is not equivalent to whole fruit.'
            yield json.dumps({'visual':False,'blocks':[{'type':'markdown','text':prose}]})
    app=create_app(tmp_path,'test-token',MemoryVault(),Capture)
    store=app.state.store
    cid=store.create('Iodine alkane reactivity')
    store.add(cid,'user',{'text':'Why does iodine react slowly with alkanes?','images':[]})
    store.add(cid,'assistant',[{'type':'markdown','text':'Hydrogen abstraction is endothermic.'}])
    question='Does fruit juice show the same association with reduced doctor visits? Reference please.'
    uid=store.add(cid,'user',{'text':question,'images':[]})
    store.add(cid,'assistant',[{'type':'markdown','text':'Old answer.'}])
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        await configure(client)
        assert (await client.post('/conversations/'+cid+'/rewind',json={'before_message_id':uid})).status_code==200
        response=await client.post('/chat',json={'conversation_id':cid,'text':question,'response_style':'concise'})
        assert response.status_code==200
    assert len(Capture.calls)==2
    assert Capture.calls[0][-1]['content']['text']==question
    assert question in Capture.calls[1][-1]['content']
    assert 'Do not switch back to an earlier topic' in Capture.calls[1][-1]['content']


async def test_legacy_mechanism_style_and_saved_blocks_keep_working(tmp_path):
    class TextProvider(FakeProvider):
        calls=0
        async def stream(self,messages,system=None):
            type(self).last_system=system
            type(self).calls+=1
            if 'suggest' in messages[-1]['content']['text'].lower() or 'next message' in messages[-1]['content']['text'].lower():
                yield 'How does pH affect this reaction?'
            else:
                yield json.dumps({'blocks':[{'type':'mechanism','caption':'Brief steps','steps':[{'smiles':'[OH-].CBr','label':'Hydroxide attacks carbon'},{'smiles':'CO.[Br-]','label':'Bromide leaves'}]}]})
    app=create_app(tmp_path,'test-token',MemoryVault(),TextProvider)
    store=app.state.store
    cid=store.create('Old chat')
    store.add(cid,'user',{'command':'spectra','text':'/spectra ethanol','images':[]})
    saved_mech={'id':'m1','type':'mechanism','steps':[{'smiles':'[OH-].CBr','label':'Attack','svg':'<svg id="old"/>'}]}
    saved_res={'id':'r1','type':'resonance','caption':'Acetate','contributors':[{'smiles':'CC(=O)[O-]','label':'Form 1','svg':'<svg id="old-r"/>'}],'hybrid':None}
    store.add(cid,'assistant',[saved_mech,saved_res],response_style='mechanism')
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer test-token'}) as client:
        await configure(client)
        restored=(await client.get('/conversations/'+cid)).json()
        assert restored['messages'][0]['content']['command'] is None
        assert restored['messages'][0]['content']['text']=='/spectra ethanol'
        assert restored['messages'][1]['response_style']=='balanced'
        assert restored['messages'][1]['content']==[saved_mech,saved_res]
        suggest=await client.post(f'/conversations/{cid}/suggest',json={'mode':'mechanism'})
        assert suggest.status_code==200
        TextProvider.calls=0
        legacy_cmd=await client.post('/chat',json={'text':'/spectra ethanol','command':'spectra'})
        assert legacy_cmd.status_code==200
        assert TextProvider.calls==1
        TextProvider.calls=0
        chat=await client.post('/chat',json={'text':'Explain the SN2 mechanism briefly','response_style':'mechanism'})
        assert chat.status_code==200
        events=[json.loads(line) for line in chat.text.splitlines()]
        blocks=[e['block'] for e in events if e['type']=='block']
        done=next(e for e in events if e['type']=='done')
        assert TextProvider.calls==1
        assert done['response_style']=='balanced'
        assert [b['type'] for b in blocks]==['markdown']
        assert 'Brief steps' in blocks[0]['text'] and 'Hydroxide attacks carbon' in blocks[0]['text']


def test_store_multi_statement_writes_roll_back_on_error(tmp_path):
    import sqlite3
    store=Store(tmp_path)
    assert store.db.execute('PRAGMA secure_delete').fetchone()[0]==1
    cid=store.create('Chat')
    store.db.execute("CREATE TRIGGER fail_search BEFORE INSERT ON message_search BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    with pytest.raises(sqlite3.Error):
        store.add(cid,'user','hello')
    assert not store.db.in_transaction
    assert store.messages(cid)==[]
    store.db.execute('DROP TRIGGER fail_search')
    store.db.execute("CREATE TRIGGER fail_archive BEFORE UPDATE OF archived ON conversations BEGIN SELECT RAISE(ABORT, 'disk full'); END")
    with pytest.raises(sqlite3.Error):
        store.update_conversation(cid,'Renamed',True,True)
    assert not store.db.in_transaction
    assert store.conversations()[0]['title']=='Chat'
    assert not store.renamed(cid)


def test_store_delete_succeeds_and_wipes_text_without_sync_vacuum(tmp_path):
    import sqlite3
    store=Store(tmp_path)
    cid=store.create('Private chat')
    marker='unique-deleted-secret-marker-98765'
    store.add(cid,'user',{'text':marker,'images':[]})
    real_db=store.db
    vacuum_attempts=[]
    class NoVacuumDB:
        def __enter__(self):return real_db.__enter__()
        def __exit__(self,*args):return real_db.__exit__(*args)
        def execute(self,sql,*args):
            if sql.strip().upper()=='VACUUM':
                vacuum_attempts.append(sql)
                raise sqlite3.OperationalError('sync VACUUM should not run on delete')
            return real_db.execute(sql,*args)
        def __getattr__(self,name):return getattr(real_db,name)
    store.db=NoVacuumDB()
    store.delete(cid)
    assert vacuum_attempts==[]
    assert not store.exists(cid)
    assert store.messages(cid)==[]
    assert marker.encode() not in (tmp_path/'bioez.sqlite3').read_bytes()


def test_store_fts5_backfills_existing_db_and_matches_substrings_and_titles(tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / 'bioez.sqlite3')
    db.executescript('''
        CREATE TABLE settings (id INTEGER PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, updated TEXT NOT NULL, pinned INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0, named INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE messages (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created TEXT NOT NULL, response_style TEXT, follow_ups TEXT);
        CREATE TABLE message_search (id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, text TEXT NOT NULL);
    ''')
    db.execute('INSERT INTO conversations VALUES (?,?,?,?,?,?)', ('c1', 'Metabolism notes', '2026-01-01T00:00:00+00:00', 0, 0, 0))
    db.execute('INSERT INTO messages VALUES (?,?,?,?,?,?,?)', ('m1', 'c1', 'assistant', json.dumps([{'type': 'markdown', 'text': 'Phosphoribosylpyrophosphate fuels purine synthesis.'}]), '2026-01-01T00:00:00+00:00', None, None))
    db.execute('INSERT INTO message_search VALUES (?,?,?)', ('m1', 'c1', 'Phosphoribosylpyrophosphate fuels purine synthesis.'))
    db.commit()
    db.close()

    store = Store(tmp_path)
    assert store._has_fts
    # Mid-word substring, case-insensitive, title-only, and FTS operator literals all match accurately.
    assert [r['id'] for r in store.search('ribosylpyro')] == ['c1']
    assert [r['id'] for r in store.search('Metabolism')] == ['c1']
    assert store.search('"purine" AND NOT') == []
    assert store.search('%') == []
    # Newly added message updates FTS via trigger, and delete removes it cleanly.
    c2 = store.create('Genetics')
    store.add(c2, 'assistant', [{'type': 'markdown', 'text': 'CRISPR-Cas9 edits DNA at PAM motifs.'}])
    assert [r['id'] for r in store.search('CRISPR-Cas9')] == [c2]
    store.delete(c2)
    assert store.search('CRISPR-Cas9') == []


async def test_auto_title_runs_in_background_without_blocking_chat_or_busy_flag(tmp_path, monkeypatch):
    monkeypatch.setenv('BIOEZ_MODEL_DECISIONS', '1')
    title_started = asyncio.Event()
    release_title = asyncio.Event()

    class SlowTitleProvider:
        def __init__(self, *args):
            pass

        async def stream(self, messages, system=None):
            text = messages[-1]['content']['text'] if isinstance(messages[-1]['content'], dict) else str(messages[-1]['content'])
            if text.startswith('Name this biology chat'):
                title_started.set()
                await release_title.wait()
                yield 'Cellular Respiration ATP'
            else:
                yield json.dumps({'blocks': [{'type': 'markdown', 'text': 'Glycolysis breaks glucose into pyruvate.'}]})

    app = create_app(tmp_path, 't', MemoryVault(), SlowTitleProvider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer t'}) as client:
        await configure(client)
        # /chat MUST finish immediately even while auto_title is still paused on release_title!
        response = await asyncio.wait_for(client.post('/chat', json={'text': 'Explain glycolysis briefly'}), timeout=2.0)
        assert response.status_code == 200
        assert not app.state.busy
        events = [json.loads(line) for line in response.text.splitlines()]
        assert events[-1]['type'] == 'done'
        await asyncio.wait_for(title_started.wait(), timeout=2.0)
        # Composer is unlocked immediately: a second chat succeeds while auto_title is still running.
        second = await asyncio.wait_for(client.post('/chat', json={'text': 'What is ATP?'}), timeout=2.0)
        assert second.status_code == 200
        release_title.set()
        if app.state.background_tasks:
            await asyncio.gather(*list(app.state.background_tasks))
        titles = {c['title'] for c in (await client.get('/conversations')).json()}
        assert 'Cellular Respiration ATP' in titles


async def test_draft_delta_sanitizes_em_dashes_and_skips_repair_rounds(tmp_path):
    class EmDashAndRepairProvider:
        calls = 0

        def __init__(self, *args):
            pass

        async def stream(self, messages, system=None):
            type(self).calls += 1
            if type(self).calls == 1:
                payload = json.dumps({'blocks': [{'type': 'markdown', 'text': 'Mitochondria \u2014 the powerhouse.'}, {'type': 'molecule'}]})
                for i in range(0, len(payload), 15):
                    yield payload[i:i + 15]
                    await asyncio.sleep(0)
            else:
                yield json.dumps({'blocks': [{'type': 'markdown', 'text': 'Repaired final prose.'}]})

    app = create_app(tmp_path, 't', MemoryVault(), EmDashAndRepairProvider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer t'}) as client:
        await configure(client)
        response = await client.post('/chat', json={'text': 'Explain mitochondria'})
        events = [json.loads(line) for line in response.text.splitlines()]
        deltas = [e['delta'] for e in events if e['type'] == 'draft_delta']
        combined = ''.join(deltas)
        assert 'Mitochondria' in combined and '\u2014' not in combined
        assert 'Repaired final prose.' not in combined
        blocks = [e['block'] for e in events if e['type'] == 'block']
        assert blocks[0]['text'] == 'Repaired final prose.'


async def test_chat_busy_flag_never_sticks_when_response_never_starts(tmp_path):
    app=create_app(tmp_path,'token',MemoryVault(),FakeProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        endpoint=next(route.endpoint for route in app.routes if route.path=='/chat')
        class Disconnected:
            async def is_disconnected(self):return True
        from bioez.models import ChatRequest
        response=await endpoint(ChatRequest(text='Explain ethanol'),Disconnected())
        assert response is not None
        assert not app.state.busy
        assert app.state.store.conversations()==[]
        # Chat remains usable and is not stuck with 409.
        follow=await client.post('/chat',json={'text':'Explain ethanol'})
        assert follow.status_code==200
        assert not app.state.busy


async def test_chat_events_reject_concurrent_start_without_clearing_owner(tmp_path):
    app=create_app(tmp_path,'token',MemoryVault(),FakeProvider)
    async with AsyncClient(transport=ASGITransport(app=app),base_url='http://test',headers={'Authorization':'Bearer token'}) as client:
        await configure(client)
        endpoint=next(route.endpoint for route in app.routes if route.path=='/chat')
        class Connected:
            async def is_disconnected(self):return False
        from bioez.models import ChatRequest
        response=await endpoint(ChatRequest(text='Explain ethanol'),Connected())
        app.state.busy=True
        try:
            events=[json.loads(line) async for line in response.body_iterator]
            assert events==[{'type':'error','message':'An answer is already being generated.'}]
            assert app.state.busy is True
        finally:
            app.state.busy=False


def test_warm_workers_retires_dead_and_locks_concurrent_prewarm():
    import threading
    from bioez.processing import _WarmWorkers
    class FakeProc:
        def __init__(self,alive=True):
            self.alive=alive;self.killed=False;self.joined=False
        def is_alive(self):return self.alive
        def kill(self):self.killed=True;self.alive=False
        def join(self,timeout=None):self.joined=True
    class FakeConn:
        def __init__(self):self.closed=False
        def close(self):self.closed=True
    pool=_WarmWorkers()
    dead=(FakeProc(False),FakeConn())
    alive=(FakeProc(True),FakeConn())
    pool.idle=[alive,dead]
    got=pool.take()
    assert got is alive
    assert dead[0].joined and dead[1].closed

    spawned=[]
    barrier=threading.Barrier(4)
    def fake_spawn():
        w=(FakeProc(True),FakeConn())
        spawned.append(w)
        return w
    pool= _WarmWorkers()
    pool._spawn=fake_spawn
    def run():
        barrier.wait()
        pool.prewarm(1)
    threads=[threading.Thread(target=run) for _ in range(4)]
    for t in threads:t.start()
    for t in threads:t.join()
    assert len(spawned)==1
    assert len(pool.idle)==1


async def test_process_biology_send_errors_retry_once_then_raise_processing_error(monkeypatch):
    import bioez.processing as processing
    class BrokenConn:
        def __init__(self):self.closed=False
        def send(self,item):raise BrokenPipeError('pipe closed')
        def close(self):self.closed=True
    class GoodConn:
        def __init__(self):self.closed=False;self.sent=[]
        def send(self,item):self.sent.append(item)
        def poll(self):return True
        def recv(self):return ('ok',{'groups':[]})
        def close(self):self.closed=True
    class AliveProc:
        def __init__(self):self.joined=False
        def is_alive(self):return True
        def kill(self):pass
        def join(self,timeout=None):self.joined=True

    retired=[]
    given=[]
    broken=(AliveProc(),BrokenConn())
    good=(AliveProc(),GoodConn())
    monkeypatch.setattr(processing.WORKERS,'take',lambda:broken)
    monkeypatch.setattr(processing.WORKERS,'_spawn',lambda:good)
    monkeypatch.setattr(processing.WORKERS,'retire',lambda w:retired.append(w))
    monkeypatch.setattr(processing.WORKERS,'give',lambda w:given.append(w))
    monkeypatch.setattr(processing.WORKERS,'prewarm',lambda count=1:None)

    result=await processing.process_biology('restore',[{'type':'markdown','text':'ok'}])
    assert result=={'groups':[]}
    assert retired==[broken]
    assert given==[good]

    retired.clear()
    spawns=[]
    def broken_spawn():
        w=(AliveProc(),BrokenConn())
        spawns.append(w)
        return w
    monkeypatch.setattr(processing.WORKERS,'take',lambda:(AliveProc(),BrokenConn()))
    monkeypatch.setattr(processing.WORKERS,'_spawn',broken_spawn)
    with pytest.raises(processing.ProcessingError):
        await processing.process_biology('restore',[{'type':'markdown','text':'ok'}])
    assert len(spawns)==1
    assert len(retired)==2


async def test_frozen_backend_ignores_eval_capture_and_credentials_file_override(tmp_path, monkeypatch):
    import sys
    from bioez.storage import Credentials

    capture_dir = tmp_path / 'capture'
    stolen_creds = tmp_path / 'other-creds.json'
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setenv('BIOEZ_EVAL_CAPTURE', str(capture_dir))
    monkeypatch.setenv('BIOEZ_CREDENTIALS_FILE', str(stolen_creds))

    creds = Credentials(tmp_path / 'profile')
    assert creds.path == tmp_path / 'profile' / 'credentials.json'

    app = create_app(tmp_path / 'data', 'test-token', MemoryVault(), FakeProvider)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer test-token'}) as client:
        await configure(client)
        response = await client.post('/chat', json={'text': 'What is ATP?'})
        assert response.status_code == 200
    assert not capture_dir.exists()
