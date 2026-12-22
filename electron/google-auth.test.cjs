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
