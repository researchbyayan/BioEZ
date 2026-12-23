"""Correct part names that came misspelled or scrambled from the 3D model source files.

Only the displayed names change; ids stay, so saved chats and focus links keep working.
Run after rebuilding a model, then run scripts/sync-diagram-parts.py.
"""
import json
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / 'frontend' / 'src' / 'diagrams' / 'models'
NAMES = {
    'organ-heart': {f'Papillary muscle of heart {k}': f'{k.capitalize()} papillary muscle' for k in ('posteromedial', 'posterior', 'medial', 'anterolateral', 'anterior')},
    'organ-eye': {'Schlemms canal': 'Schlemm’s canal', 'Corneo scleral junction': 'Corneoscleral junction', 'Optic choroid': 'Choroid'},
    'organ-brain': {
        'Ingulo parahippocampal isthmus': 'Cingulo-parahippocampal isthmus',
        'Perirhinal gyrus rostral part of (temporal fusiform gyrus)': 'Perirhinal gyrus (rostral part of temporal fusiform gyrus)',
        'Transverse temporal gyrus heschls gyrus': 'Transverse temporal gyrus (Heschl’s gyrus)',
        'Temporal agranular insular cortex area tl': 'Temporal agranular insular cortex (area TI)',
        'Frontal agranular insular cortex area fl': 'Frontal agranular insular cortex (area FI)',
        'Superior cerebellar peduncle brachium conjunctivum': 'Superior cerebellar peduncle (brachium conjunctivum)',
        'Cerebral peduncle crus cerebri': 'Cerebral peduncle (crus cerebri)',
        'Limen insula': 'Limen insulae',
        'Subcallosal gyrus parolfactory gyrus': 'Subcallosal gyrus (parolfactory gyrus)',
        'Cingulate gyrus caudal posterior part': 'Cingulate gyrus, caudal (posterior) part',
        'Cingulate gyrus rostral anterior part': 'Cingulate gyrus, rostral (anterior) part',
        'Lateral occipitotemporal fusiform gyrus occipital part': 'Lateral occipitotemporal (fusiform) gyrus, occipital part',
        'Occipitotemporal fusiform gyrus temporal part': 'Occipitotemporal (fusiform) gyrus, temporal part',
        'Lingual gyrus medial occipitotemporal gyrus': 'Lingual gyrus (medial occipitotemporal gyrus)',
        'Paracentral lobule caudal part': 'Paracentral lobule, caudal part',
        'Paracentral lobule rostral part': 'Paracentral lobule, rostral part',
        'Supraparietal lobule': 'Superior parietal lobule',
        'Gyrus rectus straight gyrus': 'Gyrus rectus (straight gyrus)',
        'Inferior frontal gyrus opercular part': 'Inferior frontal gyrus, opercular part',
        'Inferior frontal gyrus triangular part': 'Inferior frontal gyrus, triangular part',
        'Cerebellar deep nuclei': 'Deep cerebellar nuclei',
        'Reuniens nucleus medioventral nucleus of thalamus': 'Reuniens nucleus (medioventral nucleus) of thalamus',
        'Basomedial nucleus accessory basal nucleus': 'Basomedial nucleus (accessory basal nucleus)',
        'Basolateral nucleus basal nucleus': 'Basolateral nucleus (basal nucleus)',
    },
    'organ-lungs': {
        'Left posetrior basal bronchopulmonary segment': 'Left posterior basal bronchopulmonary segment',
        'Right posterior basal': 'Right posterior basal bronchus',
        **{f'Left lingula {k} {end}': f'Left {k} lingular {end}' for k in ('inferior', 'superior') for end in ('bronchus', 'bronchopulmonary segment')},
    },
    'organ-small-intestine': {'Papilla of santorini': 'Papilla of Santorini', 'Ileum terminal': 'Terminal ileum',
                              **{f'Duodenum {k}': f'{k.capitalize()} part of duodenum' for k in ('superior', 'horizontal', 'descending', 'ascending')}},
    'organ-knee': {'Lateral condyle of femur sup': 'Lateral condyle of femur (superior)', 'Lateral condyle of femur inf': 'Lateral condyle of femur (inferior)',
                   'Lateral condyle of femur frontal': 'Lateral condyle of femur (frontal)', 'Distal most point of medial condyle of femur': 'Distalmost point of medial condyle of femur'},
    'organ-blood-vessels': {'Opthalmic artery': 'Ophthalmic artery', 'Marginal artery of drummond': 'Marginal artery of Drummond'},
    'organ-lymph-node': {'Efferent lymph node': 'Efferent lymphatic vessel'},
    'organ-placenta': {'Placenta vessels': 'Placental vessels'},
    'organ-fallopian-tube': {'Uterine tube infundibulum': 'Infundibulum of uterine tube', 'Isthmus of fallopian tube': 'Isthmus of uterine tube'},
}


def main():
    changed = 0
    for model, names in NAMES.items():
        path = MODELS / f'{model}.json'
        text = path.read_text(encoding='utf-8')
        labels = [p['label'] for p in json.loads(text)['parts']]
        for old, new in names.items():
            if old in labels:
                assert new not in labels, f'{model}: "{new}" is already used'
                text = text.replace(json.dumps(old), json.dumps(new, ensure_ascii=False))
                changed += 1
            elif new not in labels:
                raise SystemExit(f'{model}: no part is named "{old}"')
        path.write_text(text, encoding='utf-8')
    print(changed, 'names corrected')


if __name__ == '__main__':
    main()
