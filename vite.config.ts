import { defineConfig, type Plugin } from 'vite';
import react from '@vitejs/plugin-react';
import {readFileSync} from 'node:fs';
const version=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8')).version;
const faLegacyFontFile=/(?:^|\/)fa-[^/]+\.(?:svg|eot|ttf)$/i;
const faLegacyFontUrl=/url\([^)]*fa-[^)]*\.(?:svg|eot|ttf)(?:[?#][^)]*)?\)/i;
function pruneLegacyFontAwesome(): Plugin{
  return{
    name:'prune-legacy-fontawesome',
    apply:'build',
    generateBundle(_options,bundle){
      for(const [fileName,output] of Object.entries(bundle)){
        if(output.type==='asset'&&faLegacyFontFile.test(fileName)){
          delete bundle[fileName];
          continue;
        }
        if(output.type==='asset'&&fileName.endsWith('.css')){
          const source=typeof output.source==='string'?output.source:Buffer.from(output.source).toString('utf8');
          const rewritten=source.replace(/@font-face\{[^}]*\}/g,(block)=>{
            if(!/fa-[^/)]+\.(?:svg|eot|ttf)/i.test(block))return block;
            return block.replace(/src\s*:\s*([^;}]+)(;?)/g,(_full,list:string,semi:string)=>{
              const kept=list.split(',').map((entry)=>entry.trim()).filter((entry)=>entry&&!faLegacyFontUrl.test(entry));
              return kept.length?`src:${kept.join(',')}${semi}`:'';
            });
          });
          output.source=rewritten;
        }
      }
    }
  };
}
export default defineConfig(({command})=>({
  root:'frontend',base:'./',define:{__APP_VERSION__:JSON.stringify(version)},assetsInclude:['**/*.glb'],plugins:[react(),pruneLegacyFontAwesome(),{name:'desktop-csp',transformIndexHtml(html){
    const scripts=command==='serve'?"'self' 'unsafe-inline'":"'self'";
    const connect=command==='serve'?"'self' ws://127.0.0.1:5174":"'self'";
    return html.replace('__CSP__',`default-src 'self'; script-src ${scripts}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src ${connect}; object-src 'none'; base-uri 'none'`);
  }}],build:{outDir:'../dist',emptyOutDir:true},server:{host:'127.0.0.1',port:5174,strictPort:true}
}));
