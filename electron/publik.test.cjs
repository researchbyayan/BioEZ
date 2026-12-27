const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const fsp = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const publik = require('./publik.cjs');

async function withTempPublikEnv(t, fn) {
  const dir = await fsp.mkdtemp(path.join(os.tmpdir(), 'bioez-publik-'));
  t.after(() => fsp.rm(dir, { recursive: true, force: true }));
  const keys = ['HOME', 'USERPROFILE', 'LOCALAPPDATA', 'XDG_CONFIG_HOME', 'PUBLIK_APP_TOKEN', 'PUBLIK_API_KEY', 'PUBLIK_ORIGIN'];
  const saved = Object.fromEntries(keys.map(k => [k, process.env[k]]));
  process.env.HOME = dir;
  process.env.USERPROFILE = dir;
  process.env.LOCALAPPDATA = dir;
  process.env.XDG_CONFIG_HOME = dir;
  process.env.PUBLIK_APP_TOKEN = 'pat_test_bioez_token_001';
  delete process.env.PUBLIK_API_KEY;
  delete process.env.PUBLIK_ORIGIN;
  try {
    return await fn(dir);
  } finally {
    for (const k of keys) {
      if (saved[k] === undefined) delete process.env[k];
      else process.env[k] = saved[k];
    }
  }
}

test('gateScreen offers exit buttons and cancel actions for unreachable and sign_in', () => {
  const unreachable = publik.gateScreen('unreachable', null);
  assert.deepEqual(unreachable.buttons, [
    { action: 'retry', label: 'Retry' },
    { action: 'offline', label: 'Continue Offline' },
  ]);
  assert.equal(unreachable.cancelAction, 'offline');

  const signIn = publik.gateScreen('sign_in', null);
  assert.deepEqual(signIn.buttons, [
    { action: 'sign_in', label: 'Sign in with Publik' },
    { action: 'cancel', label: 'Cancel' },
  ]);
  assert.equal(signIn.cancelAction, 'cancel');
});

test('ensureSignedIn leaves loop on Continue Offline when Publik is unreachable', async t => {
  await withTempPublikEnv(t, async () => {
    t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('offline'); });
    const screens = [];
    await assert.rejects(
      () => publik.ensureSignedIn({
        show: async screen => { screens.push(screen.id); return 'offline'; },
        signIn: async () => 'closed',
      }),
      err => err.code === 'PUBLIK_OFFLINE'
    );
    assert.deepEqual(screens, ['unreachable']);
    assert.deepEqual(publik.resolveProvider(null), { kind: 'needs_own_key' });
  });
});

test('ensureSignedIn leaves loop on Cancel or closed sign-in window and keeps Publik locked', async t => {
  await withTempPublikEnv(t, async () => {
    // Seed a prior credential whose claim has lapsed.
    const credFile = publik.credentialPath();
    fs.mkdirSync(path.dirname(credFile), { recursive: true });
    fs.writeFileSync(credFile, JSON.stringify({
      key: 'pk_test_bioez_key_001',
      base_url: 'https://publikhq.com/api/v1',
      install_id: 'install-1',
      claim_url: 'https://publikhq.com/claim/abc',
      embed_url: 'https://publikhq.com/embed/claim/abc',
      choice: 'publik',
    }), { mode: 0o600 });

    t.mock.method(globalThis, 'fetch', async () => ({
      ok: true,
      status: 200,
      json: async () => ({ claim_state: 'unclaimed', embed_url: 'https://publikhq.com/embed/claim/abc' }),
    }));

    // Clicking Cancel leaves the loop and clears active publik choice.
    await assert.rejects(
      () => publik.ensureSignedIn({
        show: async () => 'cancel',
        signIn: async () => 'done',
      }),
      err => err.code === 'PUBLIK_CANCELLED'
    );
    assert.deepEqual(publik.resolveProvider(null), { kind: 'needs_own_key' });

    // Closing the sign-in window leaves the loop and keeps Publik locked.
    let signInCalls = 0;
    await assert.rejects(
      () => publik.ensureSignedIn({
        show: async () => 'sign_in',
        signIn: async () => { signInCalls += 1; return 'closed'; },
      }),
      err => err.code === 'PUBLIK_CANCELLED'
    );
    assert.equal(signInCalls, 1);
    assert.deepEqual(publik.resolveProvider(null), { kind: 'needs_own_key' });
  });
});

