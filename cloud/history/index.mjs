import {Pool} from 'pg';
import {attachDatabasePool} from '@neon/functions';
import {createRemoteJWKSet,jwtVerify} from 'jose';
import {S3Client,PutObjectCommand,GetObjectCommand} from '@aws-sdk/client-s3';
import {createHash,createCipheriv,createDecipheriv,randomBytes} from 'node:crypto';
import {gzipSync} from 'node:zlib';

const KEY_SLOTS=new Set(['chat','vision']);
const PROVIDER_RE=/^[a-z0-9_-]{2,40}$/;
function encryptionKey(){
  const raw=process.env.KEY_ENCRYPTION_SECRET||'';
  const buf=Buffer.from(raw,'base64');
  if(buf.length!==32)throw new Error('KEY_ENCRYPTION_SECRET must decode to 32 bytes.');
  return buf;
}
function encryptApiKey(userId,slot,provider,apiKey){
  const iv=randomBytes(12);
  const cipher=createCipheriv('aes-256-gcm',encryptionKey(),iv);
  cipher.setAAD(Buffer.from(`${userId}|${slot}|${provider}`,'utf8'));
  const encrypted=Buffer.concat([cipher.update(apiKey,'utf8'),cipher.final()]);
  const tag=cipher.getAuthTag();
  const ciphertext=Buffer.concat([encrypted,tag]);
  const last4=apiKey.length>=4?apiKey.slice(-4):apiKey;
  return {iv,ciphertext,last4};
}
function decryptApiKey(userId,slot,provider,iv,ciphertext){
  const buf=Buffer.from(ciphertext);
  if(buf.length<16)throw new Error('Corrupt key.');
  const encrypted=buf.subarray(0,buf.length-16);
  const tag=buf.subarray(buf.length-16);
  const decipher=createDecipheriv('aes-256-gcm',encryptionKey(),Buffer.from(iv));
  decipher.setAAD(Buffer.from(`${userId}|${slot}|${provider}`,'utf8'));
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(encrypted),decipher.final()]).toString('utf8');
}

const db=new Pool({connectionString:process.env.DATABASE_URL,max:3});
attachDatabasePool(db);
const storage=new S3Client({endpoint:process.env.AWS_ENDPOINT_URL_S3,region:process.env.AWS_REGION,forcePathStyle:true});
const jwks=createRemoteJWKSet(new URL(process.env.NEON_AUTH_JWKS_URL));
const table='bioez_backup.chat_index';
const idPattern=/^[a-f0-9-]{36}$/;
const publikCache=new Map();
const PUBLIK_CACHE_TTL_MS=5*60*1000;
const fields='id,title,updated,pinned,archived';
const fail=(status)=>new Response(null,{status});

async function verifyPublik(token){
  const keyHash=createHash('sha256').update(token).digest('hex');
  const cached=publikCache.get(keyHash);
  if(cached&&cached.expiresAt>Date.now())return cached.owner;
  const response=await fetch('https://publikhq.com/api/v1/wallet',{
    headers:{authorization:`Bearer ${token}`},
    cache:'no-store',
    redirect:'error',
    signal:AbortSignal.timeout(8000),
  });
  if(!response.ok)return null;
  const wallet=await response.json();
  if(wallet?.claim_state!=='claimed')return null;
  const handle=typeof wallet?.account?.handle==='string'&&wallet.account.handle.trim()?wallet.account.handle.trim().toLowerCase():null;
  const id=createHash('sha256').update(handle?'handle:'+handle:'key:'+keyHash).digest('hex').slice(0,32);
  const owner='publik:'+id;
  if(publikCache.size>500)publikCache.clear();
  publikCache.set(keyHash,{owner,expiresAt:Date.now()+PUBLIK_CACHE_TTL_MS});
  return owner;
}

