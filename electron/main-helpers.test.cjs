const test = require('node:test');
const assert = require('node:assert/strict');
const {
  BACKEND_TIMEOUT_MS,
  sendToWindow,
  safeExternalLink,
  parseCallbackUrl,
  waitForBackendHealth,
  restoreAccountSession,
  fetchWithBackendTimeout,
  createFatalErrorHandler,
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
