"""Representative offline workload for profiling BioEZ's backend (no network, no AI provider).

It runs the answer pipeline the way a chat does: resolving built-in molecule drawings,
cleaning Markdown, and running the offline biology tools. Used with
fast-anything: fast-anything scan -- .venv/bin/python scripts/perf_workload.py
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))

from bioez.app import prepare_answer  # noqa: E402

MOLECULES = ['D-Glucose', 'ATP', 'Ethanol', 'Water', 'Urea', 'D-Fructose', 'D-Galactose']
PROSE = ('Glucose ($\\ce{C6H12O6}$) is oxidised in **cellular respiration**: glycolysis in the cytoplasm, '
         'then the Krebs cycle and oxidative phosphorylation in the mitochondria.\n\n| Stage | ATP |\n|---|---|\n'
         '| Glycolysis | 2 |\n| Krebs cycle | 2 |\n| Oxidative phosphorylation | ~28 |\n\n'
         '$$\n\\ce{C6H12O6 + 6O2 -> 6CO2 + 6H2O}\n$$')
DNA = ('ATGGTGCATCTGACTCCTGAGGAGAAGTCTGCCGTTACTGCCCTGTGGGGCAAGGTGAACGTGGATGAAGTTGGTGGTGAGGCCCTGGGCAGG'
       'CTGCTGGTGGTCTACCCTTGGACCCAGAGGTTCTTTGAGTCCTTTGGGGATCTGTCCACTCCTGATGCTGTTATGGGCAACCCTAAGGTGAAG') * 3


def answers():
    yield {'blocks': [{'type': 'markdown', 'text': PROSE}] * 3}
    yield {'blocks': [{'type': 'molecule', 'name': name, 'label': name} for name in MOLECULES]}
    yield {'blocks': [{'type': 'sequence', 'kind': 'dna', 'sequence': DNA},
                      {'type': 'gene_map', 'title': 'Lac operon', 'length': 5300,
                       'features': [{'name': 'lacZ', 'start': 1, 'end': 3075, 'strand': 1, 'kind': 'gene'},
                                    {'name': 'lacY', 'start': 3127, 'end': 4380, 'strand': 1, 'kind': 'gene'},
                                    {'name': 'lacA', 'start': 4443, 'end': 5054, 'strand': 1, 'kind': 'gene'}]},
                      {'type': 'primers', 'primers': [{'name': 'F', 'sequence': 'ATGGTGCATCTGACTCCTGA'}, {'name': 'R', 'sequence': 'TTAGTGATACTTGTGGGCCA'}]},
                      {'type': 'rna_fold', 'sequence': 'GGGCGCAAGCCUUCGGGCUUGCGCCCAGGGAAACCCUGCAUGCAAAGCAUGC'}]}


def main(rounds=3):
    started = time.perf_counter()
    blocks = 0
    for _ in range(rounds):
        for answer in answers():
            result, _ = prepare_answer(json.dumps(answer))
            blocks += len(result)
    print(f'{blocks} blocks in {time.perf_counter() - started:.2f}s')


if __name__ == '__main__':
    main()
