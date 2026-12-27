import {test} from 'node:test';
import assert from 'node:assert/strict';
import {existsSync} from 'node:fs';
import {chmod,mkdir,mkdtemp,readFile,readdir,rm,writeFile} from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import yaml from 'js-yaml';
import {pyinstallerArgs,resolveBundlePython} from './bundle-backend.mjs';
import {stageApp} from './stage-app.mjs';
import {manifestProblems} from './check-hf-manifest.mjs';
import {electronLicenseCandidates,electronTarget} from './electron-target.mjs';
import {releaseTarget,requiredSigningEnv,runReleaseGate} from './release-gate.mjs';
import {root} from './python-path.mjs';

function hasFlagPair(args,flag,value){
  for(let i=0;i<args.length-1;i++){
    if(args[i]===flag&&args[i+1]===value)return true;
  }
  return false;
}

test('backend PyInstaller args bundle molecule and diagram catalogs and omit removed chemistry and plotting packages',()=>{
  const args=pyinstallerArgs('/repo',{});
  assert.equal(hasFlagPair(args,'--exclude-module','matplotlib'),true);
  assert.equal(hasFlagPair(args,'--exclude-module','tkinter'),true);
  assert.equal(hasFlagPair(args,'--collect-data','matplotlib'),false);
  assert.equal(hasFlagPair(args,'--collect-data','dna_features_viewer'),false);
  assert.equal(hasFlagPair(args,'--collect-submodules','dna_features_viewer'),false);
  assert.equal(hasFlagPair(args,'--hidden-import','matplotlib.backends.backend_agg'),false);
  assert.equal(hasFlagPair(args,'--hidden-import','matplotlib.backends.backend_svg'),false);
  assert.equal(hasFlagPair(args,'--hidden-import','seq_encode.smiles'),false);
  assert.equal(hasFlagPair(args,'--add-data','/repo/backend/bioez/molecules.json:bioez'),true);
  assert.equal(hasFlagPair(args,'--add-data','/repo/shared/diagrams.json:bioez'),true);
  assert.equal(hasFlagPair(args,'--add-data','/repo/shared/hf-assets-manifest.json:bioez'),true);
  assert.equal(args.some(arg=>arg.includes('rdkit')),false);
  assert.equal(args.some(arg=>arg.includes('tqdm')),false);
  assert.equal(args.some(arg=>arg.includes('question_map.json')),false);
});

