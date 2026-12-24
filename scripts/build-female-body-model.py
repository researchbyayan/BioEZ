"""Build the simplified BioEZ female body model and metadata from HuBMAP HRA v1.2 GLBs.

Data: HuBMAP CCF 3D Reference Object Library, v1.2, CC BY 4.0 (the VH_F_*.glb files from
https://github.com/hubmapconsortium/ccf-releases/tree/main/v1.2/models). Usage:
  .venv/bin/python scripts/build-female-body-model.py <folder with the HRA .glb files>
Needs trimesh and fast-simplification (development only).
"""

from __future__ import annotations

import json
import re
import struct
import sys
from pathlib import Path
from typing import Callable

import fast_simplification
import numpy as np
import trimesh

SOURCE_DIR = Path(sys.argv[1])
OUT_DIR = Path(__file__).resolve().parents[1] / "frontend" / "src" / "diagrams" / "models"
OUT_GLB = OUT_DIR / "human-body-female.glb"
OUT_JSON = OUT_DIR / "human-body-female.json"

PART_ORDER = [
    "skin",
    "brain",
    "spinal-cord",
    "heart",
    "blood-vessels",
    "lungs",
    "thymus",
    "liver",
    "spleen",
    "pancreas",
    "small-intestine",
    "large-intestine",
    "kidneys",
    "ureters",
    "bladder",
    "uterus",
    "ovaries",
    "fallopian-tubes",
    "pelvis",
]


def srgb_to_linear(hex_color: str, alpha: float = 1.0) -> list[float]:
    """Convert an sRGB hex colour (e.g. '#d63a42') to linear RGBA for glTF 2.0."""
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return [round(lin[0], 5), round(lin[1], 5), round(lin[2], 5), round(float(alpha), 4)]


