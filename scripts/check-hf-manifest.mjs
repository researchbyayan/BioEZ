// Installers do not contain the 3D models: the app downloads them using shared/hf-assets-manifest.json.
// A release built before the models are uploaded would have no working 3D, so releases stop here.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';

export function manifestProblems(manifest){
  const problems=[],pinned=value=>/^[0-9a-f]{40}$/.test(value||'');
  if(!/^[A-Za-z0-9._-]+\/[A-Za-z0-9._-]+$/.test(manifest?.repo||''))problems.push('No Hugging Face repository is set.');
  const models=Object.entries(manifest?.models||{});
  if(!models.length)problems.push('No 3D models are listed.');
  const loose=models.filter(([,entry])=>!pinned(entry?.revision||manifest.revision)||!/^[0-9a-f]{64}$/.test(entry?.sha256||'')).length;
  if(loose)problems.push(`${loose} of ${models.length} 3D models have no uploaded version.`);
  return problems;
}

if(process.argv[1]&&import.meta.url===pathToFileURL(process.argv[1]).href){
  const file=path.join(path.dirname(fileURLToPath(import.meta.url)),'..','shared','hf-assets-manifest.json');
  const problems=manifestProblems(JSON.parse(readFileSync(file,'utf8')));
  if(problems.length){console.error(problems.join('\n')+'\nRun the "Build and upload Hugging Face assets" workflow, then commit the manifest it produces.');process.exit(1);}
  console.log('The 3D models are uploaded and pinned.');
}
