import {it,expect} from 'vitest';
import {markdownTables} from './markdownTables';
it('recovers collapsed table rows without changing their values',()=>{
 const broken='| Ion | Formula ||---|---|| Carbonate | CO₃²⁻ |';
 expect(markdownTables(broken)).toBe('| Ion | Formula |\n|---|---|\n| Carbonate | CO₃²⁻ |');
 expect(markdownTables('| Ion | Formula ||---|---|| Carbonate | $CO_3^{2-}$ |')).toContain('| Ion | Formula |\n|---|---|\n| Carbonate | $CO_3^{2-}$ |');
});
it('preserves proper tables, empty cells, inline code rows and code',()=>{
 const text='| A | B |\n|---|---|\n| 1 ||\n\n`| a ||---|---||b|`';expect(markdownTables(text)).toBe(text);
 const withCode='| Property | Value |\n|---|---|\n| Length | 24 nt |\n| mRNA | `5\'-AUG-3\'` |\n| Peptide | Met |\n| Code | M |';
 expect(markdownTables(withCode)).toBe(withCode);
});
it('inserts a missing header separator for consecutive pipe-delimited table rows',()=>{
 const broken='| Effector outcome | Molecular basis | Biological result |\n| Opsonization | C3b coats surface | Phagocytosis |\n| Inflammation | C3a and C5a | Chemotaxis |';
 expect(markdownTables(broken)).toBe('| Effector outcome | Molecular basis | Biological result |\n|---|---|---|\n| Opsonization | C3b coats surface | Phagocytosis |\n| Inflammation | C3a and C5a | Chemotaxis |');
});
