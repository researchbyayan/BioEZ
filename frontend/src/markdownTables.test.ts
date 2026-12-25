import {it,expect} from 'vitest';
import {markdownTables} from './markdownTables';
it('recovers collapsed table rows without changing their values',()=>{
 const broken='| Ion | Formula ||---|---|| Carbonate | CO₃²⁻ |';
 expect(markdownTables(broken)).toBe('| Ion | Formula |\n|---|---|\n| Carbonate | CO₃²⁻ |');
 expect(markdownTables('| Ion | Formula ||---|---|| Carbonate | $CO_3^{2-}$ |')).toContain('| Ion | Formula |\n|---|---|\n| Carbonate | $CO_3^{2-}$ |');
});
it('preserves proper tables, empty cells and code',()=>{
 const text='| A | B |\n|---|---|\n| 1 ||\n\n`| a ||---|---||b|`';expect(markdownTables(text)).toBe(text);
});