test('every backend module loaded by name is a PyInstaller hidden import',async()=>{
  const args=pyinstallerArgs('/repo',{});
  const folder=path.join(root,'backend/bioez');
  const names=[];
  for(const file of (await readdir(folder)).filter(file=>file.endsWith('.py'))){
    for(const match of (await readFile(path.join(folder,file),'utf8')).matchAll(/\blazy\(\s*['"]([\w.]+)['"]/g))names.push(match[1]);
  }
  assert.ok(names.includes('bioez.biology'));
  for(const name of names)assert.equal(hasFlagPair(args,'--hidden-import',name),true,`${name} is missing from the packaged backend`);
});

test('bundle-backend refuses to fall back to .venv when build/runtime-venv is missing',async()=>{
  const dir=await mkdtemp(path.join(os.tmpdir(),'bioez-bundle-py-'));
  try{
    await mkdir(path.join(dir,'.venv/bin'),{recursive:true});
    await writeFile(path.join(dir,'.venv/bin/python'),'dev-venv-python');
    assert.throws(()=>resolveBundlePython(dir,{},'darwin'),/setup:runtime.*refusing to fall back to \.venv/i);

    const runtimeBin=path.join(dir,'build/runtime-venv/bin/python');
    await mkdir(path.dirname(runtimeBin),{recursive:true});
    await writeFile(runtimeBin,'clean-runtime-python');
    assert.equal(resolveBundlePython(dir,{},'darwin'),runtimeBin);

    const winRuntime=path.join(dir,'build/runtime-venv/Scripts/python.exe');
    await mkdir(path.dirname(winRuntime),{recursive:true});
    await writeFile(winRuntime,'clean-win-python');
    assert.equal(resolveBundlePython(dir,{},'win32'),winRuntime);

    assert.equal(resolveBundlePython(dir,{BIOEZ_BUILD_PYTHON:'/custom/python'},'darwin'),'/custom/python');
  }finally{
    await rm(dir,{recursive:true,force:true});
  }
});

test('stageApp stages the tray icon and copies publik-app-token.txt only when present',async()=>{
  const dir=await mkdtemp(path.join(os.tmpdir(),'bioez-stage-'));
  try{
    await mkdir(path.join(dir,'dist'),{recursive:true});
    await mkdir(path.join(dir,'assets'),{recursive:true});
    await mkdir(path.join(dir,'electron'),{recursive:true});
    await mkdir(path.join(dir,'shared'),{recursive:true});
    await mkdir(path.join(dir,'node_modules/electron-updater'),{recursive:true});
    await writeFile(path.join(dir,'dist/index.html'),'<!doctype html>');
    await writeFile(path.join(dir,'assets/icon.png'),'png-bytes');
    await writeFile(path.join(dir,'electron/main.cjs'),"const u = require('electron-updater');\n");
    await writeFile(path.join(dir,'shared/util.mjs'),'export const ok = true;\n');
    const manifestJson=JSON.stringify({schemaVersion:1,repo:'',revision:'',models:{},dictation:{},tools:{primer3:{}}});
    await writeFile(path.join(dir,'shared/hf-assets-manifest.json'),manifestJson);
    await writeFile(path.join(dir,'node_modules/electron-updater/package.json'),JSON.stringify({name:'electron-updater',version:'6.8.11'}));
    await writeFile(path.join(dir,'package.json'),JSON.stringify({name:'bioez',version:'0.1.4',main:'electron/main.cjs',dependencies:{'electron-updater':'6.8.11'}}));

    const stagedWithoutToken=await stageApp(dir);
    assert.equal(await readFile(path.join(stagedWithoutToken,'assets/icon.png'),'utf8'),'png-bytes');
    assert.equal(await readFile(path.join(stagedWithoutToken,'shared/hf-assets-manifest.json'),'utf8'),manifestJson);
    assert.equal(existsSync(path.join(stagedWithoutToken,'publik-app-token.txt')),false);

    await writeFile(path.join(dir,'publik-app-token.txt'),'pat_test_token_12345\n');
    const stagedWithToken=await stageApp(dir);
    assert.equal(await readFile(path.join(stagedWithToken,'publik-app-token.txt'),'utf8'),'pat_test_token_12345\n');
    assert.equal(await readFile(path.join(stagedWithToken,'assets/icon.png'),'utf8'),'png-bytes');
    assert.equal(await readFile(path.join(stagedWithToken,'shared/hf-assets-manifest.json'),'utf8'),manifestJson);

    const pkg=JSON.parse(await readFile(path.join(root,'package.json'),'utf8'));
    assert.ok(pkg.build.files.includes('assets/icon.png'));
    assert.ok(pkg.build.files.includes('publik-app-token.txt'));
    assert.ok(pkg.build.files.includes('shared/*.json'));
  }finally{
    await rm(dir,{recursive:true,force:true});
  }
});

test('release gate handles Linux targets and skips macOS/Windows signing env on Linux',async()=>{
  assert.deepEqual(requiredSigningEnv('linux'),[]);
  assert.deepEqual(requiredSigningEnv('win32'),['CSC_LINK','CSC_KEY_PASSWORD']);
  assert.ok(requiredSigningEnv('darwin').includes('APPLE_ID'));

  const linuxX64=releaseTarget('linux','x64','0.1.4','/rel');
  assert.ok(linuxX64.installers.includes('BioEZ-0.1.4-linux-x86_64.AppImage'));
  assert.ok(linuxX64.installers.includes('BioEZ-0.1.4-linux-x64.AppImage'));
  assert.equal(linuxX64.appDir,path.join('/rel','linux-unpacked'));
  assert.equal(linuxX64.resources,path.join('/rel','linux-unpacked','resources'));

  const linuxArm64=releaseTarget('linux','arm64','0.1.4','/rel');
  assert.deepEqual(linuxArm64.installers,['BioEZ-0.1.4-linux-arm64.AppImage']);
  assert.equal(linuxArm64.appDir,path.join('/rel','linux-arm64-unpacked'));

  assert.throws(()=>releaseTarget('freebsd','x64','0.1.4','/rel'),/Unsupported release platform/);

  const dir=await mkdtemp(path.join(os.tmpdir(),'bioez-release-linux-'));
  try{
    await writeFile(path.join(dir,'package.json'),JSON.stringify({version:'0.1.4'}));
    await mkdir(path.join(dir,'release/linux-unpacked/resources/backend'),{recursive:true});
    await mkdir(path.join(dir,'dist/release'),{recursive:true});
    const appImage=path.join(dir,'release/BioEZ-0.1.4-linux-x86_64.AppImage');
    const backendBin=path.join(dir,'release/linux-unpacked/resources/backend/bioez-backend');
    await writeFile(appImage,'appimage-bytes');
    await writeFile(backendBin,'backend-bytes');
    await chmod(appImage,0o755);
    await chmod(backendBin,0o755);
    await writeFile(path.join(dir,'dist/release/credits.json'),JSON.stringify({missingLicenseFiles:[]}));
    await writeFile(path.join(dir,'dist/release/build.json'),JSON.stringify({platform:'linux',arch:'x64',dirty:false}));

    const {result,failures}=await runReleaseGate({mode:'--artifacts',rootDir:dir,platform:'linux',arch:'x64',env:{}});
    assert.deepEqual(failures,[]);
    assert.equal(result.artifacts.length,1);
    assert.equal(result.artifacts[0].name,'BioEZ-0.1.4-linux-x86_64.AppImage');
    assert.ok(result.installedBytes>0);
    assert.ok(result.components.backend>0);

    if(process.platform!=='win32'){
      await chmod(appImage,0o644);
      const nonExec=await runReleaseGate({mode:'--artifacts',rootDir:dir,platform:'linux',arch:'x64',env:{}});
      assert.ok(nonExec.failures.some(m=>m.includes('Executable Linux release artifact')));
    }
  }finally{
    await rm(dir,{recursive:true,force:true});
  }
});

test('Intel Mac builds resolve Electron 39 version and Chromium notices from electron-target',async()=>{
  const repoRoot=path.join(path.sep,'repo');
  const resolve=id=>path.join(repoRoot,'node_modules',...id.split('/'));
  const load=id=>({version:id.startsWith('electron39/')?'39.8.10':'45.8.2'});

  const intel=electronTarget({platform:'darwin',arch:'x64',choice:'',resolve,load});
  assert.equal(intel.legacy,true);
  assert.equal(intel.packageName,'electron39');
  assert.equal(intel.version,'39.8.10');
  assert.equal(intel.dist,path.join(repoRoot,'node_modules','electron39','dist'));
  assert.deepEqual(electronLicenseCandidates('Electron',intel),[
    path.join(repoRoot,'node_modules','electron39','LICENSE'),
    path.join(repoRoot,'node_modules','electron39','dist','LICENSE'),
  ]);
  assert.deepEqual(electronLicenseCandidates('Chromium notices',{...intel,rootDir:repoRoot}),[
    path.join(repoRoot,'node_modules','electron39','dist','LICENSES.chromium.html'),
  ]);

  const arm=electronTarget({platform:'darwin',arch:'arm64',choice:'',resolve,load});
  assert.equal(arm.legacy,false);
  assert.equal(arm.packageName,'electron');
  assert.equal(arm.version,'45.8.2');
  assert.deepEqual(electronLicenseCandidates('Chromium notices',{...arm,rootDir:repoRoot}),[
    path.join(repoRoot,'node_modules','electron','dist','LICENSES.chromium.html'),
    path.join(repoRoot,'licenses','chromium-LICENSES-electron-45.html.gz'),
  ]);

  assert.equal(electronTarget({platform:'linux',arch:'x64',choice:'legacy',resolve,load}).packageName,'electron39');
  assert.equal(electronTarget({platform:'darwin',arch:'x64',choice:'current',resolve,load}).packageName,'electron');

  const buildInfoSrc=await readFile(path.join(root,'scripts/build-info.mjs'),'utf8');
  assert.ok(buildInfoSrc.includes('./electron-target.mjs'));
  assert.equal(buildInfoSrc.includes('node_modules/electron/package.json'),false);

  const attributionsSrc=await readFile(path.join(root,'scripts/attributions.mjs'),'utf8');
  assert.ok(attributionsSrc.includes('./electron-target.mjs'));
  assert.equal(attributionsSrc.includes('node_modules/electron/package.json'),false);
  assert.equal(attributionsSrc.includes('node_modules/electron/dist/LICENSES.chromium.html'),false);
});

test('GitHub Actions workflow YAML files parse cleanly',async()=>{
  const wfDir=path.join(root,'.github/workflows');
  const files=(await readdir(wfDir)).filter(f=>/\.ya?ml$/.test(f)).sort();
  assert.ok(files.includes('hf-assets.yml'),'hf-assets.yml should exist');
  for(const file of files){
    const raw=await readFile(path.join(wfDir,file),'utf8');
    const parsed=yaml.load(raw);
    assert.equal(typeof parsed,'object',`${file} should parse to an object`);
    assert.ok(parsed&&!Array.isArray(parsed),`${file} should parse to a YAML mapping`);
    assert.equal(typeof parsed.name,'string',`${file} should define a workflow name`);
    assert.ok(parsed.on&&typeof parsed.on==='object',`${file} should define triggers`);
    assert.ok(parsed.jobs&&typeof parsed.jobs==='object',`${file} should define jobs`);
  }
  const hf=yaml.load(await readFile(path.join(wfDir,'hf-assets.yml'),'utf8'));
  assert.deepEqual(Object.keys(hf.on),['workflow_dispatch']);
  assert.deepEqual(hf.permissions,{contents:'read'});
  for(const job of ['check','models','dictation','primer3','manifest']){
    assert.ok(Object.hasOwn(hf.jobs,job),`hf-assets.yml should define job ${job}`);
  }
});

test('releases stop until the 3D models are uploaded and pinned',async()=>{
  const entry={path:'models/a.glb',size:1,sha256:'a'.repeat(64)};
  assert.equal(manifestProblems({repo:'',revision:'',models:{a:entry}}).length,2);
  assert.deepEqual(manifestProblems({repo:'owner/name',revision:'b'.repeat(40),models:{a:entry}}),[]);
  for(const file of ['build.yml','release.yml'])assert.match(await readFile(path.join(root,'.github/workflows',file),'utf8'),/check-hf-manifest\.mjs/);
});
