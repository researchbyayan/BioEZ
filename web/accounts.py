"""Signing in on the web: the same accounts as the desktop app, through the same Neon Auth service."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
from urllib.parse import urlparse

import httpx

AUTH_URL = os.environ.get('BIOEZ_NEON_AUTH_BASE_URL', 'https://ep-fancy-bar-beg72s8c.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth').rstrip('/')
AUTH_ORIGIN = '{0.scheme}://{0.netloc}'.format(urlparse(AUTH_URL))
EMAIL_RE = re.compile(r'^[^@\s]+@[^@\s]+\.[^@\s]+$')


class SignInError(Exception):
    def __init__(self, message, code=''):
        super().__init__(message)
        self.code = code


def new_client():
    return httpx.AsyncClient(timeout=httpx.Timeout(12, connect=6), follow_redirects=False)


def clean_email(value) -> str:
    email = value.strip() if isinstance(value, str) else ''
    if len(email) > 254 or not EMAIL_RE.match(email):
        raise SignInError('Enter a valid email address.')
    return email


def claims(token: str) -> dict:
    """What a sign-in token says. It came straight from the sign-in service, and the backup service checks its signature."""
    try:
        payload = token.split('.')[1]
        value = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    except (IndexError, ValueError):
        value = {}
    if not isinstance(value, dict) or not value.get('sub'):
        raise SignInError('Could not start your session. Try again.')
    return value


def _cookies(response, previous='') -> str:
    jar = dict(pair.split('=', 1) for pair in previous.split('; ') if '=' in pair)
    for cookie in response.headers.get_list('set-cookie'):
        name, _, value = cookie.split(';')[0].partition('=')
        if not value or re.search(r';\s*max-age=0\b', cookie, re.I):
            jar.pop(name, None)
        else:
            jar[name] = value
    return '; '.join(f'{name}={value}' for name, value in jar.items())


def _body(response) -> dict:
    try:
        value = response.json()
    except ValueError:
        value = {}
    return value if isinstance(value, dict) else {}


async def _identity(client, cookie, method, user=None) -> dict:
    response = await client.get(AUTH_URL + '/token', headers={'Cookie': cookie})
    token = _body(response).get('token')
    if response.status_code != 200 or not isinstance(token, str) or token.count('.') != 2:
        return {}
    said = {**claims(token), **{k: v for k, v in (user or {}).items() if k in ('name', 'email') and v}}
    return {'token': token, 'method': method, 'name': str(said.get('name') or '')[:120], 'email': str(said.get('email') or '')[:254],
            'key': hashlib.sha256(said['sub'].encode()).hexdigest()[:16]}


async def email_sign_in(client, email, password, signup=False) -> dict:
    email = clean_email(email)
    if not isinstance(password, str) or not 8 <= len(password) <= 200:
        raise SignInError('Password must be at least 8 characters.')
    details = {'email': email, 'password': password, **({'name': email.split('@')[0]} if signup else {})}
    response = await client.post(AUTH_URL + ('/sign-up/email' if signup else '/sign-in/email'), json=details, headers={'Origin': AUTH_ORIGIN})
    body = _body(response)
    if response.status_code >= 400:
        code = str(body.get('code') or '').upper()
        if 'VERIF' in code:
            raise SignInError('Please confirm your email address first. Check your inbox, or select “Resend Confirmation Email”.', 'EMAIL_NOT_VERIFIED')
        if signup and 'ALREADY_EXISTS' in code:
            raise SignInError('An account with this email already exists. Log in instead, or select “Forgot or Set Password?” if you signed up with Google.', 'ACCOUNT_EXISTS')
        if response.status_code == 429:
            raise SignInError('Too many attempts. Wait a minute, then try again.')
        if not signup and response.status_code < 500:
            raise SignInError('Incorrect email or password. If you signed up with Google, select “Forgot or Set Password?” to add one.', 'PASSWORD_UNAVAILABLE_OR_WRONG')
        raise SignInError('Could not create your account. Try again.' if signup else 'Sign-in is unavailable right now. Try again in a minute.')
    identity = await _identity(client, _cookies(response), 'email', {'email': email, **(body.get('user') or {})})
    if not identity:
        if signup:
            raise SignInError(f'Account created! Check {email} to confirm your email, then log in.', 'VERIFY_EMAIL')
        raise SignInError('Could not start your session. Try again.')
    return identity


async def start_google(client, callback) -> tuple[str, str]:
    origin = '{0.scheme}://{0.netloc}'.format(urlparse(callback))
    response = await client.post(AUTH_URL + '/sign-in/social', json={'provider': 'google', 'callbackURL': callback}, headers={'Origin': origin})
    url, challenge = _body(response).get('url'), _cookies(response)
    if response.status_code != 200 or not challenge or not isinstance(url, str) or urlparse(url).scheme != 'https':
        raise SignInError('Google sign-in is not available here yet. Use your email address instead.')
    return url, challenge


async def finish_google(client, verifier, challenge, origin) -> dict:
    response = await client.get(AUTH_URL + '/get-session', params={'neon_auth_session_verifier': verifier}, headers={'Cookie': challenge, 'Origin': origin})
    identity = await _identity(client, _cookies(response, challenge), 'google') if response.status_code == 200 else {}
    if not identity:
        raise SignInError('Google sign-in did not finish. Try again.')
    return identity


async def reset_password(client, email) -> str:
    email = clean_email(email)
    response = await client.post(AUTH_URL + '/request-password-reset', json={'email': email, 'redirectTo': AUTH_URL + '/reset-password'}, headers={'Origin': AUTH_ORIGIN})
    if response.status_code >= 400:
        raise SignInError('Could not send the reset email. Try again.')
    return f'If an account exists for {email}, we sent a link to set or reset your password.'


async def resend_confirmation(client, email) -> str:
    email = clean_email(email)
    response = await client.post(AUTH_URL + '/send-verification-email', json={'email': email}, headers={'Origin': AUTH_ORIGIN})
    if response.status_code >= 400:
        raise SignInError('Could not send the confirmation email. Try again.')
    return f'Confirmation email sent to {email}. Check your inbox and spam folder.'