export default {async fetch(request){
  let owner;
  try {
    const token=request.headers.get('authorization')?.match(/^Bearer (\S+)$/i)?.[1];
    if(!token) return fail(401);
    if(token.startsWith('pk_')){
      owner=await verifyPublik(token);
      if(!owner) return fail(401);
    }else{
      const {payload}=await jwtVerify(token,jwks,{issuer:new URL(process.env.NEON_AUTH_BASE_URL).origin,algorithms:['EdDSA'],requiredClaims:['sub','exp']});
      if (!idPattern.test(payload.sub)) return fail(401);
      owner='user:'+payload.sub;
    }
  } catch {return fail(401);}
  const url=new URL(request.url);
  if(url.pathname.endsWith('/profile')){
    const userId=owner.startsWith('user:')?owner.slice(5):owner;
    if(request.method==='GET'){
      const p=await db.query('SELECT user_id,name,email,country,birth_year,school,consent_version,consent_at,updates_opt_in FROM shared.profiles WHERE user_id=$1',[userId]);
      if(!p.rowCount)return fail(404);
      const a=await db.query('SELECT level FROM shared.app_profiles WHERE user_id=$1 AND app_slug=$2',[userId,'bioez']);
      return Response.json({...p.rows[0],level:a.rows[0]?.level||'undergraduate'},{headers:{'Cache-Control':'no-store'}});
    }
    if(request.method==='PUT'){
      let body;
      try{body=await request.json();}catch{return fail(400);}
      const currentYear=new Date().getUTCFullYear();
      const name=typeof body?.name==='string'?body.name.trim():'';
      const email=typeof body?.email==='string'&&body.email.trim()?body.email.trim().slice(0,254):null;
      const country=typeof body?.country==='string'?body.country.trim().slice(0,60):'';
      const birthYear=Number(body?.birth_year);
      const school=typeof body?.school==='string'&&body.school.trim()?body.school.trim().slice(0,160):null;
      const level=['school','undergraduate','graduate'].includes(body?.level)?body.level:null;
      const consentVersion=typeof body?.consent_version==='string'?body.consent_version.trim().slice(0,40):'';
      const consentAt=body?.consent_at&&Number.isFinite(Date.parse(body.consent_at))?new Date(body.consent_at).toISOString():null;
      const updatesOptIn=!!body?.updates_opt_in;
      if(!Number.isInteger(birthYear)||birthYear<1900||birthYear>currentYear)return fail(400);
      if(currentYear-birthYear<13)return new Response(JSON.stringify({error:'BioEZ is for ages 13 and older.'}),{status:403,headers:{'Content-Type':'application/json'}});
      if(!name||name.length>120||!country||!level||!consentVersion||!consentAt)return fail(400);
      await db.query(
        'INSERT INTO shared.profiles (user_id,name,email,country,birth_year,school,consent_version,consent_at,updates_opt_in) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9) ON CONFLICT (user_id) DO UPDATE SET name=excluded.name,email=COALESCE(excluded.email,shared.profiles.email),country=excluded.country,birth_year=excluded.birth_year,school=excluded.school,consent_version=excluded.consent_version,consent_at=excluded.consent_at,updates_opt_in=excluded.updates_opt_in',
        [userId,name,email,country,birthYear,school,consentVersion,consentAt,updatesOptIn]
      );
      await db.query(
        'INSERT INTO shared.app_profiles (user_id,app_slug,level,updated_at) VALUES ($1,$2,$3,NOW()) ON CONFLICT (user_id,app_slug) DO UPDATE SET level=excluded.level,updated_at=NOW()',
        [userId,'bioez',level]
      );
      return Response.json({ok:true},{headers:{'Cache-Control':'no-store'}});
    }
    return fail(405);
  }
  if(url.pathname.endsWith('/chats')){
    if(request.method==='DELETE'){
      await db.query('DELETE FROM '+table+' WHERE namespace=$1',[owner]);
      return new Response(null,{status:204,headers:{'Cache-Control':'no-store'}});
    }
    return fail(405);
  }
  if(url.pathname.endsWith('/account')){
    const userId=owner.startsWith('user:')?owner.slice(5):owner;
    if(request.method==='DELETE'){
      await db.query('DELETE FROM shared.api_keys WHERE user_id=$1',[userId]);
      await db.query('DELETE FROM shared.app_profiles WHERE user_id=$1',[userId]);
      await db.query('DELETE FROM shared.profiles WHERE user_id=$1',[userId]);
      await db.query('DELETE FROM shared.usage WHERE user_id=$1',[userId]);
      await db.query('DELETE FROM '+table+' WHERE namespace=$1',[owner]);
      return new Response(null,{status:204,headers:{'Cache-Control':'no-store'}});
    }
    return fail(405);
  }
  if(url.pathname.endsWith('/account/keys')){
    const userId=owner.startsWith('user:')?owner.slice(5):owner;
    if(request.method==='DELETE'){
      await db.query('DELETE FROM shared.api_keys WHERE user_id=$1',[userId]);
      return new Response(null,{status:204,headers:{'Cache-Control':'no-store'}});
    }
    return fail(405);
  }
  const keyMatch=url.pathname.match(/\/keys(?:\/([^/]+)\/([^/]+)(\/reveal)?)?$/);
  if(keyMatch){
    const userId=owner.startsWith('user:')?owner.slice(5):owner;
    const [,slot,provider,reveal]=keyMatch;
    if(!slot&&request.method==='GET'){
      const r=await db.query('SELECT slot,provider,last4,updated_at FROM shared.api_keys WHERE user_id=$1 ORDER BY slot,provider',[userId]);
      return Response.json(r.rows,{headers:{'Cache-Control':'no-store'}});
    }
    if(!KEY_SLOTS.has(slot||'')||!PROVIDER_RE.test(provider||''))return fail(400);
    if(reveal){
      if(request.method!=='GET')return fail(405);
      const r=await db.query('SELECT iv,ciphertext FROM shared.api_keys WHERE user_id=$1 AND slot=$2 AND provider=$3',[userId,slot,provider]);
      if(!r.rowCount)return fail(404);
      const apiKey=decryptApiKey(userId,slot,provider,r.rows[0].iv,r.rows[0].ciphertext);
      return Response.json({api_key:apiKey},{headers:{'Cache-Control':'no-store'}});
    }
    if(request.method==='PUT'){
      let body;
      try{body=await request.json();}catch{return fail(400);}
      const apiKey=typeof body?.api_key==='string'?body.api_key.trim():'';
      if(!apiKey||apiKey.length>512)return fail(400);
      const {iv,ciphertext,last4}=encryptApiKey(userId,slot,provider,apiKey);
      await db.query(
        'INSERT INTO shared.api_keys (user_id,slot,provider,iv,ciphertext,last4,updated_at) VALUES ($1,$2,$3,$4,$5,$6,NOW()) ON CONFLICT (user_id,slot,provider) DO UPDATE SET iv=excluded.iv,ciphertext=excluded.ciphertext,last4=excluded.last4,updated_at=NOW()',
        [userId,slot,provider,iv,ciphertext,last4]
      );
      return Response.json({ok:true,slot,provider,last4},{headers:{'Cache-Control':'no-store'}});
    }
    if(request.method==='DELETE'){
      const r=await db.query('DELETE FROM shared.api_keys WHERE user_id=$1 AND slot=$2 AND provider=$3',[userId,slot,provider]);
      return r.rowCount?new Response(null,{status:204,headers:{'Cache-Control':'no-store'}}):fail(404);
    }
    return fail(405);
  }
  const id=url.searchParams.get('id');
  if(!id && request.method==='GET'){
    const result=await db.query('SELECT '+fields+' FROM '+table+' WHERE namespace=$1 ORDER BY updated DESC',[owner]);
    return Response.json(result.rows);
  }
  if(!idPattern.test(id||'')) return fail(400);
  const storageOwner=owner.startsWith('publik:')?'publik-'+owner.slice(7):owner.slice(5);
  const key=digest=>'users/'+storageOwner+'/chats/'+id+'/'+digest+'.gz';
  if(request.method==='GET'){
    const result=await db.query('SELECT digest FROM '+table+' WHERE namespace=$1 AND id=$2',[owner,id]);
    if(!result.rowCount)return fail(404);
    const etag=`"${result.rows[0].digest}"`;
    if(request.headers.get('if-none-match')===etag)return new Response(null,{status:304,headers:{'ETag':etag,'Cache-Control':'no-store'}});
    const file=await storage.send(new GetObjectCommand({Bucket:'uploads',Key:key(result.rows[0].digest)}));
    return new Response(await file.Body.transformToByteArray(),{headers:{'Content-Type':'application/gzip','ETag':etag,'Cache-Control':'no-store'}});
  }
  if(request.method==='DELETE'){
    await db.query('DELETE FROM '+table+' WHERE namespace=$1 AND id=$2',[owner,id]);
    return fail(204);
  }
  if(request.method!=='PUT')return fail(405);
  if(Number(request.headers.get('content-length'))>48000000)return fail(413);
  const parts=[];let length=0;
  for await(const chunk of request.body){length+=chunk.length;if(length>48000000)return fail(413);parts.push(chunk);}
  const bytes=Buffer.concat(parts);
  let backup;
  try{backup=JSON.parse(bytes);}catch{return fail(400);}
  const chat=backup?.conversation;
  if(chat?.id!==id||typeof chat.title!=='string'||chat.title.length>80||!Array.isArray(backup.messages)||!Number.isFinite(Date.parse(chat.updated)))return fail(400);
  const updated=new Date(chat.updated).toISOString();
  const digest=createHash('sha256').update(bytes).digest('hex');
  await storage.send(new PutObjectCommand({Bucket:'uploads',Key:key(digest),Body:gzipSync(bytes),ContentType:'application/gzip'}));
  await db.query('INSERT INTO '+table+' (namespace,id,title,updated,pinned,archived,digest) VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT(namespace,id) DO UPDATE SET title=excluded.title,updated=excluded.updated,pinned=excluded.pinned,archived=excluded.archived,digest=excluded.digest WHERE chat_index.updated <= excluded.updated',[owner,id,chat.title,updated,!!chat.pinned,!!chat.archived,digest]);
  return new Response(null,{status:204,headers:{'ETag':`"${digest}"`,'Cache-Control':'no-store'}});
}};
