import {spawnSync} from 'node:child_process';
import {existsSync,mkdirSync,readdirSync,rmSync} from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {root,python} from './python-path.mjs';
const isWin=process.platform==='win32';
const directory=path.join(root,'build/runtime-venv'),runtime=path.join(directory,isWin?'Scripts/python.exe':'bin/python');
function run(exe,args,extraEnv={}){const result=spawnSync(exe,args,{cwd:root,stdio:'inherit',env:{...process.env,...extraEnv}});if(result.status!==0)throw new Error('Isolated runtime setup failed.');}
if(!existsSync(runtime))run(python,['-m','venv',directory]);
run(runtime,['-m','pip','install','-c','backend/constraints-runtime.txt','-r','backend/requirements-runtime.txt','pyinstaller==6.13.0','setuptools==84.2.1']);
// Build the MIT Rust bioez-native wheel in a separate build venv so maturin never enters runtime-venv.
const nativeDir=path.join(root,'native/bioez-native');
const cargoBin=path.join(os.homedir(),'.cargo','bin');
const rustPath=existsSync(cargoBin)?`${cargoBin}${path.delimiter}${process.env.PATH||''}`:process.env.PATH||'';
const hasCargo=spawnSync('cargo',['--version'],{env:{...process.env,PATH:rustPath},stdio:'ignore'}).status===0;
if(existsSync(path.join(nativeDir,'Cargo.toml'))&&hasCargo){
  const buildVenv=path.join(root,'build/maturin-venv');
  const buildPy=path.join(buildVenv,isWin?'Scripts/python.exe':'bin/python');
  const maturinBin=path.join(buildVenv,isWin?'Scripts/maturin.exe':'bin/maturin');
  const wheelDir=path.join(root,'build/wheels');
  if(!existsSync(buildPy))run(python,['-m','venv',buildVenv]);
  if(!existsSync(maturinBin))run(buildPy,['-m','pip','install','maturin>=1.7,<2.0']);
  rmSync(wheelDir,{recursive:true,force:true});
  mkdirSync(wheelDir,{recursive:true});
  run(maturinBin,['build','--release','--features','python','-m',path.join(nativeDir,'Cargo.toml'),'-i',runtime,'--out',wheelDir],{PATH:rustPath});
  const wheel=readdirSync(wheelDir).find(name=>name.startsWith('bioez_native-')&&name.endsWith('.whl'));
  if(!wheel)throw new Error('bioez-native wheel was not produced.');
  run(runtime,['-m','pip','install','--no-deps','--force-reinstall',path.join(wheelDir,wheel)]);
}else if(existsSync(path.join(nativeDir,'Cargo.toml'))){
  console.log('Cargo not found; skipping optional MIT bioez-native Rust build (pure-Python fallback stays active).');
}
console.log('Native runtime/build environment ready; testing dependencies are separate.');
