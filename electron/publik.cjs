// publik.cjs: Sign in with Publik, usage counting, and publik API as one provider option.
// CommonJS port of the reference module at https://publikhq.com/sdk/publik.ts.md (Electron main process only;
// the install key never reaches the renderer). At start-up, before the app's own screens: `await ensureSignedIn(ui)`.
//   1. loads or provisions this computer's publik key (POST /api/v1/installs);
//   2. shows Sign in with Publik until GET /api/v1/wallet says "claimed". The sign-in runs inside the app;
//   3. uses the publik account for AI, with no pay screen (setChoice() changes it);
//   4. starts usage counting: app_opened now, active_session every 30 minutes (POST /api/v1/telemetry).
// On a 402: `await offerPlan(ui, body)`.
const { randomUUID } = require('node:crypto');
const { existsSync, mkdirSync, readFileSync, writeFileSync, writeSync } = require('node:fs');
const { arch, homedir, hostname, platform } = require('node:os');
const { dirname, join } = require('node:path');
const { writeAtomicSync } = require('./atomic-write.cjs');

const APP_SLUG = "bioez";
const APP_VERSION = require('../package.json').version;
const USES_AI = true;
const PROD_ORIGIN = 'https://publikhq.com';
const MODELS = { fast: 'publik-fast', balanced: 'publik-balanced', smart: 'publik-smart' };
const INSTALLS_PATH = '/api/v1/installs';
const TELEMETRY_PATH = '/api/v1/telemetry';
const POLL_MS = 3_000, POLL_LIMIT_MS = 10 * 60_000;
const OS = { darwin: 'macos', win32: 'windows', linux: 'linux' }[platform()];

function defaultIsPackaged() {
  try { return !!require('electron')?.app?.isPackaged; } catch { return false; }
}

function resolvePublikEnv(env = process.env, isPackaged = defaultIsPackaged()) {
  const allowTest = !isPackaged;
  const origin = allowTest && env?.PUBLIK_ORIGIN ? env.PUBLIK_ORIGIN : PROD_ORIGIN;
  const defaultBaseUrl = `${origin}/api/v1`;
  return {
    origin,
    defaultBaseUrl,
    allowLoopbackOrigin: allowTest && !!env?.PUBLIK_ORIGIN,
    appTokenEnv: allowTest ? (env?.PUBLIK_APP_TOKEN?.trim() || '') : '',
    apiKey: allowTest ? (env?.PUBLIK_API_KEY || '') : '',
    apiBaseUrl: allowTest ? (env?.PUBLIK_API_BASE_URL || defaultBaseUrl) : defaultBaseUrl,
    selfTest: env?.PUBLIK_SELF_TEST === '1',
    telemetryUrl: allowTest && env?.PUBLIK_TELEMETRY_URL ? env.PUBLIK_TELEMETRY_URL : `${origin}${TELEMETRY_PATH}`,
    telemetryIntervalSeconds: allowTest ? Number(env?.PUBLIK_TELEMETRY_INTERVAL_SECONDS) : NaN,
    telemetryDebug: allowTest && env?.PUBLIK_TELEMETRY_DEBUG === '1',
  };
}

const DEFAULT_BASE_URL = `${resolvePublikEnv().origin}/api/v1`;

function appToken() {
  const env = resolvePublikEnv().appTokenEnv;
  if (env) return env;
  for (let dir = __dirname; ; dir = dirname(dir)) {
    const file = join(dir, 'publik-app-token.txt');
    if (existsSync(file)) return readFileSync(file, 'utf8').trim();
    if (dirname(dir) === dir) return '';
  }
}

/** ~/Library/Application Support/publik, %LOCALAPPDATA%\publik, ~/.config/publik: shared by every publik app. */
function publikDir() {
  const os = platform();
  const base = os === 'darwin' ? join(homedir(), 'Library', 'Application Support')
    : os === 'win32' ? (process.env.LOCALAPPDATA ?? join(homedir(), 'AppData', 'Local'))
    : (process.env.XDG_CONFIG_HOME ?? join(homedir(), '.config'));
  return join(base, 'publik');
}
const credentialPath = () => join(publikDir(), 'apps', `${APP_SLUG}.json`);

