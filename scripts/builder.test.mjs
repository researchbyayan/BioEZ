import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {createRequire} from 'node:module';
import path from 'node:path';
import {prepareBuilderArgs} from './builder.mjs';
import {root} from './python-path.mjs';

const require=createRequire(import.meta.url);
const {createYargs,configureBuildCommand,normalizeOptions}=require('electron-builder/out/builder');
const {getConfig,validateConfiguration}=require('app-builder-lib/out/util/config/config');

async function resolveEffectiveConfig(argv){
 const parsed=configureBuildCommand(createYargs()).parse(argv);
 const norm=normalizeOptions(parsed);
 const configPath=typeof norm.config==='string'?norm.config:null;
 const configFromOptions=typeof norm.config==='string'?null:norm.config;
 const effective=await getConfig(root,configPath,configFromOptions);
 await validateConfiguration(effective,{isEnabled:false});
 return {norm,effective};
}

test('prepareBuilderArgs leaves non-legacy release.yml arguments unchanged',()=>{
 const input=['--config','release-config/public.cjs','--publish','never','--mac','--arm64'];
 const {args,cleanup}=prepareBuilderArgs(input,{legacy:false,cwd:root});
 try{
  assert.deepEqual(args,input);
 }finally{
  cleanup();
 }
});

test('prepareBuilderArgs merges Intel Mac Electron 39 pin with release-config/public.cjs without duplicating config arrays',async()=>{
 const legacyDist=path.join(root,'node_modules','electron39','dist');
 const input=['--config','release-config/public.cjs','--publish','never','--mac','--x64'];
 const {args,cleanup}=prepareBuilderArgs(input,{legacy:true,electronVersion:'39.8.10',electronDist:legacyDist,cwd:root});
 const configIdx=args.indexOf('--config');
 assert.ok(configIdx>=0);
 const tmpConfig=args[configIdx+1];
 assert.notEqual(tmpConfig,'release-config/public.cjs');
 assert.equal(args.some(a=>a.startsWith('-c.electronVersion=')),false);
 try{
  const {effective}=await resolveEffectiveConfig(args);
  assert.equal(effective.forceCodeSigning,true);
  assert.equal(effective.dmg?.sign,true);
  assert.equal(effective.mac?.notarize,true);
  assert.equal(effective.electronVersion,'39.8.10');
  assert.equal(effective.electronDist,legacyDist);
  assert.equal(effective.mac?.target?.length,1);
  assert.equal(effective.extraResources?.length,3);
  assert.equal(effective.publish?.length,1);
 }finally{
  cleanup();
 }
 assert.equal(existsSync(tmpConfig),false);
});

test('prepareBuilderArgs preserves build.yml dot-notation flags on Intel Mac',async()=>{
 const legacyDist=path.join(root,'node_modules','electron39','dist');
 const input=['--publish','never','-c.mac.identity=-','-c.mac.hardenedRuntime=false'];
 const {args,cleanup}=prepareBuilderArgs(input,{legacy:true,electronVersion:'39.8.10',electronDist:legacyDist,cwd:root});
 try{
  const {effective}=await resolveEffectiveConfig(args);
  assert.equal(effective.mac?.identity,'-');
  assert.equal(effective.mac?.hardenedRuntime,false);
  assert.equal(effective.electronVersion,'39.8.10');
  assert.equal(effective.electronDist,legacyDist);
  assert.equal(effective.mac?.target?.length,1);
  assert.equal(effective.extraResources?.length,3);
 }finally{
  cleanup();
 }
});
