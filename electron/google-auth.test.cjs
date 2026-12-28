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

/* A stand-in for the sign-in service, so Google sign-in runs start to finish without the network. */
const http=require('node:http'),crypto=require('node:crypto');
const {issuer,jwksUrl}=auth.resolveAuthEndpoints();
const keys=crypto.generateKeyPairSync('ed25519');
const jwt=(claims={})=>{const part=value=>Buffer.from(JSON.stringify(value)).toString('base64url');const body=part({alg:'EdDSA',kid:'k'})+'.'+part({sub:'11111111-1111-4111-8111-111111111111',iss:issuer,exp:Math.floor(Date.now()/1000)+900,...claims});return body+'.'+crypto.sign(null,Buffer.from(body),keys.privateKey).toString('base64url');};
function service(t,routes){
  const all={[jwksUrl]:()=>Response.json({keys:[{...keys.publicKey.export({format:'jwk'}),kid:'k'}]}),
    [issuer+'/sign-in/social']:init=>new Response(JSON.stringify({url:'https://accounts.example/start?back='+encodeURIComponent(JSON.parse(init.body).callbackURL)}),{headers:{'Set-Cookie':'challenge=c1; Path=/; HttpOnly'}}),...Object.fromEntries(Object.entries(routes).map(([route,answer])=>[issuer+route,answer]))};
  t.mock.method(globalThis,'fetch',async(url,init={})=>{if(!all[url])throw new Error('Unexpected request '+url);return all[url](init);});
}
const visit=url=>new Promise((resolve,reject)=>http.get(url,res=>{res.resume();res.on('end',()=>resolve(res.statusCode));}).on('error',reject));
async function begin(signal){
  let opened;const result=auth.googleSignIn(async url=>{opened=url;},'google',signal);result.catch(()=>{});
  // A sign-in that fails before it opens a page ends the test instead of waiting for ever.
  while(!opened)await Promise.race([new Promise(resolve=>setTimeout(resolve,5)),result.then(()=>{throw new Error('Sign-in ended early');})]);
  return {result,back:new URL(opened).searchParams.get('back')};
}

test('Google sign-in keeps a renewable session, so the next start does not ask again',async t=>{
  service(t,{
    '/get-session?neon_auth_session_verifier=v1':init=>{assert.equal(init.headers.Cookie,'challenge=c1');return new Response('{}',{headers:{'Set-Cookie':'session=one; Path=/; HttpOnly'}});},
    '/token':init=>{assert.match(init.headers.Cookie,/session=one/);return Response.json({token:jwt()});},
  });
  const {result,back}=await begin();
  assert.equal(await visit(back+'?neon_auth_session_verifier=v1'),200);
  const identity=await result;
  assert.equal(identity.subject,'11111111-1111-4111-8111-111111111111');
  assert.match(identity.cookie,/session=one/);
  assert.equal((await auth.refreshSession(identity.cookie)).subject,identity.subject);
  await assert.rejects(visit(back),'the local page closes after one use');
});
test('a Google return without a valid verifier is refused',async t=>{
  service(t,{});
  const {result,back}=await begin();
  assert.equal(await visit(back),401);
  await assert.rejects(result,/did not finish/);
});
test('cancelling a browser sign-in ends it at once and closes the port',async t=>{
  service(t,{});
  const stop=new AbortController();const {result,back}=await begin(stop.signal);
  stop.abort();await assert.rejects(result,{code:'CANCELLED'});
  await assert.rejects(visit(back));
});
test('email sign-in keeps its session and never reads an opaque token as a signed one',async t=>{
  let token=()=>Response.json({token:jwt()});
  service(t,{'/sign-in/email':()=>new Response(JSON.stringify({token:'opaque',user:{email:'a@example.com'}}),{headers:{'Set-Cookie':'session=two; Path=/'}}),'/token':()=>token()});
  const login={email:'a@example.com',password:'long-enough',mode:'login'};
  assert.match((await auth.emailSignIn(login)).cookie,/session=two/);
  token=()=>new Response('{}',{status:500});
  await assert.rejects(auth.emailSignIn(login),/Could not start your session/);
  await assert.rejects(auth.refreshSession('session=two'),error=>error.code===undefined);
  token=()=>new Response('{}',{status:401});
  await assert.rejects(auth.refreshSession('session=two'),{code:'SESSION_ENDED'});
});