function readCredential() {
  try {
    const c = JSON.parse(readFileSync(credentialPath(), 'utf8'));
    return typeof c.key === 'string' && c.key.startsWith('pk_') ? c : null;
  } catch { return null; }
}
function writeCredential(c) {
  writeAtomicSync(credentialPath(), JSON.stringify(c ?? {}, null, 2), { mode: 0o600 });
}
/** 'publik', 'own_key', or null (ask again at the next start). */
function setChoice(choice) {
  const c = readCredential();
  if (c) writeCredential({ ...c, choice });
}

/** The key this app uses: the stored choice decides. PUBLIK_API_KEY / PUBLIK_API_BASE_URL override (development). */
function resolveProvider(userKey) {
  const cfg = resolvePublikEnv();
  if (cfg.apiKey) return { kind: 'publik', baseURL: cfg.apiBaseUrl, apiKey: cfg.apiKey };
  const c = readCredential();
  if (c?.choice === 'publik') return { kind: 'publik', baseURL: c.base_url || cfg.defaultBaseUrl, apiKey: c.key };
  return userKey?.apiKey ? { kind: 'own', ...userKey } : { kind: 'needs_own_key' };
}

/** POST /api/v1/installs: this computer's publik key. Throws a readable message. */
async function provision() {
  const cfg = resolvePublikEnv();
  const token = appToken();
  if (!token.startsWith('pat_')) throw new Error('This build has no publik app token. Ask the developer for a new build.');
  const prior = readCredential();
  let installId = prior?.install_id ?? randomUUID();
  for (let attempt = 0; attempt < 2; attempt++) {
    const res = await fetch(`${cfg.origin}${INSTALLS_PATH}`, {
      method: 'POST', headers: { 'content-type': 'application/json' }, signal: AbortSignal.timeout(20_000),
      body: JSON.stringify({ app_token: token, app_slug: APP_SLUG, app_version: APP_VERSION, os: OS ?? 'linux', ...(arch() === 'arm64' || arch() === 'x64' ? { arch: arch() } : {}),
        device_name: hostname().slice(0, 120), install_id: installId, disclosure_version: 1, dialects: ['chat_completions'] }),
    });
    const body = await res.json().catch(() => ({}));
    const key = body.key ?? (res.status === 200 ? prior?.key ?? null : null);
    if ((res.status === 201 || res.status === 200) && key) {
      const c = { key, base_url: body.base_url ?? cfg.defaultBaseUrl, install_id: body.install_id ?? installId, claim_url: body.claim_url ?? null,
        embed_url: body.embed_url ?? null, choice: prior?.choice ?? null };
      writeCredential(c); // the key reaches disk before anything else sees it
      return c;
    }
    if (res.status === 200 || body.error?.type === 'install_revoked') { installId = randomUUID(); continue; }
    throw new Error(body.error?.message ?? `Publik could not set up this computer (${res.status}).`);
  }
  throw new Error('Publik could not set up this computer.');
}

/** GET /api/v1/wallet. 401: the key is gone (null wallet). Throws when Publik is not reachable. */
async function readWallet(key) {
  const cfg = resolvePublikEnv();
  const res = await fetch(`${cfg.origin}/api/v1/wallet`, { headers: { authorization: `Bearer ${key}` }, signal: AbortSignal.timeout(15_000) });
  const b = await res.json().catch(() => ({}));
  if (!res.ok || typeof b.claim_state !== 'string') return { status: res.status, wallet: null, message: b.error?.message ?? null };
  return { status: res.status, message: null, wallet: { ...b, embed_url: b.embed_url ?? null, account: b.account ?? null, plan: b.plan ?? { kind: 'none', label: null }, balance_micros: b.balance_micros ?? 0 } };
}

