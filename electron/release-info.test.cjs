const {test}=require('node:test');const assert=require('node:assert/strict');
const {mkdtemp,mkdir,writeFile,rm}=require('node:fs/promises');const os=require('node:os');const path=require('node:path');
const {selectUpdate,newer,createReleaseInfo}=require('./release-info.cjs');
const release=(name,url)=>({tag_name:'v1.2.0',draft:false,prerelease:false,assets:[{name,size:123,browser_download_url:url||'https://github.com/researchbyayan/BioEZ/releases/download/v1.2.0/'+name}]});
test('stable updates select exact platform assets and compare numeric versions',()=>{
 assert.equal(newer('1.10.0','1.9.0'),true);
 assert.equal(selectUpdate(release('BioEZ-1.2.0-mac-arm64.dmg'),'1.0.0','darwin','arm64').status,'available');
 assert.equal(selectUpdate(release('BioEZ-1.2.0-win-x64.exe'),'1.0.0','win32','x64').status,'available');
 assert.equal(selectUpdate(release('ignored'),'1.2.0','darwin','x64').status,'current');
 assert.throws(()=>selectUpdate(release('BioEZ-1.2.0-mac-x64.dmg','https://evil.invalid/file'),'1.0.0','darwin','x64'));
 assert.throws(()=>selectUpdate(release('BioEZ-1.2.0-mac-arm64.dmg'),'1.0.0','darwin','x64'));
 assert.throws(()=>selectUpdate({...release('a'),prerelease:true},'1.0.0','darwin','x64'));
 assert.throws(()=>newer('2.0.0-beta','1.0.0'));
});
test('offline licenses are allowlisted and Rosetta recommends native architecture',async()=>{
 const root=await mkdtemp(path.join(os.tmpdir(),'BioEZ credits with spaces '));
 try{
 await mkdir(path.join(root,'dist/release/licenses'),{recursive:true});await writeFile(path.join(root,'dist/release/credits.json'),JSON.stringify({entries:[{id:'mit',url:'https://github.com/researchbyayan/BioEZ',licenseAvailable:true}]}));await writeFile(path.join(root,'dist/release/licenses/mit.txt'),'MIT license');
 const api=createReleaseInfo({root,app:{getVersion:()=> '1.0.0',runningUnderARM64Translation:true},fetchImpl:async()=>{throw new Error('offline');}});
 assert.equal(await api.license('mit'),'MIT license');await assert.rejects(()=>api.license('../../credentials'));await assert.rejects(()=>api.license('unlisted'));await assert.rejects(()=>api.updates());
 assert.equal((await api.appInfo()).build,'development');if(process.platform==='darwin')assert.equal((await api.appInfo()).nativeArch,'arm64');
 }finally{await rm(root,{recursive:true,force:true});}
});
test('development About uses the project version instead of the Electron runtime version',async()=>{
 const root=await mkdtemp(path.join(os.tmpdir(),'BioEZ version '));
 try{await writeFile(path.join(root,'package.json'),JSON.stringify({version:'1.2.3'}));const api=createReleaseInfo({root,app:{getVersion:()=> '45.0.0',isPackaged:false}});assert.equal((await api.appInfo()).version,'1.2.3');}finally{await rm(root,{recursive:true,force:true});}
});
test('manual update checks support Linux AppImage assets',()=>{
 const x64=selectUpdate(release('BioEZ-1.2.0-linux-x64.AppImage'),'1.0.0','linux','x64');
 assert.equal(x64.status,'available');
 assert.equal(x64.version,'1.2.0');
 assert.equal(x64.url,'https://github.com/researchbyayan/BioEZ/releases/download/v1.2.0/BioEZ-1.2.0-linux-x64.AppImage');
 const x86_64=selectUpdate(release('BioEZ-1.2.0-linux-x86_64.AppImage'),'1.0.0','linux','x64');
 assert.equal(x86_64.status,'available');
 assert.equal(x86_64.url,'https://github.com/researchbyayan/BioEZ/releases/download/v1.2.0/BioEZ-1.2.0-linux-x86_64.AppImage');
 const arm64=selectUpdate(release('BioEZ-1.2.0-linux-arm64.AppImage'),'1.0.0','linux','arm64');
 assert.equal(arm64.status,'available');
 assert.throws(()=>selectUpdate(release('BioEZ-1.2.0-linux-x64.AppImage'),'1.0.0','linux','arm64'));
 assert.throws(()=>selectUpdate(release('BioEZ-1.2.0-linux-x64.deb'),'1.0.0','linux','x64'));
});
