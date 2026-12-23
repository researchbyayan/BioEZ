import {useEffect,useRef,type ReactNode} from 'react';

// dismissible=false: no close button, and Escape or a click outside does nothing (a required step such as sign-in).
export function Dialog({title,onClose,children,className='',dismissible=true}:{title:string;onClose:()=>void;children:ReactNode;className?:string;dismissible?:boolean}){
  const dialog=useRef<HTMLDialogElement>(null);
  useEffect(()=>{const element=dialog.current!;element.showModal();element.querySelector<HTMLElement>('[data-autofocus]')?.focus();return()=>element.close();},[]);
  return <dialog ref={dialog} className={'utility-dialog '+className} aria-label={title} onCancel={event=>{event.preventDefault();if(dismissible&&event.target===event.currentTarget)onClose();}} onClick={event=>{if(dismissible&&event.target===event.currentTarget){const bounds=event.currentTarget.getBoundingClientRect();if(event.clientX<bounds.left||event.clientX>bounds.right||event.clientY<bounds.top||event.clientY>bounds.bottom)onClose();}}}>
    <div className="utility-dialog-header"><h2>{title}</h2>{dismissible&&<button type="button" className="icon-action" onClick={onClose} aria-label={`Close ${title}`}><i className="fas fa-times" aria-hidden="true"/></button>}</div>
    {children}
  </dialog>;
}
