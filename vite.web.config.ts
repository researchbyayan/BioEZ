// The web version (web/server.py serves the result at /bioez/). The desktop build stays in vite.config.ts.
import {readFileSync} from 'node:fs';
import react from '@vitejs/plugin-react';
import {defineConfig, type Plugin} from 'vite';
const {version}=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8'));
const CSP="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self'; connect-src 'self' data: https://huggingface.co https://*.huggingface.co https://*.hf.co https://publikhq.com; frame-src https://publikhq.com; object-src 'none'; base-uri 'none'; form-action 'self'";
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
export default defineConfig({
  root:'frontend',base:'/bioez/',
  define:{__APP_VERSION__:JSON.stringify(version),__BUILD__:JSON.stringify((process.env.RENDER_GIT_COMMIT||process.env.BIOEZ_BUILD_COMMIT||'web').slice(0,12))},
  plugins:[react(),pruneLegacyFontAwesome(),{name:'web-csp',transformIndexHtml:html=>html.replace('__CSP__',CSP)}],
  build:{outDir:'../dist-web',emptyOutDir:true,assetsInlineLimit:0,commonjsOptions:{include:[/node_modules/,/electron\/protocol\.cjs$/]},rollupOptions:{input:'frontend/web.html'}},
});
