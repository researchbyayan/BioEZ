// electron-builder with the Electron chosen for this machine (see electron-target.mjs).
import {spawnSync} from 'node:child_process';
import {mkdtempSync,realpathSync,rmSync,writeFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import os from 'node:os';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {legacy as defaultLegacy,electronVersion as defaultElectronVersion,electronDist as defaultElectronDist} from './electron-target.mjs';

const require=createRequire(import.meta.url);

// Combining --config <file> with -c.electronVersion=... makes electron-builder load both
// package.json's "build" field and <file> as a parent config, duplicating array fields.
// Wrap JS/JSON config files in a temporary .cjs module that merges the Intel Mac Electron pin.
export function prepareBuilderArgs(rawArgs,{legacy=defaultLegacy,electronVersion=defaultElectronVersion,electronDist=defaultElectronDist,cwd=process.cwd()}={}){
 const args=[...rawArgs];
 if(!legacy)return {args,cleanup(){}};
 let configIndex=-1,configPath=null,configEq=false;
 for(let i=0;i<args.length;i++){
  const arg=args[i];
  if((arg==='--config'||arg==='-c')&&i+1<args.length){configIndex=i;configPath=args[i+1];configEq=false;break;}
  if(arg.startsWith('--config=')){configIndex=i;configPath=arg.slice('--config='.length);configEq=true;break;}
  if(arg.startsWith('-c=')){configIndex=i;configPath=arg.slice('-c='.length);configEq=true;break;}
 }
 if(configPath&&/\.(?:cjs|js|json)$/i.test(configPath)){
  const resolved=path.resolve(cwd,configPath);
  const tmpDir=mkdtempSync(path.join(os.tmpdir(),'bioez-builder-'));
  const tmpConfig=path.join(tmpDir,'config.cjs');
  const overrides=`electronVersion:${JSON.stringify(electronVersion)},electronDist:${JSON.stringify(electronDist)}`;
  writeFileSync(tmpConfig,`const cfg=require(${JSON.stringify(resolved)});\nmodule.exports=typeof cfg==='function'?async(...a)=>({...(await cfg(...a)),${overrides}}):{...cfg,${overrides}};\n`);
  if(configEq)args.splice(configIndex,1,'--config',tmpConfig);
  else args.splice(configIndex,2,'--config',tmpConfig);
  return {args,cleanup(){rmSync(tmpDir,{recursive:true,force:true});}};
 }
 args.push(`-c.electronVersion=${electronVersion}`,`-c.electronDist=${electronDist}`);
 return {args,cleanup(){}};
}

function isMain(){
 if(!process.argv[1])return false;
 try{return realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url));}
 catch{return path.resolve(process.argv[1])===fileURLToPath(import.meta.url);}
}

if(isMain()){
 const cli=require.resolve('electron-builder/cli.js');
 const {args,cleanup}=prepareBuilderArgs(process.argv.slice(2));
 if(defaultLegacy)console.log(`Packaging with Electron ${defaultElectronVersion} for this Intel Mac.`);
 let status=1;
 try{status=spawnSync(process.execPath,[cli,...args],{stdio:'inherit'}).status??1;}
 finally{cleanup();}
 process.exit(status);
}
