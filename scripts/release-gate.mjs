import {realpathSync} from 'node:fs';
import {readFile,writeFile,readdir,stat,mkdir} from 'node:fs/promises';
import {spawnSync} from 'node:child_process';
import {createHash} from 'node:crypto';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {root} from './python-path.mjs';

export function requiredSigningEnv(platform=process.platform){
 if(platform==='darwin')return ['CSC_LINK','CSC_KEY_PASSWORD','APPLE_ID','APPLE_APP_SPECIFIC_PASSWORD','APPLE_TEAM_ID'];
 if(platform==='win32')return ['CSC_LINK','CSC_KEY_PASSWORD'];
 return [];
}

export function releaseTarget(platform,arch,version,directory){
 if(platform==='darwin'){
  const appDir=path.join(directory,arch==='arm64'?'mac-arm64':'mac','BioEZ.app');
  return {installers:[`BioEZ-${version}-mac-${arch}.dmg`],appDir,resources:path.join(appDir,'Contents/Resources')};
 }
 if(platform==='win32'){
  const appDir=path.join(directory,arch==='arm64'?'win-arm64-unpacked':'win-unpacked');
  return {installers:[`BioEZ-${version}-win-${arch}.exe`],appDir,resources:path.join(appDir,'resources')};
 }
 if(platform==='linux'){
  const appDir=path.join(directory,arch==='arm64'?'linux-arm64-unpacked':'linux-unpacked');
  const arches=arch==='x64'?['x86_64','x64']:[arch];
  return {installers:arches.map(a=>`BioEZ-${version}-linux-${a}.AppImage`),appDir,resources:path.join(appDir,'resources')};
 }
 throw new Error('Unsupported release platform: '+platform);
}

