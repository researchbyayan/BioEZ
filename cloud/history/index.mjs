// BioEZ's cloud backup: a Neon Function that keeps each account's chats, study data, profile and AI service keys.
import {createCipheriv,createDecipheriv,createHash,randomBytes} from 'node:crypto';
import {gzipSync} from 'node:zlib';
import {DeleteObjectsCommand,GetObjectCommand,ListObjectsV2Command,PutObjectCommand,S3Client} from '@aws-sdk/client-s3';
import {attachDatabasePool} from '@neon/functions';
import {createRemoteJWKSet,jwtVerify} from 'jose';
import {Pool} from 'pg';

const BUCKET='bioez',S='bioez_backup',DEVICE_DAYS=90,MAX_CHAT=48e6,MAX_JSON=8e6;
const KINDS=new Set(['flashcards','quizzes','quiz_results','tutor_sessions','settings']);
const UUID=/^[a-f0-9-]{36}$/;
const db=new Pool({connectionString:process.env.DATABASE_URL,max:3});
attachDatabasePool(db);
const storage=new S3Client({endpoint:process.env.AWS_ENDPOINT_URL_S3,region:process.env.AWS_REGION,forcePathStyle:true});
const jwks=createRemoteJWKSet(new URL(process.env.NEON_AUTH_JWKS_URL));
const ISSUER=new URL(process.env.NEON_AUTH_JWKS_URL).origin;

class Fail extends Error{constructor(status,message=''){super(message);this.status=status;}}
const NO_STORE={'Cache-Control':'no-store'};
const json=value=>Response.json(value,{headers:NO_STORE});
const done=(headers={})=>new Response(null,{status:204,headers:{...NO_STORE,...headers}});
const sha256=value=>createHash('sha256').update(value).digest('hex');

async function readBody(request,limit){
  if(Number(request.headers.get('content-length'))>limit)throw new Fail(413);
  const parts=[];let length=0;
  for await(const chunk of request.body||[]){length+=chunk.length;if(length>limit)throw new Fail(413);parts.push(chunk);}
  const bytes=Buffer.concat(parts);
  try{return {bytes,value:JSON.parse(bytes)};}catch{throw new Fail(400);}
}

/* ---------- Who is asking ---------- */
const publikOwners=new Map();
async function publikOwner(token){
  const hash=sha256(token),cached=publikOwners.get(hash);
  if(cached?.until>Date.now())return cached.owner;
  const response=await fetch('https://publikhq.com/api/v1/wallet',{headers:{authorization:`Bearer ${token}`},cache:'no-store',redirect:'error',signal:AbortSignal.timeout(8000)});
  if(response.status>=500||response.status===429)throw new Fail(503);
  const wallet=response.ok?await response.json():null;
  if(wallet?.claim_state!=='claimed')throw new Fail(401);
  const handle=typeof wallet.account?.handle==='string'?wallet.account.handle.trim().toLowerCase():'';
  const owner='publik:'+sha256(handle?'handle:'+handle:'key:'+hash).slice(0,32);
  if(publikOwners.size>500)publikOwners.clear();
  publikOwners.set(hash,{owner,until:Date.now()+3e5});
  return owner;
}
async function identify(request){
  const token=request.headers.get('authorization')?.match(/^Bearer (\S+)$/i)?.[1];
  if(!token)throw new Fail(401);
  if(token.startsWith('pk_'))return {owner:await publikOwner(token)};
  if(token.startsWith('bzd_')){
    // Deleting the sign-in account ends every computer's access with it.
    const hash=sha256(token),found=await db.query(`SELECT owner FROM ${S}.devices d WHERE token_hash=$1 AND expires>now() AND EXISTS(SELECT 1 FROM neon_auth."user" u WHERE 'user:'||u.id::text=d.owner)`,[hash]);
    if(!found.rowCount)throw new Fail(401);
    return {owner:found.rows[0].owner,device:hash};
  }
  let payload;
  try{({payload}=await jwtVerify(token,jwks,{issuer:ISSUER,algorithms:['EdDSA'],requiredClaims:['sub','exp']}));}catch{throw new Fail(401);}
  if(!UUID.test(payload.sub))throw new Fail(401);
  return {owner:'user:'+payload.sub,fresh:true};
}

