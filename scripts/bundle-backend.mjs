import {spawnSync} from 'node:child_process';
import {existsSync,realpathSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {root} from './python-path.mjs';

export function resolveBundlePython(rootDir=root,env=process.env,platform=process.platform){
  if(env.BIOEZ_BUILD_PYTHON)return env.BIOEZ_BUILD_PYTHON;
  const expected=path.join(rootDir,'build/runtime-venv',platform==='win32'?'Scripts/python.exe':'bin/python');
  if(!existsSync(expected)){
    throw new Error(`Clean runtime environment missing (${expected}). Run "npm run setup:runtime" first; refusing to fall back to .venv.`);
  }
  return expected;
}

export function pyinstallerArgs(rootDir=root,env=process.env){
  const args=['-m','PyInstaller','--noconfirm','--onedir','--name','bioez-backend','--distpath','backend-dist','--workpath','build/python','--specpath','build','--paths','backend','--collect-data','pint','--hidden-import','uvicorn.logging','--hidden-import','uvicorn.loops.auto','--hidden-import','uvicorn.protocols.http.auto','--hidden-import','uvicorn.protocols.http.h11_impl','--hidden-import','uvicorn.lifespan.on'];
  // Loaded by name through bioez/lazy.py, so PyInstaller cannot see the import.
  args.push('--hidden-import','bioez.biology');
  // Optional clean-room MIT Rust extension for SantaLucia primers and Turner-2004 RNA folding.
  args.push('--hidden-import','bioez_native');
  if(env.BIOEZ_CLEAN_BUILD==='1')args.push('--clean');
  for(const dependency of ['fastapi','starlette','uvicorn','httpx','pydantic','biopython','Pillow','numpy','pint','molmass','flexcache','flexparser','platformdirs']) args.push('--recursive-copy-metadata',dependency);
  // The built-in molecule catalog, diagram catalog, and HF asset manifest are read at run time, so they ship beside the bioez package.
  args.push('--add-data',rootDir+'/backend/bioez/molecules.json:bioez');
  args.push('--add-data',rootDir+'/shared/diagrams.json:bioez');
  args.push('--add-data',rootDir+'/shared/hf-assets-manifest.json:bioez');
  args.push('backend/run.py');
  for(const module of ['matplotlib','pytest','tkinter','IPython','unittest','pydoc','doctest','pdb','numpy.tests','numpy.f2py'])args.push('--exclude-module',module);
  return args;
}

function isMain(){
  if(!process.argv[1])return false;
  try{return realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url));}
  catch{return path.resolve(process.argv[1])===fileURLToPath(import.meta.url);}
}

if(isMain()){
  let bundlePython;
  try{bundlePython=resolveBundlePython();}
  catch(error){console.error(error.message);process.exit(1);}
  const args=pyinstallerArgs();
  const result=spawnSync(bundlePython,args,{cwd:root,stdio:'inherit',env:{...process.env,PYINSTALLER_CONFIG_DIR:root+'/build/pyinstaller-cache'}});
  process.exit(result.status??1);
}
