"""What each model can actually do, taken from the public models.dev catalogue.

A service's own model list gives an id and little else, so somebody choosing a model cannot tell
whether it reads images until an upload fails, or whether it reasons until the answers disappoint.
models.dev publishes that detail for most of the services BioEZ offers.

Nothing here is ever required. The catalogue is fetched at most once a week, kept beside the other
settings, and every failure is silent: when it cannot be reached the model list is exactly what it
always was, without the extra detail.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import httpx

URL = 'https://models.dev/api.json'
# BioEZ's own service names on the left, the catalogue's provider ids on the right.
PROVIDERS = {'openai': 'openai', 'anthropic': 'anthropic', 'gemini': 'google'}
# The hosted services BioEZ reaches through an OpenAI-compatible endpoint. GitHub Models is not in
# the catalogue, and neither is Ollama, Publik or an endpoint somebody typed in: those get no detail.
ENDPOINTS = {
    'https://integrate.api.nvidia.com/v1': 'nvidia',
    'https://openrouter.ai/api/v1': 'openrouter',
}
FRESH_FOR = 7 * 24 * 60 * 60
# The published file is over 7 MB. Anything far larger than that is not the catalogue.
MAX_BYTES = 40_000_000
# Some networks swallow a connection instead of refusing it. Nobody waits longer than this for the
# extra detail: the download carries on behind the model list and is there the next time.
PATIENCE = 2.0
GIVE_UP_AFTER = 60
RETRY_AFTER = 15 * 60


def catalog_provider(provider: str, endpoint: str = '') -> str | None:
    """Which models.dev provider a BioEZ configuration corresponds to, if any."""
    if provider == 'compatible':
        return ENDPOINTS.get((endpoint or '').rstrip('/'))
    return PROVIDERS.get(provider or '')


def condense(raw) -> dict:
    """Keep only the services BioEZ offers, and only the four facts it shows.

    The published file is over 7 MB, almost all of it detail BioEZ never displays: pricing, release
    dates, knowledge cut-offs, every provider on the internet. What is kept here is a few tens of
    kilobytes, which is a reasonable thing to write into somebody's settings folder once a week.
    """
    wanted = set(PROVIDERS.values()) | set(ENDPOINTS.values())
    catalog: dict[str, dict] = {}
    for name, provider in (raw or {}).items():
        if name not in wanted or not isinstance(provider, dict):
            continue
        models = {}
        for model_id, model in (provider.get('models') or {}).items():
            if not isinstance(model_id, str) or not isinstance(model, dict):
                continue
            inputs = (model.get('modalities') or {}).get('input') or []
            context = (model.get('limit') or {}).get('context')
            models[model_id] = {
                'images': 'image' in inputs if isinstance(inputs, list) else False,
                'reasoning': bool(model.get('reasoning')),
                'tools': bool(model.get('tool_call')),
                'context': context if isinstance(context, int) and context > 0 else None,
            }
        if models:
            catalog[name] = models
    return catalog


class Catalog:
    """The condensed catalogue, kept in one file and refreshed at most once a week."""

    def __init__(self, path, client_factory=lambda: httpx.AsyncClient(follow_redirects=True)):
        self.path = Path(path)
        self.client_factory = client_factory
        self.refreshing = None
        self.failed_at = None

    def _stored(self):
        try:
            stored = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        if not isinstance(stored, dict):
            return None
        fetched, catalog = stored.get('fetched'), stored.get('catalog')
        if not isinstance(fetched, (int, float)) or not isinstance(catalog, dict):
            return None
        return {'fetched': fetched, 'catalog': catalog}

    async def _refresh(self) -> dict | None:
        try:
            catalog = await asyncio.wait_for(self._download(), GIVE_UP_AFTER)
        except asyncio.TimeoutError:
            catalog = None
        self.failed_at = None if catalog else time.monotonic()
        return catalog

    async def _download(self) -> dict | None:
        try:
            async with self.client_factory() as client:
                response = await client.get(URL, timeout=20)
            if response.status_code != 200 or len(response.content) > MAX_BYTES:
                return None
            catalog = condense(response.json())
        except Exception:
            # The catalogue is a courtesy. A service that is down, slow or answering with something
            # unexpected must never stop somebody choosing a model.
            return None
        if not catalog:
            return None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({'fetched': time.time(), 'catalog': catalog}), encoding='utf-8')
        except OSError:
            pass  # Usable in memory even when it cannot be kept.
        return catalog

    async def read(self) -> dict:
        """The catalogue, refreshed when stale. A stale copy beats none when the fetch fails."""
        stored = self._stored()
        if stored and time.time() - stored['fetched'] < FRESH_FOR:
            return stored['catalog']
        fallback = stored['catalog'] if stored else {}
        if self.failed_at is not None and time.monotonic() - self.failed_at < RETRY_AFTER:
            return fallback
        if self.refreshing is None or self.refreshing.done():
            self.refreshing = asyncio.create_task(self._refresh())
        done, _ = await asyncio.wait({self.refreshing}, timeout=PATIENCE)
        return (self.refreshing.result() if done else None) or fallback

    async def describe(self, models, provider: str, endpoint: str = '') -> list:
        """Each model as given, plus what the catalogue knows about it. Unknown models are unchanged."""
        name = catalog_provider(provider, endpoint)
        if not name:
            return models
        known = (await self.read()).get(name) or {}
        described = []
        for model in models:
            entry = known.get(model.get('id')) if isinstance(model, dict) else None
            described.append({**model, **entry} if entry else model)
        return described
