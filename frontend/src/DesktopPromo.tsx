import {useState} from 'react';

const STORAGE_KEY='bioez-desktop-promo-until';
const COOLDOWN_MS=30*24*60*60*1000;
const DOWNLOAD_URL='https://researchbyayan.github.io/BioEZ/';

function isDismissed(){
  try{
    const until=Number(localStorage.getItem(STORAGE_KEY)||'0');
    return Number.isFinite(until)&&Date.now()<until;
  }catch{
    return false;
  }
}

export function DesktopPromo({show}:{show:boolean}){
  const [dismissed,setDismissed]=useState(isDismissed);
  if(!show||dismissed)return null;
  function dismiss(){
    try{localStorage.setItem(STORAGE_KEY,String(Date.now()+COOLDOWN_MS));}catch{/* ignore storage failures */}
    setDismissed(true);
  }
  return <aside className="desktop-promo" aria-label="BioEZ desktop app">
    <i className="fas fa-bolt desktop-promo-icon" aria-hidden="true"/>
    <span className="desktop-promo-text">Answers are faster on the app.</span>
    <a className="desktop-promo-link" href={DOWNLOAD_URL} target="_blank" rel="noopener noreferrer">Get BioEZ</a>
    <button type="button" className="desktop-promo-close" aria-label="Dismiss" onClick={dismiss}><i className="fas fa-times" aria-hidden="true"/></button>
  </aside>;
}
