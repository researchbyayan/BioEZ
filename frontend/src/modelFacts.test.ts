import {describe,it,expect} from 'vitest';
import {contextSize,modelFacts,visionWarning} from './modelFacts';

describe('what a model can do, in words',()=>{
  it('says nothing at all about a model the catalogue has not heard of',()=>{
    expect(modelFacts(undefined)).toEqual([]);
    expect(modelFacts({})).toEqual([]);
  });
  it('states the abilities a model has',()=>{
    expect(modelFacts({images:true,reasoning:true,tools:true,context:1000000}))
      .toEqual(['Reads images','Thinks before answering','Uses tools','1M context']);
  });
  it('says "text only" rather than staying silent, because that is the mistake worth catching',()=>{
    expect(modelFacts({images:false})).toEqual(['Text only']);
  });
  it('leaves out an ability the catalogue does not claim',()=>{
    expect(modelFacts({images:true,reasoning:false})).toEqual(['Reads images']);
  });
});

describe('context in round numbers',()=>{
  it.each([[200000,'200K context'],[1000000,'1M context'],[1050000,'1.1M context'],[128000,'128K context']])
    ('%i reads as %s',(tokens,expected)=>{expect(contextSize(tokens)).toBe(expected);});
  it('says nothing for a missing or nonsensical size',()=>{
    for(const bad of [undefined,null,0,-5,Number.NaN])expect(contextSize(bad as number)).toBe('');
  });
});

describe('warning before a picture question fails',()=>{
  it('warns when a text-only model is chosen to read pictures',()=>{
    expect(visionWarning({images:false},true)).toMatch(/cannot read images/);
  });
  it('stays quiet for the chat slot, which never sends a picture',()=>{
    expect(visionWarning({images:false},false)).toBe('');
  });
  it('stays quiet when the model reads images, or when nothing is known about it',()=>{
    expect(visionWarning({images:true},true)).toBe('');
    expect(visionWarning({},true)).toBe('');
    expect(visionWarning(null,true)).toBe('');
  });
});
