"""Biology block rendering using local bio tools and the built-in molecule catalog."""
from uuid import uuid4
from .molecules import lookup_molecule


def _bio_result(block, bio_tools):
    if block.type == 'sequence':
        return bio_tools.sequence_result(block.kind, block.sequence)
    if block.type == 'rna_fold':
        return bio_tools.rna_fold_result(block.sequence)
    if block.type == 'gene_map':
        return bio_tools.gene_map_result(block.model_dump())
    if block.type == 'primers':
        return bio_tools.primers_result([p.model_dump() for p in block.primers])
    if block.type == 'diagram':
        return bio_tools.diagram_result(block.model_dump())
    return bio_tools.protein_result(block.model_dump())


def render_block(block):
    block_id = str(uuid4())
    if block.type in ('sequence', 'rna_fold', 'gene_map', 'primers', 'protein', 'diagram'):
        result = block.model_dump()
        result['id'] = block_id
        from . import bio_tools
        try:
            result.update(_bio_result(block, bio_tools))
        except ValueError:
            raise
        except Exception as exc:  # network failures and library errors become a readable block error
            name = type(exc).__name__
            raise ValueError(
                'The online database could not be reached; check your connection and retry.'
                if 'HTTP' in name or 'Connect' in name or 'Timeout' in name
                else f'The {block.type.replace("_", " ")} tool could not process this input.'
            ) from exc
        return result
    if block.type == 'molecule':
        entry = lookup_molecule(
            name=block.name,
            label=block.label,
            iupac_name=block.iupac_name,
            smiles=block.smiles,
            formula=block.formula,
        )
        if entry is not None:
            return {
                'id': block_id,
                'type': 'molecule',
                'molecule_id': entry['id'],
                'name': entry['name'],
                'label': block.label or block.name or entry['name'],
                'formula': entry['formula'],
                'iupac_name': entry['iupac_name'],
                'svg': entry['svg'],
            }
        display_name = block.name or block.label or block.iupac_name
        return {
            'id': block_id,
            'type': 'molecule',
            'name': display_name,
            'label': block.label or block.name or block.iupac_name,
            'formula': block.formula,
            'iupac_name': block.iupac_name,
        }
    result = block.model_dump()
    result['id'] = block_id
    return result
