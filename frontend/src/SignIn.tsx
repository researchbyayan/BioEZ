import {useState,type FormEvent} from 'react';
import {Dialog} from './Dialog';
import type {ConfigState} from './types';
import {errorMessage} from './errors';
import {BugButton} from './BugButton';

function GoogleLogo(){
  return <svg className="google-mark" viewBox="0 0 48 48" aria-hidden="true">
    <path fill="#4285F4" d="M43.61 24.46c0-1.36-.12-2.65-.35-3.92H24v7.42h11.02a9.42 9.42 0 0 1-4.09 6.18v5.13h6.63c3.88-3.57 6.05-8.82 6.05-14.81z"/>
    <path fill="#34A853" d="M24 44c5.51 0 10.13-1.83 13.56-4.97l-6.63-5.13c-1.83 1.23-4.17 1.97-6.93 1.97-5.32 0-9.82-3.59-11.43-8.42H5.74v5.28A20.47 20.47 0 0 0 24 44z"/>
    <path fill="#FBBC05" d="M12.57 27.45a12.3 12.3 0 0 1 0-7.9v-5.28H5.74a20.1 20.1 0 0 0 0 18.46z"/>
    <path fill="#EA4335" d="M24 11.13c3.01 0 5.69 1.04 7.82 3.09l5.87-5.87C34.12 5.03 29.51 3 24 3A20.47 20.47 0 0 0 5.74 14.27l6.83 5.28C14.18 14.72 18.68 11.13 24 11.13z"/>
  </svg>;
}

function PublikLogo(){
  return <svg className="publik-mark" viewBox="0 0 122 140" width="16" height="18" aria-hidden="true">
    <path fill="currentColor" d="M18 4 H66 C98 4 119 26 119 56 C119 86 98 108 66 108 H50 V136 H18 Z"/>
    <ellipse cx="72" cy="52" rx="27" ry="19" fill="var(--publik-eye,#141716)"/>
    <circle cx="61" cy="56" r="11" fill="currentColor"/>
  </svg>;
}

