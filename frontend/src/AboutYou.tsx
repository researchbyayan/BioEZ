import {useState,type FormEvent} from 'react';
import {Dialog} from './Dialog';
import {LEVELS,type Level} from './levels';
import type {UserProfile} from './types';
import {errorMessage} from './errors';

import {LEGAL_VERSION} from './legal';

export const CONSENT_VERSION=LEGAL_VERSION;

export const COUNTRIES:readonly [string,string][]=[
  ['US','United States'],
  ['CA','Canada'],
  ['GB','United Kingdom'],
  ['AU','Australia'],
  ['IN','India'],
  ['DE','Germany'],
  ['FR','France'],
  ['NL','Netherlands'],
  ['SG','Singapore'],
  ['JP','Japan'],
  ['BR','Brazil'],
  ['MX','Mexico'],
  ['PK','Pakistan'],
  ['NG','Nigeria'],
  ['ZA','South Africa'],
  ['NZ','New Zealand'],
  ['IE','Ireland'],
  ['SE','Sweden'],
  ['CH','Switzerland'],
  ['ES','Spain'],
  ['IT','Italy'],
  ['KR','South Korea'],
  ['PH','Philippines'],
  ['ID','Indonesia'],
  ['AE','United Arab Emirates'],
  ['SA','Saudi Arabia'],
  ['OTHER','Other'],
];

export interface AboutYouDraft{
  name:string;
  birthYear:string;
  country:string;
  school:string;
  level:Level;
  acceptedTerms:boolean;
  updatesOptIn:boolean;
}

export function validateAboutYou(draft:AboutYouDraft,currentYear=new Date().getFullYear()):{ok:true;profile:UserProfile}|{ok:false;blocked?:boolean;message:string}{
  const name=draft.name.trim();
  if(!name)return {ok:false,message:'Enter your name to continue.'};
  if(name.length>120)return {ok:false,message:'Name must be 120 characters or fewer.'};
  const birthYear=Number(draft.birthYear.trim());
  if(!/^\d{4}$/.test(draft.birthYear.trim())||!Number.isInteger(birthYear)||birthYear<1900||birthYear>currentYear){
    return {ok:false,message:`Enter a valid 4-digit birth year (1900–${currentYear}).`};
  }
  if(currentYear-birthYear<13){
    return {ok:false,blocked:true,message:'BioEZ is for ages 13 and older. Nothing has been saved.'};
  }
  const country=draft.country.trim();
  if(!country)return {ok:false,message:'Choose your country.'};
  const school=draft.school.trim();
  if(school.length>160)return {ok:false,message:'School name must be 160 characters or fewer.'};
  if(!draft.acceptedTerms){
    return {ok:false,message:'Please agree to the Terms and Privacy Policy to continue.'};
  }
  return {
    ok:true,
    profile:{
      name,
      birth_year:birthYear,
      country,
      ...(school?{school}:{}),
      level:draft.level,
      consent_version:CONSENT_VERSION,
      consent_at:new Date().toISOString(),
      updates_opt_in:draft.updatesOptIn,
    },
  };
}

