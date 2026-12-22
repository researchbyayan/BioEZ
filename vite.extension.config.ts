// Builds the browser extension's side panel (extension/panel) from the app's own answer renderer.
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import {readFileSync} from 'node:fs';
const version=JSON.parse(readFileSync(new URL('./package.json',import.meta.url),'utf8')).version;
export default defineConfig({
  root:'frontend',base:'./',define:{__APP_VERSION__:JSON.stringify(version)},plugins:[react()],assetsInclude:['**/*.glb'],
  build:{outDir:'../extension/panel',emptyOutDir:true,rollupOptions:{input:{index:new URL('./frontend/panel.html',import.meta.url).pathname}},chunkSizeWarningLimit:4000},
});
