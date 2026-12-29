const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const { PassThrough } = require('node:stream');
const {
  BACKEND_TIMEOUT_MS,
  DEFAULT_CLOUD_HISTORY_URL,
  OPENROUTER_CALLBACK_HEADERS,
  isKnownPublikSubject,
  isIsolatedTempProfile,
  allowSkipSignIn,
  allowTestSignInOverride,
  allowPublikSelfTest,
  resolveCloudHistoryEndpoint,
  buildBackendEnv,
  restoreReturningPublikAccount,
  renewIdentity,
  restoreIdentity,
  resolveActiveAccountMethod,
  sendToWindow,
  safeExternalLink,
  parseCallbackUrl,
  waitForBackendReady,
  waitForBackendHealth,
  restoreAccountSession,
  fetchWithBackendTimeout,
  createFatalErrorHandler,
  createUnhandledRejectionHandler,
} = require('./main-helpers.cjs');

test('restoreAccountSession resets backingUp and reopens history before restarting backup', async () => {
  const calls = [];
  const account = { subject: 'sub-1', cloudToken: 'tok-1', backingUp: true };
  await restoreAccountSession(account, {
    openHistory: async (subject, token) => {
      assert.equal(account.backingUp, false);
      calls.push(['openHistory', subject, token]);
    },
    startBackup: async () => {
      calls.push(['startBackup']);
    },
  });
  assert.deepEqual(calls, [
    ['openHistory', 'sub-1', 'tok-1'],
    ['startBackup'],
  ]);

  // No-op when no account is open.
  let called = false;
  await restoreAccountSession(null, {
    openHistory: async () => { called = true; },
    startBackup: async () => { called = true; },
  });
  assert.equal(called, false);
});

test('waitForBackendReady resolves immediately on stdout ready JSON line and rejects on exit or timeout', async () => {
  const stdout = new PassThrough();
  const service = new EventEmitter();
  service.kill = () => {};
  const pending = waitForBackendReady({ stdout, service, timeoutMs: 2000 });
  stdout.write('non-json log line\n');
  stdout.write('{"ready":false,"port":1234}\n');
  stdout.write('{"ready":true,"port":48123}\n');
  const result = await pending;
  assert.equal(result.port, 48123);
  assert.equal(result.url, 'http://127.0.0.1:48123');
  assert.equal(result.service, service);

  const exitStdout = new PassThrough();
  const exitService = new EventEmitter();
  exitService.kill = () => {};
  const exitPromise = waitForBackendReady({ stdout: exitStdout, service: exitService, timeoutMs: 2000 });
  exitService.emit('exit', 1);
  await assert.rejects(exitPromise, /exited during startup/);

  const timeoutStdout = new PassThrough();
  const timeoutService = new EventEmitter();
  let killed = false;
  timeoutService.kill = () => { killed = true; };
  await assert.rejects(
    () => waitForBackendReady({ stdout: timeoutStdout, service: timeoutService, timeoutMs: 15 }),
    /did not start/
  );
  assert.equal(killed, true);
});

test('waitForBackendHealth kills wedged child via onTimeout when health never succeeds', async () => {
  let killed = false;
  await assert.rejects(
    () => waitForBackendHealth({
      baseURL: 'http://127.0.0.1:9999',
      token: 'secret',
      attempts: 2,
      delayMs: 1,
      fetchImpl: async () => ({ ok: false }),
      onTimeout: () => { killed = true; },
    }),
    /startup health check/
  );
  assert.equal(killed, true);

  let killedWhenOk = false;
  await waitForBackendHealth({
    baseURL: 'http://127.0.0.1:9999',
    token: 'secret',
    attempts: 2,
    delayMs: 1,
    fetchImpl: async () => ({ ok: true }),
    onTimeout: () => { killedWhenOk = true; },
  });
  assert.equal(killedWhenOk, false);

  // Superseded backend must stop polling without triggering onTimeout on a newer child.
  let killedWhenStale = false;
  let stale = false;
  await assert.rejects(
    () => waitForBackendHealth({
      baseURL: 'http://127.0.0.1:9999',
      token: 'secret',
      attempts: 5,
      delayMs: 1,
      isStale: () => stale,
      fetchImpl: async () => { stale = true; return { ok: false }; },
      onTimeout: () => { killedWhenStale = true; },
    }),
    /restarted during startup/
  );
  assert.equal(killedWhenStale, false);
});

