// The BioEZ browser extension's side panel. It asks the BioEZ desktop app (over the extension's loopback
// bridge) to solve the page, and shows each answer with the app's own renderer.
import React from 'react';
import {createRoot} from 'react-dom/client';
import '@fortawesome/fontawesome-free/css/all.min.css';
import '../icons.css';
import '../style.css';
import '../chat-layout.css';
import '../diagram-layout.css';
import './panel.css';
import {Panel} from './Panel';

// The answer renderer reaches for the desktop bridge only to open links and save images. In the panel,
// links open in a new browser tab, and image saving is the desktop app's job.
window.bioez={openReference:async(url:string)=>{window.open(url,'_blank','noopener');return true;},saveImage:async()=>false} as unknown as Window['bioez'];
document.documentElement.dataset.theme='dark';
createRoot(document.getElementById('root')!).render(<React.StrictMode><Panel/></React.StrictMode>);
