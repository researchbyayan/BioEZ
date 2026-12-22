import asyncio
import httpx
import pytest

from backend.bioez.providers import Provider, ProviderError

GITHUB_ENDPOINT = 'https://models.github.ai/inference'


def _provider(transport):
    return Provider(
        {'provider': 'compatible', 'endpoint': GITHUB_ENDPOINT, 'model': 'auto'},
        'fake-token',
        transport=transport,
    )


def test_github_models_catalog_list_parsing_and_sorting():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers.get('authorization')))
        return httpx.Response(
            200,
            json=[
                {'id': 'openai/gpt-4o', 'name': 'OpenAI GPT-4o'},
                {'id': 'meta/llama-3.3', 'friendly_name': 'Llama 3.3'},
                {'id': 'mistral/small', 'label': 'Mistral Small'},
                {'id': 'cohere/command', 'name': ''},
                {'id': 'openai/gpt-4o', 'name': 'Duplicate'},
            ],
        )

    models = asyncio.run(_provider(httpx.MockTransport(handler)).gateway_models())
    assert seen == [('https://models.github.ai/catalog/models', 'Bearer fake-token')]
    assert models == [
        {'id': 'cohere/command', 'label': 'cohere/command'},
        {'id': 'meta/llama-3.3', 'label': 'Llama 3.3'},
        {'id': 'mistral/small', 'label': 'Mistral Small'},
        {'id': 'openai/gpt-4o', 'label': 'OpenAI GPT-4o'},
    ]


def test_github_models_catalog_data_dict():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                'data': [
                    {'id': 'z/model', 'label': 'Zebra'},
                    {'id': 'a/model', 'name': 'Alpha'},
                ]
            },
        )

    models = asyncio.run(_provider(httpx.MockTransport(handler)).gateway_models())
    assert models == [
        {'id': 'a/model', 'label': 'Alpha'},
        {'id': 'z/model', 'label': 'Zebra'},
    ]


def test_github_models_404_fallback_to_models():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if request.url.path == '/catalog/models':
            return httpx.Response(404, json={'error': 'not found'})
        return httpx.Response(
            200,
            json={'data': [{'id': 'openai/gpt-4.1-mini', 'friendly_name': 'GPT-4.1 mini'}]},
        )

    models = asyncio.run(_provider(httpx.MockTransport(handler)).gateway_models())
    assert seen == [
        'https://models.github.ai/catalog/models',
        'https://models.github.ai/inference/models',
    ]
    assert models == [{'id': 'openai/gpt-4.1-mini', 'label': 'GPT-4.1 mini'}]


def test_github_models_empty_list_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[])

    with pytest.raises(ProviderError, match='no model aliases'):
        asyncio.run(_provider(httpx.MockTransport(handler)).gateway_models())


@pytest.mark.parametrize('status,expected', [(401, 'rejected the API key'), (403, 'Access denied')])
def test_github_models_http_errors(status, expected):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={'error': 'fail'})

    with pytest.raises(ProviderError, match=expected):
        asyncio.run(_provider(httpx.MockTransport(handler)).gateway_models())
