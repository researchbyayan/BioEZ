import {Dialog} from './Dialog';
import {LEGAL_DATE,LEGAL_VERSION,PRIVACY_SECTIONS,TERMS_SECTIONS,WEB_PRIVACY} from './legal';

export function LegalModal({kind,onClose}:{kind:'terms'|'privacy';onClose:()=>void}){
  const isPrivacy=kind==='privacy';
  const title=isPrivacy?'Privacy Policy':'Terms of Use';
  const sections=!isPrivacy?TERMS_SECTIONS:window.bioez?.platform==='web'?[WEB_PRIVACY,...PRIVACY_SECTIONS]:PRIVACY_SECTIONS;
  return <Dialog title={title} onClose={onClose} className="legal-dialog">
    <p className="legal-meta">Version {LEGAL_VERSION} · Updated {LEGAL_DATE}</p>
    <div className="legal-body">
      {sections.map(section=><section key={section.heading}>
        <h3>{section.heading}</h3>
        <p>{section.body}</p>
      </section>)}
    </div>
    <div className="account-actions account-actions-footer">
      <button type="button" className="account-action-btn" onClick={onClose}>Close</button>
    </div>
  </Dialog>;
}
