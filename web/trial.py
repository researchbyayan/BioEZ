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

SETTINGS = (
    'TRIAL_API_KEY',
    'TRIAL_API_KEYS',
    'TRIAL_API_URL',
    'TRIAL_CHAT_MODELS',
    'TRIAL_IMAGE_MODELS',
    'TRIAL_USES',
    'TRIAL_DAILY_MAX',
) + tuple(f'TRIAL_CHAT_{i}' for i in range(1, 31)) + tuple(f'TRIAL_IMAGE_{i}' for i in range(1, 31))
SECRET_FILE = '/etc/secrets/trial.env'  # where Render puts an uploaded secret file
CONFIG = {'provider': 'openai', 'model': 'Free Trial', 'api_key': 'trial'}
CALLS_PER_QUESTION = 2  # the answer, and one repair if its drawing was wrong
FIRST_WORD_SECONDS = 8
DEAD_MODEL_COOLDOWN = 600  # 10 minutes after 400/403/404 model failures
TIMEOUT_COOLDOWN = 300  # 5 minutes after first-word timeout
MAX_TRIES_PER_CALL = 4
SAME_ADDRESS = 4  # a shared network, such as a school, gets this many people's worth a day
MAX_GUESTS = 10
BUSY = 'The free questions are busy right now. Try again in a minute, or sign in and connect your own AI service.'
USED_UP = 'You have used today’s free questions. Sign in and connect your own AI service, or come back tomorrow.'
DAY_OVER = 'Today’s free questions are used up. Sign in and connect your own AI service, or come back tomorrow.'


NVIDIA_URL = 'https://integrate.api.nvidia.com/v1'
OPENROUTER_URL = 'https://openrouter.ai/api/v1'
NVIDIA_CHAT_FALLBACKS = (
    'nvidia/nemotron-3.5-lightning-30b-a3b',
    'z-ai/glm-5.3-flash',
    'google/gemma-3-12b-it',
    'google/gemma-3-4b-it',
)
NVIDIA_IMAGE_FALLBACKS = (
    'nvidia/cosmos-reason2-8b',
    'moonshotai/kimi-k3.1-pro',
    'nvidia/nemotron-3.5-super-vl-120b-a12b',
    'nvidia/nemotron-3-nano-omni-30b-a3b-reasoning',
    'qwen/qwen4-35b-a3b',
)
_MODEL_HEADING = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.:-]+$')
_NUMBERED_KEY = re.compile(r'^\d+[.)]\s*(\S+)\s*$')
_VISION_HINT = re.compile(r'(?:^|[-/_])(?:vl|vision|multimodal)(?:[-/_]|$)', re.IGNORECASE)


def read_settings(environ=os.environ) -> dict:
    """From the environment, or from an uploaded trial.env file (supports model headings + numbered keys)."""
    values, path = {}, Path(environ.get('TRIAL_ENV_FILE') or SECRET_FILE)
    chat_numbered, image_numbered, pairs = [], [], []
    if os.access(path, os.R_OK):
        current_model = ''
        for raw_line in path.read_text().splitlines():
            line = raw_line.strip()
            if not line or line.startswith('#'):
                continue
            numbered = _NUMBERED_KEY.match(line)
            if numbered and current_model:
                pairs.append((current_model, numbered.group(1).strip().strip('"\'')))
                continue
            if '=' in line:
                name, _, value = line.partition('=')
                key_name = name.strip()
                if re.fullmatch(r'[A-Z0-9_]+', key_name):
                    values[key_name] = value.strip().strip('"\'')
                    current_model = ''
                    continue
            if _MODEL_HEADING.match(line):
                current_model = line
    result = {name: environ.get(name) or values.get(name, '') for name in SETTINGS}
    # A key's own prefix says where it works; anything else uses TRIAL_API_URL.
    fallback = (result.get('TRIAL_API_URL') or '').rstrip('/')
    for model, key in pairs:
        url = NVIDIA_URL if key.startswith('nvapi-') else OPENROUTER_URL if key.startswith('sk-or-') else fallback
        if not url:
            continue
        (image_numbered if _VISION_HINT.search(model) else chat_numbered).append(f'{url}|{model}|{key}')
    for prefix, entries in (('TRIAL_CHAT_', chat_numbered), ('TRIAL_IMAGE_', image_numbered)):
        idx = 1
        for entry in entries:
            while idx <= 30 and result.get(f'{prefix}{idx}'):
                idx += 1
            if idx <= 30:
                result[f'{prefix}{idx}'] = entry
                idx += 1
    return result


def _allow_model(url: str, model: str) -> bool:
    # On OpenRouter only names ending in :free cost nothing, and anything else is never called.
    return bool(model) and (urlparse(url).hostname != 'openrouter.ai' or model.endswith(':free'))


