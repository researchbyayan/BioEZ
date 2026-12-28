"""A few free questions before signing in, paid for by one LabEZ key.

The key stays in this module: a guest's own copy of BioEZ only ever holds a placeholder, so nothing a guest can
ask for contains it. Counts are kept in memory, with a signed cookie so a restart does not hand out new questions.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import hmac
import os
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlparse

from bioez.providers import Provider, ProviderError

from .net import PublicOnlyTransport

SETTINGS = ('TRIAL_API_KEY', 'TRIAL_API_URL', 'TRIAL_CHAT_MODELS', 'TRIAL_IMAGE_MODELS', 'TRIAL_USES', 'TRIAL_DAILY_MAX')
SECRET_FILE = '/etc/secrets/trial.env'  # where Render puts an uploaded secret file
CONFIG = {'provider': 'openai', 'model': 'Free Trial', 'api_key': 'trial'}
CALLS_PER_QUESTION = 2  # the answer, and one repair if its drawing was wrong
FIRST_WORD_SECONDS = 45
SAME_ADDRESS = 4  # a shared network, such as a school, gets this many people's worth a day
MAX_GUESTS = 10
BUSY = 'The free questions are busy right now. Try again in a minute, or sign in and connect your own AI service.'
USED_UP = 'You have used your free questions. Sign in and connect your own AI service to keep going.'
DAY_OVER = 'Today’s free questions are used up. Sign in and connect your own AI service, or come back tomorrow.'


def read_settings(environ=os.environ) -> dict:
    """From the environment, or from an uploaded trial.env file."""
    values, path = {}, Path(environ.get('TRIAL_ENV_FILE') or SECRET_FILE)
    if os.access(path, os.R_OK):
        for line in path.read_text().splitlines():
            name, found, value = line.partition('=')
            if found and not name.strip().startswith('#'):
                values[name.strip()] = value.strip().strip('"\'')
    return {name: environ.get(name) or values.get(name, '') for name in SETTINGS}


class Guest:
    def __init__(self, name, used):
        self.name, self.used = name, used
        self.asking, self.calls, self.answer, self.failed = False, 0, '', False


class Trial:
    def __init__(self, settings, provider=Provider):
        self.key, self.url = settings['TRIAL_API_KEY'], (settings.get('TRIAL_API_URL') or 'https://openrouter.ai/api/v1').rstrip('/')
        self.uses, self.daily = int(settings.get('TRIAL_USES') or 5), int(settings.get('TRIAL_DAILY_MAX') or 50)
        self.chat_models, self.image_models = self._models(settings.get('TRIAL_CHAT_MODELS')), self._models(settings.get('TRIAL_IMAGE_MODELS'))
        if not self.chat_models:
            raise RuntimeError('TRIAL_CHAT_MODELS has no free model in it.')
        self.provider = provider
        self.secret = hmac.new(self.key.encode(), b'bioez trial cookie', hashlib.sha256).digest()
        self.guests: collections.OrderedDict[str, Guest] = collections.OrderedDict()
        self.day, self.calls, self.addresses = '', 0, collections.Counter()

    def _models(self, value):
        names = [name.strip() for name in (value or '').split(',') if name.strip()]
        # On OpenRouter only names ending in :free cost nothing, and anything else is never called.
        return [name for name in names if name.endswith(':free')] if urlparse(self.url).hostname == 'openrouter.ai' else names

    @classmethod
    def from_environment(cls):
        settings = read_settings()
        return cls(settings) if settings['TRIAL_API_KEY'] else None

    def _sign(self, text):
        return hmac.new(self.secret, text.encode(), hashlib.sha256).hexdigest()[:32]

    def cookie(self, guest):
        text = f'{guest.name}.{guest.used}'
        return text + '.' + self._sign(text)

    def guest(self, cookie) -> Guest:
        match = re.fullmatch(r'(([a-f0-9]{32})\.(\d{1,4}))\.([a-f0-9]{32})', cookie or '')
        if match and hmac.compare_digest(self._sign(match[1]), match[4]):
            name, used = match[2], int(match[3])
        else:
            name, used = secrets.token_hex(16), 0
        guest = self.guests.get(name)
        if guest is None:
            guest = self.guests[name] = Guest(name, used)
            while len(self.guests) > 20000:
                self.guests.popitem(last=False)
        self.guests.move_to_end(name)
        return guest

    def _today(self):
        today = time.strftime('%Y-%m-%d', time.gmtime())
        if today != self.day:
            self.day, self.calls = today, 0
            self.addresses.clear()

    def left(self, guest) -> int:
        return max(0, self.uses - guest.used)

    def refusal(self, guest, address) -> str:
        self._today()
        if not self.left(guest):
            return USED_UP
        if self.calls >= self.daily or self.addresses[address] >= self.uses * SAME_ADDRESS:
            return DAY_OVER
        return ''

    def begin(self, guest):
        guest.asking, guest.calls, guest.answer, guest.failed = True, 0, '', False

    def finish(self, guest, address):
        """Only a question the AI answered counts; sums and failures are free."""
        guest.asking = False
        if guest.answer and not guest.failed:
            guest.used += 1
            self.addresses[address] += 1

    def provider_for(self, guest):
        trial = self

        class TrialProvider:
            def __init__(self, _config, _key):
                pass

            def image_support(self):
                return 'supported'

            async def models(self):
                return []

            def stream(self, messages, system=None):
                return trial.stream(guest, messages, system)
        return TrialProvider

    async def stream(self, guest, messages, system):
        if (system or '').startswith('Reply exactly as instructed'):
            yield ''  # naming a chat is not worth one of the day's calls: it keeps the question as its name
            return
        if guest.calls >= CALLS_PER_QUESTION:
            yield guest.answer  # no more tries: the best answer so far is kept
            return
        pictures = any(isinstance(m['content'], dict) and m['content'].get('images') for m in messages)
        guest.calls += 1
        for model in self.image_models if pictures else self.chat_models:
            self._today()
            if self.calls >= self.daily:
                break
            self.calls += 1
            config = {'provider': 'compatible', 'endpoint': self.url, 'model': model}
            source = self.provider(config, self.key, transport=PublicOnlyTransport()).stream(messages, system=system).__aiter__()
            said = []
            try:
                said.append(await asyncio.wait_for(source.__anext__(), FIRST_WORD_SECONDS))
                yield said[0]
                async for chunk in source:
                    said.append(chunk)
                    yield chunk
            except (ProviderError, asyncio.TimeoutError, StopAsyncIteration):
                if said:
                    break  # part of an answer is already on its way, so another model cannot take over
                continue
            finally:
                await source.aclose()
            guest.answer = ''.join(said)
            return
        if guest.answer:
            yield guest.answer
            return
        guest.failed = True
        raise ProviderError(BUSY)
