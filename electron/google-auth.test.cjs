const test=require('node:test');
const assert=require('node:assert/strict');
const auth=require('./google-auth.cjs');

test('email requests name their origin, which the sign-in service requires',async t=>{
  const seen=[];
  t.mock.method(globalThis,'fetch',async(url,options)=>{seen.push([String(url),options.headers.Origin]);return new Response('{"code":"INVALID_EMAIL_OR_PASSWORD"}',{status:401});});
  await assert.rejects(auth.emailSignIn({email:'a@example.com',password:'long-enough',mode:'login'}),{code:'PASSWORD_UNAVAILABLE_OR_WRONG'});
  await assert.rejects(auth.requestPasswordReset('a@example.com'));
  await assert.rejects(auth.sendVerificationEmail('a@example.com'));
  assert.equal(seen.length,3);
  for(const [url,origin] of seen)assert.equal(origin,new URL(url).origin);
});

test('packaged mode ignores Neon Auth URL environment overrides',()=>{
  const env={
    BIOEZ_NEON_AUTH_BASE_URL:'https://evil.example/auth',
    NEON_AUTH_BASE_URL:'https://evil2.example/auth',
    BIOEZ_NEON_AUTH_JWKS_URL:'https://evil.example/jwks.json',
  };
  const dev=auth.resolveAuthEndpoints(env,false);
  assert.equal(dev.issuer,'https://evil.example/auth');
  assert.equal(dev.jwksUrl,'https://evil.example/jwks.json');

  const pkg=auth.resolveAuthEndpoints(env,true);
  assert.ok(pkg.issuer.startsWith('https://'));
  assert.notEqual(pkg.issuer,'https://evil.example/auth');
  assert.equal(pkg.jwksUrl,pkg.issuer+'/.well-known/jwks.json');
});

test('OAuth callback headers enforce no-store, no-referrer, and a strict CSP',()=>{
  const headers=auth.callbackHeaders('https://auth.example');
  assert.equal(headers['Cache-Control'],'no-store');
  assert.equal(headers['Referrer-Policy'],'no-referrer');
  assert.equal(headers['X-Content-Type-Options'],'nosniff');
  const csp=headers['Content-Security-Policy'];
  assert.ok(csp.includes("default-src 'none'"));
  assert.ok(csp.includes("script-src 'self'"));
  assert.ok(csp.includes("connect-src 'self' https://auth.example"));
  assert.ok(csp.includes("frame-ancestors 'none'"));
  assert.ok(csp.includes("base-uri 'none'"));
  assert.ok(!csp.includes('unsafe-eval'));
});
