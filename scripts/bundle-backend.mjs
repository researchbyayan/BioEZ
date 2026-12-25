import {spawnSync} from 'node:child_process';
import {realpathSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {root,runtimePython} from './python-path.mjs';

// RDKit is not collected whole: PyInstaller follows the imports, so only the modules BioEZ uses are shipped.
export function pyinstallerArgs(rootDir=root,env=process.env){
  const args=['-m','PyInstaller','--noconfirm','--onedir','--name','bioez-backend','--distpath','backend-dist','--workpath','build/python','--specpath','build','--paths','backend','--collect-data','pint','--hidden-import','uvicorn.logging','--hidden-import','uvicorn.loops.auto','--hidden-import','uvicorn.protocols.http.auto','--hidden-import','uvicorn.protocols.http.h11_impl','--hidden-import','uvicorn.lifespan.on'];
  if(env.BIOEZ_CLEAN_BUILD==='1')args.push('--clean');
  for(const dependency of ['fastapi','uvicorn','httpx','pydantic','rdkit','numpy','tqdm','pint','molmass','flexcache','flexparser','platformdirs']) args.push('--recursive-copy-metadata',dependency);
  // The question map is read at run time, so it ships beside the bioez package.
  args.push('--add-data',rootDir+'/backend/bioez/question_map.json:bioez');
  args.push('--add-data',rootDir+'/shared/diagrams.json:bioez');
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
  const args=pyinstallerArgs();
  const result=spawnSync(runtimePython,args,{cwd:root,stdio:'inherit',env:{...process.env,PYINSTALLER_CONFIG_DIR:root+'/build/pyinstaller-cache'}});
  process.exit(result.status??1);
}