/** The words of the gate. The same in every publik module. */
function gateScreen(id, w, note = null, message, browser = false) {
  if (id === 'unreachable') return { id, title: 'Sign in with Publik', body: message ?? 'Publik is not reachable. Check your connection.', note,
    buttons: [{ action: 'retry', label: 'Retry' }, { action: 'offline', label: 'Continue Offline' }], cancelAction: 'offline' };
  if (id === 'sign_in') return { id, title: 'Sign in with Publik', note,
    buttons: [{ action: 'sign_in', label: 'Sign in with Publik' }, { action: 'cancel', label: 'Cancel' }], cancelAction: 'cancel',
    body: browser ? 'This app uses your publik account. Click Sign in with Publik, then sign in in your browser. This window continues when you are signed in.'
      : 'This app uses your publik account. Click Sign in with Publik and sign in here. No browser opens.' };
  const who = w?.account?.handle ? `You are signed in as @${w.account.handle}.` : 'You are signed in to Publik.';
  if (!w || (w.plan.kind === 'none' && w.balance_micros === 0)) return { id, title: 'Choose how to pay for AI', note,
    body: `${who} This app uses AI. Get a Publik plan, or use your own key.`, buttons: [{ action: 'get_plan', label: 'Get a plan' }, { action: 'own_key', label: 'Use my own key' }] };
  const what = w.plan.kind === 'plan' ? `Your plan: ${w.plan.label ?? 'publik'}.` : 'You have Publik use ready.';
  return { id, title: 'Connect your plan', note, body: `${who} ${what} Connect it to use AI in this app, or use your own key.`,
    buttons: [{ action: 'connect', label: 'Connect your plan' }, { action: 'own_key', label: 'Use my own key' }] };
}

function gateExit(code, message) {
  const err = new Error(message);
  err.code = code;
  return err;
}