/* ---------- Keys ---------- */
function cipherKey(){
  const key=Buffer.from(process.env.KEY_ENCRYPTION_SECRET||'','base64');
  if(key.length!==32)throw new Error('KEY_ENCRYPTION_SECRET must be 32 bytes.');
  return key;
}
function seal(owner,name,secret){
  const iv=randomBytes(12),cipher=createCipheriv('aes-256-gcm',cipherKey(),iv).setAAD(Buffer.from(owner+'|'+name));
  return {iv,ciphertext:Buffer.concat([cipher.update(secret,'utf8'),cipher.final(),cipher.getAuthTag()])};
}
function open(owner,{name,iv,ciphertext}){
  const decipher=createDecipheriv('aes-256-gcm',cipherKey(),iv).setAAD(Buffer.from(owner+'|'+name)).setAuthTag(ciphertext.subarray(-16));
  return Buffer.concat([decipher.update(ciphertext.subarray(0,-16)),decipher.final()]).toString('utf8');
}

/* ---------- Chat files ---------- */
const folder=(owner,id='')=>`${owner.replace(':','-')}/chats/${id?id+'/':''}`;
async function removeFiles(prefix,keep=''){
  let next;
  do{
    const page=await storage.send(new ListObjectsV2Command({Bucket:BUCKET,Prefix:prefix,ContinuationToken:next}));
    const old=(page.Contents||[]).filter(file=>file.Key!==keep).map(file=>({Key:file.Key}));
    if(old.length)await storage.send(new DeleteObjectsCommand({Bucket:BUCKET,Delete:{Objects:old,Quiet:true}}));
    next=page.IsTruncated?page.NextContinuationToken:undefined;
  }while(next);
}
// A deleted chat leaves its id behind, so the account's other computers delete their copy too.
const tombstone=(owner,filter,values=[])=>db.query(`INSERT INTO ${S}.items (owner,kind,id,data) SELECT namespace,'deleted_chats',id,'{}'::jsonb FROM ${S}.chat_index WHERE namespace=$1${filter} ON CONFLICT (owner,kind,id) DO NOTHING`,[owner,...values]);
async function removeChats(owner){
  await tombstone(owner,'');
  await db.query(`DELETE FROM ${S}.chat_index WHERE namespace=$1`,[owner]);
  await removeFiles(folder(owner));
}

