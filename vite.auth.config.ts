import {readFileSync} from 'node:fs';
import {defineConfig} from 'vite';
export default defineConfig({plugins:[{name:'openrouter-return-styles',generateBundle(){
  const font = readFileSync('frontend/src/fonts/Lexend-Variable.ttf').toString('base64');
  const css = readFileSync('frontend/auth/status.css','utf8').replace('../src/fonts/Lexend-Variable.ttf?inline','data:font/ttf;base64,'+font);
  this.emitFile({type:'asset',fileName:'return.css',source:css});
}}],define:{'process.env':JSON.stringify({NODE_ENV:'production'})},build:{outDir:'dist/auth',emptyOutDir:false,rollupOptions:{output:{banner:'var process = {env:{NODE_ENV:"production"},versions:{},platform:"browser"};'}},lib:{entry:'frontend/auth/google.ts',name:'BioEZAuth',formats:['iife'],fileName:()=> 'google.js'}}});