function isLoopbackTestOrigin(parsed, expectedOrigin, cfg = resolvePublikEnv()) {
  return cfg.allowLoopbackOrigin && !!expectedOrigin && parsed.origin === expectedOrigin
    && parsed.protocol === 'http:' && (parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost');
}

function parsePublikEmbedUrl(embedUrl, cfg = resolvePublikEnv()) {
  try {
    const parsed = new URL(String(embedUrl));
    const configuredOrigin = new URL(cfg.origin).origin;
    if (parsed.protocol === 'https:' || isLoopbackTestOrigin(parsed, configuredOrigin, cfg)) return parsed;
    return null;
  } catch {
    return null;
  }
}

function isAllowedPublikNav(url, expectedOrigin, cfg = resolvePublikEnv()) {
  if (url === 'about:blank') return true;
  try {
    const parsed = new URL(String(url));
    if (parsed.protocol === 'https:') return true;
    return isLoopbackTestOrigin(parsed, expectedOrigin, cfg);
  } catch {
    return false;
  }
}

function isPublikDoneUrl(url, expectedOrigin) {
  try {
    const parsed = new URL(String(url));
    return !!expectedOrigin && parsed.origin === expectedOrigin && parsed.pathname.startsWith('/embed/done');
  } catch {
    return false;
  }
}

/** Show a screen; with `until`, also poll GET /wallet every 3 s for at most 10 minutes. */
async function ask(ui, screen, key, until) {
  const stop = new AbortController();
  const poll = async () => {
    for (const end = Date.now() + POLL_LIMIT_MS; Date.now() < end && !stop.signal.aborted; ) {
      await new Promise((r) => setTimeout(r, POLL_MS));
      if (stop.signal.aborted) break;
      const w = await readWallet(key).then((r) => r.wallet, () => null);
      if (w && until(w)) return 'done';
    }
    return 'timeout';
  };
  try { return await Promise.race([ui.show(screen, stop.signal), ...(until ? [poll()] : [])]); } finally { stop.abort(); }
}

/** The gate. Resolves once the person is signed in. */
async function ensureSignedIn(ui) {
  const cfg = resolvePublikEnv();
  if (cfg.selfTest) {
    // writeSync, not console.log: in an Electron main process a buffered console line can be dropped at exit.
    writeSync(1, `${await selfTest()}\n`);
    process.exit(0);
    await new Promise(() => {});
  }
  let signNote = null, signPoll = true;
  for (;;) {
    let c, r;
    try {
      c = cfg.apiKey ? { key: cfg.apiKey, base_url: cfg.defaultBaseUrl, install_id: '', claim_url: null, embed_url: null } : readCredential() ?? (await provision());
      r = await readWallet(c.key);
    } catch (e) {
      const offline = e instanceof TypeError || (e instanceof Error && /abort|timeout/i.test(e.name));
      const a = await ask(ui, gateScreen('unreachable', null, null, offline ? undefined : String(e.message)));
      if (a !== 'retry') throw gateExit('PUBLIK_OFFLINE', 'Continuing offline without Publik.');
      continue;
    }
    if (r.status === 401 && !cfg.apiKey) { writeCredential(null); continue; } // a revoked key: provision again
    const w = r.wallet;
    if (!w) {
      const a = await ask(ui, gateScreen('unreachable', null, null, r.message ?? undefined));
      if (a !== 'retry') throw gateExit('PUBLIK_OFFLINE', 'Continuing offline without Publik.');
      continue;
    }
    if (w.claim_state !== 'claimed') {
      // An unclaimed install must never resolve as an active Publik provider.
      if (!cfg.apiKey && c.choice === 'publik') writeCredential({ ...c, choice: null });
      const browser = !ui.signIn, claim = w.claim_url ?? c.claim_url;
      const a = await ask(ui, gateScreen('sign_in', w, signNote, undefined, browser), c.key, browser && signPoll ? (x) => x.claim_state === 'claimed' : undefined);
      if (a === 'done') continue;
      if (a === 'timeout') { signNote = 'No sign-in after 10 minutes. Click Sign in with Publik to try again.'; signPoll = false; continue; }
      if (a !== 'sign_in') throw gateExit('PUBLIK_CANCELLED', 'Publik sign-in was cancelled.');
      const embed = w.embed_url ?? c.embed_url ?? claim?.replace('/claim/', '/embed/claim/');
      if (ui.signIn) {
        if (!embed) throw gateExit('PUBLIK_CANCELLED', 'Publik sign-in is unavailable right now.');
        const outcome = await ui.signIn(embed);
        if (outcome !== 'done') throw gateExit('PUBLIK_CANCELLED', 'Publik sign-in was cancelled.');
      } else {
        ui.openUrl?.(claim ?? `${cfg.origin}/wallet`);
        signNote = 'Waiting for you to sign in in your browser.';
        signPoll = true;
      }
      continue;
    }
    let choice = USES_AI ? readCredential()?.choice ?? null : null;
    if (USES_AI && !choice) { choice = 'publik'; setChoice(choice); } // no pay screen at start
    startTelemetry();
    return { key: c.key, wallet: w, choice };
  }
}

function sanitizeSelfTestMessage(raw) {
  const singleLine = String(raw ?? '').replace(/[\r\n\t]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (!singleLine) return 'Unknown error.';
  return singleLine
    .replace(/\bBearer\s+\S+/gi, 'Bearer [redacted]')
    .replace(/\b(?:pk|pat|hf|gsk|sk|ghp|gho|github_pat)_[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*/g, '[redacted]')
    .replace(/\b(?:sk|nvapi)-[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*/g, '[redacted]')
    .replace(/\bAIza[A-Za-z0-9_-]{10,}/g, '[redacted]');
}

/** Builder check, run by the BUILT app: PUBLIK_SELF_TEST=1 makes ensureSignedIn() print this line and exit. */
async function selfTest() {
  try {
    const r = await readWallet((await provision()).key);
    if (!r.wallet) throw new Error(r.message ?? `GET /wallet answered ${r.status}`);
    return `publik self-test: ok ${APP_SLUG} ${APP_VERSION}`;
  } catch (e) {
    const offline = e instanceof TypeError || (e instanceof Error && /abort|timeout/i.test(e.name));
    const detail = offline
      ? 'Publik is not reachable. Check your connection.'
      : sanitizeSelfTestMessage(e instanceof Error ? e.message : String(e));
    return `publik self-test: failed: ${detail}`;
  }
}

// ---------- usage counting ----------
let timer = null, installIdOnce = null;
function usageOff() {
  const dnt = (process.env.DO_NOT_TRACK ?? '').trim().toLowerCase();
  if (dnt !== '' && dnt !== '0' && dnt !== 'false') return true;
  if (['0', 'false', 'off'].includes((process.env.PUBLIK_TELEMETRY ?? '').trim().toLowerCase())) return true;
  try { return JSON.parse(readFileSync(join(publikDir(), 'consent.json'), 'utf8')).usage === false; } catch { return false; }
}
/** One random UUID per computer account, shared by every publik app, in <publik dir>/telemetry.json (mode 0600). */
function telemetryInstallId() {
  const file = join(publikDir(), 'telemetry.json');
  const saved = () => {
    try {
      const id = String(JSON.parse(readFileSync(file, 'utf8')).install_id).toLowerCase();
      return /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(id) ? id : null;
    } catch { return null; }
  };
  if ((installIdOnce ??= saved())) return installIdOnce;
  const fresh = randomUUID();
  try {
    mkdirSync(publikDir(), { recursive: true, mode: 0o700 });
    writeFileSync(file, JSON.stringify({ install_id: fresh, created_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z') }) + '\n', { flag: 'wx', mode: 0o600 });
    return (installIdOnce = fresh);
  } catch { return (installIdOnce = saved() ?? fresh); }
}
async function sendEvent(event) {
  const cfg = resolvePublikEnv();
  const say = (result) => { if (cfg.telemetryDebug) process.stderr.write(`publik-telemetry: ${event} -> ${result}\n`); };
  try {
    if (!OS) return;
    if (usageOff()) return say('off (opt-out)');
    const key = cfg.apiKey || readCredential()?.key;
    const body = { v: 1, app: APP_SLUG, install_id: telemetryInstallId(), event, app_version: APP_VERSION.replace(/^v/i, ''), os: OS,
      ...(arch() === 'arm64' || arch() === 'x64' ? { arch: arch() } : {}) };
    const res = await fetch(cfg.telemetryUrl, { method: 'POST', signal: AbortSignal.timeout(5_000),
      headers: { 'content-type': 'application/json', ...(key?.startsWith('pk_') ? { authorization: `Bearer ${key}` } : {}) }, body: JSON.stringify(body) });
    say(res.status);
  } catch (e) { say(e instanceof Error ? e.name : 'error'); }
}
/** app_opened now, active_session every 30 minutes; never fails the app, never blocks. */
function startTelemetry() {
  if (timer) return;
  const s = resolvePublikEnv().telemetryIntervalSeconds; // tests only
  timer = setInterval(() => void sendEvent('active_session'), (s >= 1 && s <= 86_400 ? s : 1_800) * 1000);
  timer.unref?.();
  void sendEvent('app_opened');
}

// ---------- 402: Get a plan / Use my own key ----------
function publikPage(url, path) {
  try { const u = new URL(String(url)); return u.origin === new URL(resolvePublikEnv().origin).origin && u.pathname.startsWith(path) ? u.href : null; } catch { return null; }
}
function insideUrlOf(e) { return publikPage(e?.plan_embed_url, '/embed/plan/') ?? publikPage(e?.embed_url, '/embed/claim/'); }
function topUpUrlFrom402(body) {
  const e = body?.error;
  return { message: e?.message ?? 'Not enough Publik API balance.', url: e?.top_up_url ?? null, insideUrl: insideUrlOf(e) };
}
/** The "choose" screen, for a 402 (pass its body) or a setting (no body). */
async function offerPlan(ui, body) {
  const cfg = resolvePublikEnv();
  const key = cfg.apiKey || readCredential()?.key || '';
  const wallet = () => readWallet(key).then((r) => r.wallet, () => null);
  let w = await wallet();
  const a = await ask(ui, gateScreen('choose', w));
  if (a === 'own_key') setChoice('own_key');
  if (a === 'get_plan') {
    const t = topUpUrlFrom402(body), inside = t.insideUrl ?? insideUrlOf(w);
    if (inside && ui.signIn) await ui.signIn(inside);
    else ui.openUrl?.(t.url ?? w?.top_up_url ?? `${cfg.origin}/wallet`);
    w = await wallet();
  }
  if (a === 'get_plan' || a === 'connect') setChoice('publik');
  return { choice: readCredential()?.choice ?? null, wallet: w };
}

module.exports = { APP_SLUG, APP_VERSION, USES_AI, DEFAULT_BASE_URL, MODELS, credentialPath, readCredential, setChoice, resolveProvider,
  provision, readWallet, gateScreen, ensureSignedIn, selfTest, startTelemetry, insideUrlOf, topUpUrlFrom402, offerPlan, app_opened: 'app_opened',
  parsePublikEmbedUrl, isAllowedPublikNav, isPublikDoneUrl, resolvePublikEnv };

/** True once this build carries a publik app token (publik-app-token.txt or PUBLIK_APP_TOKEN). */
module.exports.hasAppToken = () => appToken().startsWith('pat_');
