const http = require('node:http');
const crypto = require('node:crypto');
const {readFile} = require('node:fs/promises');
const path = require('node:path');
// BioEZ and ChemEZ share one Neon Auth service, so one account works in both apps. This address is public, not a secret.
// NEON_AUTH_BASE_URL (and optionally NEON_AUTH_JWKS_URL) points a build at another service.
const SHARED_AUTH_URL = 'https://ep-fancy-bar-beg72s8c.neonauth.c-9.us-east-2.aws.neon.tech/neondb/auth';
function defaultIsPackaged() {
  try { return !!require('electron')?.app?.isPackaged; } catch { return false; }
}
function resolveAuthEndpoints(env = process.env, isPackaged = defaultIsPackaged()) {
  const issuer = (isPackaged ? SHARED_AUTH_URL : (env?.BIOEZ_NEON_AUTH_BASE_URL || env?.NEON_AUTH_BASE_URL || SHARED_AUTH_URL)).trim().replace(/\/+$/, '');
  const jwksUrl = (isPackaged ? '' : (env?.BIOEZ_NEON_AUTH_JWKS_URL || env?.NEON_AUTH_JWKS_URL || '')).trim() || (issuer ? issuer + '/.well-known/jwks.json' : '');
  return { issuer, jwksUrl };
}
const { issuer, jwksUrl } = resolveAuthEndpoints();
function configured() { try { return /^https:\/\//.test(issuer) && !!new URL(issuer).host; } catch { return false; } }
const issuerOrigin = configured() ? new URL(issuer).origin : '';
function callbackHeaders(origin = issuerOrigin) {
  return {
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': `default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'self' ${origin}; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'`,
  };
}
// The service rejects requests without an Origin, and Node does not add one by itself.
const JSON_HEADERS = { 'Content-Type': 'application/json', Origin: issuerOrigin };
function requireConfigured() {
  if (!configured()) { const err = Error('Google and email sign-in aren’t set up in this build of BioEZ yet. Use publik, or try again in a later version.'); err.code = 'AUTH_NOT_CONFIGURED'; throw err; }
}
let jwksCache = { keys: null, fetchedAt: 0 };
const JWKS_TTL_MS = 60 * 60 * 1000;
async function getJwks(force = false) {
  if (!force && jwksCache.keys && Date.now() - jwksCache.fetchedAt < JWKS_TTL_MS) return jwksCache.keys;
  const response = await fetch(jwksUrl, { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(8000) });
  const { keys } = await response.json();
  if (!Array.isArray(keys)) throw Error('Invalid JWKS');
  jwksCache = { keys, fetchedAt: Date.now() };
  return keys;
}
async function verify(token) {
  requireConfigured();
  const [header, payload, signature] = token.split('.');
  const {kid, alg} = JSON.parse(Buffer.from(header,'base64url'));
  if (alg !== 'EdDSA') throw Error('Invalid signature type');
  let keys = await getJwks(false);
  let key = keys.find(item=>item.kid===kid && item.crv==='Ed25519');
  if (!key) {
    keys = await getJwks(true);
    key = keys.find(item=>item.kid===kid && item.crv==='Ed25519');
  }
  if (!key || !crypto.verify(null,Buffer.from(header+'.'+payload),crypto.createPublicKey({key,format:'jwk'}),Buffer.from(signature,'base64url'))) throw Error('Invalid signature');
  const claims = JSON.parse(Buffer.from(payload,'base64url'));
  if (!claims.sub || !Number.isFinite(claims.exp) || claims.exp*1000<=Date.now()) throw Error('Session expired');
  if (claims.iss && claims.iss !== issuerOrigin && claims.iss !== issuer) throw Error('Invalid issuer');
  return {
    subject:claims.sub,
    expires:claims.exp*1000,
    token,
    ...(typeof claims.email==='string'?{email:claims.email}:{}),
    ...(typeof claims.name==='string'?{name:claims.name}:{}),
  };
}
async function googleSignIn(open, mode = 'google') {
  requireConfigured();
  const script = await readFile(path.join(__dirname,'../dist/auth/google.js'));
  const prefix = '/'+crypto.randomBytes(32).toString('hex')+'/';
  const label = mode === 'email' ? 'Email' : 'Google';
  return new Promise((resolve,reject)=>{
    let origin;
    const timer = setTimeout(()=>finish(Error(`${label} sign-in timed out.`)),300000);
    function finish(error,identity) {
      clearTimeout(timer);
      server.close();
      if(error) reject(error); else resolve(identity);
    }
    const server = http.createServer(async(req,res)=>{
      for(const [header,value] of Object.entries(callbackHeaders())) res.setHeader(header,value);
      if(req.headers.host!==new URL(origin).host || !req.url.startsWith(prefix)) return res.writeHead(404).end();
      const route=req.url.slice(prefix.length).split('?')[0];
      if(req.method==='GET' && route==='google.js') return res.writeHead(200,{'Content-Type':'application/javascript'}).end('var __BIOEZ_NEON_AUTH_URL__='+JSON.stringify(issuer)+';\n'+script);
      if(req.method==='GET' && ['','finish'].includes(route)) return res.writeHead(200,{'Content-Type':'text/html; charset=utf-8'}).end(`<title>BioEZ</title><p>Connecting to ${label}…</p><script src="google.js"></script>`);
      if(req.method!=='POST' || route!=='complete' || req.headers.origin!==origin) return res.writeHead(403).end();
      try {
        let body='';
        for await(const chunk of req){body+=chunk;if(body.length>16384) throw Error();}
        const identity=await verify(JSON.parse(body).token);
        res.writeHead(200).end();finish(null,identity);
      } catch {res.writeHead(401).end();finish(Error(`${label} identity could not be verified.`));}
    });
    server.once('error',finish);
    server.listen(0,'127.0.0.1',()=>{
      origin='http://127.0.0.1:'+server.address().port;
      open(origin+prefix+(mode==='email'?'?mode=email':'')).catch(finish);
    });
  });
}
async function requestPasswordReset(email) {
  requireConfigured();
  const cleanEmail = typeof email === 'string' ? email.trim() : '';
  if (!cleanEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
    throw Error('Enter a valid email address.');
  }
  const res = await fetch(issuer + '/request-password-reset', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ email: cleanEmail, redirectTo: issuer + '/reset-password' }),
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(12000),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw Error(body?.message || body?.error?.message || 'Could not send reset email. Try again.');
  }
  return { ok: true, message: `If an account exists for ${cleanEmail}, we sent a link to set or reset your password.` };
}
async function sendVerificationEmail(email) {
  requireConfigured();
  const cleanEmail = typeof email === 'string' ? email.trim() : '';
  if (!cleanEmail || !/^[^@\s]+\@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
    throw Error('Enter a valid email address.');
  }
  const res = await fetch(issuer + '/send-verification-email', {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify({ email: cleanEmail }),
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(12000),
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw Error(body?.message || body?.error?.message || 'Could not send confirmation email. Try again.');
  }
  return { ok: true, message: `Confirmation email sent to ${cleanEmail}. Check your inbox and spam folder.` };
}
async function emailSignIn({email, password, mode}) {
  requireConfigured();
  const cleanEmail = typeof email === 'string' ? email.trim() : '';
  if (!cleanEmail || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
    throw Error('Enter a valid email address.');
  }
  if (typeof password !== 'string' || password.length < 8) {
    throw Error('Password must be at least 8 characters.');
  }
  const endpoint = mode === 'signup' ? '/sign-up/email' : '/sign-in/email';
  const payload = mode === 'signup'
    ? { email: cleanEmail, password, name: cleanEmail.split('@')[0] }
    : { email: cleanEmail, password };
  const res = await fetch(issuer + endpoint, {
    method: 'POST',
    headers: JSON_HEADERS,
    body: JSON.stringify(payload),
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(12000),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const code = String(body?.code || body?.error?.code || '').toUpperCase();
    const rawMsg = body?.message || body?.error?.message || '';
    if (/VERIF/.test(code) || /verify.*email|email.*not.*verified/i.test(rawMsg)) {
      const err = Error('Please confirm your email address first. Check your inbox or click "Resend confirmation email".');
      err.code = 'EMAIL_NOT_VERIFIED';
      throw err;
    }
    if (mode === 'login' && (res.status === 401 || /INVALID_EMAIL_OR_PASSWORD|CREDENTIAL|PASSWORD/.test(code))) {
      const err = Error('Incorrect password. If you signed up with Google, no password has been set yet. Select "Forgot or set password?" below.');
      err.code = 'PASSWORD_UNAVAILABLE_OR_WRONG';
      throw err;
    }
    if (mode === 'signup' && (/USER_ALREADY_EXISTS/i.test(code) || /already exists/i.test(rawMsg))) {
      const err = Error('An account with this email already exists. Log in instead, or click "Forgot or set password?" if you signed up with Google.');
      err.code = 'ACCOUNT_EXISTS';
      throw err;
    }
    throw Error(rawMsg || (mode === 'signup' ? 'Could not create your account.' : 'Wrong email or password.'));
  }
  const rawCookies = typeof res.headers.getSetCookie === 'function' ? res.headers.getSetCookie() : [];
  const cookieHeader = rawCookies.map(c => c.split(';')[0]).filter(Boolean).join('; ');
  const tokenRes = await fetch(issuer + '/token', {
    headers: cookieHeader ? { Cookie: cookieHeader } : {},
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(8000),
  });
  const tokenBody = await tokenRes.json().catch(() => ({}));
  const token = tokenBody?.token || body?.token;
  if (!token) {
    if (mode === 'signup') {
      const err = Error(`Account created! Check ${cleanEmail} to confirm your email, then log in.`);
      err.code = 'VERIFY_EMAIL';
      throw err;
    }
    throw Error('Could not start your session. Try again.');
  }
  const verified = await verify(token);
  const userName = typeof body?.user?.name === 'string' && body.user.name.trim() ? body.user.name.trim() : verified.name;
  const userEmail = typeof body?.user?.email === 'string' && body.user.email.trim() ? body.user.email.trim() : (verified.email || cleanEmail);
  return { ...verified, ...(userName ? { name: userName } : {}), email: userEmail };
}
module.exports={configured,googleSignIn,emailSignIn,requestPasswordReset,sendVerificationEmail,verify,resolveAuthEndpoints,callbackHeaders};
