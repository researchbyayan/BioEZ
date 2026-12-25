"""Build the simplified BioEZ human breast model and metadata from HuBMAP HRA GLB.

Data: HuBMAP CCF 3D Reference Object Library, CC BY 4.0 (the VH_F_*.glb files of v1.2 from
https://github.com/hubmapconsortium/ccf-releases/tree/main/v1.2/models, and the mammary glands v1.1 from
https://cdn.humanatlas.io/digital-objects/ref-organ/mammary-gland-female-left/ and -right/). Usage:
  .venv/bin/python scripts/build-breast-model.py <folder with all these .glb files>
Needs trimesh and fast-simplification (development only).
"""

from __future__ import annotations

import json
import re
import struct
import sys
from dataclasses import dataclass
from pathlib import Path

import fast_simplification
import numpy as np
import trimesh

SOURCE_DIR = Path(sys.argv[1])
SOURCE_FILE = "3d-vh-f-mammary-gland-l.glb"
OUT_DIR = Path(__file__).resolve().parents[1] / "frontend" / "src" / "diagrams" / "models"
OUT_GLB = OUT_DIR / "organ-breast.glb"
OUT_JSON = OUT_DIR / "organ-breast.json"

MAX_TOTAL_TRIS = 220_000
SAFE_TOTAL_TRIS = 210_000
MAX_GLB_BYTES = 5_000_000

PART_ORDER = [
    "fat",
    "mammary-lobes",
    "lactiferous-ducts",
    "lactiferous-sinuses",
    "suspensory-ligaments",
    "areola",
    "nipple",
    "areolar-tubercles",
]


def srgb_to_linear(hex_color: str, alpha: float = 1.0) -> list[float]:
    """Convert an sRGB hex colour (e.g. '#d63a42') to linear RGBA for glTF 2.0."""
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return [round(lin[0], 5), round(lin[1], 5), round(lin[2], 5), round(float(alpha), 4)]


