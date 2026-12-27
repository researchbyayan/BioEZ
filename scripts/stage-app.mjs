import {realpathSync} from 'node:fs';
import {cp,mkdir,readdir,readFile,writeFile,rm} from 'node:fs/promises';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {root} from './python-path.mjs';
// Main-process packages the app needs at run time; each is copied with its dependency tree.
const RUNTIME=['electron-updater'];

export async function stageApp(rootDir=root){
 const stage=path.join(rootDir,'build/desktop-app');await rm(stage,{recursive:true,force:true});await mkdir(stage,{recursive:true});
 await cp(path.join(rootDir,'dist'),path.join(stage,'dist'),{recursive:true});
 await mkdir(path.join(stage,'assets'),{recursive:true});
 await cp(path.join(rootDir,'assets/icon.png'),path.join(stage,'assets/icon.png'));
 try{await cp(path.join(rootDir,'publik-app-token.txt'),path.join(stage,'publik-app-token.txt'));}
 catch(error){if(error.code!=='ENOENT')throw error;}
 for(const dir of ['electron','shared']){
  await mkdir(path.join(stage,dir),{recursive:true});
  for(const file of await readdir(path.join(rootDir,dir))){
   if(/\.(test|spec)\./.test(file))continue;
   const isCode=/\.(cjs|mjs)$/.test(file);
   const isSharedJson=dir==='shared'&&/\.json$/.test(file);
   if(!isCode&&!isSharedJson)continue;
   if(isCode){
    const text=await readFile(path.join(rootDir,dir,file),'utf8');
    for(const match of text.matchAll(/require\(['"]([^'"]+)['"]\)/g))if(!match[1].startsWith('.')&&!match[1].startsWith('node:')&&match[1]!=='electron'&&!RUNTIME.includes(match[1]))throw new Error('Register the main-process runtime dependency before staging: '+match[1]);
   }
   await cp(path.join(rootDir,dir,file),path.join(stage,dir,file));
  }
 }
 const pkg=JSON.parse(await readFile(path.join(rootDir,'package.json'),'utf8'));
 const copied=new Set();
 async function copyPackage(name){
  if(copied.has(name))return;copied.add(name);
  const from=path.join(rootDir,'node_modules',name);
  await cp(from,path.join(stage,'node_modules',name),{recursive:true});
  const meta=JSON.parse(await readFile(path.join(from,'package.json'),'utf8'));
  for(const dep of Object.keys(meta.dependencies||{}))await copyPackage(dep);
 }
 for(const name of RUNTIME)await copyPackage(name);
 await writeFile(path.join(stage,'package.json'),JSON.stringify({name:pkg.name,version:pkg.version,description:pkg.description,author:pkg.author,license:pkg.license,main:pkg.main,private:true,dependencies:Object.fromEntries(RUNTIME.map(name=>[name,pkg.dependencies[name]]))},null,2));
 return stage;
}

function isMain(){
 if(!process.argv[1])return false;
 try{return realpathSync(process.argv[1])===realpathSync(fileURLToPath(import.meta.url));}
 catch{return path.resolve(process.argv[1])===fileURLToPath(import.meta.url);}
}

if(isMain()){
 await stageApp();
 console.log('Staged desktop app without duplicate browser node_modules.');
}