test('sendToWindow guards null and destroyed windows', () => {
  assert.equal(sendToWindow(null, 'bioez:event', { type: 'error' }), false);
  let sent = null;
  const destroyed = { isDestroyed: () => true, webContents: { send: () => { sent = 'bad'; } } };
  assert.equal(sendToWindow(destroyed, 'bioez:event', { type: 'error' }), false);
  assert.equal(sent, null);

  const live = { isDestroyed: () => false, webContents: { send: (ch, v) => { sent = [ch, v]; } } };
  assert.equal(sendToWindow(live, 'bioez:event', { type: 'error' }), true);
  assert.deepEqual(sent, ['bioez:event', { type: 'error' }]);
});

test('safeExternalLink and parseCallbackUrl guard malformed or disallowed URLs', () => {
  const hosts = ['github.com', 'openrouter.ai'];
  assert.equal(safeExternalLink('https://github.com/researchbyayan/BioEZ', hosts), 'https://github.com/researchbyayan/BioEZ');
  assert.equal(safeExternalLink('mailto:user@example.com', hosts), 'mailto:user@example.com');
  assert.equal(safeExternalLink('http://github.com/test', hosts), null);
  assert.equal(safeExternalLink('https://evil.example/path', hosts), null);
  assert.equal(safeExternalLink('javascript:alert(1)', hosts), null);
  assert.equal(safeExternalLink('not a valid url', hosts), null);

  const parsed = parseCallbackUrl('/callback?code=abc&state=123');
  assert.equal(parsed.pathname, '/callback');
  assert.equal(parsed.searchParams.get('code'), 'abc');
  assert.equal(parseCallbackUrl('http://[invalid'), null);
});

test('fetchWithBackendTimeout enforces default timeout for plain calls and respects explicit signal', async () => {
  assert.ok(BACKEND_TIMEOUT_MS > 300_000);
  await assert.rejects(
    () => fetchWithBackendTimeout({
      url: 'http://127.0.0.1:9999/config/test',
      method: 'POST',
      token: 'tok',
      timeoutMs: 30,
      fetchImpl: (_url, opts) => new Promise((_resolve, reject) => {
        opts.signal.addEventListener('abort', () => reject(opts.signal.reason), { once: true });
      }),
    }),
    /took too long/
  );

  let receivedSignal = null;
  const controller = new AbortController();
  const res = await fetchWithBackendTimeout({
    url: 'http://127.0.0.1:9999/chat',
    method: 'POST',
    token: 'tok',
    body: { text: 'hi' },
    signal: controller.signal,
    fetchImpl: async (_url, opts) => {
      receivedSignal = opts.signal;
      return { ok: true, json: async () => ({ ok: true }) };
    },
  });
  assert.equal(receivedSignal, controller.signal);
  assert.equal(res.ok, true);
});

test('createFatalErrorHandler shows one clean error without secrets, runs cleanup, and exits once', () => {
  const calls = [];
  const handle = createFatalErrorHandler({
    onCleanup: () => calls.push('cleanup'),
    showErrorBox: (title, body) => calls.push(['dialog', title, body]),
    exit: code => calls.push(['exit', code]),
  });
  handle(new Error('Bearer secret-token-value'));
  handle(new Error('second error should be ignored'));
  assert.equal(calls.length, 3);
  assert.equal(calls[0], 'cleanup');
  assert.equal(calls[1][0], 'dialog');
  assert.ok(!calls[1][1].includes('secret-token-value'));
  assert.ok(!calls[1][2].includes('secret-token-value'));
  assert.deepEqual(calls[2], ['exit', 1]);
});

