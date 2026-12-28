// Publik's sign-in and plans in a frame over the page, as https://publikhq.com/embed.js does it, but as a modal dialog
// so it can sit above BioEZ's own sign-in window. The page learns nothing from the frame: the server asks Publik.
let close:(()=>void)|null=null;
export const closePublik=()=>close?.();
export function showPublik(url:string):Promise<void>{
  closePublik();
  const origin=new URL(url).origin;
  return new Promise(resolve=>{
    const dialog=document.createElement('dialog');
    dialog.className='publik-frame';dialog.setAttribute('aria-label','Publik');
    const frame=document.createElement('iframe');
    frame.src=url;frame.title='Publik';frame.allow='payment *';
    const button=document.createElement('button');
    button.type='button';button.textContent='×';button.setAttribute('aria-label','Close Publik');
    const message=(event:MessageEvent)=>{
      if(event.origin===origin&&event.source===frame.contentWindow&&event.data?.source==='publik'&&['done','close'].includes(event.data.type))finish();
    };
    const finish=()=>{if(close!==finish)return;close=null;window.removeEventListener('message',message);dialog.remove();resolve();};
    close=finish;
    button.addEventListener('click',finish);dialog.addEventListener('close',finish);
    window.addEventListener('message',message);
    dialog.append(frame,button);document.body.append(dialog);dialog.showModal();
  });
}
