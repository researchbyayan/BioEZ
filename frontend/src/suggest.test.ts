import {describe,it,expect} from 'vitest';
import {cleanSuggestion,composerSuggestion,topic} from './suggest';
describe('composer suggestion safety',()=>{
  it('rejects serialized answers, fragments, arrays, markup and long output',()=>{
    for(const value of ['{"blocks":[{"type":"diagram","title":"Mitosis"}]}','{"blocks":[','["What next?"]','<script>bad</script>','```json\n{}\n```','x'.repeat(141),null])expect(cleanSuggestion(value)).toBeUndefined();
  });
  it('keeps natural biology questions and supported wrappers',()=>{
    expect(cleanSuggestion('Why is [Ca2+] important in muscle contraction?')).toBe('Why is [Ca2+] important in muscle contraction?');
    expect(cleanSuggestion('"/versus mitosis vs meiosis"')).toBe('mitosis vs meiosis');
    expect(cleanSuggestion('{"question":"How does ATP synthase work?"}')).toBe('How does ATP synthase work?');
  });
  it('extracts topics from biology diagrams, proteins, sequences and catalog molecules',()=>{
    expect(topic([{id:'a',role:'assistant',content:[{id:'d',type:'diagram',name:'cell-animal',title:'Animal cell',focus_label:'Mitochondrion',caption:'',kind:'section',section:'Cell',group:'Cells'}]}])).toBe('mitochondrion');
    expect(topic([{id:'a',role:'assistant',content:[{id:'p',type:'protein',label:'Hemoglobin',name:'Hemoglobin',source:'UniProt'}]}])).toBe('hemoglobin');
    expect(topic([{id:'a',role:'assistant',content:[{id:'s',type:'sequence',kind:'dna',label:'BRCA1 exon',sequence:'ATGGCC',length:6,facts:[],source:'Local'}]}])).toBe('BRCA1 exon');
    expect(topic([{id:'a',role:'assistant',content:[{id:'m',type:'molecule',name:'D-Glucose',formula:'C6H12O6'}]}])).toBe('D-Glucose');
  });
  it('falls back to the existing topic-based suggestion when a proposed hint is JSON',()=>{
    const messages:any=[{id:'a',role:'assistant',content:[{id:'m',type:'molecule',name:'Adenosine'}],follow_ups:['{"blocks":[]}']}];
    expect(composerSuggestion(messages,'balanced','')).toContain('adenosine');
  });
});