test('restoreReturningPublikAccount opens own history when app token is absent and never guesses when subject is unknown', async () => {
  const knownSubject = 'publik-' + 'a'.repeat(32);

  // Returning Publik user without app token but with known subject: opens own history, no write/move/delete.
  const openedCalls = [];
  let ensureCalled = false;
  let writeCalled = false;
  let state = null;
  const resKnown = await restoreReturningPublikAccount({
    savedAccount: { method: 'publik', subject: knownSubject },
    hasAppToken: false,
    ensureSignedIn: async () => { ensureCalled = true; },
    toHistorySession: () => null,
    waitForBackend: async () => {},
    openHistory: async (subject, token) => openedCalls.push([subject, token]),
    matchService: async () => {},
    writeAccount: async () => { writeCalled = true; },
    setPublikState: s => { state = s; },
  });
  assert.equal(ensureCalled, false);
  assert.equal(writeCalled, false);
  assert.deepEqual(state, { verified: false, locked: true });
  assert.deepEqual(openedCalls, [[knownSubject, '']]);
  assert.deepEqual(resKnown, { opened: true, subject: knownSubject });
  assert.equal(resolveActiveAccountMethod({
    savedAccount: { method: 'publik', subject: knownSubject },
    googleIdentity: undefined,
    openAccount: { subject: knownSubject, cloudToken: '', backingUp: false },
    skipGate: false,
  }), 'publik');

  // Returning Publik user without app token and with no known subject: never opens shared store, shows sign-in.
  const unknownOpened = [];
  let unknownWritten = false;
  for (const badAccount of [{ method: 'publik' }, { method: 'publik', subject: '' }, { method: 'publik', subject: 'not-a-publik-id' }]) {
    const resUnknown = await restoreReturningPublikAccount({
      savedAccount: badAccount,
      hasAppToken: false,
      ensureSignedIn: async () => { throw new Error('should not be called'); },
      toHistorySession: () => null,
      waitForBackend: async () => {},
      openHistory: async (subject, token) => unknownOpened.push([subject, token]),
      matchService: async () => {},
      writeAccount: async () => { unknownWritten = true; },
      setPublikState: () => {},
    });
    assert.deepEqual(resUnknown, { opened: false, subject: null });
    assert.equal(resolveActiveAccountMethod({
      savedAccount: badAccount,
      googleIdentity: undefined,
      openAccount: null,
      skipGate: false,
    }), null);
  }
  assert.equal(unknownOpened.length, 0);
  assert.equal(unknownWritten, false);

  // Returning Publik user WITH app token whose sign-in fails still opens own history if subject is known,
  // and falls back to sign-in if subject is missing.
  const fallbackOpened = [];
  const resFallback = await restoreReturningPublikAccount({
    savedAccount: { method: 'publik', subject: knownSubject },
    hasAppToken: true,
    ensureSignedIn: async () => { throw new Error('offline'); },
    toHistorySession: () => null,
    waitForBackend: async () => {},
    openHistory: async (subject, token) => fallbackOpened.push([subject, token]),
    matchService: async () => {},
    writeAccount: async () => {},
    setPublikState: () => {},
  });
  assert.deepEqual(resFallback, { opened: true, subject: knownSubject });
  assert.deepEqual(fallbackOpened, [[knownSubject, '']]);

  assert.equal(isKnownPublikSubject(knownSubject), true);
  assert.equal(isKnownPublikSubject('publik-short'), false);
  assert.equal(resolveActiveAccountMethod({
    savedAccount: { method: 'publik' },
    googleIdentity: undefined,
    openAccount: null,
    skipGate: true,
  }), 'publik');
});