# Tissue-like palette with clear visual separation between neighbouring structures.
# Fat is warm translucent yellow (0.28 opacity) so internal breast anatomy stays visible.
MATERIALS: dict[str, dict] = {
    "fat":                  {"hex": "#ffd56b", "alpha": 0.28, "alphaMode": "BLEND"},
    "mammary-lobes":        {"hex": "#d67e91", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "lactiferous-ducts":    {"hex": "#ebe0c4", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "lactiferous-sinuses":  {"hex": "#d4733b", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "suspensory-ligaments": {"hex": "#9eb0bf", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "areola":               {"hex": "#b57467", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "nipple":               {"hex": "#8f5349", "alpha": 1.0, "alphaMode": "OPAQUE"},
    "areolar-tubercles":    {"hex": "#d49b8a", "alpha": 1.0, "alphaMode": "OPAQUE"},
}

METADATA = {
    "title": "Human breast",
    "credit": (
        "HuBMAP Human Reference Atlas (CCF 3D Reference Object Library), "
        "CC BY 4.0. Simplified for BioEZ."
    ),
    "parts": [
        {
            "id": "fat",
            "label": "Fatty tissue",
            "info": (
                "Soft adipose tissue that cushions the mammary gland and "
                "gives the breast its shape."
            ),
        },
        {
            "id": "mammary-lobes",
            "label": "Mammary lobes",
            "info": (
                "Clusters of milk-producing glands arranged around the breast "
                "and separated by fibrous and fatty tissue."
            ),
        },
        {
            "id": "lactiferous-ducts",
            "label": "Lactiferous ducts",
            "info": (
                "Branching tubes that carry milk from the mammary lobes "
                "towards the nipple."
            ),
        },
        {
            "id": "lactiferous-sinuses",
            "label": "Lactiferous sinuses",
            "info": (
                "Widened sections of the lactiferous ducts just behind the "
                "areola where milk collects before leaving through the nipple."
            ),
        },
        {
            "id": "suspensory-ligaments",
            "label": "Suspensory ligaments",
            "info": (
                "Bands of fibrous connective tissue that anchor the mammary "
                "gland to the skin and underlying chest wall to support the breast."
            ),
        },
        {
            "id": "areola",
            "label": "Areola",
            "info": (
                "Ring of darker pigmented skin surrounding the nipple that "
                "contains oil-producing glands to protect the surface."
            ),
        },
        {
            "id": "nipple",
            "label": "Nipple",
            "info": (
                "Raised tip at the centre of the areola where the lactiferous "
                "ducts open to release milk during breastfeeding."
            ),
        },
        {
            "id": "areolar-tubercles",
            "label": "Areolar tubercles",
            "info": (
                "Small bumps on the areola containing glands that secrete an "
                "oily fluid to lubricate and protect the skin."
            ),
        },
    ],
}


@dataclass(frozen=True)
class PartConfig:
    """Per-part subdivision, smoothing, fragment filtering and triangle budget."""

    target_faces: int
    subdivide_2_below: int
    subdivide_1_below: int
    max_subdivide_faces: int
    smooth_iters: int
    smooth_lamb: float
    smooth_mu: float
    min_faces: int
    min_area: float


# Per-part caps sum to 207,000 triangles (safely under 220,000 tris and 5 MB).
PART_CONFIGS: dict[str, PartConfig] = {
    "fat": PartConfig(
        target_faces=32_000,
        subdivide_2_below=4_000,
        subdivide_1_below=18_000,
        max_subdivide_faces=128_000,
        smooth_iters=3,
        smooth_lamb=0.45,
        smooth_mu=-0.47,
        min_faces=20,
        min_area=1e-6,
    ),
    "mammary-lobes": PartConfig(
        target_faces=65_000,
        subdivide_2_below=350,
        subdivide_1_below=1_800,
        max_subdivide_faces=160_000,
        smooth_iters=3,
        smooth_lamb=0.40,
        smooth_mu=-0.42,
        min_faces=12,
        min_area=1e-8,
    ),
    "lactiferous-ducts": PartConfig(
        target_faces=28_000,
        subdivide_2_below=0,
        subdivide_1_below=2_000,
        max_subdivide_faces=84_000,
        smooth_iters=2,
        smooth_lamb=0.30,
        smooth_mu=-0.31,
        min_faces=8,
        min_area=1e-8,
    ),
    "lactiferous-sinuses": PartConfig(
        target_faces=18_000,
        subdivide_2_below=150,
        subdivide_1_below=600,
        max_subdivide_faces=54_000,
        smooth_iters=2,
        smooth_lamb=0.30,
        smooth_mu=-0.31,
        min_faces=8,
        min_area=1e-8,
    ),
    "suspensory-ligaments": PartConfig(
        target_faces=30_000,
        subdivide_2_below=0,
        subdivide_1_below=1_500,
        max_subdivide_faces=90_000,
        smooth_iters=2,
        smooth_lamb=0.28,
        smooth_mu=-0.29,
        min_faces=8,
        min_area=1e-8,
    ),
    "areola": PartConfig(
        target_faces=12_000,
        subdivide_2_below=1_200,
        subdivide_1_below=6_000,
        max_subdivide_faces=48_000,
        smooth_iters=3,
        smooth_lamb=0.45,
        smooth_mu=-0.47,
        min_faces=12,
        min_area=1e-8,
    ),
    "nipple": PartConfig(
        target_faces=10_000,
        subdivide_2_below=1_000,
        subdivide_1_below=5_000,
        max_subdivide_faces=40_000,
        smooth_iters=3,
        smooth_lamb=0.45,
        smooth_mu=-0.47,
        min_faces=12,
        min_area=1e-8,
    ),
    "areolar-tubercles": PartConfig(
        target_faces=12_000,
        subdivide_2_below=150,
        subdivide_1_below=600,
        max_subdivide_faces=48_000,
        smooth_iters=3,
        smooth_lamb=0.45,
        smooth_mu=-0.47,
        min_faces=4,
        min_area=1e-9,
    ),
}


# ---------------------------------------------------------------------------
# Source node-name matching
# ---------------------------------------------------------------------------


def match_part_id(name: str) -> str | None:
    """Map a source GLB node or geometry name to one of the 8 breast part IDs.

    Checks areolar tubercles before areola so tubercles are never merged into areola.
    """
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    norm = re.sub(r"[^a-z0-9]+", "_", spaced.lower()).strip("_")
    tokens = set(norm.split("_"))

    if "tuberc" in norm or "montgomery" in norm:
        return "areolar-tubercles"
    if "areola" in norm:
        return "areola"
    if "nipple" in norm or "papilla" in norm:
        return "nipple"
    if "sinus" in norm:
        return "lactiferous-sinuses"
    if "duct" in norm:
        return "lactiferous-ducts"
    if "ligament" in norm or "cooper" in norm:
        return "suspensory-ligaments"
    if "lobe" in norm or "lobule" in norm or "glandular" in norm:
        return "mammary-lobes"
    if (
        "fat" in tokens
        or re.search(r"(?:^|_)fat(?:_?[lr])?(?:_|\d|$)", norm) is not None
        or "adipose" in norm
        or "subcutaneous" in norm
    ):
        return "fat"
    return None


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
    if len(m.faces) > 0:
        keep_u = m.unique_faces()
        if not np.all(keep_u):
            m.update_faces(keep_u)
    if len(m.faces) > 0:
        m.remove_unreferenced_vertices()
    return m


def load_submeshes(filename: str) -> dict[str, trimesh.Trimesh]:
    """Load all geometry nodes from a source GLB with world transforms applied."""
    scene = trimesh.load(SOURCE_DIR / filename, force="scene")
    out: dict[str, trimesh.Trimesh] = {}
    for node_name in scene.graph.nodes_geometry:
        matrix, geom_name = scene.graph[node_name]
        geom = scene.geometry[geom_name]
        if not hasattr(geom, "faces") or len(geom.faces) == 0:
            continue
        m = trimesh.Trimesh(
            vertices=np.asarray(geom.vertices, dtype=np.float64).copy(),
            faces=np.asarray(geom.faces, dtype=np.int64).copy(),
            process=False,
        )
        m.apply_transform(matrix)
        m = clean_mesh(m)
        if len(m.faces) == 0:
            continue
        key = node_name
        if (
            match_part_id(node_name) is None
            and isinstance(geom_name, str)
            and match_part_id(geom_name) is not None
        ):
            key = f"{node_name}__{geom_name}"
        out[key] = m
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


def extract_submesh(
    mesh: trimesh.Trimesh,
    face_indices: list[int] | np.ndarray,
) -> trimesh.Trimesh:
    """Extract a subset of faces into a standalone Trimesh with compacted vertices."""
    idx = np.asarray(face_indices, dtype=np.int64)
    sub_faces = np.asarray(mesh.faces, dtype=np.int64)[idx]
    uniq_v, inv = np.unique(sub_faces, return_inverse=True)
    new_verts = np.asarray(mesh.vertices, dtype=np.float64)[uniq_v]
    new_faces = inv.reshape(-1, 3)
    return trimesh.Trimesh(vertices=new_verts, faces=new_faces, process=False)


def keep_largest_area_component(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Keep only the single largest-area connected component."""
    groups = connected_face_groups(mesh)
    if len(groups) <= 1:
        return mesh
    areas = mesh.area_faces
    best = max(groups, key=lambda idxs: float(areas[idxs].sum()))
    return clean_mesh(extract_submesh(mesh, best))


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
    return clean_mesh(extract_submesh(mesh, kept_faces))


def concat_meshes(meshes: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    """Concatenate meshes and merge shared vertices."""
    non_empty = [m for m in meshes if len(m.faces) > 0 and len(m.vertices) > 0]
    if not non_empty:
        return trimesh.Trimesh(
            vertices=np.zeros((0, 3), dtype=np.float64),
            faces=np.zeros((0, 3), dtype=np.int64),
            process=False,
        )
    if len(non_empty) == 1:
        return clean_mesh(non_empty[0])
    verts = []
    faces = []
    offset = 0
    for m in non_empty:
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
# Topology checks, winding repair, hole filling, subdivision & Taubin smoothing
# ---------------------------------------------------------------------------


def count_boundary_edges(mesh: trimesh.Trimesh) -> int:
    """Return the number of undirected edges shared by only 1 face."""
    if len(mesh.faces) == 0:
        return 0
    faces = np.asarray(mesh.faces, dtype=np.int64)
    edges = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    undirected = np.sort(edges, axis=1)
    n_verts = np.int64(len(mesh.vertices))
    keys = undirected[:, 0] * n_verts + undirected[:, 1]
    _, counts = np.unique(keys, return_counts=True)
    return int(np.sum(counts == 1))


def is_consistent_winding(mesh: trimesh.Trimesh) -> bool:
    """Return True if no directed half-edge is shared by two faces in the same direction."""
    if len(mesh.faces) == 0:
        return True
    faces = np.asarray(mesh.faces, dtype=np.int64)
    directed = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    n_verts = np.int64(len(mesh.vertices))
    dir_keys = directed[:, 0] * n_verts + directed[:, 1]
    return len(np.unique(dir_keys)) == len(dir_keys)


def is_closed_manifold(mesh: trimesh.Trimesh) -> bool:
    """Return True if every undirected edge belongs to exactly 2 consistently wound faces."""
    if len(mesh.faces) < 4 or len(mesh.vertices) < 4:
        return False
    faces = np.asarray(mesh.faces, dtype=np.int64)
    directed = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    undirected = np.sort(directed, axis=1)
    n_verts = np.int64(len(mesh.vertices))
    keys = undirected[:, 0] * n_verts + undirected[:, 1]
    _, counts = np.unique(keys, return_counts=True)
    if not np.all(counts == 2):
        return False
    dir_keys = directed[:, 0] * n_verts + directed[:, 1]
    return len(np.unique(dir_keys)) == len(dir_keys)


def signed_volume(mesh: trimesh.Trimesh) -> float:
    """Compute signed volume of a closed mesh (positive means outward-facing normals)."""
    if len(mesh.faces) == 0:
        return 0.0
    v = np.asarray(mesh.vertices, dtype=np.float64)
    v = v - v.mean(axis=0)
    tris = v[mesh.faces]
    cross = np.cross(tris[:, 1], tris[:, 2])
    return float(np.einsum("ij,ij->", tris[:, 0], cross) / 6.0)


def fix_component_winding(comp: trimesh.Trimesh) -> trimesh.Trimesh:
    """Ensure consistent face winding on one connected component, outward if closed."""
    if len(comp.faces) == 0:
        return comp

    faces = np.asarray(comp.faces, dtype=np.int64).copy()
    if not is_consistent_winding(comp):
        edge_map: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
        for fi, (a, b, c) in enumerate(faces.tolist()):
            for u, v in ((a, b), (b, c), (c, a)):
                key = (u, v) if u < v else (v, u)
                edge_map.setdefault(key, []).append((fi, u, v))

        adj: list[list[tuple[int, bool]]] = [[] for _ in range(len(faces))]
        for entries in edge_map.values():
            if len(entries) == 2:
                (f1, u1, v1), (f2, u2, v2) = entries
                need_flip = (u1 == u2) and (v1 == v2)
                adj[f1].append((f2, need_flip))
                adj[f2].append((f1, need_flip))

        visited = [False] * len(faces)
        flipped = [False] * len(faces)
        for start in range(len(faces)):
            if visited[start]:
                continue
            visited[start] = True
            stack = [start]
            while stack:
                cur = stack.pop()
                cur_flip = flipped[cur]
                for nxt, need_flip in adj[cur]:
                    if not visited[nxt]:
                        visited[nxt] = True
                        flipped[nxt] = (not cur_flip) if need_flip else cur_flip
                        stack.append(nxt)

        flip_mask = np.asarray(flipped, dtype=bool)
        if np.any(flip_mask):
            faces[flip_mask] = faces[flip_mask][:, [0, 2, 1]]

    out = trimesh.Trimesh(
        vertices=np.asarray(comp.vertices, dtype=np.float64).copy(),
        faces=faces,
        process=False,
    )
    if count_boundary_edges(out) == 0 and signed_volume(out) < 0.0:
        faces = faces[:, [0, 2, 1]]
        out = trimesh.Trimesh(
            vertices=np.asarray(comp.vertices, dtype=np.float64).copy(),
            faces=faces,
            process=False,
        )
    return out


def repair_small_holes(
    comp: trimesh.Trimesh,
    force_if_was_closed: bool = False,
) -> trimesh.Trimesh:
    """Seal tiny accidental holes without webbing over intentionally open surfaces."""
    n_bound = count_boundary_edges(comp)
    if n_bound == 0 or len(comp.faces) == 0:
        return comp

    max_pinhole_edges = max(24, int(0.03 * len(comp.faces)))
    if not force_if_was_closed and n_bound > max_pinhole_edges:
        return comp

    orig_area = float(comp.area)
    candidate = trimesh.Trimesh(
        vertices=np.asarray(comp.vertices, dtype=np.float64).copy(),
        faces=np.asarray(comp.faces, dtype=np.int64).copy(),
        process=False,
    )
    try:
        trimesh.repair.fill_holes(candidate)
    except Exception:
        return comp

    candidate = clean_mesh(candidate)
    if len(candidate.faces) == 0:
        return comp
    new_bound = count_boundary_edges(candidate)
    new_area = float(candidate.area)
    if new_bound < n_bound and (orig_area <= 0.0 or new_area <= orig_area * 1.15):
        return fix_component_winding(candidate)
    return comp


def repair_mesh_components(
    mesh: trimesh.Trimesh,
    force_fill: bool = False,
) -> trimesh.Trimesh:
    """Fix winding and repair small holes on each connected component."""
    groups = connected_face_groups(mesh)
    if not groups:
        return mesh
    repaired = []
    for g in groups:
        comp = extract_submesh(mesh, g)
        comp = fix_component_winding(comp)
        comp = repair_small_holes(comp, force_if_was_closed=force_fill)
        repaired.append(comp)
    return concat_meshes(repaired)


def taubin_smooth(
    mesh: trimesh.Trimesh,
    iterations: int = 3,
    lamb: float = 0.45,
    mu: float = -0.47,
    pin_boundary: bool = True,
) -> trimesh.Trimesh:
    """Apply shrinkage-free Taubin smoothing using pure NumPy."""
    if iterations <= 0 or len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        return mesh

    verts = np.asarray(mesh.vertices, dtype=np.float64).copy()
    faces = np.asarray(mesh.faces, dtype=np.int64)
    n_verts = len(verts)

    raw_edges = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    undirected = np.sort(raw_edges, axis=1)
    keys = undirected[:, 0] * np.int64(n_verts) + undirected[:, 1]
    _, first_idx, counts = np.unique(keys, return_index=True, return_counts=True)
    uniq_edges = undirected[first_idx]

    pinned = np.zeros(n_verts, dtype=bool)
    if pin_boundary:
        b_edges = uniq_edges[counts == 1]
        if len(b_edges) > 0:
            pinned[b_edges[:, 0]] = True
            pinned[b_edges[:, 1]] = True

    u = uniq_edges[:, 0]
    v = uniq_edges[:, 1]
    src = np.concatenate((u, v))
    dst = np.concatenate((v, u))

    deg = np.bincount(src, minlength=n_verts).astype(np.float64)
    valid = (deg > 0) & (~pinned)
    inv_deg = np.zeros(n_verts, dtype=np.float64)
    inv_deg[valid] = 1.0 / deg[valid]

    def laplacian_step(pts: np.ndarray, factor: float) -> np.ndarray:
        neighbors = pts[dst]
        avg_x = np.bincount(src, weights=neighbors[:, 0], minlength=n_verts) * inv_deg
        avg_y = np.bincount(src, weights=neighbors[:, 1], minlength=n_verts) * inv_deg
        avg_z = np.bincount(src, weights=neighbors[:, 2], minlength=n_verts) * inv_deg
        avg = np.column_stack((avg_x, avg_y, avg_z))
        out = pts.copy()
        out[valid] = pts[valid] + factor * (avg[valid] - pts[valid])
        return out

    for _ in range(iterations):
        verts = laplacian_step(verts, lamb)
        verts = laplacian_step(verts, mu)

    return trimesh.Trimesh(vertices=verts, faces=faces.copy(), process=False)


def subdivide_component(
    comp: trimesh.Trimesh,
    iterations: int,
    cfg: PartConfig,
) -> tuple[trimesh.Trimesh, bool]:
    """Subdivide one component smoothly; returns (mesh, used_loop)."""
    if iterations <= 0 or len(comp.faces) == 0:
        return comp, False

    if is_closed_manifold(comp):
        try:
            v, f = trimesh.remesh.subdivide_loop(
                np.asarray(comp.vertices, dtype=np.float64),
                np.asarray(comp.faces, dtype=np.int64),
                iterations=iterations,
            )
            if len(f) > 0 and np.all(np.isfinite(v)):
                out = clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False))
                if len(out.faces) > 0 and is_closed_manifold(out):
                    return fix_component_winding(out), True
        except Exception:
            pass

    # Fallback for non-watertight or non-manifold components: midpoint subdivide + Taubin.
    v = np.asarray(comp.vertices, dtype=np.float64)
    f = np.asarray(comp.faces, dtype=np.int64)
    for _ in range(iterations):
        v, f = trimesh.remesh.subdivide(v, f)
    out = clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False))
    out = taubin_smooth(
        out,
        iterations=max(cfg.smooth_iters, 3 * iterations),
        lamb=cfg.smooth_lamb,
        mu=cfg.smooth_mu,
        pin_boundary=True,
    )
    return fix_component_winding(out), False


def simplify_preserving_watertight(
    mesh: trimesh.Trimesh,
    target_faces: int,
) -> trimesh.Trimesh:
    """Simplify mesh toward target_faces while avoiding new open boundary edges."""
    mesh = clean_mesh(mesh)
    if len(mesh.faces) <= target_faces:
        return mesh

    pre_bound = count_boundary_edges(mesh)
    out = simplify_mesh(mesh, target_faces=target_faces, agg=5)
    if len(out.faces) > int(target_faces * 1.05):
        out = simplify_mesh(mesh, target_faces=target_faces, agg=7)

    out_bound = count_boundary_edges(out)
    if out_bound > pre_bound:
        force_fill = pre_bound == 0
        repaired = repair_mesh_components(out, force_fill=force_fill)
        rep_bound = count_boundary_edges(repaired)
        if rep_bound <= pre_bound:
            return repaired
        conservative = simplify_mesh(mesh, target_faces=target_faces, agg=3)
        conservative = repair_mesh_components(conservative, force_fill=force_fill)
        cons_bound = count_boundary_edges(conservative)
        if (
            len(conservative.faces) <= int(target_faces * 1.15)
            and cons_bound < rep_bound
        ):
            return conservative
        return repaired

    return out


# ---------------------------------------------------------------------------
# Per-part processing and total-budget safety guard
# ---------------------------------------------------------------------------


def process_part(raw_mesh: trimesh.Trimesh, cfg: PartConfig) -> trimesh.Trimesh:
    """Clean, repair, smoothly subdivide if coarse, simplify if dense, and polish."""
    mesh = clean_mesh(raw_mesh)
    mesh = drop_loose_fragments(mesh, min_faces=cfg.min_faces, min_area=cfg.min_area)

    groups = connected_face_groups(mesh)
    components: list[trimesh.Trimesh] = []
    closed_flags: list[bool] = []
    for g in groups:
        comp = extract_submesh(mesh, g)
        comp = fix_component_winding(comp)
        comp = repair_small_holes(comp, force_if_was_closed=False)
        components.append(comp)
        closed_flags.append(is_closed_manifold(comp))

    # Plan per-component subdivision iterations while respecting max_subdivide_faces.
    desired_iters: list[int] = []
    for comp in components:
        nf = len(comp.faces)
        if cfg.subdivide_2_below > 0 and nf < cfg.subdivide_2_below:
            desired_iters.append(2)
        elif cfg.subdivide_1_below > 0 and nf < cfg.subdivide_1_below:
            desired_iters.append(1)
        else:
            desired_iters.append(0)

    def projected_subdivided_faces(iters_list: list[int]) -> int:
        return sum(
            len(c.faces) * (4 ** it)
            for c, it in zip(components, iters_list)
            if it > 0
        )

    if projected_subdivided_faces(desired_iters) > cfg.max_subdivide_faces:
        desired_iters = [min(it, 1) for it in desired_iters]
    if projected_subdivided_faces(desired_iters) > cfg.max_subdivide_faces:
        desired_iters = [0 for _ in desired_iters]

    subdivided: list[trimesh.Trimesh] = []
    all_loop_subdivided = len(components) > 0
    for comp, iters in zip(components, desired_iters):
        if iters > 0:
            sub_comp, used_loop = subdivide_component(comp, iters, cfg)
            subdivided.append(sub_comp)
            all_loop_subdivided = all_loop_subdivided and used_loop
        else:
            subdivided.append(comp)
            all_loop_subdivided = False

    merged = concat_meshes(subdivided)
    all_closed = len(closed_flags) > 0 and all(closed_flags)

    did_simplify = len(merged.faces) > cfg.target_faces
    if did_simplify:
        merged = simplify_preserving_watertight(
            merged,
            target_faces=cfg.target_faces,
        )

    # Polish with light shrinkage-free Taubin smoothing unless already a pure Loop surface.
    if did_simplify or not all_loop_subdivided:
        merged = taubin_smooth(
            merged,
            iterations=cfg.smooth_iters,
            lamb=cfg.smooth_lamb,
            mu=cfg.smooth_mu,
            pin_boundary=True,
        )

    merged = clean_mesh(merged)
    merged = drop_loose_fragments(merged, min_faces=cfg.min_faces, min_area=cfg.min_area)
    merged = repair_mesh_components(merged, force_fill=all_closed)
    return merged


# ---------------------------------------------------------------------------
# Dedicated fat outer-shell rebuild: voxel volume resampling + Kuhn Marching Tetrahedra
# ---------------------------------------------------------------------------


# 6 Kuhn tetrahedra partitioning the unit cube along the (000)->(111) diagonal.
# Corner encoding: c = dx + 2*dy + 4*dz, so:
#   0:(0,0,0), 1:(1,0,0), 2:(0,1,0), 3:(1,1,0),
#   4:(0,0,1), 5:(1,0,1), 6:(0,1,1), 7:(1,1,1).
# Every tetrahedron (v0, v1, v2, v3) has det([v1-v0, v2-v0, v3-v0]) == +1 > 0,
# and all shared cube faces use identical diagonals across neighboring cubes.
_KUHN_TETS = np.array(
    [
        [0, 1, 3, 7],
        [0, 3, 2, 7],
        [0, 2, 6, 7],
        [0, 6, 4, 7],
        [0, 4, 5, 7],
        [0, 5, 1, 7],
    ],
    dtype=np.int64,
)

# Marching Tetrahedra lookup table for positively oriented tet (v0, v1, v2, v3)
# where inside := (phi > iso) and bit k corresponds to vertex k.
# Every emitted triangle is wound with outward normal (from inside toward outside).
_TET_TRI_TABLE: dict[
    int, tuple[tuple[tuple[int, int], tuple[int, int], tuple[int, int]], ...]
] = {
    1:  (((0, 1), (0, 2), (0, 3)),),
    2:  (((0, 1), (1, 3), (1, 2)),),
    3:  (((0, 2), (0, 3), (1, 3)), ((0, 2), (1, 3), (1, 2))),
    4:  (((0, 2), (1, 2), (2, 3)),),
    5:  (((0, 1), (1, 2), (2, 3)), ((0, 1), (2, 3), (0, 3))),
    6:  (((0, 1), (1, 3), (2, 3)), ((0, 1), (2, 3), (0, 2))),
    7:  (((0, 3), (1, 3), (2, 3)),),
    8:  (((0, 3), (2, 3), (1, 3)),),
    9:  (((0, 1), (2, 3), (1, 3)), ((0, 1), (0, 2), (2, 3))),
    10: (((0, 1), (2, 3), (1, 2)), ((0, 1), (0, 3), (2, 3))),
    11: (((0, 2), (2, 3), (1, 2)),),
    12: (((0, 2), (1, 3), (0, 3)), ((0, 2), (1, 2), (1, 3))),
    13: (((0, 1), (1, 2), (1, 3)),),
    14: (((0, 1), (0, 3), (0, 2)),),
}


def _barycentric_grid(n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return barycentric weights (u, v, w) for an n-subdivided triangle."""
    idx = np.arange(n + 1, dtype=np.int64)
    aa, bb = np.meshgrid(idx, idx, indexing="ij")
    mask = (aa + bb) <= n
    inv_n = 1.0 / float(n)
    u = aa[mask].astype(np.float64) * inv_n
    v = bb[mask].astype(np.float64) * inv_n
    w = 1.0 - u - v
    return u, v, w


def _rasterize_triangles_to_grid(
    verts: np.ndarray,
    faces: np.ndarray,
    origin: np.ndarray,
    h: float,
    shape: tuple[int, int, int],
) -> np.ndarray:
    """Densely rasterize all mesh triangles into a 3D boolean voxel occupancy grid."""
    nx, ny, nz = shape
    occ = np.zeros(shape, dtype=bool)
    if len(faces) == 0 or len(verts) == 0:
        return occ

    p0 = verts[faces[:, 0]]
    p1 = verts[faces[:, 1]]
    p2 = verts[faces[:, 2]]

    l0 = np.linalg.norm(p1 - p0, axis=1)
    l1 = np.linalg.norm(p2 - p1, axis=1)
    l2 = np.linalg.norm(p0 - p2, axis=1)
    max_e = np.maximum(np.maximum(l0, l1), l2)

    # Sample spacing <= 0.45 * h guarantees sub-half-voxel coverage on every triangle.
    n_req = np.maximum(np.ceil(max_e / (0.45 * h)).astype(np.int64), 1)
    inv_h = 1.0 / h

    def mark_batch(tri_ids: np.ndarray, n: int) -> None:
        u, v, w = _barycentric_grid(n)
        k_pts = len(u)
        u3 = u[None, :, None]
        v3 = v[None, :, None]
        w3 = w[None, :, None]
        batch_tris = max(1, 500_000 // k_pts)
        for start in range(0, len(tri_ids), batch_tris):
            chunk = tri_ids[start : start + batch_tris]
            pts = (
                w3 * p0[chunk, None, :]
                + u3 * p1[chunk, None, :]
                + v3 * p2[chunk, None, :]
            ).reshape(-1, 3)
            ijk = np.rint((pts - origin) * inv_h).astype(np.int64)
            np.clip(ijk[:, 0], 0, nx - 1, out=ijk[:, 0])
            np.clip(ijk[:, 1], 0, ny - 1, out=ijk[:, 1])
            np.clip(ijk[:, 2], 0, nz - 1, out=ijk[:, 2])
            occ[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = True

    tiers = (1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48, 64)
    prev = 0
    for t in tiers:
        sel = np.flatnonzero((n_req > prev) & (n_req <= t))
        prev = t
        if len(sel) > 0:
            mark_batch(sel, t)

    giant = np.flatnonzero(n_req > tiers[-1])
    for fi in giant.tolist():
        n = min(int(n_req[fi]), 256)
        mark_batch(np.array([fi], dtype=np.int64), n)

    return occ


def _cap_open_loops_for_raster(
    verts: np.ndarray,
    faces: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Fan each connected open boundary component to its centroid for barrier rasterization."""
    if len(faces) == 0 or len(verts) == 0:
        return verts, faces

    all_e = np.vstack((faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]))
    undir = np.sort(all_e, axis=1)
    n_verts = np.int64(len(verts))
    keys = undir[:, 0] * n_verts + undir[:, 1]
    _, first_idx, counts = np.unique(keys, return_index=True, return_counts=True)
    b_edges = all_e[first_idx[counts == 1]]
    if len(b_edges) == 0:
        return verts, faces

    b_verts = np.unique(b_edges)
    parent = {int(v): int(v) for v in b_verts.tolist()}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for u, v in b_edges.tolist():
        ru, rv = find(u), find(v)
        if ru != rv:
            parent[rv] = ru

    comp_edges: dict[int, list[tuple[int, int]]] = {}
    comp_verts: dict[int, set[int]] = {}
    for u, v in b_edges.tolist():
        r = find(u)
        comp_edges.setdefault(r, []).append((u, v))
        vset = comp_verts.setdefault(r, set())
        vset.add(u)
        vset.add(v)

    extra_verts: list[np.ndarray] = []
    cap_faces: list[tuple[int, int, int]] = []
    base_vid = len(verts)
    for r, elist in comp_edges.items():
        if len(elist) < 3:
            continue
        c_vid = base_vid + len(extra_verts)
        c_pt = verts[sorted(comp_verts[r])].mean(axis=0)
        extra_verts.append(c_pt)
        for u, v in elist:
            cap_faces.append((v, u, c_vid))

    if not cap_faces:
        return verts, faces

    new_verts = np.vstack((verts, np.asarray(extra_verts, dtype=np.float64)))
    new_faces = np.vstack((faces, np.asarray(cap_faces, dtype=np.int64)))
    return new_verts, new_faces


def _dilate3d_box(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """Separable 3x3x3 (Chebyshev) 3D binary dilation using pure NumPy."""
    out = mask.copy()
    for _ in range(steps):
        tmp = out.copy()
        tmp[1:, :, :] |= out[:-1, :, :]
        tmp[:-1, :, :] |= out[1:, :, :]
        out = tmp

        tmp = out.copy()
        tmp[:, 1:, :] |= out[:, :-1, :]
        tmp[:, :-1, :] |= out[:, 1:, :]
        out = tmp

        tmp = out.copy()
        tmp[:, :, 1:] |= out[:, :, :-1]
        tmp[:, :, :-1] |= out[:, :, 1:]
        out = tmp
    return out


def _erode3d_box(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """Separable 3x3x3 (Chebyshev) 3D binary erosion using pure NumPy."""
    return ~_dilate3d_box(~mask, steps=steps)


def _dilate3d_6(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """6-connected (von Neumann) 3D binary dilation using pure NumPy."""
    out = mask.copy()
    for _ in range(steps):
        nxt = out.copy()
        nxt[1:, :, :] |= out[:-1, :, :]
        nxt[:-1, :, :] |= out[1:, :, :]
        nxt[:, 1:, :] |= out[:, :-1, :]
        nxt[:, :-1, :] |= out[:, 1:, :]
        nxt[:, :, 1:] |= out[:, :, :-1]
        nxt[:, :, :-1] |= out[:, :, 1:]
        out = nxt
    return out


def _erode3d_6(mask: np.ndarray, steps: int = 1) -> np.ndarray:
    """6-connected (von Neumann) 3D binary erosion using pure NumPy."""
    return ~_dilate3d_6(~mask, steps=steps)


def _exterior_flood_fill(barrier: np.ndarray) -> np.ndarray:
    """6-connected exterior flood-fill seeded from all 6 outer faces of a 3D grid."""
    free = ~barrier
    ext = np.zeros_like(barrier, dtype=bool)
    ext[0, :, :] = True
    ext[-1, :, :] = True
    ext[:, 0, :] = True
    ext[:, -1, :] = True
    ext[:, :, 0] = True
    ext[:, :, -1] = True
    ext &= free

    while True:
        nxt = ext.copy()
        nxt[1:, :, :] |= ext[:-1, :, :]
        nxt[:-1, :, :] |= ext[1:, :, :]
        nxt[:, 1:, :] |= ext[:, :-1, :]
        nxt[:, :-1, :] |= ext[:, 1:, :]
        nxt[:, :, 1:] |= ext[:, :, :-1]
        nxt[:, :, :-1] |= ext[:, :, 1:]
        nxt &= free
        if np.array_equal(nxt, ext):
            return ext
        ext = nxt


def _axis_hull_fill(barrier: np.ndarray) -> np.ndarray:
    """Fallback solid fill: voxels bracketed by barrier along all 3 axes (or >= 2)."""
    bx = (np.cumsum(barrier, axis=0) > 0) & (
        np.cumsum(barrier[::-1, :, :], axis=0)[::-1, :, :] > 0
    )
    by = (np.cumsum(barrier, axis=1) > 0) & (
        np.cumsum(barrier[:, ::-1, :], axis=1)[:, ::-1, :] > 0
    )
    bz = (np.cumsum(barrier, axis=2) > 0) & (
        np.cumsum(barrier[:, :, ::-1], axis=2)[:, :, ::-1] > 0
    )
    hull3 = bx & by & bz
    if int(hull3.sum()) > 0:
        return hull3
    return (bx.astype(np.int8) + by.astype(np.int8) + bz.astype(np.int8)) >= 2


def _gaussian_blur_3d(field: np.ndarray, sigma: float) -> np.ndarray:
    """Pure-NumPy separable zero-padded 3D Gaussian blur."""
    if sigma <= 0.0:
        return field.astype(np.float64, copy=True)

    radius = max(1, int(np.ceil(3.0 * sigma)))
    offsets = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (offsets / sigma) ** 2)
    kernel /= kernel.sum()

    # Axis 0
    arr = field.astype(np.float64, copy=False)
    n0 = arr.shape[0]
    out = kernel[radius] * arr
    for d in range(1, radius + 1):
        w = float(kernel[radius + d])
        if d < n0:
            out[d:, :, :] += w * arr[:-d, :, :]
            out[:-d, :, :] += w * arr[d:, :, :]

    # Axis 1
    arr = out
    n1 = arr.shape[1]
    out = kernel[radius] * arr
    for d in range(1, radius + 1):
        w = float(kernel[radius + d])
        if d < n1:
            out[:, d:, :] += w * arr[:, :-d, :]
            out[:, :-d, :] += w * arr[:, d:, :]

    # Axis 2
    arr = out
    n2 = arr.shape[2]
    out = kernel[radius] * arr
    for d in range(1, radius + 1):
        w = float(kernel[radius + d])
        if d < n2:
            out[:, :, d:] += w * arr[:, :, :-d]
            out[:, :, :-d] += w * arr[:, :, d:]

    return out


def _marching_tetrahedra(
    phi: np.ndarray,
    origin: np.ndarray,
    h: float,
    iso: float = 0.5,
) -> trimesh.Trimesh:
    """Extract a closed, consistently wound isosurface via 6-tet Kuhn Marching Tetrahedra."""
    nx, ny, nz = phi.shape
    if nx < 2 or ny < 2 or nz < 2:
        return trimesh.Trimesh(
            vertices=np.zeros((0, 3), dtype=np.float64),
            faces=np.zeros((0, 3), dtype=np.int64),
            process=False,
        )

    inside = phi > iso
    c000 = inside[:-1, :-1, :-1]
    c100 = inside[1:, :-1, :-1]
    c010 = inside[:-1, 1:, :-1]
    c110 = inside[1:, 1:, :-1]
    c001 = inside[:-1, :-1, 1:]
    c101 = inside[1:, :-1, 1:]
    c011 = inside[:-1, 1:, 1:]
    c111 = inside[1:, 1:, 1:]

    any_in = c000 | c100 | c010 | c110 | c001 | c101 | c011 | c111
    all_in = c000 & c100 & c010 & c110 & c001 & c101 & c011 & c111
    ci, cj, ck = np.nonzero(any_in & (~all_in))
    if len(ci) == 0:
        return trimesh.Trimesh(
            vertices=np.zeros((0, 3), dtype=np.float64),
            faces=np.zeros((0, 3), dtype=np.int64),
            process=False,
        )

    s_i = np.int64(ny * nz)
    s_j = np.int64(nz)
    n_grid = np.int64(nx) * s_i
    base = ci.astype(np.int64) * s_i + cj.astype(np.int64) * s_j + ck.astype(np.int64)

    corners = np.empty((len(base), 8), dtype=np.int64)
    corners[:, 0] = base
    corners[:, 1] = base + s_i
    corners[:, 2] = base + s_j
    corners[:, 3] = base + s_i + s_j
    corners[:, 4] = base + 1
    corners[:, 5] = base + s_i + 1
    corners[:, 6] = base + s_j + 1
    corners[:, 7] = base + s_i + s_j + 1

    tets = corners[:, _KUHN_TETS].reshape(-1, 4)
    phi_flat = np.ascontiguousarray(phi, dtype=np.float64).ravel()
    tet_in = phi_flat[tets] > iso
    masks = (
        tet_in[:, 0].astype(np.int32)
        | (tet_in[:, 1].astype(np.int32) << 1)
        | (tet_in[:, 2].astype(np.int32) << 2)
        | (tet_in[:, 3].astype(np.int32) << 3)
    )

    tri_g0_chunks: list[np.ndarray] = []
    tri_g1_chunks: list[np.ndarray] = []
    for m, tri_defs in _TET_TRI_TABLE.items():
        sel = np.flatnonzero(masks == m)
        if len(sel) == 0:
            continue
        sub = tets[sel]
        for (a0, b0), (a1, b1), (a2, b2) in tri_defs:
            u0, v0 = sub[:, a0], sub[:, b0]
            u1, v1 = sub[:, a1], sub[:, b1]
            u2, v2 = sub[:, a2], sub[:, b2]
            g0 = np.column_stack(
                (np.minimum(u0, v0), np.minimum(u1, v1), np.minimum(u2, v2))
            )
            g1 = np.column_stack(
                (np.maximum(u0, v0), np.maximum(u1, v1), np.maximum(u2, v2))
            )
            tri_g0_chunks.append(g0)
            tri_g1_chunks.append(g1)

    if not tri_g0_chunks:
        return trimesh.Trimesh(
            vertices=np.zeros((0, 3), dtype=np.float64),
            faces=np.zeros((0, 3), dtype=np.int64),
            process=False,
        )

    flat_g0 = np.vstack(tri_g0_chunks).ravel()
    flat_g1 = np.vstack(tri_g1_chunks).ravel()
    edge_keys = flat_g0 * n_grid + flat_g1
    _, first_idx, inv = np.unique(edge_keys, return_index=True, return_inverse=True)
    faces = inv.reshape(-1, 3).astype(np.int64)

    ug0 = flat_g0[first_idx]
    ug1 = flat_g1[first_idx]
    val0 = phi_flat[ug0]
    val1 = phi_flat[ug1]
    t = np.clip((iso - val0) / (val1 - val0), 1e-3, 1.0 - 1e-3)

    i0 = ug0 // s_i
    rem0 = ug0 - i0 * s_i
    j0 = rem0 // s_j
    k0 = rem0 - j0 * s_j

    i1 = ug1 // s_i
    rem1 = ug1 - i1 * s_i
    j1 = rem1 // s_j
    k1 = rem1 - j1 * s_j

    p0 = np.column_stack((i0, j0, k0)).astype(np.float64)
    p1 = np.column_stack((i1, j1, k1)).astype(np.float64)
    verts = origin + h * (p0 + t[:, None] * (p1 - p0))

    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def process_fat(raw_mesh: trimesh.Trimesh, cfg: PartConfig) -> trimesh.Trimesh:
    """Rebuild fat as ONE smooth, closed outer shell with zero internal sheets or flaps."""
    mesh = clean_mesh(raw_mesh)
    if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
        return mesh

    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64)
    vmin = verts.min(axis=0)
    vmax = verts.max(axis=0)
    extents = vmax - vmin
    max_extent = float(extents.max())
    if max_extent <= 1e-12:
        return mesh

    # 1. Padded 3D voxel grid (~100 interior voxels along longest axis + 7-voxel margin).
    pad = 7
    h = max_extent / 100.0
    origin = vmin - pad * h
    shape = (
        int(np.ceil(extents[0] / h)) + 2 * pad + 1,
        int(np.ceil(extents[1] / h)) + 2 * pad + 1,
        int(np.ceil(extents[2] / h)) + 2 * pad + 1,
    )

    # 2. Dense vectorized triangle rasterization into occupancy grid.
    occ = _rasterize_triangles_to_grid(verts, faces, origin, h, shape)

    # 3. Seal cracks (dilate 2) -> exterior flood-fill (swallows all internal sheets/flaps!)
    #    -> restore exact outer surface (erode 2).
    barrier = _dilate3d_box(occ, steps=2)
    ext = _exterior_flood_fill(barrier)
    solid_dil = ~ext
    solid = _erode3d_box(solid_dil, steps=2)

    # Safety check: if a large open back hole (> ~7 mm) let flood-fill leak inside,
    # cap open boundary loops for barrier rasterization (and fall back to axis hull if needed).
    bbox_vol = float(extents[0] * extents[1] * extents[2])
    voxel_vol = h ** 3
    solid_vol = float(solid.sum()) * voxel_vol
    if bbox_vol > 0.0 and (
        solid_vol < 0.10 * bbox_vol
        or float(solid_dil.sum()) * voxel_vol < 0.10 * bbox_vol
    ):
        c_verts, c_faces = _cap_open_loops_for_raster(verts, faces)
        occ2 = _rasterize_triangles_to_grid(c_verts, c_faces, origin, h, shape)
        barrier2 = _dilate3d_box(occ2, steps=2)
        ext2 = _exterior_flood_fill(barrier2)
        solid_dil2 = ~ext2
        solid2 = _erode3d_box(solid_dil2, steps=2)
        if int(solid2.sum()) > int(solid.sum()):
            solid = solid2
            solid_vol = float(solid.sum()) * voxel_vol
        if solid_vol < 0.10 * bbox_vol:
            hull_dil = _axis_hull_fill(barrier2)
            hull_solid = _erode3d_box(hull_dil, steps=2)
            if int(hull_solid.sum()) > int(solid.sum()):
                solid = hull_solid

    # Gentle 1-voxel 6-connected opening shaves off any 1-2 voxel thin outward fin/burr
    # while preserving the slender axillary tail (skipped if volume drops > 15%).
    pre_open_count = int(solid.sum())
    if pre_open_count > 0:
        opened = _dilate3d_6(_erode3d_6(solid, steps=1), steps=1)
        if int(opened.sum()) >= int(0.85 * pre_open_count):
            solid = opened

    # 4. Smooth scalar field via separable 3D Gaussian blur (sigma = 1.8 voxels, ~3.2 mm).
    iso = 0.5
    phi = _gaussian_blur_3d(solid, sigma=1.8)
    phi[0, :, :] = 0.0
    phi[-1, :, :] = 0.0
    phi[:, 0, :] = 0.0
    phi[:, -1, :] = 0.0
    phi[:, :, 0] = 0.0
    phi[:, :, -1] = 0.0
    near_iso = np.abs(phi - iso) < 1e-9
    if np.any(near_iso):
        phi[near_iso] = iso + 1e-9

    # 5. Extract closed, watertight 2-manifold outer surface via 6-tet Marching Tetrahedra.
    rebuilt = _marching_tetrahedra(phi, origin=origin, h=h, iso=iso)
    if len(rebuilt.faces) == 0 or len(rebuilt.vertices) == 0:
        return process_part(raw_mesh, cfg)

    mesh = clean_mesh(rebuilt)
    mesh = keep_largest_area_component(mesh)
    mesh = fix_component_winding(mesh)

    # 6. Shrinkage-free Taubin smoothing removes voxel ripple -> glass-smooth outer skin.
    mesh = taubin_smooth(
        mesh,
        iterations=12,
        lamb=0.45,
        mu=-0.47,
        pin_boundary=False,
    )

    # 7. Simplify to cfg.target_faces while preserving closed manifoldness.
    if len(mesh.faces) > cfg.target_faces:
        best_closed: trimesh.Trimesh | None = None
        cand = simplify_preserving_watertight(mesh, target_faces=cfg.target_faces)
        cand = keep_largest_area_component(cand)
        cand = fix_component_winding(cand)
        if is_closed_manifold(cand):
            best_closed = cand
        else:
            for agg_val in (3, 2):
                cons = simplify_mesh(mesh, target_faces=cfg.target_faces, agg=agg_val)
                cons = keep_largest_area_component(cons)
                cons = fix_component_winding(cons)
                if not is_closed_manifold(cons):
                    cons = repair_mesh_components(cons, force_fill=True)
                    cons = keep_largest_area_component(cons)
                    cons = fix_component_winding(cons)
                if is_closed_manifold(cons):
                    best_closed = cons
                    break
        mesh = best_closed if best_closed is not None else cand

    # 8. Final light Taubin polish, outward winding verification, and diagnostic log.
    mesh = taubin_smooth(
        mesh,
        iterations=4,
        lamb=0.42,
        mu=-0.44,
        pin_boundary=False,
    )
    mesh = clean_mesh(mesh)
    mesh = keep_largest_area_component(mesh)
    mesh = fix_component_winding(mesh)

    closed = is_closed_manifold(mesh)
    vol = signed_volume(mesh)
    print(
        f"  [fat voxel rebuild] grid={shape} h={h * 1000.0:.2f}mm "
        f"tris={len(mesh.faces)} closed_manifold={closed} "
        f"signed_vol={vol * 1e6:.1f}cm3"
    )
    if not closed or vol <= 0.0:
        print(
            f"  WARNING: fat rebuild invariant check failed: "
            f"closed_manifold={closed}, signed_vol={vol:.6e}"
        )
    return mesh


def enforce_triangle_budget(
    built: list[tuple[str, trimesh.Trimesh]],
    max_tris: int = MAX_TOTAL_TRIS,
    safe_tris: int = SAFE_TOTAL_TRIS,
) -> list[tuple[str, trimesh.Trimesh]]:
    """Guarantee total triangles stay at or below max_tris."""
    current = built
    for _ in range(2):
        total = sum(len(m.faces) for _, m in current)
        if total <= max_tris:
            return current

        scale = safe_tris / float(total)
        updated: list[tuple[str, trimesh.Trimesh]] = []
        for part_id, mesh in current:
            nf = len(mesh.faces)
            floor_faces = min(nf, 1_500)
            target = max(floor_faces, int(nf * scale))
            if target < nf:
                pre_bound = count_boundary_edges(mesh)
                mesh = simplify_preserving_watertight(mesh, target_faces=target)
                mesh = repair_mesh_components(mesh, force_fill=(pre_bound == 0))
            updated.append((part_id, mesh))
        current = updated
    return current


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
        if len(verts) < 65535:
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
        "asset": {"version": "2.0", "generator": "BioEZ female-body work/build_breast.py"},
        "scene": 0,
        "scenes": [{"name": "organ-breast", "nodes": list(range(len(nodes)))}],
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
    sub = load_submeshes(SOURCE_FILE)
    grouped: dict[str, list[trimesh.Trimesh]] = {part_id: [] for part_id in PART_ORDER}
    unmatched: list[str] = []

    for node_name, mesh in sub.items():
        part_id = match_part_id(node_name)
        if part_id is None:
            unmatched.append(node_name)
        else:
            grouped[part_id].append(mesh)

    if unmatched:
        print(f"WARNING: ignored {len(unmatched)} unmatched node(s): {sorted(unmatched)}")

    missing = [part_id for part_id in PART_ORDER if not grouped[part_id]]
    if missing:
        raise ValueError(
            f"Missing geometry in {SOURCE_FILE} for expected part(s): {missing}. "
            f"Available nodes: {sorted(sub.keys())}"
        )

    built: list[tuple[str, trimesh.Trimesh]] = []
    for part_id in PART_ORDER:
        raw_mesh = concat_meshes(grouped[part_id])
        if part_id == "fat":
            mesh = process_fat(raw_mesh, PART_CONFIGS[part_id])
        else:
            mesh = process_part(raw_mesh, PART_CONFIGS[part_id])
        if len(mesh.faces) == 0 or len(mesh.vertices) == 0:
            raise ValueError(f"Processing produced empty mesh for part {part_id!r}")
        built.append((part_id, mesh))

    built = enforce_triangle_budget(built, max_tris=MAX_TOTAL_TRIS, safe_tris=SAFE_TOTAL_TRIS)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_glb(built, OUT_GLB)

    # Automatic file-size safety guard so the GLB is guaranteed <= 5 MB.
    for _ in range(3):
        size_bytes = OUT_GLB.stat().st_size
        if size_bytes <= MAX_GLB_BYTES:
            break
        scale = (MAX_GLB_BYTES * 0.90) / float(size_bytes)
        new_total = max(1, int(sum(len(m.faces) for _, m in built) * scale))
        built = enforce_triangle_budget(
            built,
            max_tris=new_total,
            safe_tris=max(1, int(new_total * 0.95)),
        )
        write_glb(built, OUT_GLB)

    total_verts = 0
    total_tris = 0
    for part_id, mesh in built:
        n_v = len(mesh.vertices)
        n_f = len(mesh.faces)
        n_b = count_boundary_edges(mesh)
        total_verts += n_v
        total_tris += n_f
        print(
            f"  {part_id:20s}  verts={n_v:6d}  tris={n_f:6d}  "
            f"open_edges={n_b:4d}  watertight={n_b == 0}"
        )

    OUT_JSON.write_text(json.dumps(METADATA, indent=1) + "\n", encoding="utf-8")

    size_mb = OUT_GLB.stat().st_size / 1e6
    print(f"TOTAL: verts={total_verts}, tris={total_tris}, size={size_mb:.2f} MB")


if __name__ == "__main__":
    main()