const routes={
  async 'POST /session'({owner,fresh}){
    // Only a sign-in from the last few minutes can add a computer; a computer cannot add another.
    if(!fresh)throw new Fail(403);
    const token='bzd_'+randomBytes(32).toString('base64url'),expires=new Date(Date.now()+DEVICE_DAYS*864e5);
    await db.query(`DELETE FROM ${S}.devices WHERE owner=$1 AND expires<now()`,[owner]);
    await db.query(`INSERT INTO ${S}.devices (token_hash,owner,expires) VALUES ($1,$2,$3)`,[sha256(token),owner,expires]);
    return json({token,expires:expires.getTime()});
  },
  async 'DELETE /session'({device}){
    if(device)await db.query(`DELETE FROM ${S}.devices WHERE token_hash=$1`,[device]);
    return done();
  },
  async 'GET /profile'({owner}){
    const found=await db.query(`SELECT profile FROM ${S}.profiles WHERE owner=$1`,[owner]);
    if(!found.rowCount)throw new Fail(404);
    return json(found.rows[0].profile);
  },
  async 'PUT /profile'({owner,request}){
    const {value:p}=await readBody(request,2e4),text=(v,max)=>typeof v==='string'?v.trim().slice(0,max):'';
    const profile={name:text(p?.name,120),birth_year:Number(p?.birth_year),country:text(p?.country,60),level:p?.level,consent_version:text(p?.consent_version,40),consent_at:text(p?.consent_at,40),updates_opt_in:!!p?.updates_opt_in};
    if(text(p?.school,160))profile.school=text(p.school,160);
    const year=new Date().getUTCFullYear();
    if(!Number.isInteger(profile.birth_year)||profile.birth_year<1900||profile.birth_year>year)throw new Fail(400);
    if(year-profile.birth_year<13)throw new Fail(403);
    if(!profile.name||!profile.country||!profile.consent_version||!Number.isFinite(Date.parse(profile.consent_at))||!['school','undergraduate','graduate'].includes(profile.level))throw new Fail(400);
    await db.query(`INSERT INTO ${S}.profiles (owner,profile) VALUES ($1,$2) ON CONFLICT (owner) DO UPDATE SET profile=excluded.profile,updated=now()`,[owner,profile]);
    return done();
  },
  async 'GET /keys'({owner}){
    const found=await db.query(`SELECT name,iv,ciphertext FROM ${S}.api_keys WHERE owner=$1`,[owner]);
    return json(Object.fromEntries(found.rows.map(row=>[row.name,open(owner,row)])));
  },
  async 'PUT /keys'({owner,request}){
    const {value}=await readBody(request,1e4),name=value?.name,secret=value?.secret;
    if(typeof name!=='string'||!name||name.length>400||typeof secret!=='string'||!secret||secret.length>4000)throw new Fail(400);
    const {iv,ciphertext}=seal(owner,name,secret);
    await db.query(`INSERT INTO ${S}.api_keys (owner,name,iv,ciphertext) VALUES ($1,$2,$3,$4) ON CONFLICT (owner,name) DO UPDATE SET iv=excluded.iv,ciphertext=excluded.ciphertext,updated=now()`,[owner,name,iv,ciphertext]);
    return done();
  },
  async 'DELETE /keys'({owner,url}){
    await db.query(`DELETE FROM ${S}.api_keys WHERE owner=$1 AND name=$2`,[owner,url.searchParams.get('name')||'']);
    return done();
  },
  async 'GET /items'({owner,url}){
    const since=Number(url.searchParams.get('since')||0);
    if(!Number.isSafeInteger(since)||since<0)throw new Fail(400);
    const found=await db.query(`SELECT kind,id,data,revision FROM ${S}.items WHERE owner=$1 AND revision>$2 ORDER BY revision LIMIT 500`,[owner,since]);
    return json({items:found.rows.map(({kind,id,data})=>({kind,id,data})),cursor:Number(found.rows.at(-1)?.revision||since),more:found.rowCount===500});
  },
  async 'PUT /items'({owner,request}){
    const {value}=await readBody(request,MAX_JSON),items=value?.items;
    if(!Array.isArray(items)||!items.length||items.length>200||items.some(i=>!KINDS.has(i?.kind)||typeof i.id!=='string'||!i.id||i.id.length>80||(i.data!==null&&(typeof i.data!=='object'||Array.isArray(i.data)))))throw new Fail(400);
    const unique=[...new Map(items.map(i=>[i.kind+'|'+i.id,i])).values()],client=await db.connect();
    try{
      await client.query('BEGIN');
      // One writer at a time for an account, so a reader never skips a revision that is saved late.
      await client.query('SELECT pg_advisory_xact_lock(hashtextextended($1,0))',[owner]);
      await client.query(`INSERT INTO ${S}.items (owner,kind,id,data) SELECT $1,x.kind,x.id,NULLIF(x.data,'null'::jsonb) FROM jsonb_to_recordset($2::jsonb) AS x(kind text,id text,data jsonb) ON CONFLICT (owner,kind,id) DO UPDATE SET data=excluded.data,revision=nextval('${S}.item_revision')`,[owner,JSON.stringify(unique)]);
      await client.query('COMMIT');
    }catch(error){await client.query('ROLLBACK').catch(()=>{});throw error;}finally{client.release();}
    return done();
  },
  async 'DELETE /chats'({owner}){await removeChats(owner);return done();},
  async 'DELETE /account'({owner}){
    await removeChats(owner);
    for(const table of ['api_keys','items','profiles','devices'])await db.query(`DELETE FROM ${S}.${table} WHERE owner=$1`,[owner]);
    return done();
  },
  async 'GET /'({owner,url,request}){
    const id=url.searchParams.get('id');
    if(!id)return json((await db.query(`SELECT id,title,updated,pinned,archived FROM ${S}.chat_index WHERE namespace=$1 ORDER BY updated DESC`,[owner])).rows);
    if(!UUID.test(id))throw new Fail(400);
    const found=await db.query(`SELECT digest FROM ${S}.chat_index WHERE namespace=$1 AND id=$2`,[owner,id]);
    if(!found.rowCount)throw new Fail(404);
    const {digest}=found.rows[0],etag=`"${digest}"`;
    if(request.headers.get('if-none-match')===etag)return new Response(null,{status:304,headers:{ETag:etag,...NO_STORE}});
    const file=await storage.send(new GetObjectCommand({Bucket:BUCKET,Key:folder(owner,id)+digest+'.gz'}));
    return new Response(await file.Body.transformToByteArray(),{headers:{'Content-Type':'application/gzip',ETag:etag,...NO_STORE}});
  },
  async 'PUT /'({owner,url,request}){
    const id=url.searchParams.get('id')||'';
    if(!UUID.test(id))throw new Fail(400);
    const {bytes,value}=await readBody(request,MAX_CHAT),chat=value?.conversation;
    if(chat?.id!==id||typeof chat.title!=='string'||chat.title.length>80||!Array.isArray(value.messages)||!Number.isFinite(Date.parse(chat.updated)))throw new Fail(400);
    if((await db.query(`SELECT 1 FROM ${S}.items WHERE owner=$1 AND kind='deleted_chats' AND id=$2`,[owner,id])).rowCount)throw new Fail(410);
    const digest=sha256(bytes),key=folder(owner,id)+digest+'.gz';
    await storage.send(new PutObjectCommand({Bucket:BUCKET,Key:key,Body:gzipSync(bytes),ContentType:'application/gzip'}));
    const saved=await db.query(`INSERT INTO ${S}.chat_index AS c (namespace,id,title,updated,pinned,archived,digest) VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (namespace,id) DO UPDATE SET title=excluded.title,updated=excluded.updated,pinned=excluded.pinned,archived=excluded.archived,digest=excluded.digest WHERE c.updated<=excluded.updated`,[owner,id,chat.title,new Date(chat.updated).toISOString(),!!chat.pinned,!!chat.archived,digest]);
    // Keep only the current version. When another computer already saved a newer one, this copy is the old one.
    const current=saved.rowCount?digest:(await db.query(`SELECT digest FROM ${S}.chat_index WHERE namespace=$1 AND id=$2`,[owner,id])).rows[0]?.digest;
    if(current)await removeFiles(folder(owner,id),folder(owner,id)+current+'.gz').catch(()=>{});
    return done(saved.rowCount?{ETag:`"${digest}"`}:{});
  },
  async 'DELETE /'({owner,url}){
    const id=url.searchParams.get('id')||'';
    if(!UUID.test(id))throw new Fail(400);
    await tombstone(owner,' AND id=$2',[id]);
    await db.query(`DELETE FROM ${S}.chat_index WHERE namespace=$1 AND id=$2`,[owner,id]);
    await removeFiles(folder(owner,id));
    return done();
  },
};

export default {async fetch(request){
  try{
    const url=new URL(request.url),route=routes[`${request.method} ${url.pathname.replace(/(.)\/+$/,'$1')}`];
    const who=await identify(request);
    if(!route)throw new Fail(404);
    return await route({...who,request,url});
  }catch(error){
    if(error instanceof Fail)return new Response(null,{status:error.status,headers:NO_STORE});
    // The error's kind only: never request contents, tokens or keys.
    console.error('request failed',request.method,error?.name,error?.code||'');
    return new Response(null,{status:500,headers:NO_STORE});
  }
}};
