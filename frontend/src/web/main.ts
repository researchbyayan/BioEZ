import {createWebBridge} from './bridge';
import './web.css';
window.bioez=createWebBridge();
document.documentElement.classList.add('web');
// On a phone the sidebar is a menu: closed at first, and closed again after a choice or a tap beside it.
const phone=matchMedia('(max-width:720px)');
if(phone.matches)localStorage.setItem('bioez-sidebar','collapsed');
document.addEventListener('click',event=>{
  const target=event.target as Element;
  if(!phone.matches||!document.querySelector('.app-shell:not(.sidebar-collapsed)')||target.closest('.sidebar-toggle,dialog,.chat-menu'))return;
  if(target.closest('.sidebar')&&!target.closest('.navigation-action,.new-chat,.appearance-trigger,.history button:not(.chat-menu-trigger)'))return;
  document.querySelector<HTMLButtonElement>('.sidebar-toggle')?.click();
});
// The app reads window.bioez as it loads, so it is loaded only now.
void import('../main');
export {};
