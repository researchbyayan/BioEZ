import {describe,expect,it} from 'vitest';
import {CONSENT_VERSION,validateAboutYou} from './AboutYou';

describe('validateAboutYou',()=>{
  const base={name:'Ayan',birthYear:'2005',country:'US',school:'State U',level:'undergraduate' as const,acceptedTerms:true,updatesOptIn:false};

  it('accepts valid 13+ profile with consent and keeps updates off by default',()=>{
    const result=validateAboutYou(base,2026);
    expect(result.ok).toBe(true);
    if(result.ok){
      expect(result.profile.name).toBe('Ayan');
      expect(result.profile.birth_year).toBe(2005);
      expect(result.profile.country).toBe('US');
      expect(result.profile.school).toBe('State U');
      expect(result.profile.level).toBe('undergraduate');
      expect(result.profile.consent_version).toBe(CONSENT_VERSION);
      expect(result.profile.consent_at).toMatch(/^\d{4}-\d{2}-\d{2}T/);
      expect(result.profile.updates_opt_in).toBe(false);
    }
  });

  it('blocks under-13 users and returns blocked=true without a profile',()=>{
    const result=validateAboutYou({...base,birthYear:'2015'},2026);
    expect(result.ok).toBe(false);
    if(!result.ok){
      expect(result.blocked).toBe(true);
      expect(result.message).toMatch(/13/);
      expect(result.message).toMatch(/Nothing has been saved/i);
    }
  });

  it('allows exactly 13 years old',()=>{
    const result=validateAboutYou({...base,birthYear:'2013'},2026);
    expect(result.ok).toBe(true);
  });

  it('requires Terms and Privacy Policy consent',()=>{
    const result=validateAboutYou({...base,acceptedTerms:false},2026);
    expect(result.ok).toBe(false);
    if(!result.ok){
      expect(result.blocked).toBeFalsy();
      expect(result.message).toMatch(/Terms and Privacy Policy/i);
    }
  });

  it('omits optional school when left blank',()=>{
    const result=validateAboutYou({...base,school:'   '},2026);
    expect(result.ok).toBe(true);
    if(result.ok){
      expect(result.profile.school).toBeUndefined();
    }
  });
});
