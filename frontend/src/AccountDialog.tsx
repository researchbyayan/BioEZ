import {useState} from 'react';
import {Dialog} from './Dialog';
import {LEVELS,type Level} from './levels';
import type {UserProfile} from './types';
import {errorMessage} from './errors';

function methodLabel(method:'google'|'email'|'publik'|'test'|null){
  if(method==='publik')return 'Publik';
  if(method==='google')return 'Google';
  if(method==='email')return 'Email';
  return 'Signed in';
}

function initials(name?:string,email?:string){
  const source=(name||email||'C').trim();
  const parts=source.split(/\s+/).filter(Boolean);
  if(parts.length>=2)return (parts[0][0]+parts[1][0]).toUpperCase();
  return source.slice(0,2).toUpperCase();
}

export function AccountDialog({
  method,
  name,
  email,
  profile,
  level,
  onEditProfile,
  onSwitchMethod,
  onOpenLegal,
  onSignOut,
  onClose,
}:{
  method:'google'|'email'|'publik'|'test'|null;
  name?:string;
  email?:string;
  profile:UserProfile|null;
  level:Level;
  onEditProfile:()=>void;
  onSwitchMethod:()=>void;
  onOpenLegal:(kind:'terms'|'privacy')=>void;
  onSignOut:()=>void;
  onClose:()=>void;
}){
  const displayName=profile?.name||name||email||'Your account';
  const badge=methodLabel(method);
  const studyLevel=LEVELS[profile?.level||level]?.short||'University';
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);

  function openDataEmail(kind:'export'|'delete'){
    const subject=kind==='export'?'BioEZ data request':'BioEZ data deletion request';
    const body=[
      kind==='export'
        ?'Hi LabEZ team,\n\nI would like to request a copy of my BioEZ account data and chat history.'
        :'Hi LabEZ team,\n\nI would like to request permanent deletion of my BioEZ account, profile, chat history, and saved keys.',
      '',
      `Name: ${displayName}`,
      `Email: ${email||'(not provided)'}`,
      `Sign-in method: ${badge}`,
      `Country: ${profile?.country||'(not provided)'}`,
    ].join('\n');
    const url=`mailto:labez@duck.com?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`;
    if(window.bioez.openLink)void window.bioez.openLink(url);
    else if(window.bioez.openReference)void window.bioez.openReference(url);
    else window.open(url,'_blank','noopener,noreferrer');
    setStatus(kind==='export'?'Opened your email app to send the request to labez@duck.com.':'Opened your email app to send the deletion request to labez@duck.com.');
  }

  async function handleExportLocal(){
    setStatus('');setBusy(true);
    try{
      const r=await window.bioez.exportData?.();
      if(r?.ok)setStatus('Local profile saved as JSON.');
    }catch(e){setStatus(errorMessage(e));}
    finally{setBusy(false);}
  }

  return <Dialog title="Account" onClose={onClose} className="account-dialog">
    <div className="account-header-card">
      <div className="account-avatar" aria-hidden="true">{initials(displayName,email)}</div>
      <div className="account-identity">
        <strong>{displayName}</strong>
        <span>{email||`${badge} account`}</span>
      </div>
      <span className="account-badge">{badge}</span>
    </div>

    <div className="account-meta">
      <div><span>Study level</span><strong>{studyLevel}</strong></div>
      {profile?.country&&<div><span>Country</span><strong>{profile.country}</strong></div>}
      {profile?.school&&<div><span>School</span><strong>{profile.school}</strong></div>}
      {profile?.consent_version&&<div><span>Terms accepted</span><strong>{profile.consent_version}</strong></div>}
    </div>

    <div className="account-actions">
      <button type="button" className="account-action-btn" disabled={busy} onClick={onEditProfile}>
        <i className="fas fa-user-edit account-action-icon" aria-hidden="true"/>
        <span>{profile?'Edit About you':'Complete About you'}</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
      <button type="button" className="account-action-btn" disabled={busy} onClick={onSwitchMethod}>
        <i className="fas fa-exchange-alt account-action-icon" aria-hidden="true"/>
        <span>Switch accounts</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
    </div>

    <p className="account-section-label">Your data</p>
    <div className="account-actions">
      <button type="button" className="account-action-btn" disabled={busy} onClick={()=>void handleExportLocal()}>
        <i className="fas fa-download account-action-icon" aria-hidden="true"/>
        <span>Download local profile (JSON)</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
      <button type="button" className="account-action-btn" disabled={busy} onClick={()=>openDataEmail('export')}>
        <i className="fas fa-envelope account-action-icon" aria-hidden="true"/>
        <span>Request data</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
      <button type="button" className="account-action-btn account-action-danger" disabled={busy} onClick={()=>openDataEmail('delete')}>
        <i className="fas fa-trash-alt account-action-icon" aria-hidden="true"/>
        <span>Request deletion of data</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
    </div>

    <p className="account-section-label">Legal</p>
    <div className="account-actions">
      <button type="button" className="account-action-btn" disabled={busy} onClick={()=>onOpenLegal('terms')}>
        <i className="fas fa-file-contract account-action-icon" aria-hidden="true"/>
        <span>Terms of Use</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
      <button type="button" className="account-action-btn" disabled={busy} onClick={()=>onOpenLegal('privacy')}>
        <i className="fas fa-shield-alt account-action-icon" aria-hidden="true"/>
        <span>Privacy Policy</span>
        <i className="fas fa-chevron-right account-action-chevron" aria-hidden="true"/>
      </button>
    </div>

    {status&&<p className="account-status" role="status">{status}</p>}

    <div className="account-actions account-actions-footer">
      <button type="button" className="account-action-btn" disabled={busy} onClick={onSignOut}>
        <i className="fas fa-sign-out-alt account-action-icon" aria-hidden="true"/>
        <span>Log out</span>
      </button>
    </div>
  </Dialog>;
}
