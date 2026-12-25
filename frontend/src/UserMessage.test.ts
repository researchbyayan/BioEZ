import {describe,it,expect} from 'vitest';
import {createElement} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {plainQuote,UserMessage} from './UserMessage';
import type {Message} from './types';
describe('follow-up quotes',()=>{
  it('show answers as plain text',()=>{
    expect(plainQuote('There are **20 standard amino acids** in `code`, see [PubChem](https://x.org).\n\n## Notes\n- $\\ce{H2O}$ is _water_'))
      .toBe('There are 20 standard amino acids in code, see PubChem. Notes H2O is water');
  });
});
describe('slash commands in saved questions',()=>{
  const renderUser=(text:string)=>renderToStaticMarkup(createElement(UserMessage,{message:{id:'u1',role:'user',content:{text,images:[]}} as Message,busy:false,onEdit:()=>{},onPreview:()=>{}}));
  it('renders kept commands as a tag',()=>{
    const html=renderUser('/versus mitosis vs meiosis');
    expect(html).toContain('slash-chip');expect(html).toContain('Versus');expect(html).toContain('mitosis vs meiosis');
  });
  it('renders removed commands from old chats as plain text',()=>{
    for(const text of ['/spectra ethanol','/synthesis benzene to phenol','/nomenclature CCO','/lab aspirin']){
      const html=renderUser(text);
      expect(html).not.toContain('slash-chip');
      expect(html).toContain(text);
    }
  });
});