test('packaged app restricts test-only env vars while allowing isolated temporary smoke profiles', async t => {
  const tmpBase = await fs.mkdtemp(path.join(os.tmpdir(), 'bioez-tmp-root-'));
  const isolatedProfile = await fs.mkdtemp(path.join(tmpBase, 'BioEZ smoke profile '));
  const outsideDir = await fs.mkdtemp(path.join(os.tmpdir(), 'bioez-outside-'));
  const escapedLink = path.join(tmpBase, 'escape-link');
  await fs.symlink(outsideDir, escapedLink);
  t.after(async () => {
    await fs.rm(tmpBase, { recursive: true, force: true });
    await fs.rm(outsideDir, { recursive: true, force: true });
  });

  // isIsolatedTempProfile accepts strict subdirectory inside tmpBase and rejects root, traversal, and symlink escape.
  assert.equal(isIsolatedTempProfile(isolatedProfile, tmpBase), true);
  assert.equal(isIsolatedTempProfile(tmpBase, tmpBase), false);
  assert.equal(isIsolatedTempProfile('', tmpBase), false);
  assert.equal(isIsolatedTempProfile(path.join(tmpBase, '..', path.basename(outsideDir)), tmpBase), false);
  assert.equal(isIsolatedTempProfile(escapedLink, tmpBase), false);

  // BIOEZ_TEST_SKIP_PUBLIK in packaged mode requires BOTH BIOEZ_SESSION_ONLY=1 AND an isolated temp profile.
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1' }, false, tmpBase), true);
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1' }, true, tmpBase), false);
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1', BIOEZ_PROFILE: isolatedProfile }, true, tmpBase), false);
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1', BIOEZ_SESSION_ONLY: '1', BIOEZ_PROFILE: outsideDir }, true, tmpBase), false);
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1', BIOEZ_SESSION_ONLY: '1', BIOEZ_PROFILE: escapedLink }, true, tmpBase), false);
  assert.equal(allowSkipSignIn({ BIOEZ_TEST_SKIP_PUBLIK: '1', BIOEZ_SESSION_ONLY: '1', BIOEZ_PROFILE: isolatedProfile }, true, tmpBase), true);

  // BIOEZ_TEST_SIGN_IN never works when packaged; PUBLIK_SELF_TEST=1 is allowed in both dev and packaged builds.
  assert.equal(allowTestSignInOverride({ BIOEZ_TEST_SIGN_IN: '1' }, false), true);
  assert.equal(allowTestSignInOverride({ BIOEZ_TEST_SIGN_IN: '1' }, true), false);
  assert.equal(allowPublikSelfTest({ PUBLIK_SELF_TEST: '1' }, false), true);
  assert.equal(allowPublikSelfTest({ PUBLIK_SELF_TEST: '1' }, true), true);
  for (const val of ['0', '', 'true', undefined]) {
    const env = val === undefined ? {} : { PUBLIK_SELF_TEST: val };
    assert.equal(allowPublikSelfTest(env, false), false);
    assert.equal(allowPublikSelfTest(env, true), false);
  }

  // BIOEZ_CLOUD_HISTORY_URL allows empty local-only opt-out in packaged mode, but ignores non-empty redirects.
  assert.equal(resolveCloudHistoryEndpoint({ BIOEZ_CLOUD_HISTORY_URL: '' }, true), '');
  assert.equal(resolveCloudHistoryEndpoint({ BIOEZ_CLOUD_HISTORY_URL: 'https://evil.example/history' }, true), DEFAULT_CLOUD_HISTORY_URL);
  assert.equal(resolveCloudHistoryEndpoint({ BIOEZ_CLOUD_HISTORY_URL: 'https://custom.example/history/' }, false), 'https://custom.example/history');

  // buildBackendEnv strips eval capture, credentials file override, and model decision override when packaged,
  // even when BIOEZ_PROFILE is set.
  const rawEnv = {
    BIOEZ_PROFILE: isolatedProfile,
    BIOEZ_EVAL_CAPTURE: '/tmp/dump',
    BIOEZ_CREDENTIALS_FILE: '/tmp/stolen.json',
    BIOEZ_MODEL_DECISIONS: '0',
    BIOEZ_PRIMER3_DIR: '/tmp/untrusted-primer3',
    BIOEZ_ASSETS_MANIFEST: '/tmp/untrusted-manifest.json',
  };
  const pkgEnv = buildBackendEnv(rawEnv, { isPackaged: true, token: 'tok', dataDir: isolatedProfile, cloudHistoryEndpoint: DEFAULT_CLOUD_HISTORY_URL });
  assert.equal(pkgEnv.BIOEZ_EVAL_CAPTURE, '');
  assert.equal(pkgEnv.BIOEZ_CREDENTIALS_FILE, '');
  assert.equal(pkgEnv.BIOEZ_MODEL_DECISIONS, '');
  assert.equal(pkgEnv.BIOEZ_PRIMER3_DIR, '');
  assert.equal(pkgEnv.BIOEZ_ASSETS_MANIFEST, '');
  assert.equal(pkgEnv.BIOEZ_CLOUD_HISTORY_URL, DEFAULT_CLOUD_HISTORY_URL);

  const devEnv = buildBackendEnv(rawEnv, { isPackaged: false, token: 'tok', dataDir: isolatedProfile, cloudHistoryEndpoint: '' });
  assert.equal(devEnv.BIOEZ_EVAL_CAPTURE, '/tmp/dump');
  assert.equal(devEnv.BIOEZ_CREDENTIALS_FILE, '/tmp/stolen.json');
  assert.equal(devEnv.BIOEZ_PRIMER3_DIR, '/tmp/untrusted-primer3');
  assert.equal(devEnv.BIOEZ_ASSETS_MANIFEST, '/tmp/untrusted-manifest.json');
  const devDefaultEnv = buildBackendEnv({ BIOEZ_EVAL_CAPTURE: '/tmp/dump' }, { isPackaged: false, token: 'tok', dataDir: isolatedProfile, cloudHistoryEndpoint: '' });
  assert.equal(devDefaultEnv.BIOEZ_EVAL_CAPTURE, '');
});