export async function runReleaseGate({mode=process.argv[2],rootDir=root,platform=process.platform,arch=process.arch,env=process.env}={}){
 const pkg=JSON.parse(await readFile(path.join(rootDir,'package.json'),'utf8'));
 const failures=[];
 const result={schemaVersion:1,platform,arch,version:pkg.version,checks:[],artifacts:[]};
 function check(ok,message){result.checks.push({ok:!!ok,message});if(!ok)failures.push(message);}
 function run(exe,args){const r=spawnSync(exe,args,{encoding:'utf8'});return r.status===0;}
 if(mode==='--preflight'){
  for(const name of requiredSigningEnv(platform))check(!!env[name],'Signing input available: '+name);
  const reference=env.GITHUB_REF_NAME;
  if(reference)check(reference==='v'+pkg.version,'Release tag matches package version.');
  const dirty=spawnSync('git',['status','--porcelain','--untracked-files=normal'],{cwd:rootDir,encoding:'utf8'});check(dirty.status===0&&!dirty.stdout.trim(),'Public candidates require a clean committed checkpoint.');
 }
 if(mode==='--readiness'){
  const readiness=JSON.parse(await readFile(path.resolve(rootDir,env.BIOEZ_READINESS_FILE||'release-config/readiness.json'),'utf8'));
  const head=spawnSync('git',['rev-parse','HEAD'],{cwd:rootDir,encoding:'utf8'}).stdout.trim();
  check(readiness.sourceCommit===head,'Readiness evidence is tied to the exact release commit.');
  for(const [name,value] of Object.entries(readiness.approvals)){const evidence=readiness.evidence[name];check(value===true&&evidence&&typeof evidence.path==='string'&&/^[a-f0-9]{64}$/.test(evidence.sha256||''),'Documented readiness approval: '+name);if(evidence?.path){try{const location=path.resolve(rootDir,evidence.path);if(!location.startsWith(rootDir+path.sep))throw new Error('Evidence must be inside the workspace.');const data=await readFile(location);check(createHash('sha256').update(data).digest('hex')===evidence.sha256,'Readiness evidence checksum: '+name);}catch{check(false,'Readiness evidence file exists: '+name);}}}
 }
 if(mode==='--artifacts'){
  const directory=path.resolve(rootDir,env.BIOEZ_RELEASE_DIR||'release');
  const entries=await readdir(directory);
  const target=releaseTarget(platform,arch,pkg.version,directory);
  const installers=entries.filter(name=>target.installers.includes(name));
  check(installers.length===1,'Exactly one correctly named installer for this native target.');
  async function bytes(dir){let total=0;for(const e of await readdir(dir,{withFileTypes:true})){const f=path.join(dir,e.name);total+=e.isDirectory()?await bytes(f):e.isSymbolicLink()?0:(await stat(f)).size;}return total;}
  for(const name of installers){const file=path.join(directory,name),data=await readFile(file);check(data.length<=250000000,'Installer ≤250,000,000 bytes: '+name);result.artifacts.push({name,bytes:data.length,sha256:createHash('sha256').update(data).digest('hex')});}
  const {appDir,resources}=target;
  const credits=JSON.parse(await readFile(path.join(rootDir,'dist/release/credits.json'),'utf8'));
  check(!credits.missingLicenseFiles.length,'All required offline license texts collected.');
  const build=JSON.parse(await readFile(path.join(rootDir,'dist/release/build.json'),'utf8'));
  check(build.platform===platform&&build.arch===arch,'Build metadata matches native target.');result.build=build;
  check(!build.dirty,'Public candidate build metadata is clean.');
  if(platform==='darwin'){
   const signature=spawnSync('codesign',['-d','--verbose=4',appDir],{encoding:'utf8'});check(signature.status===0&&signature.stderr.includes('Authority=Developer ID Application:')&&(!env.APPLE_TEAM_ID||signature.stderr.includes('TeamIdentifier='+env.APPLE_TEAM_ID)),'Expected Developer ID Application signature.');
   check(run('codesign',['--verify','--deep','--strict',appDir]),'Nested macOS signatures verify.');
   check(run('xcrun',['stapler','validate',appDir]),'Notarization ticket is stapled to the app.');
   for(const name of installers)check(run('xcrun',['stapler','validate',path.join(directory,name)]),'Notarization ticket is stapled to '+name);
   check(run('spctl',['--assess','--type','execute',appDir]),'Gatekeeper assessment passes.');
  }else if(platform==='win32'){
   for(const file of [path.join(appDir,'BioEZ.exe'),path.join(resources,'backend/bioez-backend.exe'),...installers.map(n=>path.join(directory,n))]){
    const script=`$s=Get-AuthenticodeSignature -LiteralPath '${file.replaceAll("'","''")}'; if($s.Status -ne 'Valid'){exit 1}`;
    check(run('powershell',['-NoProfile','-NonInteractive','-Command',script]),'Authenticode signature verifies: '+path.basename(file));
   }
  }else if(platform==='linux'){
   for(const file of [path.join(resources,'backend/bioez-backend'),...installers.map(n=>path.join(directory,n))]){
    const info=await stat(file).catch(()=>null);
    const executable=process.platform==='win32'||((info?.mode??0)&0o111)!==0;
    check(!!info?.isFile()&&executable,'Executable Linux release artifact exists: '+path.basename(file));
   }
  }
  result.installedBytes=await bytes(appDir);result.components={backend:await bytes(path.join(resources,'backend')),resources:await bytes(resources)};
 }
 if(!['--preflight','--readiness','--artifacts'].includes(mode))throw new Error('Choose --preflight, --readiness or --artifacts.');
 await mkdir(path.join(rootDir,'test-results/release'),{recursive:true});await writeFile(path.join(rootDir,'test-results/release',mode.slice(2)+'.json'),JSON.stringify(result,null,2));
 return {result,failures};
}

function isMain(){
 if(!process.argv[1])return false;
 try{return realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url));}
 catch{return path.resolve(process.argv[1])===fileURLToPath(import.meta.url);}
}

if(isMain()){
 const {result,failures}=await runReleaseGate();
 for(const failure of failures)console.error(failure);
 console.log(`${result.checks.filter(c=>c.ok).length}/${result.checks.length} release checks passed.`);if(failures.length)process.exitCode=1;
}
