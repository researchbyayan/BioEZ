import asyncio
import json
import time

import pytest

from bioez import catalog as module
from bioez.catalog import Catalog, catalog_provider, condense

RAW = {
    'anthropic': {'models': {
        'claude-opus-4-7': {'reasoning': True, 'tool_call': True, 'modalities': {'input': ['text', 'image', 'pdf']}, 'limit': {'context': 1000000}},
        'claude-haiku-3': {'reasoning': False, 'tool_call': True, 'modalities': {'input': ['text']}, 'limit': {'context': 200000}},
    }},
    'nvidia': {'models': {'nvidia/nemotron-3.5-super-vl-120b-a12b': {'modalities': {'input': ['text', 'image']}}}},
    'some-service-bioez-does-not-offer': {'models': {'x': {'reasoning': True}}},
}


def test_only_the_services_bioez_offers_are_kept():
    catalog = condense(RAW)
    assert set(catalog) == {'anthropic', 'nvidia'}


def test_only_the_four_facts_shown_are_kept():
    entry = condense(RAW)['anthropic']['claude-opus-4-7']
    assert entry == {'images': True, 'reasoning': True, 'tools': True, 'context': 1000000}


def test_a_model_with_no_image_input_is_marked_as_such():
    assert condense(RAW)['anthropic']['claude-haiku-3']['images'] is False


def test_nonsense_in_the_published_file_is_dropped_rather_than_trusted():
    catalog = condense({'anthropic': {'models': {
        'a': {'limit': {'context': 'lots'}},        # a context that is not a number
        'b': {'modalities': {'input': 'image'}},     # inputs that are not a list
        'c': 'not a model at all',
    }}})
    assert catalog['anthropic']['a']['context'] is None
    assert catalog['anthropic']['b']['images'] is False
    assert 'c' not in catalog['anthropic']


def test_condense_survives_rubbish_instead_of_a_catalogue():
    assert condense(None) == {} and condense({'anthropic': None}) == {}


@pytest.mark.parametrize('provider,endpoint,expected', [
    ('openai', '', 'openai'),
    ('gemini', '', 'google'),
    ('compatible', 'https://integrate.api.nvidia.com/v1', 'nvidia'),
    ('compatible', 'https://openrouter.ai/api/v1/', 'openrouter'),
    ('compatible', 'https://models.github.ai/inference', None),   # GitHub Models is not listed
    ('compatible', 'http://localhost:1234/v1', None),             # somebody's own endpoint
    ('ollama', '', None),
])
def test_a_configuration_maps_to_the_right_catalogue_provider(provider, endpoint, expected):
    assert catalog_provider(provider, endpoint) == expected


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status
        self.content = json.dumps(payload).encode()

    def json(self):
        return self._payload


def client(result):
    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, url, timeout=None):
            if isinstance(result, Exception):
                raise result
            return result
    return lambda: Client()


async def test_a_fetched_catalogue_is_kept_and_reused_without_fetching_again(tmp_path):
    calls = []

    def factory():
        calls.append(1)
        return client(FakeResponse(RAW))()
    catalog = Catalog(tmp_path / 'model-catalog.json', factory)
    assert (await catalog.read())['anthropic']['claude-opus-4-7']['images'] is True
    assert (await catalog.read())['anthropic']['claude-opus-4-7']['images'] is True
    assert len(calls) == 1


async def test_a_service_that_is_down_leaves_the_model_list_alone(tmp_path):
    catalog = Catalog(tmp_path / 'model-catalog.json', client(RuntimeError('models.dev is down')))
    assert await catalog.read() == {}
    models = [{'id': 'claude-opus-4-7', 'label': 'Claude Opus'}]
    assert await catalog.describe(models, 'anthropic') == models


async def test_a_stale_copy_is_used_when_the_refresh_fails(tmp_path):
    path = tmp_path / 'model-catalog.json'
    path.write_text(json.dumps({'fetched': time.time() - 90 * 24 * 60 * 60, 'catalog': {'anthropic': {'old': {'images': True}}}}))
    catalog = Catalog(path, client(RuntimeError('models.dev is down')))
    assert await catalog.read() == {'anthropic': {'old': {'images': True}}}


async def test_an_unreadable_file_is_replaced_rather_than_crashing(tmp_path):
    path = tmp_path / 'model-catalog.json'
    path.write_text('{ this is not json')
    catalog = Catalog(path, client(FakeResponse(RAW)))
    assert 'anthropic' in await catalog.read()


async def test_describe_adds_what_is_known_and_leaves_the_rest_as_it_was(tmp_path):
    catalog = Catalog(tmp_path / 'model-catalog.json', client(FakeResponse(RAW)))
    described = await catalog.describe(
        [{'id': 'claude-opus-4-7', 'label': 'Opus'}, {'id': 'not-in-the-catalogue', 'label': 'Mystery'}],
        'anthropic')
    assert described[0] == {'id': 'claude-opus-4-7', 'label': 'Opus', 'images': True, 'reasoning': True, 'tools': True, 'context': 1000000}
    assert described[1] == {'id': 'not-in-the-catalogue', 'label': 'Mystery'}


async def test_a_service_outside_the_catalogue_is_never_fetched_for(tmp_path):
    calls = []

    def factory():
        calls.append(1)
        return client(FakeResponse(RAW))()
    catalog = Catalog(tmp_path / 'model-catalog.json', factory)
    models = [{'id': 'gpt-4o', 'label': 'GPT'}]
    assert await catalog.describe(models, 'compatible', 'https://models.github.ai/inference') == models
    assert not calls


def slow_client(release, calls):
    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, url, timeout=None):
            calls.append(1)
            await release.wait()
            return FakeResponse(RAW)
    return Client


async def test_a_hanging_connection_never_holds_up_the_model_list(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'PATIENCE', 0.05)
    release, calls = asyncio.Event(), []
    catalog = Catalog(tmp_path / 'model-catalog.json', slow_client(release, calls))
    models = [{'id': 'claude-opus-4-7', 'label': 'Opus'}]
    started = time.monotonic()
    assert await catalog.describe(models, 'anthropic') == models
    assert await catalog.describe(models, 'anthropic') == models
    assert time.monotonic() - started < 2
    assert len(calls) == 1          # the second list joined the same download
    release.set()                   # it arrives late, and is used from then on
    await catalog.refreshing
    assert (await catalog.describe(models, 'anthropic'))[0]['images'] is True


async def test_a_failed_fetch_is_not_repeated_straight_away(tmp_path):
    calls = []

    def factory():
        calls.append(1)
        return client(RuntimeError('models.dev is down'))()
    catalog = Catalog(tmp_path / 'model-catalog.json', factory)
    assert await catalog.read() == {} and await catalog.read() == {}
    assert len(calls) == 1