test('Publik embed URL, navigation, and /embed/done origin guards reject unsafe URLs', () => {
  const embed = publik.parsePublikEmbedUrl('https://publikhq.com/embed/claim/token123');
  assert.ok(embed);
  assert.equal(embed.origin, 'https://publikhq.com');

  assert.equal(publik.parsePublikEmbedUrl('http://publikhq.com/embed/claim/token123'), null);
  assert.equal(publik.parsePublikEmbedUrl('data:text/html,hi'), null);
  assert.equal(publik.parsePublikEmbedUrl('not a url'), null);

  assert.equal(publik.isAllowedPublikNav('https://publikhq.com/login', embed.origin), true);
  assert.equal(publik.isAllowedPublikNav('https://accounts.google.com/o/oauth2', embed.origin), true);
  assert.equal(publik.isAllowedPublikNav('about:blank', embed.origin), true);
  assert.equal(publik.isAllowedPublikNav('http://example.com', embed.origin), false);
  assert.equal(publik.isAllowedPublikNav('data:text/html,<script>', embed.origin), false);
  assert.equal(publik.isAllowedPublikNav('blob:https://publikhq.com/123', embed.origin), false);
  assert.equal(publik.isAllowedPublikNav('javascript:alert(1)', embed.origin), false);
  assert.equal(publik.isAllowedPublikNav('file:///etc/passwd', embed.origin), false);
  assert.equal(publik.isAllowedPublikNav(':::bad:::', embed.origin), false);

  assert.equal(publik.isPublikDoneUrl('https://publikhq.com/embed/done?ok=1', embed.origin), true);
  assert.equal(publik.isPublikDoneUrl('https://evil.example/embed/done', embed.origin), false);
  assert.equal(publik.isPublikDoneUrl('https://publikhq.com/embed/claim/123', embed.origin), false);
  assert.equal(publik.isPublikDoneUrl('not-a-url', embed.origin), false);
});

test('packaged mode allows only PUBLIK_SELF_TEST=1 and ignores all other Publik test/dev overrides', () => {
  const env = {
    PUBLIK_ORIGIN: 'http://127.0.0.1:9999',
    PUBLIK_APP_TOKEN: 'pat_fake',
    PUBLIK_API_KEY: 'pk_fake',
    PUBLIK_API_BASE_URL: 'http://127.0.0.1:9999/api/v1',
    PUBLIK_SELF_TEST: '1',
    PUBLIK_TELEMETRY_URL: 'http://127.0.0.1:9999/telemetry',
    PUBLIK_TELEMETRY_INTERVAL_SECONDS: '2',
    PUBLIK_TELEMETRY_DEBUG: '1',
  };

  const devCfg = publik.resolvePublikEnv(env, false);
  assert.equal(devCfg.origin, 'http://127.0.0.1:9999');
  assert.equal(devCfg.allowLoopbackOrigin, true);
  assert.equal(devCfg.appTokenEnv, 'pat_fake');
  assert.equal(devCfg.apiKey, 'pk_fake');
  assert.equal(devCfg.apiBaseUrl, 'http://127.0.0.1:9999/api/v1');
  assert.equal(devCfg.selfTest, true);
  assert.equal(devCfg.telemetryUrl, 'http://127.0.0.1:9999/telemetry');
  assert.equal(devCfg.telemetryIntervalSeconds, 2);
  assert.equal(devCfg.telemetryDebug, true);
  assert.ok(publik.parsePublikEmbedUrl('http://127.0.0.1:9999/embed/claim/abc', devCfg));
  assert.equal(publik.isAllowedPublikNav('http://127.0.0.1:9999/login', 'http://127.0.0.1:9999', devCfg), true);

  const pkgCfg = publik.resolvePublikEnv(env, true);
  assert.equal(pkgCfg.origin, 'https://publikhq.com');
  assert.equal(pkgCfg.defaultBaseUrl, 'https://publikhq.com/api/v1');
  assert.equal(pkgCfg.allowLoopbackOrigin, false);
  assert.equal(pkgCfg.appTokenEnv, '');
  assert.equal(pkgCfg.apiKey, '');
  assert.equal(pkgCfg.apiBaseUrl, 'https://publikhq.com/api/v1');
  assert.equal(pkgCfg.selfTest, true);
  assert.equal(pkgCfg.telemetryUrl, 'https://publikhq.com/api/v1/telemetry');
  assert.ok(Number.isNaN(pkgCfg.telemetryIntervalSeconds));
  assert.equal(pkgCfg.telemetryDebug, false);
  assert.equal(publik.parsePublikEmbedUrl('http://127.0.0.1:9999/embed/claim/abc', pkgCfg), null);
  assert.equal(publik.isAllowedPublikNav('http://127.0.0.1:9999/login', 'http://127.0.0.1:9999', pkgCfg), false);

  for (const val of ['0', '', 'true', undefined]) {
    const offEnv = val === undefined ? {} : { PUBLIK_SELF_TEST: val };
    assert.equal(publik.resolvePublikEnv(offEnv, false).selfTest, false);
    assert.equal(publik.resolvePublikEnv(offEnv, true).selfTest, false);
  }
});

