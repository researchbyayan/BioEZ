// Intel Macs get Electron 39: from Electron 40 on, Chromium's software WebGL fallback crashes on
// Intel Mac GPUs that Chromium can't drive (for example an OpenCore-patched MacBook Air), so 3D
// models would not show. Everything else uses the current Electron (see package.json).
// Override with BIOEZ_ELECTRON=current or BIOEZ_ELECTRON=legacy.
import {createRequire} from 'node:module';
import path from 'node:path';
const require=createRequire(import.meta.url);
export function isLegacyTarget(platform=process.platform,arch=process.arch,choice=process.env.BIOEZ_ELECTRON){
 return choice?choice==='legacy':platform==='darwin'&&arch==='x64';
}
export function electronTarget({platform=process.platform,arch=process.arch,choice=process.env.BIOEZ_ELECTRON,resolve=id=>require.resolve(id),load=id=>require(id)}={}){
 const isLegacy=isLegacyTarget(platform,arch,choice);
 const packageName=isLegacy?'electron39':'electron';
 const packageDir=path.dirname(resolve(`${packageName}/package.json`));
 const version=load(`${packageName}/package.json`).version;
 const dist=path.join(packageDir,'dist');
 return {legacy:isLegacy,packageName,packageDir,version,dist};
}
const target=electronTarget();
export const legacy=target.legacy;
export const electronDir=target.packageDir;
export const electronBinary=require(target.packageName);
export const electronVersion=target.version;
export const electronDist=target.dist;
export function electronLicenseCandidates(name,{version=electronVersion,dist=electronDist,rootDir}={}){
 const dir=path.dirname(dist);
 if(name==='Electron')return [path.join(dir,'LICENSE'),path.join(dist,'LICENSE')];
 return [path.join(dist,'LICENSES.chromium.html'),...(version==='45.8.2'&&rootDir?[path.join(rootDir,'licenses/chromium-LICENSES-electron-45.html.gz')]:[])];
}
