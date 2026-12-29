import json
import pytest
from bioez.processing import process_biology, ProcessingError
from bioez.styles import answer_system, style_issue
from bioez.providers import Provider, ProviderError, SYSTEM


async def test_native_worker_failure_does_not_kill_the_next_answer():
    with pytest.raises(ProcessingError, match='stopped unexpectedly'):
        await process_biology('probe', None, timeout=60)
    blocks, failed = await process_biology('answer', json.dumps({'blocks': [{'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGGTGCATCTGACTCCTGAGGAG'}]}))
    assert not failed and blocks[0]['length'] == 24
    mol_blocks, mol_failed = await process_biology('answer', json.dumps({'blocks': [{'type': 'molecule', 'name': 'Ethanol'}]}))
    assert not mol_failed and mol_blocks[0]['formula'] == 'C2H6O'


async def test_processing_timeout_stops_worker_and_next_request_works():
    seq_payload = json.dumps({'blocks': [{'type': 'sequence', 'kind': 'dna', 'sequence': 'ATGC' * 5000}]})
    with pytest.raises(ProcessingError, match='too long'):
        await process_biology('answer', seq_payload, timeout=0.0001)
    blocks, failed = await process_biology('answer', '{"blocks":[{"type":"markdown","text":"Still running."}]}')
    assert not failed and blocks[0]['text'] == 'Still running.'


def test_nvidia_bolt_uses_structured_outputs_and_rejects_images_before_sending():
    provider = Provider({'provider': 'compatible', 'model': 'nvidia/nemotron-3.5-bolt-e4b', 'endpoint': 'https://integrate.api.nvidia.com/v1'}, 'NOT-A-REAL-KEY')
    _, _, body = provider.request([{'role': 'user', 'content': 'Explain ATP.'}], answer_system(SYSTEM, 'balanced'))
    assert body['response_format']['type'] == 'json_schema'
    assert body['response_format']['json_schema']['schema']['required'] == ['blocks']
    assert body['max_tokens'] >= 8192
    with pytest.raises(ProviderError, match='accepts text only'):
        provider.request([{'role': 'user', 'content': {'text': 'Identify', 'images': [{'mime': 'image/png', 'data': 'abc'}]}}])


def test_nvidia_qwen_preserves_image_content_and_uses_documented_controls():
    provider = Provider({'provider': 'compatible', 'model': 'qwen/qwen3.5-122b-a10b', 'endpoint': 'https://integrate.api.nvidia.com/v1'}, 'NOT-A-REAL-KEY')
    assert provider.image_support() == 'supported'
    _, _, body = provider.request([{'role': 'user', 'content': {'text': 'Identify', 'images': [{'mime': 'image/png', 'data': 'abc'}]}}], answer_system(SYSTEM, 'balanced'))
    assert body['messages'][-1]['content'][-1]['image_url']['url'] == 'data:image/png;base64,abc'
    assert body['chat_template_kwargs'] == {'enable_thinking': True}
    assert body['max_tokens'] == 16384
    assert 'response_format' not in body


def test_answer_modes_are_distinct_and_out_of_mode_responses_are_flagged():
    assert '50–100' in answer_system(SYSTEM, 'concise')
    from bioez.styles import STYLES
    assert set(STYLES) == {'balanced', 'concise'}
    verbose = [{'type': 'markdown', 'text': 'word ' * 170}]
    assert style_issue(verbose, 'concise', 'Explain glycolysis')


def test_live_nvidia_latex_escapes_are_recovered_without_changing_biology():
    from bioez.answer_format import decode_answer
    raw = r'{"blocks":[{"type":"markdown","text":"Formula $\ce{C6H12O6}$ and $\underbrace{x}$."},{"type":"molecule","name":"D-Glucose","formula":"C6H12O6"}]}'
    result = decode_answer(raw)
    assert result['blocks'][0]['text'] == r'Formula $\ce{C6H12O6}$ and $\underbrace{x}$.'
    assert result['blocks'][1]['name'] == 'D-Glucose'
    with pytest.raises(ValueError):
        decode_answer(raw[:-2])


async def test_corrupt_saved_text_is_isolated_and_health_still_responds(tmp_path):
    from bioez.app import create_app
    from httpx import AsyncClient, ASGITransport
    app = create_app(tmp_path, 'test-token')
    store = app.state.store
    cid = store.create('Corrupt saved text')
    store.add(cid, 'assistant', [{'id': 'broken', 'type': 'markdown', 'text': {'not': 'text'}}, {'id': 'good', 'type': 'markdown', 'text': 'Still readable.'}])
    async with AsyncClient(transport=ASGITransport(app=app), base_url='http://test', headers={'Authorization': 'Bearer test-token'}) as client:
        response = await client.get('/conversations/' + cid)
        assert response.status_code == 200
        blocks = response.json()['messages'][0]['content']
        assert blocks[0]['type'] == 'error' and blocks[1]['text'] == 'Still readable.'
        assert (await client.get('/health')).json()['ok']


def test_standalone_biology_macros_render_without_changing_code_or_existing_math():
    from bioez.answer_format import biology_markdown
    text = r'Use \ce{NaOH}, $\ce{H2O}$, and literal `\ce{CO2}`.'
    assert biology_markdown(text) == r'Use $\ce{NaOH}$, $\ce{H2O}$, and literal `\ce{CO2}`.'


async def test_partial_recovery_keeps_complete_blocks_and_discloses_missing_parts():
    raw = '{"blocks":[{"type":"markdown","text":"A complete explanation."}},{"type":"molecule","name":"Ethanol","formula":"C2H6O"}]} '
    blocks = await process_biology('partial', [raw])
    assert [b['type'] for b in blocks] == ['markdown', 'molecule', 'error']
    assert blocks[1]['formula'] == 'C2H6O' and 'Only complete' in blocks[-1]['text']


def test_every_nvidia_nemotron_model_answers_without_hidden_reasoning():
    provider = Provider({'provider': 'compatible', 'model': 'nvidia/nemotron-3-ultra-550b-a55b', 'endpoint': 'https://integrate.api.nvidia.com/v1'}, 'NOT-A-REAL-KEY')
    _, _, body = provider.request([{'role': 'user', 'content': 'Hi'}], answer_system(SYSTEM, 'balanced'))
    assert body['chat_template_kwargs'] == {'enable_thinking': False}


def test_decode_answer_fast_path_skips_latex_scan_unless_ctrl_collision(monkeypatch):
    import bioez.answer_format as af
    called = []
    orig = af.latex_escapes
    def spy(text):
        called.append(True)
        return orig(text)
    monkeypatch.setattr(af, 'latex_escapes', spy)
    clean = json.dumps({'blocks': [{'type': 'markdown', 'text': 'Glucose ($\\ce{C6H12O6}$) and $\\frac{1}{2}$ and $\\times$.\n\nSecond line.'}]})
    assert af.decode_answer(clean)['blocks'][0]['text'].startswith('Glucose')
    assert called == []
    # Single-backslash \times collides with JSON \t -> triggers latex_escapes recovery.
    dirty = r'{"blocks":[{"type":"markdown","text":"Compute $2 \times 3$ and $\frac{1}{2}$."}]}'
    decoded = af.decode_answer(dirty)
    assert called == [True]
    assert r'\times' in decoded['blocks'][0]['text'] and r'\frac' in decoded['blocks'][0]['text']