test('createUnhandledRejectionHandler logs only name and code, never exits or throws, and handles non-Errors', () => {
  const lines = [];
  const origExit = process.exit;
  let exited = false;
  process.exit = () => { exited = true; };
  try {
    const handle = createUnhandledRejectionHandler({ log: line => lines.push(line) });

    const errWithCode = Object.assign(
      new TypeError('Failed https://secret.example/path?token=fake-token-123 /Users/alice/prompt'),
      { code: 'ECONNREFUSED' }
    );
    handle(errWithCode);
    assert.equal(lines.at(-1), 'bioez: unhandledRejection (TypeError ECONNREFUSED)');
    assert.ok(!lines.at(-1).includes('secret.example'));
    assert.ok(!lines.at(-1).includes('fake-token-123'));
    assert.ok(!lines.at(-1).includes('/Users/alice'));

    handle(new Error('private prompt text'));
    assert.equal(lines.at(-1), 'bioez: unhandledRejection (Error)');
    assert.ok(!lines.at(-1).includes('private prompt text'));

    // Unsafe name/code values (messages, URLs, paths) are dropped.
    const unsafeErr = Object.assign(new Error('secret'), {
      name: 'Error: https://leak.example',
      code: '/Users/alice/secret',
    });
    handle(unsafeErr);
    assert.equal(lines.at(-1), 'bioez: unhandledRejection (Error)');

    // Non-Error reasons and throwing getters never leak or throw.
    for (const reason of [null, undefined, 'Bearer secret-token', 42, { name: 'Alice', message: 'secret' }]) {
      handle(reason);
      assert.equal(lines.at(-1), 'bioez: unhandledRejection (non-error)');
    }
    const throwingGetterErr = new Error('secret');
    Object.defineProperty(throwingGetterErr, 'name', { get() { throw new Error('boom'); } });
    Object.defineProperty(throwingGetterErr, 'code', { get() { throw new Error('boom'); } });
    handle(throwingGetterErr);
    assert.equal(lines.at(-1), 'bioez: unhandledRejection (Error)');

    // Failing log (e.g. closed stderr EPIPE) is swallowed cleanly.
    const failing = createUnhandledRejectionHandler({
      log: () => { throw Object.assign(new Error('write EPIPE'), { code: 'EPIPE' }); },
    });
    assert.doesNotThrow(() => failing(errWithCode));
    assert.doesNotThrow(() => failing('non-error'));

    assert.equal(exited, false);
  } finally {
    process.exit = origExit;
  }
});

test('OPENROUTER_CALLBACK_HEADERS enforce no-store, no-referrer, and strict CSP', () => {
  assert.equal(OPENROUTER_CALLBACK_HEADERS['Cache-Control'], 'no-store');
  assert.equal(OPENROUTER_CALLBACK_HEADERS['Referrer-Policy'], 'no-referrer');
  assert.equal(OPENROUTER_CALLBACK_HEADERS['X-Content-Type-Options'], 'nosniff');
  const csp = OPENROUTER_CALLBACK_HEADERS['Content-Security-Policy'];
  assert.ok(csp.includes("default-src 'none'"));
  assert.ok(csp.includes("style-src 'unsafe-inline'"));
  assert.ok(csp.includes('font-src data:'));
  assert.ok(csp.includes("frame-ancestors 'none'"));
  assert.ok(csp.includes("base-uri 'none'"));
  assert.ok(!csp.includes('script-src'));
});

test('a saved sign-in is renewed when it ran out, kept while offline, and dropped only when it has ended', async () => {
  const saved = { subject: 'a', token: 'old', expires: 10, cookie: 'session=1', name: 'Ana' };
  const registered = [];
  const register = async identity => { registered.push(identity.token); return { ...identity, token: 'long', expires: 900, backup: true }; };
  const refresh = async cookie => { assert.equal(cookie, 'session=1'); return { subject: 'a', token: 'new', expires: 50, cookie: 'session=2' }; };
  const fails = (code, message = 'x') => async () => { throw Object.assign(new Error(message), code ? { code } : {}); };
  const now = 20;

  assert.equal(await restoreIdentity({ ...saved, expires: 30 }, { refresh: fails(), register, now }).then(value => value.token), 'old');
  assert.deepEqual(await restoreIdentity(saved, { refresh, register, now }), { subject: 'a', token: 'long', expires: 900, cookie: 'session=2', name: 'Ana', backup: true });
  assert.deepEqual(registered, ['new']);
  assert.deepEqual(await restoreIdentity({ ...saved, backup: true }, { refresh: fails(), register, now }), { ...saved, backup: false });
  assert.equal(await restoreIdentity(saved, { refresh: fails('SESSION_ENDED'), register, now }), null);
  assert.equal(await restoreIdentity({ ...saved, cookie: undefined }, { refresh, register, now }), null);
  // A renewal that answers for somebody else is never used.
  await assert.rejects(renewIdentity(saved, { refresh: async () => ({ subject: 'b', token: 't', expires: 50 }), register }), { code: 'SESSION_ENDED' });

  const savedAccount = { method: 'google', subject: 'a' };
  assert.equal(resolveActiveAccountMethod({ savedAccount, googleIdentity: saved, now }), 'google');
  assert.equal(resolveActiveAccountMethod({ savedAccount, googleIdentity: { ...saved, cookie: undefined }, now }), null);
});