export function AboutYou({initialName='',initialLevel='undergraduate',initialProfile=null,onDone,onClose}:{initialName?:string;initialLevel?:Level;initialProfile?:UserProfile|null;onDone:(profile:UserProfile)=>void;onClose?:()=>void}){
  const [name,setName]=useState(initialProfile?.name||initialName);
  const [birthYear,setBirthYear]=useState(initialProfile?.birth_year?String(initialProfile.birth_year):'');
  const [country,setCountry]=useState(initialProfile?.country||'');
  const [school,setSchool]=useState(initialProfile?.school||'');
  const [level,setLevel]=useState<Level>(initialProfile?.level||initialLevel);
  const [acceptedTerms,setAcceptedTerms]=useState(!!initialProfile?.consent_version);
  const [updatesOptIn,setUpdatesOptIn]=useState(!!initialProfile?.updates_opt_in);
  const [error,setError]=useState('');
  const [blocked,setBlocked]=useState(false);
  const [busy,setBusy]=useState(false);

  async function submit(event:FormEvent){
    event.preventDefault();
    setError('');
    const result=validateAboutYou({name,birthYear,country,school,level,acceptedTerms,updatesOptIn});
    if(!result.ok){
      setError(result.message);
      setBlocked(!!result.blocked);
      return;
    }
    setBlocked(false);
    setBusy(true);
    try{
      if(window.bioez.saveProfile){
        const saved=await window.bioez.saveProfile(result.profile);
        if(!saved.ok){
          setError(saved.message||'Could not save your profile. Try again.');
          if(saved.blocked)setBlocked(true);
          return;
        }
      }
      onDone(result.profile);
    }catch(e){
      setError(errorMessage(e));
    }finally{
      setBusy(false);
    }
  }

  return <Dialog title="About You" onClose={onClose||(()=>{})} dismissible={!!onClose} className="level-dialog about-you-dialog">
    <p className="level-intro">A few quick details so BioEZ can tailor answers to your study level.</p>
    <form className="about-you-form" onSubmit={event=>void submit(event)} noValidate>
      <label className="about-you-field">
        <span>Name</span>
        <input type="text" name="name" autoComplete="name" maxLength={120} value={name} onChange={e=>setName(e.target.value)} disabled={busy||blocked} required/>
      </label>
      <div className="about-you-row">
        <label className="about-you-field">
          <span>Birth year</span>
          <input type="text" inputMode="numeric" name="birthYear" placeholder="e.g. 2004" maxLength={4} value={birthYear} onChange={e=>{setBirthYear(e.target.value.replace(/\D/g,'').slice(0,4));if(blocked)setBlocked(false);}} disabled={busy} required/>
        </label>
        <label className="about-you-field">
          <span>Country</span>
          <select name="country" value={country} onChange={e=>setCountry(e.target.value)} disabled={busy||blocked} required>
            <option value="">Select country…</option>
            {COUNTRIES.map(([code,label])=><option key={code} value={code}>{label}</option>)}
          </select>
        </label>
      </div>
      <label className="about-you-field">
        <span>School <small>(optional)</small></span>
        <input type="text" name="school" autoComplete="organization" maxLength={160} placeholder="High school or university" value={school} onChange={e=>setSchool(e.target.value)} disabled={busy||blocked}/>
      </label>
      <fieldset className="about-you-fieldset" disabled={busy||blocked}>
        <legend>Study level</legend>
        <div className="level-options" role="radiogroup" aria-label="Study level">
          {(Object.keys(LEVELS) as Level[]).map(option=><button key={option} type="button" role="radio" aria-checked={level===option} className="level-option" onClick={()=>setLevel(option)}>
            <i className={LEVELS[option].icon} aria-hidden="true"/>
            <span className="level-name">{LEVELS[option].label}</span>
            <span className="level-blurb">{LEVELS[option].blurb}</span>
          </button>)}
        </div>
      </fieldset>
      <label className="about-you-check">
        <input type="checkbox" checked={acceptedTerms} onChange={e=>setAcceptedTerms(e.target.checked)} disabled={busy||blocked} required/>
        <span>I agree to the Terms and Privacy Policy</span>
      </label>
      <label className="about-you-check about-you-check-optional">
        <input type="checkbox" checked={updatesOptIn} onChange={e=>setUpdatesOptIn(e.target.checked)} disabled={busy||blocked}/>
        <span>Email me about BioEZ updates <small>(optional)</small></span>
      </label>
      {error&&<p className="about-you-error" role="alert">{error}</p>}
      <div className="about-you-actions">
        <button type="submit" className="primary-action" disabled={busy||blocked}>{busy?'Saving…':'Continue'}</button>
      </div>
    </form>
  </Dialog>;
}