export function SignIn({googleReady,publikReady,onDone,onClose,onSignOut,onOpenLegal,initialError=''}:{googleReady:boolean;publikReady:boolean;onDone:(config?:ConfigState)=>void;onClose?:()=>void;onSignOut?:()=>void;onOpenLegal?:(kind:'terms'|'privacy')=>void;initialError?:string}){
  const [busy,setBusy]=useState<'login'|'signup'|'reset'|'verify'|'google'|'publik'|null>(null);
  const [mode,setMode]=useState<'login'|'signup'>('login');
  const [email,setEmail]=useState('');
  const [password,setPassword]=useState('');
  const [message,setMessage]=useState('');
  const [errorCode,setErrorCode]=useState('');

  async function choose(method:'google'|'publik'){
    setBusy(method);setMessage('');setErrorCode('');
    try{
      if(!window.bioez.signIn)throw new Error('Restart the updated BioEZ app to use sign-in.');
      const result=await window.bioez.signIn(method);
      if(result.ok)onDone(result.config);
      else{setErrorCode(result.code||'');setMessage(result.message||'Sign-in did not finish. Try again.');}
    }catch(e){
      setMessage(errorMessage(e));
    }finally{
      setBusy(null);
    }
  }

  async function submitEmail(nextMode:'login'|'signup'=mode){
    const cleanEmail=email.trim();
    if(!cleanEmail||!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)){
      setMessage('Enter a valid email address.');
      return;
    }
    if(password.length<8){
      setMessage('Password must be at least 8 characters.');
      return;
    }
    setBusy(nextMode);setMessage('');setErrorCode('');
    try{
      if(!window.bioez.signIn)throw new Error('Restart the updated BioEZ app to use sign-in.');
      const result=await window.bioez.signIn('email',{email:cleanEmail,password,mode:nextMode});
      if(result.ok)onDone(result.config);
      else{setErrorCode(result.code||'');setMessage(result.message||(nextMode==='signup'?'Could not create your account.':'Incorrect email or password.'));}
    }catch(e){
      setMessage(errorMessage(e));
    }finally{
      setBusy(null);
    }
  }

  async function handleReset(){
    const cleanEmail=email.trim();
    if(!cleanEmail||!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)){
      setMessage('Enter your email address above first, then click Forgot or set password.');
      return;
    }
    setBusy('reset');setMessage('');setErrorCode('');
    try{
      if(!window.bioez.resetPassword)throw new Error('Restart BioEZ to reset your password.');
      const result=await window.bioez.resetPassword(cleanEmail);
      setMessage(result.message||(result.ok?'Password setup email sent.':'Could not send reset email.'));
    }catch(e){
      setMessage(errorMessage(e));
    }finally{
      setBusy(null);
    }
  }

  async function handleResendVerify(){
    const cleanEmail=email.trim();
    if(!cleanEmail||!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)){
      setMessage('Enter your email address above first.');
      return;
    }
    setBusy('verify');setMessage('');
    try{
      if(!window.bioez.sendVerificationEmail)throw new Error('Restart BioEZ to resend confirmation email.');
      const result=await window.bioez.sendVerificationEmail(cleanEmail);
      setMessage(result.message||(result.ok?'Confirmation email sent.':'Could not send confirmation email.'));
    }catch(e){
      setMessage(errorMessage(e));
    }finally{
      setBusy(null);
    }
  }

  function onSubmit(event:FormEvent){
    event.preventDefault();
    void submitEmail(mode);
  }

  return <Dialog title="Sign In to BioEZ" onClose={onClose||(()=>{})} dismissible={!!onClose} className="level-dialog sign-in-dialog">
    <p className="level-intro">{mode==='login'?'Sign in or create an account to get started.':'Create your free BioEZ account.'}</p>
    <div className="level-options sign-in-options">
      {publikReady&&<button type="button" className="level-option" disabled={!!busy} aria-describedby="publik-blurb" onClick={()=>void choose('publik')}>
        <i aria-hidden="true"><PublikLogo/></i>
        <span className="level-name">{busy==='publik'?'Signing in…':'Sign In with Publik'}</span>
        <span className="level-blurb" id="publik-blurb">Use Publik’s AI. No API key needed.</span>
      </button>}
      <button type="button" className="level-option" disabled={!!busy} aria-describedby="google-blurb" onClick={()=>void choose('google')}>
        <GoogleLogo/>
        <span className="level-name">{busy==='google'?'Signing in…':'Continue with Google'}</span>
        <span className="level-blurb" id="google-blurb">Sign in to your account, then connect your own AI key.{googleReady?'':' Coming soon.'}</span>
      </button>
    </div>
    {busy==='google'&&window.bioez.cancelSignIn&&<p className="sign-in-switch">Finish in your browser, or <button type="button" onClick={()=>void window.bioez.cancelSignIn?.()}>cancel</button>.</p>}
    <div className="sign-in-divider" aria-hidden="true"><span>OR</span></div>
    <form className="sign-in-email-form" onSubmit={onSubmit} noValidate>
      <input className="sign-in-pill-input" type="email" name="email" aria-label="Email address" autoComplete="email" placeholder="Email address" value={email} onChange={e=>setEmail(e.target.value)} disabled={!!busy} required/>
      <input className="sign-in-pill-input" type="password" name="password" aria-label="Password" autoComplete={mode==='login'?'current-password':'new-password'} placeholder="Password" value={password} onChange={e=>setPassword(e.target.value)} disabled={!!busy} required/>
      <button type="submit" className="sign-in-pill-primary" disabled={!!busy}>
        {busy==='login'?'Logging in…':busy==='signup'?'Creating account…':mode==='login'?'Log In':'Sign Up'}
      </button>
    </form>
    <p className="sign-in-switch">
      {mode==='login'
        ?<>Don’t have an account? <button type="button" disabled={!!busy} onClick={()=>{setMode('signup');setMessage('');setErrorCode('');}}>Sign Up</button> · <button type="button" disabled={!!busy} onClick={()=>void handleReset()}>{busy==='reset'?'Sending…':'Forgot or Set Password?'}</button></>
        :<>Already have an account? <button type="button" disabled={!!busy} onClick={()=>{setMode('login');setMessage('');setErrorCode('');}}>Log In</button></>}
    </p>
    {(errorCode==='EMAIL_NOT_VERIFIED'||errorCode==='VERIFY_EMAIL')&&<p className="sign-in-switch"><button type="button" disabled={!!busy} onClick={()=>void handleResendVerify()}>{busy==='verify'?'Sending…':'Resend Confirmation Email'}</button></p>}
    <p className="level-note sign-in-status" role="status" aria-live="polite">{message||initialError}</p>
    {onOpenLegal&&<p className="sign-in-legal">By continuing you agree to the <button type="button" onClick={()=>onOpenLegal('terms')}>Terms</button> and <button type="button" onClick={()=>onOpenLegal('privacy')}>Privacy Policy</button>.</p>}
    {onSignOut&&<p className="sign-in-switch sign-in-signout"><button type="button" disabled={!!busy} onClick={onSignOut}>Sign Out of Current Account</button></p>}
    <footer className="sign-in-family"><a href="https://labezhq.github.io/" target="_blank" rel="noopener noreferrer" aria-label="Part of LabEZ" onClick={event=>{if(window.bioez.openReference){event.preventDefault();void window.bioez.openReference('https://labezhq.github.io/');}}}><span>Part of</span><span className="labez-wordmark" role="img" aria-label="LabEZ"><img src={import.meta.env.BASE_URL+'brand/labez-lab.png'} width="1197" height="552" alt=""/><img src={import.meta.env.BASE_URL+'brand/labez-ez.png'} width="793" height="552" alt=""/></span></a></footer>
    <BugButton className={onClose?'beside-close':''}/>
  </Dialog>;
}