def _interleave_by_model(slots):
    groups = {}
    for slot in slots:
        groups.setdefault(slot[1], []).append(slot)
    ordered = []
    while any(groups.values()):
        for model in list(groups):
            if groups[model]:
                ordered.append(groups[model].pop(0))
            if not groups[model]:
                del groups[model]
    return ordered


def _model_perm_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(hint in text for hint in ('not found', 'access denied', 'rejected this request', '404', '403', '400'))


def _parse_slot(raw: str) -> tuple[str, str, str] | None:
    """Parse 'url|model|key' or 'provider|url|model|key'."""
    parts = [part.strip() for part in (raw or '').split('|')]
    if len(parts) == 4:
        _, url, model, key = parts
    elif len(parts) == 3:
        url, model, key = parts
    else:
        return None
    url = url.rstrip('/')
    if not (url.startswith(('http://', 'https://')) and model and key and _allow_model(url, model)):
        return None
    return url, model, key


class Guest:
    def __init__(self, name, used, day=''):
        self.name, self.used, self.day = name, used, day
        self.asking, self.calls, self.answer, self.failed = False, 0, '', False


class Trial:
    def __init__(self, settings, provider=Provider):
        self.url = (settings.get('TRIAL_API_URL') or 'https://openrouter.ai/api/v1').rstrip('/')
        self.uses, self.daily = int(settings.get('TRIAL_USES') or 5), int(settings.get('TRIAL_DAILY_MAX') or 50)
        shared_keys = [k.strip() for k in (settings.get('TRIAL_API_KEYS') or '').split(',') if k.strip()]
        if settings.get('TRIAL_API_KEY') and settings['TRIAL_API_KEY'] not in shared_keys:
            shared_keys.insert(0, settings['TRIAL_API_KEY'].strip())
        self.chat_models = self._models(settings.get('TRIAL_CHAT_MODELS'))
        self.image_models = self._models(settings.get('TRIAL_IMAGE_MODELS'))
        self.chat_slots = self._slots(settings, 'TRIAL_CHAT_', self.chat_models, shared_keys)
        self.image_slots = self._slots(settings, 'TRIAL_IMAGE_', self.image_models, shared_keys)
        if not self.chat_slots:
            raise RuntimeError('TRIAL_CHAT_MODELS / TRIAL_CHAT_1..30 has no free model in it.')
        self.key = self.chat_slots[0][2]
        self._chat_cursor = 0
        self._image_cursor = 0
        self._known_good_chat = []
        self._known_good_image = []
        self._dead_models: dict[str, float] = {}
        self.provider = provider
        self.secret = hmac.new(self.key.encode(), b'bioez trial cookie', hashlib.sha256).digest()
        self.guests: collections.OrderedDict[str, Guest] = collections.OrderedDict()
        self.day, self.calls, self.addresses = '', 0, collections.Counter()

    def _models(self, value):
        names = [name.strip() for name in (value or '').split(',') if name.strip()]
        return [name for name in names if _allow_model(self.url, name)]

    def _slots(self, settings, prefix, models, shared_keys):
        slots = []
        for i in range(1, 31):
            parsed = _parse_slot(settings.get(f'{prefix}{i}', ''))
            if parsed:
                slots.append(parsed)
        # Every key counts: numbered slots first, then the shared key (OpenRouter by default) with its models.
        for model in models:
            for key in shared_keys:
                slots.append((self.url, model, key))
        return _interleave_by_model(list(dict.fromkeys(slots)))

    @classmethod
    def from_environment(cls):
        settings = read_settings()
        has_any = bool(settings.get('TRIAL_API_KEY') or settings.get('TRIAL_API_KEYS') or any(settings.get(f'TRIAL_CHAT_{i}') for i in range(1, 31)))
        return cls(settings) if has_any else None

    def _is_cooled_down(self, model: str) -> bool:
        until = self._dead_models.get(model)
        if until is None:
            return False
        if time.monotonic() >= until:
            del self._dead_models[model]
            return False
        return True

    def _next_slots(self, pictures: bool):
        pool = self.image_slots if pictures else self.chat_slots
        if pictures and not pool:
            nv_keys = list(dict.fromkeys(key for url, _, key in self.chat_slots if url == NVIDIA_URL and key.startswith('nvapi-')))
            pool = [(NVIDIA_URL, model, key) for model in NVIDIA_IMAGE_FALLBACKS for key in nv_keys]
        if not pool:
            return []
        if pictures:
            start = self._image_cursor % len(pool)
            self._image_cursor = (start + 1) % len(pool)
            rotated = pool[start:] + pool[:start]
            good = self._known_good_image
        else:
            start = self._chat_cursor % len(pool)
            self._chat_cursor = (start + 1) % len(pool)
            rotated = pool[start:] + pool[:start]
            nv_keys = list(dict.fromkeys(key for url, _, key in pool if url == NVIDIA_URL and key.startswith('nvapi-')))
            if nv_keys:
                extra = _interleave_by_model([(NVIDIA_URL, model, key) for model in NVIDIA_CHAT_FALLBACKS for key in nv_keys])
                extra_set = set(extra)
                non_nv = [s for s in rotated if not (s[0] == NVIDIA_URL and s[2].startswith('nvapi-'))]
                nv_rest = [s for s in rotated if s[0] == NVIDIA_URL and s[2].startswith('nvapi-') and s not in extra_set]
                rotated = non_nv + extra + nv_rest
            good = self._known_good_chat
        active = [s for s in rotated if not self._is_cooled_down(s[1])]
        ordered = active or rotated
        if good:
            return [s for s in ordered if s[1] in good] + [s for s in ordered if s[1] not in good]
        return ordered

    def _sign(self, text):
        return hmac.new(self.secret, text.encode(), hashlib.sha256).hexdigest()[:32]

    def _today(self) -> str:
        today = time.strftime('%Y-%m-%d', time.gmtime())
        if today != self.day:
            self.day, self.calls = today, 0
            self.addresses.clear()
        return today

    def _sync_guest_day(self, guest: Guest) -> str:
        today = self._today()
        if guest.day != today:
            guest.day = today
            guest.used = 0
        return today

    def cookie(self, guest):
        self._sync_guest_day(guest)
        text = f'{guest.name}.{guest.used}.{guest.day}'
        return text + '.' + self._sign(text)

    def guest(self, cookie) -> Guest:
        today = self._today()
        raw = cookie or ''
        match4 = re.fullmatch(r'(([a-f0-9]{32})\.(\d{1,4})\.(\d{4}-\d{2}-\d{2}))\.([a-f0-9]{32})', raw)
        if match4 and hmac.compare_digest(self._sign(match4[1]), match4[5]):
            name = match4[2]
            cookie_used, cookie_day = int(match4[3]), match4[4]
            used = cookie_used if cookie_day == today else 0
        else:
            match3 = re.fullmatch(r'(([a-f0-9]{32})\.(\d{1,4}))\.([a-f0-9]{32})', raw)
            if match3 and hmac.compare_digest(self._sign(match3[1]), match3[4]):
                # Legacy 3-part cookie: preserve guest identity and reset daily counter for today.
                name, used = match3[2], 0
            else:
                name, used = secrets.token_hex(16), 0
        guest = self.guests.get(name)
        if guest is None:
            guest = self.guests[name] = Guest(name, used, today)
            while len(self.guests) > 20000:
                self.guests.popitem(last=False)
        elif guest.day != today:
            guest.day = today
            guest.used = 0
        self.guests.move_to_end(name)
        return guest

    def left(self, guest) -> int:
        self._sync_guest_day(guest)
        return max(0, self.uses - guest.used)

    def refusal(self, guest, address) -> str:
        self._sync_guest_day(guest)
        if not self.left(guest):
            return USED_UP
        if self.calls >= self.daily or self.addresses[address] >= self.uses * SAME_ADDRESS:
            return DAY_OVER
        return ''

    def begin(self, guest):
        guest.asking, guest.calls, guest.answer, guest.failed = True, 0, '', False

    def finish(self, guest, address):
        """Only a question the AI answered counts; sums and failures are free."""
        self._sync_guest_day(guest)
        guest.asking = False
        if address and guest.answer and not guest.failed:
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
        tries = 0
        skip_models = set()
        for url, model, key in self._next_slots(pictures):
            if model in skip_models:
                continue
            if tries >= 8:
                break
            self._today()
            if self.calls >= self.daily:
                break
            self.calls += 1
            tries += 1
            config = {'provider': 'compatible', 'endpoint': url, 'model': model}
            source = self.provider(config, key, transport=PublicOnlyTransport()).stream(messages, system=system).__aiter__()
            said = []
            try:
                said.append(await asyncio.wait_for(source.__anext__(), 20 if pictures else FIRST_WORD_SECONDS))
                yield said[0]
                async for chunk in source:
                    said.append(chunk)
                    yield chunk
            except (ProviderError, asyncio.TimeoutError, StopAsyncIteration) as exc:
                print(f'[trial] slot failed model={model} err={type(exc).__name__}: {str(exc)[:140]}', flush=True)
                skip_models.add(model)
                if isinstance(exc, asyncio.TimeoutError):
                    self._dead_models[model] = time.monotonic() + TIMEOUT_COOLDOWN
                elif _model_perm_error(exc):
                    self._dead_models[model] = time.monotonic() + DEAD_MODEL_COOLDOWN
                if said:
                    break  # part of an answer is already on its way, so another model cannot take over
                continue
            finally:
                await source.aclose()
            guest.answer = ''.join(said)
            self._dead_models.pop(model, None)
            target = self._known_good_image if pictures else self._known_good_chat
            if model not in target:
                target.insert(0, model)
            return
        if guest.answer:
            yield guest.answer
            return
        guest.failed = True
        raise ProviderError(BUSY)