# Tissue-like palette with clear visual separation between neighbouring organs.
# Tuned for the bright multi-light viewer so surfaces keep rich 3D shading without clipping.
# Skin is a neutral light tone at 0.22 opacity (anatomical glass body).
MATERIALS: dict[str, dict] = {
    "skin":            {"hex": "#e2deda", "alpha": 0.22, "alphaMode": "BLEND"},
    "brain":           {"hex": "#c98f98", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "spinal-cord":     {"hex": "#d9be72", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "heart":           {"hex": "#6e1524", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "blood-vessels":   {"hex": "#c92428", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "lungs":           {"hex": "#cc7688", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "thymus":          {"hex": "#c49849", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "liver":           {"hex": "#63291d", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "spleen":          {"hex": "#6b274e", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "pancreas":        {"hex": "#d4ab48", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "small-intestine": {"hex": "#d98c68", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "large-intestine": {"hex": "#8c6244", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "kidneys":         {"hex": "#8f312e", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "ureters":         {"hex": "#c9a44e", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "bladder":         {"hex": "#c7803c", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "uterus":          {"hex": "#a63d5e", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "ovaries":         {"hex": "#dfba63", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "fallopian-tubes": {"hex": "#cf6664", "alpha": 1.0,  "alphaMode": "OPAQUE"},
    "pelvis":          {"hex": "#cfc4ae", "alpha": 1.0,  "alphaMode": "OPAQUE"},
}

METADATA = {
    "title": "Female body: skin and organs",
    "credit": (
        "HuBMAP Human Reference Atlas (CCF 3D Reference Object Library v1.2), "
        "CC BY 4.0. Simplified for BioEZ."
    ),
    "parts": [
        {
            "id": "skin",
            "label": "Skin",
            "info": (
                "The body's largest organ: a waterproof, protective barrier "
                "that also senses and helps control temperature."
            ),
            "detail": "vs-skin",
        },
        {
            "id": "brain",
            "label": "Brain",
            "info": "Controls the body and processes information.",
            "detail": "organ-brain",
        },
        {
            "id": "spinal-cord",
            "label": "Spinal cord",
            "info": (
                "Bundle of nerves that carries signals between the brain "
                "and the rest of the body."
            ),
            "detail": "organ-spinal-cord",
        },
        {
            "id": "heart",
            "label": "Heart",
            "info": "Muscular pump that drives blood around the body.",
            "detail": "organ-heart",
        },
        {
            "id": "blood-vessels",
            "label": "Major blood vessels",
            "info": "Arteries and veins that carry blood to and from the heart.",
            "detail": "organ-blood-vessels",
        },
        {
            "id": "lungs",
            "label": "Lungs",
            "info": "Site of gas exchange between air and blood.",
            "detail": "organ-lungs",
        },
        {
            "id": "thymus",
            "label": "Thymus",
            "info": (
                "Immune organ behind the breastbone where T cells mature "
                "to fight infection."
            ),
            "detail": "organ-thymus",
        },
        {
            "id": "liver",
            "label": "Liver",
            "info": "Processes nutrients, makes bile and detoxifies the blood.",
            "detail": "organ-liver",
        },
        {
            "id": "spleen",
            "label": "Spleen",
            "info": (
                "Filters old red blood cells from the blood and stores white "
                "blood cells for immunity."
            ),
            "detail": "organ-spleen",
        },
        {
            "id": "pancreas",
            "label": "Pancreas",
            "info": (
                "Makes digestive enzymes and hormones such as insulin to "
                "control blood sugar."
            ),
            "detail": "organ-pancreas",
        },
        {
            "id": "small-intestine",
            "label": "Small intestine",
            "info": "Where most digestion and absorption of nutrients happen.",
            "detail": "organ-small-intestine",
        },
        {
            "id": "large-intestine",
            "label": "Large intestine",
            "info": "Absorbs water and forms faeces.",
            "detail": "organ-large-intestine",
        },
        {
            "id": "kidneys",
            "label": "Kidneys",
            "info": "Filter the blood to make urine and balance water and salts.",
            "detail": "organ-kidney",
        },
        {
            "id": "ureters",
            "label": "Ureters",
            "info": (
                "Narrow muscular tubes that carry urine from the kidneys "
                "down to the bladder."
            ),
            "detail": "organ-renal-pelvis-ureter",
        },
        {
            "id": "bladder",
            "label": "Urinary bladder",
            "info": (
                "Muscular sac that collects and stores urine until it leaves "
                "the body."
            ),
            "detail": "organ-bladder",
        },
        {
            "id": "uterus",
            "label": "Uterus",
            "info": (
                "Hollow muscular organ where a fertilised egg can implant "
                "and a baby develops."
            ),
            "detail": "organ-uterus",
        },
        {
            "id": "ovaries",
            "label": "Ovaries",
            "info": (
                "Pair of organs that release egg cells and produce hormones "
                "such as oestrogen and progesterone."
            ),
            "detail": "organ-ovary",
        },
        {
            "id": "fallopian-tubes",
            "label": "Fallopian tubes",
            "info": (
                "These tubes carry the egg from the ovary towards the uterus, "
                "and fertilisation usually happens in the tubes."
            ),
            "detail": "organ-fallopian-tube",
        },
        {
            "id": "pelvis",
            "label": "Pelvis",
            "info": (
                "Ring of hip bones and the sacrum that supports the spine, "
                "transfers weight to the legs and protects pelvic organs."
            ),
            "detail": "organ-pelvis",
        },
    ],
}


# ---------------------------------------------------------------------------
# Geometry helpers (pure numpy + trimesh + fast_simplification)
# ---------------------------------------------------------------------------


def clean_mesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Merge duplicate vertices and drop degenerate/duplicate faces."""
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    m = trimesh.Trimesh(vertices=verts, faces=faces, process=False)
    m.merge_vertices()
    if len(m.faces) > 0:
        keep = m.nondegenerate_faces()
        if not np.all(keep):
            m.update_faces(keep)
        keep_u = m.unique_faces()
        if not np.all(keep_u):
            m.update_faces(keep_u)
        m.remove_unreferenced_vertices()
    return m


def load_submeshes(filename: str) -> dict[str, trimesh.Trimesh]:
    """Load all geometry nodes from a source GLB with world transforms applied."""
    scene = trimesh.load(SOURCE_DIR / filename, force="scene")
    out: dict[str, trimesh.Trimesh] = {}
    for node_name in scene.graph.nodes_geometry:
        matrix, geom_name = scene.graph[node_name]
        geom = scene.geometry[geom_name]
        m = trimesh.Trimesh(
            vertices=np.asarray(geom.vertices, dtype=np.float64).copy(),
            faces=np.asarray(geom.faces, dtype=np.int64).copy(),
            process=False,
        )
        m.apply_transform(matrix)
        out[node_name] = clean_mesh(m)
    return out


def connected_face_groups(mesh: trimesh.Trimesh) -> list[list[int]]:
    """Split face indices into vertex-connected components using Union-Find."""
    n_verts = len(mesh.vertices)
    if n_verts == 0 or len(mesh.faces) == 0:
        return []
    parent = list(range(n_verts))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, c in mesh.faces.tolist():
        ra, rb, rc = find(a), find(b), find(c)
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra

    groups: dict[int, list[int]] = {}
    for i, (a, _, _) in enumerate(mesh.faces.tolist()):
        groups.setdefault(find(a), []).append(i)
    return list(groups.values())


def keep_largest_area_component(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Keep only the single largest-area connected component (drops inner lumen wall)."""
    groups = connected_face_groups(mesh)
    if len(groups) <= 1:
        return mesh
    areas = mesh.area_faces
    best = max(groups, key=lambda idxs: float(areas[idxs].sum()))
    return clean_mesh(mesh.submesh([best], append=True))


def drop_loose_fragments(
    mesh: trimesh.Trimesh,
    min_faces: int = 12,
    min_area: float = 1e-7,
    min_area_ratio: float = 0.0,
) -> trimesh.Trimesh:
    """Drop tiny disconnected loose fragments while preserving real sub-parts."""
    groups = connected_face_groups(mesh)
    if len(groups) <= 1:
        return mesh
    areas = mesh.area_faces
    comp_areas = [float(areas[g].sum()) for g in groups]
    max_area = max(comp_areas)
    kept_faces: list[int] = []
    for g, area in zip(groups, comp_areas):
        if len(g) >= min_faces and area >= min_area and area >= min_area_ratio * max_area:
            kept_faces.extend(g)
    if not kept_faces:
        return keep_largest_area_component(mesh)
    return clean_mesh(mesh.submesh([kept_faces], append=True))


def concat_meshes(meshes: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    """Concatenate meshes and merge shared vertices."""
    if len(meshes) == 1:
        return clean_mesh(meshes[0])
    verts = []
    faces = []
    offset = 0
    for m in meshes:
        if len(m.faces) == 0:
            continue
        verts.append(np.asarray(m.vertices, dtype=np.float64))
        faces.append(np.asarray(m.faces, dtype=np.int64) + offset)
        offset += len(m.vertices)
    combined = trimesh.Trimesh(
        vertices=np.vstack(verts),
        faces=np.vstack(faces),
        process=False,
    )
    return clean_mesh(combined)


def simplify_mesh(
    mesh: trimesh.Trimesh,
    target_faces: int,
    agg: int = 5,
    preserve_border: bool = False,
) -> trimesh.Trimesh:
    """Simplify mesh with fast_simplification and clean the result."""
    mesh = clean_mesh(mesh)
    if len(mesh.faces) <= target_faces:
        return mesh
    v, f = fast_simplification.simplify(
        np.asarray(mesh.vertices, dtype=np.float64),
        np.asarray(mesh.faces, dtype=np.int64),
        target_count=int(target_faces),
        agg=agg,
        preserve_border=preserve_border,
    )
    out = clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False))
    return out


# ---------------------------------------------------------------------------
# Per-part builders
# ---------------------------------------------------------------------------


def build_skin() -> trimesh.Trimesh:
    """Simplify skin to ~90k triangles while preserving face, hands and feet."""
    sub = load_submeshes("VH_F_Skin.glb")
    skin = keep_largest_area_component(list(sub.values())[0])

    # Split into high-detail regions (head/face, hands, feet) and body/limbs,
    # simplify both with preserve_border=True so the seam stitches with 0 open edges.
    fc = skin.triangles_center
    detail_mask = (
        (fc[:, 1] > 0.61)  # head & face
        | ((np.abs(fc[:, 0]) > 0.24) & (fc[:, 1] < 0.25))  # hands & wrists
        | (fc[:, 1] < -0.64)  # feet & ankles
    )
    detail = clean_mesh(skin.submesh([np.where(detail_mask)[0]], append=True))
    body = clean_mesh(skin.submesh([np.where(~detail_mask)[0]], append=True))

    detail = simplify_mesh(detail, target_faces=50000, agg=5, preserve_border=True)
    body = simplify_mesh(body, target_faces=40000, agg=5, preserve_border=True)
    merged = concat_meshes([detail, body])
    return drop_loose_fragments(merged, min_faces=100, min_area=1e-5)


def build_brain() -> trimesh.Trimesh:
    """Merge outer brain cortex, cerebellum and brainstem; drop deep internal nuclei."""
    sub = load_submeshes("Allen_F_Brain.glb")
    internal_keywords = (
        "ventricle",
        "white_matter",
        "nucleus",
        "nuclei",
        "nuclear_",
        "thalamus",
        "hypothalamus",
        "_HTH",
        "hippocampus",
        "amygdal",
        "putamen",
        "caudate",
        "globus_pallidus",
        "claustrum",
        "fornix",
        "corpus_callosum",
        "commissure",
        "zona_incerta",
        "pineal",
        "substantia_nigra",
        "red_nucleus",
        "colliculus",
        "pretectal",
        "aqueduct",
        "central_canal",
        "optic_radiation",
        "mammillothalamic",
        "basal_forebrain",
        "cerebellar_deep",
        "stria_terminalis",
        "habenular",
        "inferior_olive",
    )
    kept = [
        m for name, m in sub.items()
        if not any(kw in name for kw in internal_keywords)
    ]
    merged = concat_meshes(kept)
    merged = simplify_mesh(merged, target_faces=75000, agg=5)
    return drop_loose_fragments(merged, min_faces=12, min_area=1e-7)


def build_spinal_cord() -> trimesh.Trimesh:
    """Merge all 29 spinal cord segments and simplify cleanly."""
    sub = load_submeshes("VH_F_Spinal_Cord.glb")
    merged = concat_meshes(list(sub.values()))
    merged = simplify_mesh(merged, target_faces=14000, agg=6)
    return drop_loose_fragments(merged, min_faces=12, min_area=1e-7)


def build_heart() -> trimesh.Trimesh:
    """Keep the 4 outer cardiac chambers; drop internal valves, papillary muscles & septum."""
    sub = load_submeshes("VH_F_Heart.glb")
    rv = drop_loose_fragments(sub["VH_F_right_ventricle"], min_faces=100, min_area=1e-5)
    ra = keep_largest_area_component(sub["VH_F_right_cardiac_atrium"])
    lv = keep_largest_area_component(sub["VH_F_left_ventricle"])
    # Left atrium has an inner and outer shell; keep only the outer shell.
    la = keep_largest_area_component(sub["VH_F_left_cardiac_atrium"])
    merged = concat_meshes([rv, ra, lv, la])
    merged = simplify_mesh(merged, target_faces=22000, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_blood_vessels() -> trimesh.Trimesh:
    """Merge major vasculature, omitting fine ocular and orbital vessels."""
    sub = load_submeshes("VH_F_Blood_Vasculature.glb")
    ocular_substrings = (
        "opthalmic",
        "ophthalmic",
        "retina",
        "ciliary",
        "cilliary",
        "choroid",
        "chorio",
        "ocular",
        "orbital",
        "optic",
        "lacrimal",
        "lachrymal",
        "vorticose",
        "vortex",
        "scleral",
        "conjunctiv",
        "palpebral",
        "corneal",
        "uveal",
        "iridal",
        "macular",
        "eyeball",
        "eyelid",
    )
    ocular_tokens = {"eye", "eyes", "orbit", "iris"}
    major = []
    for name, m in sub.items():
        lname = name.lower()
        tokens = set(re.split(r"[^a-z0-9]+", lname))
        if any(k in lname for k in ocular_substrings) or (tokens & ocular_tokens):
            continue
        m = drop_loose_fragments(m, min_faces=12, min_area=1e-7)
        major.append(m)

    # Spend ~60k triangles on the major systemic/pulmonary/coronary vessels.
    m_major = simplify_mesh(concat_meshes(major), target_faces=60000, agg=5)
    return drop_loose_fragments(m_major, min_faces=10, min_area=1e-7)


def build_lungs() -> trimesh.Trimesh:
    """Keep outer lung segments, hila (deduplicated), trachea, carina, main bronchi & larynx.

    Drops VH_F_bronchial_cartilage (280k internal rings), internal segmental/lobar bronchi,
    and duplicate hilum_upper/middle/lower patches (exact duplicates of hilum_R / hilum_L).
    """
    sub = load_submeshes("VH_F_Lung.glb")
    airway_keep = {
        "VH_F_trachea",
        "VH_F_carina",
        "VH_F_tracheal_cartilage",
        "VH_F_cricoid_cartilage",
        "VH_F_thyroid_cartilage",
        "VH_F_epiglotic_cartilage",
        "VH_F_arytenoid_cartilage_L",
        "VH_F_arytenoid_cartilage_R",
        "VH_F_corniculate_cartilage_L",
        "VH_F_corniculate_cartilage_R",
        "VH_F_right_main_lobar_bronchus",
        "VH_F_lungs_left_main_bronchus",
        "VH_F_hilum_R",
        "VH_F_hilum_L",
    }
    lung_shells = []
    airway = []
    for name, m in sub.items():
        if "bronchopulmonary" in name or name in ("VH_F_hilum_R", "VH_F_hilum_L"):
            lung_shells.append(m)
        elif name in airway_keep:
            airway.append(m)

    # Keep all ~31.6k original lung lobe faces intact for smooth fissures;
    # simplify trachea/larynx/cartilages to ~14.5k.
    m_lobes = concat_meshes(lung_shells)
    m_airway = simplify_mesh(concat_meshes(airway), target_faces=14500, agg=5)
    merged = concat_meshes([m_lobes, m_airway])
    return drop_loose_fragments(merged, min_faces=12, min_area=1e-7)


def build_thymus() -> trimesh.Trimesh:
    """Merge left and right thymus lobes (already compact at ~3.9k faces)."""
    sub = load_submeshes("VH_F_Thymus.glb")
    merged = concat_meshes(list(sub.values()))
    return drop_loose_fragments(merged, min_faces=12, min_area=1e-6)


def build_liver() -> trimesh.Trimesh:
    """Use capsule + bare area, which stitch into a single watertight outer liver shell.

    Drops overlapping Couinaud segment duplicates, surface impression labels, and ribbon ligaments.
    """
    sub = load_submeshes("VH_F_Liver.glb")
    merged = concat_meshes([
        sub["VH_F_capsule_of_the_liver"],
        sub["VH_F_bare_area_of_liver"],
    ])
    merged = simplify_mesh(merged, target_faces=18000, agg=5)
    return keep_largest_area_component(merged)


def build_spleen() -> trimesh.Trimesh:
    """Merge all five spleen exterior surface patches and simplify."""
    sub = load_submeshes("VH_F_Spleen.glb")
    merged = concat_meshes(list(sub.values()))
    merged = simplify_mesh(merged, target_faces=6500, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_pancreas() -> trimesh.Trimesh:
    """Merge head, neck, uncinate process, body and tail of pancreas."""
    sub = load_submeshes("VH_F_Pancreas.glb")
    merged = concat_meshes(list(sub.values()))
    merged = simplify_mesh(merged, target_faces=8000, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_small_intestine() -> trimesh.Trimesh:
    """Keep outer walls of duodenum, jejunum and ileum; drop inner lumen walls & tiny sphincter."""
    sub = load_submeshes("VH_F_Small_Intestine.glb")
    kept = []
    for name, m in sub.items():
        if "sphincter" in name:
            continue
        kept.append(keep_largest_area_component(m))
    merged = concat_meshes(kept)
    merged = simplify_mesh(merged, target_faces=18000, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_large_intestine() -> trimesh.Trimesh:
    """Keep outer walls of caecum, appendix, colon segments and rectum.

    Drops inner lumen walls, internal ileocecal valve, and overlapping flexure label duplicates.
    """
    sub = load_submeshes("SBU_F_Intestine_Large.glb")
    kept = []
    for name, m in sub.items():
        if "flexure" in name or "valve" in name:
            continue
        kept.append(keep_largest_area_component(m))
    merged = concat_meshes(kept)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_kidneys() -> trimesh.Trimesh:
    """Merge left and right outer kidney cortex shells (solid watertight exterior).

    Drops internal renal pyramids, columns, hilum patches, and the double-walled capsule wrapper.
    """
    sub_l = load_submeshes("VH_F_Kidney_L.glb")
    sub_r = load_submeshes("VH_F_Kidney_R.glb")
    kid_l = keep_largest_area_component(sub_l["VH_F_outer_cortex_of_kidney_L"])
    kid_r = keep_largest_area_component(sub_r["VH_F_outer_cortex_of_kidney_R"])
    merged = concat_meshes([kid_l, kid_r])
    merged = simplify_mesh(merged, target_faces=12000, agg=5)
    return drop_loose_fragments(merged, min_faces=50, min_area=1e-5)


def build_ureters() -> trimesh.Trimesh:
    """Merge left/right ureters and outer renal pelvis walls; drop internal calyces & papillae."""
    sub_l = load_submeshes("VH_F_Ureter_L.glb")
    sub_r = load_submeshes("VH_F_Ureter_R.glb")
    parts = [
        keep_largest_area_component(sub_l["VH_F_left_ureter"]),
        keep_largest_area_component(sub_l["VH_F_renal_pelvis_L"]),
        keep_largest_area_component(sub_r["VH_F_right_ureter"]),
        keep_largest_area_component(sub_r["VH_F_renal_pelvis_R"]),
    ]
    merged = concat_meshes(parts)
    merged = simplify_mesh(merged, target_faces=10000, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_bladder() -> trimesh.Trimesh:
    """Keep outer walls of bladder base, dome and neck; drop inner lumen, trigone & orifices."""
    sub = load_submeshes("VH_F_Urinary_Bladder.glb")
    parts = [
        keep_largest_area_component(sub["VH_F_fundus_of_urinary_bladder_base"]),
        keep_largest_area_component(sub["VH_F_fundus_of_urinary_bladder_dome"]),
        keep_largest_area_component(sub["VH_F_urinary_bladder_neck_smooth_muscle"]),
    ]
    merged = concat_meshes(parts)
    merged = simplify_mesh(merged, target_faces=8000, agg=5)
    return drop_loose_fragments(merged, min_faces=20, min_area=1e-6)


def build_uterus() -> trimesh.Trimesh:
    """Keep outer shell of cervix, lower segment, body, fundus and cornua.

    Drops overlapping anterior/posterior wall solids, inner uterine cavity walls, and os labels.
    """
    sub = load_submeshes("VH_F_Uterus.glb")
    parts = [
        keep_largest_area_component(sub["VH_F_cervix"]),
        keep_largest_area_component(sub["VH_F_lower_uterine_segment"]),
        keep_largest_area_component(sub["VH_F_body_of_uterus"]),
        keep_largest_area_component(sub["VH_F_fundus_of_uterus"]),
        sub["VH_F_cornua"],  # 2 components: left and right cornu
    ]
    merged = concat_meshes(parts)
    merged = simplify_mesh(merged, target_faces=8000, agg=5)
    return drop_loose_fragments(merged, min_faces=15, min_area=1e-7)


def build_ovaries() -> trimesh.Trimesh:
    """Subdivide and smooth coarse left and right ovaries via Loop subdivision."""
    sub_l = load_submeshes("VH_F_Ovary_L.glb")
    sub_r = load_submeshes("VH_F_Ovary_R.glb")
    ovaries = []
    for m in (list(sub_l.values())[0], list(sub_r.values())[0]):
        m = keep_largest_area_component(m)
        v, f = trimesh.remesh.subdivide_loop(m.vertices, m.faces, iterations=2)
        smooth = clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False))
        smooth = simplify_mesh(smooth, target_faces=3000, agg=5)
        ovaries.append(smooth)
    return concat_meshes(ovaries)


def build_fallopian_tubes() -> trimesh.Trimesh:
    """Merge outer walls of left and right fallopian tubes plus fimbriae; drop inner lumen walls."""
    parts = []
    for fn in ("VH_F_Fallopian_Tube_L.glb", "VH_F_Fallopian_Tube_R.glb"):
        sub = load_submeshes(fn)
        for m in sub.values():
            parts.append(keep_largest_area_component(m))
    merged = concat_meshes(parts)
    merged = simplify_mesh(merged, target_faces=10000, agg=5)
    return drop_loose_fragments(merged, min_faces=12, min_area=1e-7)


def build_pelvis() -> trimesh.Trimesh:
    """Keep compact bone of ilium, ischium, pubis (L/R), sacrum and coccyx; drop internal spongy bone."""
    sub = load_submeshes("VH_F_Pelvis.glb")
    kept = [m for name, m in sub.items() if "spongy_bone" not in name]
    merged = concat_meshes(kept)
    merged = simplify_mesh(merged, target_faces=26000, agg=5)
    return drop_loose_fragments(merged, min_faces=30, min_area=1e-6)


BUILDERS: dict[str, Callable[[], trimesh.Trimesh]] = {
    "skin": build_skin,
    "brain": build_brain,
    "spinal-cord": build_spinal_cord,
    "heart": build_heart,
    "blood-vessels": build_blood_vessels,
    "lungs": build_lungs,
    "thymus": build_thymus,
    "liver": build_liver,
    "spleen": build_spleen,
    "pancreas": build_pancreas,
    "small-intestine": build_small_intestine,
    "large-intestine": build_large_intestine,
    "kidneys": build_kidneys,
    "ureters": build_ureters,
    "bladder": build_bladder,
    "uterus": build_uterus,
    "ovaries": build_ovaries,
    "fallopian-tubes": build_fallopian_tubes,
    "pelvis": build_pelvis,
}


# ---------------------------------------------------------------------------
# Compact glTF 2.0 GLB writer (POSITION + uint16/uint32 indices, no normals/UVs)
# ---------------------------------------------------------------------------


def write_glb(parts: list[tuple[str, trimesh.Trimesh]], out_path: Path) -> None:
    """Write a clean, minimal GLB 2.0 file with exact part order and materials."""
    bin_chunks: list[bytes] = []
    bin_offset = 0
    buffer_views: list[dict] = []
    accessors: list[dict] = []
    meshes: list[dict] = []
    nodes: list[dict] = []
    materials: list[dict] = []

    def append_bytes(data: bytes, target: int) -> int:
        nonlocal bin_offset
        pad = (4 - (len(data) % 4)) % 4
        bv_idx = len(buffer_views)
        buffer_views.append(
            {
                "buffer": 0,
                "byteOffset": bin_offset,
                "byteLength": len(data),
                "target": target,
            }
        )
        bin_chunks.append(data)
        if pad:
            bin_chunks.append(b"\x00" * pad)
        bin_offset += len(data) + pad
        return bv_idx

    for idx, (part_id, mesh) in enumerate(parts):
        verts = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
        faces = np.ascontiguousarray(mesh.faces, dtype=np.uint32)
        if len(verts) < 65536:
            indices = faces.astype(np.uint16).ravel()
            idx_comp_type = 5123  # UNSIGNED_SHORT
        else:
            indices = faces.ravel()
            idx_comp_type = 5125  # UNSIGNED_INT

        pos_bv = append_bytes(verts.tobytes(), target=34962)  # ARRAY_BUFFER
        idx_bv = append_bytes(indices.tobytes(), target=34963)  # ELEMENT_ARRAY_BUFFER

        pos_acc = len(accessors)
        accessors.append(
            {
                "bufferView": pos_bv,
                "componentType": 5126,  # FLOAT
                "count": int(len(verts)),
                "type": "VEC3",
                "min": [float(x) for x in verts.min(axis=0)],
                "max": [float(x) for x in verts.max(axis=0)],
            }
        )
        idx_acc = len(accessors)
        accessors.append(
            {
                "bufferView": idx_bv,
                "componentType": idx_comp_type,
                "count": int(len(indices)),
                "type": "SCALAR",
                "min": [int(indices.min())],
                "max": [int(indices.max())],
            }
        )

        mat_cfg = MATERIALS[part_id]
        materials.append(
            {
                "name": part_id,
                "pbrMetallicRoughness": {
                    "baseColorFactor": srgb_to_linear(mat_cfg["hex"], mat_cfg["alpha"]),
                    "roughnessFactor": 0.6,
                    "metallicFactor": 0.0,
                },
                "alphaMode": mat_cfg["alphaMode"],
                "doubleSided": True,
            }
        )

        meshes.append(
            {
                "name": part_id,
                "primitives": [
                    {
                        "attributes": {"POSITION": pos_acc},
                        "indices": idx_acc,
                        "material": idx,
                        "mode": 4,
                    }
                ],
            }
        )
        nodes.append({"name": part_id, "mesh": idx})

    bin_blob = b"".join(bin_chunks)
    gltf = {
        "asset": {"version": "2.0", "generator": "BioEZ female-body work/build.py"},
        "scene": 0,
        "scenes": [{"name": "female-body", "nodes": list(range(len(nodes)))}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "accessors": accessors,
        "bufferViews": buffer_views,
        "buffers": [{"byteLength": len(bin_blob)}],
    }

    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_pad = (4 - (len(json_bytes) % 4)) % 4
    json_bytes += b" " * json_pad

    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    header = struct.pack("<4sII", b"glTF", 2, total_length)
    json_chunk = struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
    bin_chunk = struct.pack("<II", len(bin_blob), 0x004E4942) + bin_blob

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(header + json_chunk + bin_chunk)


def main() -> None:
    built: list[tuple[str, trimesh.Trimesh]] = []
    total_tris = 0
    total_verts = 0

    for part_id in PART_ORDER:
        mesh = BUILDERS[part_id]()
        n_v = len(mesh.vertices)
        n_f = len(mesh.faces)
        total_verts += n_v
        total_tris += n_f
        print(f"  {part_id:16s}  verts={n_v:6d}  tris={n_f:6d}")
        built.append((part_id, mesh))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_glb(built, OUT_GLB)
    OUT_JSON.write_text(json.dumps(METADATA, indent=1) + "\n", encoding="utf-8")

    size_mb = OUT_GLB.stat().st_size / 1e6
    print(f"TOTAL: verts={total_verts}, tris={total_tris}, size={size_mb:.2f} MB")


if __name__ == "__main__":
    main()