test('publik.cjs keeps required Publik scanner literals intact', () => {
  const source = fs.readFileSync(path.join(__dirname, 'publik.cjs'), 'utf8');
  assert.ok(source.includes('APP_SLUG = "bioez"'));
  assert.ok(source.includes('/api/v1/installs'));
  assert.ok(source.includes('/api/v1/telemetry'));
  assert.ok(source.includes('app_opened'));
});

test('selfTest prints one clean line and never leaks pk_, pat_, sk-, or Bearer secrets on error', async t => {
  await withTempPublikEnv(t, async () => {
    // Success path prints slug and version without leaking keys or tokens.
    t.mock.method(globalThis, 'fetch', async url => {
      if (String(url).endsWith('/api/v1/installs')) {
        return {
          ok: true,
          status: 201,
          json: async () => ({ key: 'pk_' + 'secret_install_key_123', install_id: 'inst-1' }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ claim_state: 'unclaimed' }),
      };
    });
    const okLine = await publik.selfTest();
    assert.equal(okLine, `publik self-test: ok ${publik.APP_SLUG} ${publik.APP_VERSION}`);
    assert.ok(!okLine.includes('\n'));
    assert.ok(!okLine.includes('pk_'));
    assert.ok(!okLine.includes('pat_'));

    // Server error containing keys/tokens and newlines is redacted to one line.
    t.mock.method(globalThis, 'fetch', async () => ({
      ok: false,
      status: 401,
      json: async () => ({
        error: {
          message: `Rejected ${'pk_' + 'secret_key_999'} and ${'pat_' + 'secret_token_888'}\nwith ${'sk-' + 'or-v1-secret777'} and Bearer tok_secret_666`,
        },
      }),
    }));
    const errLine = await publik.selfTest();
    assert.ok(errLine.startsWith('publik self-test: failed: '));
    assert.ok(!errLine.includes('\n'));
    assert.ok(!errLine.includes('\r'));
    assert.ok(!errLine.includes('pk_'));
    assert.ok(!errLine.includes('pat_'));
    assert.ok(!errLine.includes('sk-'));
    assert.ok(!errLine.includes('tok_secret_666'));
    assert.ok(errLine.includes('[redacted]'));

    // Network failure prints a generic single-line offline message.
    t.mock.method(globalThis, 'fetch', async () => { throw new TypeError('connect failed for ' + 'pk_' + 'leaked_in_typeerror'); });
    const offlineLine = await publik.selfTest();
    assert.equal(offlineLine, 'publik self-test: failed: Publik is not reachable. Check your connection.');
    assert.ok(!offlineLine.includes('pk_'));
  });
});
