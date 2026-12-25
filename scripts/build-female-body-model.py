"""Build the simplified BioEZ female body model and metadata from HuBMAP HRA v1.2 GLBs.

Data: HuBMAP CCF 3D Reference Object Library, CC BY 4.0 (the VH_F_*.glb files of v1.2 from
https://github.com/hubmapconsortium/ccf-releases/tree/main/v1.2/models, and the mammary glands v1.1 from
https://cdn.humanatlas.io/digital-objects/ref-organ/mammary-gland-female-left/ and -right/). Usage:
  .venv/bin/python scripts/build-female-body-model.py <folder with all these .glb files>
Needs trimesh and fast-simplification (development only).
"""

from __future__ import annotations

from collections import deque
import json
import re
import struct
import sys
import time
from pathlib import Path
from typing import Callable

import fast_simplification
import numpy as np
import trimesh

WORK_DIR = Path(__file__).resolve().parent
if str(WORK_DIR) not in sys.path:
    sys.path.insert(0, str(WORK_DIR))

from female_hair import make_hair

SOURCE_DIR = SOURCE_BREAST_DIR = Path(sys.argv[1])
OUT_DIR = WORK_DIR.parent / "frontend" / "src" / "diagrams" / "models"
OUT_GLB = OUT_DIR / "human-body-female.glb"
OUT_JSON = OUT_DIR / "human-body-female.json"

# (id, hex, alpha, label, info, detail_or_None) — defines PART_ORDER, MATERIALS, METADATA.
_PART_SPECS: list[tuple[str, str, float, str, str, str | None]] = [
    ("skin", "#e2deda", 0.22, "Skin", "The body's largest organ: a waterproof, protective barrier that also senses and helps control temperature.", "vs-skin"),
    ("brain", "#c98f98", 1.0, "Brain", "Controls the body and processes information.", "organ-brain"),
    ("spinal-cord", "#d9be72", 1.0, "Spinal cord", "Bundle of nerves that carries signals between the brain and the rest of the body.", "organ-spinal-cord"),
    ("heart", "#6e1524", 1.0, "Heart", "Muscular pump that drives blood around the body.", "organ-heart"),
    ("blood-vessels", "#c92428", 1.0, "Major blood vessels", "Arteries and veins that carry blood to and from the heart.", "organ-blood-vessels"),
    ("lungs", "#cc7688", 1.0, "Lungs", "Site of gas exchange between air and blood.", "organ-lungs"),
    ("thymus", "#c49849", 1.0, "Thymus", "Immune organ behind the breastbone where T cells mature to fight infection.", "organ-thymus"),
    ("mammary-glands", "#e0a08c", 1.0, "Mammary glands", "Milk-producing glands in the breasts, whose ducts lead to the nipples.", "organ-breast"),
    ("liver", "#63291d", 1.0, "Liver", "Processes nutrients, makes bile and detoxifies the blood.", "organ-liver"),
    ("spleen", "#6b274e", 1.0, "Spleen", "Filters old red blood cells from the blood and stores white blood cells for immunity.", "organ-spleen"),
    ("pancreas", "#d4ab48", 1.0, "Pancreas", "Makes digestive enzymes and hormones such as insulin to control blood sugar.", "organ-pancreas"),
    ("small-intestine", "#d98c68", 1.0, "Small intestine", "Where most digestion and absorption of nutrients happen.", "organ-small-intestine"),
    ("large-intestine", "#8c6244", 1.0, "Large intestine", "Absorbs water and forms faeces.", "organ-large-intestine"),
    ("kidneys", "#8f312e", 1.0, "Kidneys", "Filter the blood to make urine and balance water and salts.", "organ-kidney"),
    ("ureters", "#c9a44e", 1.0, "Ureters", "Narrow muscular tubes that carry urine from the kidneys down to the bladder.", "organ-renal-pelvis-ureter"),
    ("bladder", "#c7803c", 1.0, "Urinary bladder", "Muscular sac that collects and stores urine until it leaves the body.", "organ-bladder"),
    ("uterus", "#a63d5e", 1.0, "Uterus", "Hollow muscular organ where a fertilised egg can implant and a baby develops.", "organ-uterus"),
    ("ovaries", "#dfba63", 1.0, "Ovaries", "Pair of organs that release egg cells and produce hormones such as oestrogen and progesterone.", "organ-ovary"),
    ("fallopian-tubes", "#cf6664", 1.0, "Fallopian tubes", "These tubes carry the egg from the ovary towards the uterus, and fertilisation usually happens in the tubes.", "organ-fallopian-tube"),
    ("pelvis", "#cfc4ae", 1.0, "Pelvis", "Ring of hip bones and the sacrum that supports the spine, transfers weight to the legs and protects pelvic organs.", "organ-pelvis"),
]

PART_ORDER: list[str] = [s[0] for s in _PART_SPECS]
MATERIALS: dict[str, dict] = {
    pid: {"hex": hx, "alpha": al, "alphaMode": "BLEND" if al < 1.0 else "OPAQUE"}
    for pid, hx, al, _, _, _ in _PART_SPECS
}
HAIR_MATERIAL: dict = {"name": "hair", "hex": "#e2b587", "alpha": 0.22, "alphaMode": "BLEND"}
METADATA = {
    "title": "Female body: skin and organs",
    "credit": "HuBMAP Human Reference Atlas (CCF 3D Reference Object Library v1.2), CC BY 4.0. Simplified for BioEZ. Skin reshaped for BioEZ.",
    "parts": [
        ({"id": pid, "label": lbl, "info": info, "detail": det} if det is not None else {"id": pid, "label": lbl, "info": info})
        for pid, _, _, lbl, info, det in _PART_SPECS
    ],
}


def srgb_to_linear(hex_color: str, alpha: float = 1.0) -> list[float]:
    h = hex_color.lstrip("#")
    rgb = [int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return [round(lin[0], 5), round(lin[1], 5), round(lin[2], 5), round(float(alpha), 4)]


# ---------------------------------------------------------------------------
# Geometry & topology helpers (pure numpy + trimesh + fast_simplification)
# ---------------------------------------------------------------------------


def clean_mesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    m = trimesh.Trimesh(vertices=np.asarray(mesh.vertices, dtype=np.float64), faces=np.asarray(mesh.faces, dtype=np.int64), process=False)
    m.merge_vertices()
    if len(m.faces) > 0:
        keep = m.nondegenerate_faces()
        if not np.all(keep):
            m.update_faces(keep)
        if len(m.faces) > 0:
            keep_u = m.unique_faces()
            if not np.all(keep_u):
                m.update_faces(keep_u)
        m.remove_unreferenced_vertices()
    return m


def load_submeshes(filename: str) -> dict[str, trimesh.Trimesh]:
    scene = trimesh.load(SOURCE_DIR / filename, force="scene")
    out: dict[str, trimesh.Trimesh] = {}
    for node_name in scene.graph.nodes_geometry:
        matrix, geom_name = scene.graph[node_name]
        geom = scene.geometry[geom_name]
        m = trimesh.Trimesh(vertices=np.asarray(geom.vertices, dtype=np.float64).copy(), faces=np.asarray(geom.faces, dtype=np.int64).copy(), process=False)
        m.apply_transform(matrix)
        out[node_name] = clean_mesh(m)
    return out


def _uf_groups(n_items: int, a_list: list[int], b_list: list[int]) -> list[np.ndarray]:
    parent = list(range(n_items))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in zip(a_list, b_list):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    groups: dict[int, list[int]] = {}
    for i in range(n_items):
        groups.setdefault(find(i), []).append(i)
    return [np.asarray(g, dtype=np.int64) for g in groups.values()]


def _edge_table(faces: np.ndarray, n_v: int):
    a, b = faces[:, [0, 1, 2]].ravel().astype(np.int64), faces[:, [1, 2, 0]].ravel().astype(np.int64)
    f_ids = np.repeat(np.arange(len(faces), dtype=np.int64), 3)
    u, v = np.minimum(a, b), np.maximum(a, b)
    keys = u * n_v + v
    order = np.argsort(keys)
    sk = keys[order]
    splits = np.flatnonzero(np.diff(sk) != 0) + 1
    return a, b, u, v, f_ids, order, np.concatenate([[0], splits]), np.concatenate([splits, [len(sk)]])


def connected_face_groups(mesh: trimesh.Trimesh) -> list[list[int]]:
    n_v = len(mesh.vertices)
    if n_v == 0 or len(mesh.faces) == 0:
        return []
    parent = list(range(n_v))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    flist = mesh.faces.tolist()
    for a, b, c in flist:
        ra, rb, rc = find(a), find(b), find(c)
        if ra != rb:
            parent[rb] = ra
        if ra != rc:
            parent[rc] = ra
    groups: dict[int, list[int]] = {}
    for i, (a, _, _) in enumerate(flist):
        groups.setdefault(find(a), []).append(i)
    return list(groups.values())


def keep_largest_area_component(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    groups = connected_face_groups(mesh)
    if len(groups) <= 1:
        return mesh
    areas = mesh.area_faces
    return clean_mesh(mesh.submesh([max(groups, key=lambda g: float(areas[g].sum()))], append=True))


def drop_loose_fragments(mesh: trimesh.Trimesh, min_faces: int = 12, min_area: float = 1e-7, min_area_ratio: float = 0.0) -> trimesh.Trimesh:
    groups = connected_face_groups(mesh)
    if len(groups) <= 1:
        return mesh
    areas = mesh.area_faces
    comp_areas = [float(areas[g].sum()) for g in groups]
    max_area = max(comp_areas)
    kept = [fi for g, a in zip(groups, comp_areas) if len(g) >= min_faces and a >= min_area and a >= min_area_ratio * max_area for fi in g]
    return clean_mesh(mesh.submesh([kept], append=True)) if kept else keep_largest_area_component(mesh)


def concat_meshes(meshes: list[trimesh.Trimesh]) -> trimesh.Trimesh:
    non_empty = [m for m in meshes if len(m.faces) > 0]
    if not non_empty:
        return trimesh.Trimesh(vertices=np.empty((0, 3)), faces=np.empty((0, 3), dtype=np.int64), process=False)
    if len(non_empty) == 1:
        return clean_mesh(non_empty[0])
    verts, faces, off = [], [], 0
    for m in non_empty:
        verts.append(np.asarray(m.vertices, dtype=np.float64))
        faces.append(np.asarray(m.faces, dtype=np.int64) + off)
        off += len(m.vertices)
    return clean_mesh(trimesh.Trimesh(vertices=np.vstack(verts), faces=np.vstack(faces), process=False))


def simplify_mesh(mesh: trimesh.Trimesh, target_faces: int, agg: int = 5, preserve_border: bool = False) -> trimesh.Trimesh:
    mesh = clean_mesh(mesh)
    if len(mesh.faces) <= target_faces:
        return mesh
    v, f = fast_simplification.simplify(np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64), target_count=int(target_faces), agg=agg, preserve_border=preserve_border)
    return clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False))


# ---------------------------------------------------------------------------
# Breast source loader (HuBMAP HRA mammary gland L/R GLBs)
# ---------------------------------------------------------------------------

BREAST_FILES = ("3d-vh-f-mammary-gland-l.glb", "3d-vh-f-mammary-gland-r.glb")


def _classify_breast_part(name: str) -> str | None:
    lname = name.lower()
    for kw, cat in (
        ("tubercle", "areolar_tubercles"), ("areola", "areola"), ("nipple", "nipple"),
        ("ligament", "suspensory_ligaments"), ("cooper", "suspensory_ligaments"),
        ("lobe", "mammary_lobes"), ("lobule", "mammary_lobes"),
        ("sinus", "main_lactiferous_sinuses"), ("duct", "main_lactiferous_ducts"),
    ):
        if kw in lname:
            return cat
    tokens = {t for t in re.split(r"[^a-z0-9]+", lname) if t}
    if "fat" in tokens or "adipose" in lname or re.search(r"(?:^|[^a-z])fat(?:_?[lr])?(?:[^a-z]|$)", lname):
        return "fat"
    return None


def load_breast_parts() -> dict[str, list[trimesh.Trimesh]]:
    grouped: dict[str, list[trimesh.Trimesh]] = {}
    discovered: list[str] = []
    for fname in BREAST_FILES:
        scene = trimesh.load(SOURCE_BREAST_DIR / fname, force="scene")
        for node_name in scene.graph.nodes_geometry:
            matrix, geom_name = scene.graph[node_name]
            geom = scene.geometry[geom_name]
            if not hasattr(geom, "faces") or len(geom.faces) == 0:
                continue
            m = trimesh.Trimesh(vertices=np.asarray(geom.vertices, dtype=np.float64).copy(), faces=np.asarray(geom.faces, dtype=np.int64).copy(), process=False)
            m.apply_transform(matrix)
            m = clean_mesh(m)
            if len(m.faces) == 0:
                continue
            cat = _classify_breast_part(node_name) or _classify_breast_part(geom_name) or _classify_breast_part(f"{node_name} {geom_name}")
            discovered.append(f"{fname}:{node_name}({geom_name})->{cat}")
            if cat is not None:
                grouped.setdefault(cat, []).append(m)
    if not grouped:
        raise RuntimeError(f"No breast parts matched in {SOURCE_BREAST_DIR}. Discovered: {discovered}")
    return grouped


# ---------------------------------------------------------------------------
# Smooth C2 math, normals, outward winding & fast pure-NumPy voxel hash
# ---------------------------------------------------------------------------


def smoothstep5(t: np.ndarray | float) -> np.ndarray:
    u = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def smooth_band(x: np.ndarray, a0: float, a1: float, b0: float, b1: float) -> np.ndarray:
    up = smoothstep5((x - a0) / (a1 - a0)) if a1 > a0 else (x >= a0).astype(np.float64)
    down = 1.0 - smoothstep5((x - b0) / (b1 - b0)) if b1 > b0 else (x <= b1).astype(np.float64)
    return up * down


def smooth_bump(x: np.ndarray, center: float, half_width: float) -> np.ndarray:
    return smoothstep5(1.0 - np.abs(x - center) / half_width)


def _first_of_runs(sorted_arr: np.ndarray) -> np.ndarray:
    if len(sorted_arr) == 0:
        return np.empty(0, dtype=bool)
    first = np.empty(len(sorted_arr), dtype=bool)
    first[0] = True
    if len(sorted_arr) > 1:
        first[1:] = sorted_arr[1:] != sorted_arr[:-1]
    return first


def _gaussian_1d(arr: np.ndarray, sigma: float, axis: int = 0, reflect_low: bool = False) -> np.ndarray:
    if sigma <= 0.0 or arr.shape[axis] <= 1:
        return arr.copy()
    rad = max(1, int(np.ceil(3.0 * sigma)))
    kern = np.exp(-0.5 * (np.arange(-rad, rad + 1, dtype=np.float64) / sigma) ** 2)
    kern /= kern.sum()
    a = np.moveaxis(arr, axis, 0)
    n = a.shape[0]
    low = a[np.clip(np.arange(rad, 0, -1), 0, n - 1)] if reflect_low else np.repeat(a[0:1], rad, axis=0)
    padded = np.concatenate([low, a, np.repeat(a[n - 1 : n], rad, axis=0)], axis=0)
    out = np.zeros_like(a)
    for k, w in enumerate(kern):
        out += w * padded[k : k + n]
    return np.moveaxis(out, 0, axis)


def _gaussian_2d(arr: np.ndarray, s0: float, s1: float, reflect_0_low: bool = False) -> np.ndarray:
    return _gaussian_1d(_gaussian_1d(arr, s0, axis=0, reflect_low=reflect_0_low), s1, axis=1)


def _bspline2d_eval(grid: np.ndarray, t_vals: np.ndarray, y_vals: np.ndarray, t0: float, dt: float, y0: float, dy: float, mirror_t0: bool = True) -> np.ndarray:
    nt, ny = grid.shape
    st = np.clip((t_vals - t0) / dt, 0.0, float(nt - 1) - 1e-9)
    sy = np.clip((y_vals - y0) / dy, 0.0, float(ny - 1) - 1e-9)
    it, iy = np.floor(st).astype(np.int64), np.floor(sy).astype(np.int64)
    ft, fy = st - it, sy - iy

    def _w(f):
        om, f2, f3 = 1.0 - f, f * f, f * f * f
        return ((om * om * om) / 6.0, (3.0 * f3 - 6.0 * f2 + 4.0) / 6.0, (-3.0 * f3 + 3.0 * f2 + 3.0 * f + 1.0) / 6.0, f3 / 6.0)

    wt, wy = _w(ft), _w(fy)
    out = np.zeros_like(st, dtype=np.float64)
    for a in range(4):
        idx_t = np.clip(np.abs(it + a - 1) if mirror_t0 else it + a - 1, 0, nt - 1)
        for b in range(4):
            out += (wt[a] * wy[b]) * grid[idx_t, np.clip(iy + b - 1, 0, ny - 1)]
    return out


def _bspline1d_eval(grid: np.ndarray, y_vals: np.ndarray, y0: float, dy: float) -> np.ndarray:
    """Evaluate a uniform 1D C2 cubic B-spline on grid[0..ny-1] with clamping."""
    ny = len(grid)
    sy = np.clip((np.asarray(y_vals, dtype=np.float64) - y0) / dy, 0.0, float(ny - 1) - 1e-9)
    iy = np.floor(sy).astype(np.int64)
    f = sy - iy
    om, f2, f3 = 1.0 - f, f * f, f * f * f
    w0 = (om * om * om) / 6.0
    w1 = (3.0 * f3 - 6.0 * f2 + 4.0) / 6.0
    w2 = (-3.0 * f3 + 3.0 * f2 + 3.0 * f + 1.0) / 6.0
    w3 = f3 / 6.0
    return (
        w0 * grid[np.clip(iy - 1, 0, ny - 1)]
        + w1 * grid[np.clip(iy, 0, ny - 1)]
        + w2 * grid[np.clip(iy + 1, 0, ny - 1)]
        + w3 * grid[np.clip(iy + 2, 0, ny - 1)]
    )


def _cubic_spline_1d(xk: np.ndarray, yk: np.ndarray, x_eval: np.ndarray) -> np.ndarray:
    """Evaluate a C2 natural cubic spline through strictly increasing knots (xk, yk)."""
    xk = np.asarray(xk, dtype=np.float64)
    yk = np.asarray(yk, dtype=np.float64)
    xe = np.clip(np.asarray(x_eval, dtype=np.float64), xk[0], xk[-1])
    n = len(xk) - 1
    if n < 2:
        return np.interp(xe, xk, yk)
    h = np.diff(xk)
    k = n - 1
    b = 2.0 * (h[:-1] + h[1:])
    a = h[:-1].copy()
    c = h[1:].copy()
    rhs = 6.0 * (np.diff(yk[1:]) / h[1:] - np.diff(yk[:-1]) / h[:-1])
    for j in range(1, k):
        w = a[j] / b[j - 1]
        b[j] -= w * c[j - 1]
        rhs[j] -= w * rhs[j - 1]
    m_int = np.empty(k, dtype=np.float64)
    m_int[k - 1] = rhs[k - 1] / b[k - 1]
    for j in range(k - 2, -1, -1):
        m_int[j] = (rhs[j] - c[j] * m_int[j + 1]) / b[j]
    M = np.zeros(n + 1, dtype=np.float64)
    M[1:n] = m_int
    idx = np.clip(np.searchsorted(xk, xe, side="right") - 1, 0, n - 1)
    hi = h[idx]
    dx0 = xe - xk[idx]
    dx1 = xk[idx + 1] - xe
    return (
        (M[idx] * (dx1 ** 3) + M[idx + 1] * (dx0 ** 3)) / (6.0 * hi)
        + (yk[idx] / hi - M[idx] * hi / 6.0) * dx1
        + (yk[idx + 1] / hi - M[idx + 1] * hi / 6.0) * dx0
    )


def compute_mesh_normals(verts: np.ndarray, faces: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    v0, v1, v2 = verts[faces[:, 0]], verts[faces[:, 1]], verts[faces[:, 2]]
    e01, e12, e20 = v1 - v0, v2 - v1, v0 - v2
    fn_raw = np.cross(e01, -e20)
    fn_len = np.linalg.norm(fn_raw, axis=1, keepdims=True)
    fn = np.divide(fn_raw, fn_len, out=np.zeros_like(fn_raw), where=fn_len > 1e-15)

    def _ang(a, b):
        den = np.linalg.norm(a, axis=1) * np.linalg.norm(b, axis=1)
        return np.arccos(np.clip(np.divide(np.einsum("ij,ij->i", a, b), den, out=np.ones(len(a)), where=den > 1e-15), -1.0, 1.0))

    ang0, ang1, ang2 = _ang(e01, -e20), _ang(e12, -e01), _ang(e20, -e12)
    n_v = len(verts)
    vn = np.zeros((n_v, 3), dtype=np.float64)
    for c in range(3):
        vn[:, c] = (
            np.bincount(faces[:, 0], weights=fn[:, c] * ang0, minlength=n_v)
            + np.bincount(faces[:, 1], weights=fn[:, c] * ang1, minlength=n_v)
            + np.bincount(faces[:, 2], weights=fn[:, c] * ang2, minlength=n_v)
        )
    vn_len = np.linalg.norm(vn, axis=1, keepdims=True)
    return fn, np.divide(vn, vn_len, out=np.zeros_like(vn), where=vn_len > 1e-15)


def fix_outward_normals(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    faces = np.asarray(mesh.faces, dtype=np.int64).copy()
    n_v, n_f = len(verts), len(faces)
    if n_v == 0 or n_f == 0:
        return mesh
    a, b, _, _, f_ids, order, starts, ends = _edge_table(faces, n_v)
    counts = ends - starts
    s2 = starts[counts == 2]
    i0, i1 = order[s2], order[s2 + 1]
    adj: list[list[tuple[int, int]]] = [[] for _ in range(n_f)]
    for fa, fb, sd in zip(f_ids[i0].tolist(), f_ids[i1].tolist(), ((a[i0] < b[i0]) == (a[i1] < b[i1])).tolist()):
        fl = 1 if sd else 0
        adj[fa].append((fb, fl))
        adj[fb].append((fa, fl))

    visited, flipped, comps = bytearray(n_f), bytearray(n_f), []
    for seed in range(n_f):
        if visited[seed]:
            continue
        visited[seed], comp, q = 1, [seed], deque([seed])
        while q:
            cur = q.popleft()
            fc = flipped[cur]
            for nb, fl in adj[cur]:
                if not visited[nb]:
                    visited[nb], flipped[nb] = 1, fc ^ fl
                    comp.append(nb)
                    q.append(nb)
        comps.append(comp)

    flip_arr = np.frombuffer(flipped, dtype=np.uint8) == 1
    if np.any(flip_arr):
        faces[flip_arr] = faces[flip_arr][:, [0, 2, 1]]

    open_face = np.zeros(n_f, dtype=bool)
    s1 = starts[counts == 1]
    if len(s1) > 0:
        open_face[f_ids[order[s1]]] = True
    largest = max((len(c) for c in comps), default=0)
    for comp in comps:
        idx = np.asarray(comp, dtype=np.int64)
        if len(idx) < largest and (len(idx) < 50 or float(open_face[idx].mean()) > 0.05):
            continue
        cf = faces[idx]
        ctr = verts[np.unique(cf)].mean(axis=0)
        if float(np.sum(np.einsum("ij,ij->i", verts[cf[:, 0]] - ctr, np.cross(verts[cf[:, 1]] - ctr, verts[cf[:, 2]] - ctr)))) < 0.0:
            faces[idx] = cf[:, [0, 2, 1]]
    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)


def _voxel_downsample_points(points: np.ndarray, voxel_size: float = 0.002) -> tuple[np.ndarray, np.ndarray]:
    pts = np.asarray(points, dtype=np.float64)
    if len(pts) == 0:
        return pts, np.empty(0, dtype=np.int64)
    vc = np.floor((pts - pts.min(axis=0)) / voxel_size).astype(np.int64)
    _, first_idx = np.unique((vc[:, 0] * 100003 + vc[:, 1]) * 100003 + vc[:, 2], return_index=True)
    return pts[first_idx], first_idx.astype(np.int64)


class _VoxelHash:
    """Fast pure-NumPy 2-level coarse voxel hash (fine 3x3x3 + coarse 3x3x3 for misses)."""

    def __init__(self, points: np.ndarray, cell_size: float = 0.025, coarse_cell: float = 0.075) -> None:
        self.points = np.asarray(points, dtype=np.float64)
        self._cell, self._coarse = float(cell_size), float(coarse_cell)
        self._grids: dict[tuple[float, float], tuple] = {}

    def _get_grid(self, cell: float, downsample: float = 0.0):
        gkey = (cell, downsample)
        if gkey not in self._grids:
            if downsample > 0.0:
                pts, orig_idx = _voxel_downsample_points(self.points, voxel_size=downsample)
            else:
                pts, orig_idx = self.points, np.arange(len(self.points), dtype=np.int64)
            p_min = pts.min(axis=0) - cell
            vc = np.floor((pts - p_min) / cell).astype(np.int64) + 50000
            keys = (vc[:, 0] * 100003 + vc[:, 1]) * 100003 + vc[:, 2]
            order = np.argsort(keys)
            u_keys, u_starts, u_counts = np.unique(keys[order], return_index=True, return_counts=True)
            self._grids[gkey] = (p_min, pts[order], orig_idx[order], u_keys, u_starts, u_counts)
        return self._grids[gkey]

    def _pass(self, queries: np.ndarray, cell: float, best_d2: np.ndarray, best_idx: np.ndarray, subset: np.ndarray, downsample: float = 0.0) -> None:
        if len(subset) == 0:
            return
        p_min, pts_s, mapped_order, u_keys, u_starts, u_counts = self._get_grid(cell, downsample)
        qc = np.floor((queries[subset] - p_min) / cell).astype(np.int64) + 50000
        n_uk = len(u_keys)
        for dx in (-1, 0, 1):
            cx = qc[:, 0] + dx
            for dy in (-1, 0, 1):
                cxy = cx * 100003 + (qc[:, 1] + dy)
                for dz in (-1, 0, 1):
                    qk = cxy * 100003 + (qc[:, 2] + dz)
                    pos = np.searchsorted(u_keys, qk)
                    valid = (pos < n_uk) & (u_keys[np.minimum(pos, n_uk - 1)] == qk)
                    if not np.any(valid):
                        continue
                    vl = np.flatnonzero(valid)
                    starts, counts = u_starts[pos[vl]], u_counts[pos[vl]]
                    for off in range(int(counts.max())):
                        act = counts > off
                        if not np.any(act):
                            break
                        vl, starts, counts = vl[act], starts[act], counts[act]
                        qi, ti = subset[vl], starts + off
                        diff = queries[qi] - pts_s[ti]
                        d2 = np.einsum("ij,ij->i", diff, diff)
                        better = d2 < best_d2[qi]
                        if np.any(better):
                            upd = qi[better]
                            best_d2[upd], best_idx[upd] = d2[better], mapped_order[ti[better]]

    def query_1(self, queries: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        q = np.asarray(queries, dtype=np.float64)
        n_q = len(q)
        if n_q == 0:
            return np.empty(0), np.empty(0, dtype=np.int64)
        if len(self.points) == 0:
            return np.full(n_q, np.inf), np.full(n_q, -1, dtype=np.int64)
        best_d2, best_idx = np.full(n_q, np.inf), np.full(n_q, -1, dtype=np.int64)
        self._pass(q, self._cell, best_d2, best_idx, np.arange(n_q, dtype=np.int64))
        if self._coarse > self._cell:
            miss = np.flatnonzero(best_idx < 0)
            if len(miss) > 0:
                self._pass(q, self._coarse, best_d2, best_idx, miss, downsample=0.010)
        return np.sqrt(best_d2), best_idx


# ---------------------------------------------------------------------------
# Outer skin shell cleanup (removes inner sheets/flaps without poking holes)
# ---------------------------------------------------------------------------


def clean_outer_skin_shell(mesh: trimesh.Trimesh, peel_flaps: bool = True) -> trimesh.Trimesh:
    """Extract clean outer skin shell, peeling loose inner sheets/flaps beside arms & back."""
    mesh = clean_mesh(mesh)
    verts, faces = np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64)
    n_v, n_f = len(verts), len(faces)
    if n_v == 0 or n_f == 0:
        return mesh

    # Stage 1: Split across non-manifold edges (>=3 faces) and keep largest edge-manifold shell.
    _, _, u, v, f_ids, order, starts, ends = _edge_table(faces, n_v)
    counts = ends - starts
    s2 = starts[counts == 2]
    comps = _uf_groups(n_f, f_ids[order[s2]].tolist(), f_ids[order[s2 + 1]].tolist())
    if len(comps) > 1:
        areas = mesh.area_faces
        main_cid = int(np.argmax([float(areas[c].sum()) for c in comps]))
        face_cid = np.empty(n_f, dtype=np.int64)
        for cid, cf in enumerate(comps):
            face_cid[cf] = cid
        s1 = starts[counts == 1]
        comp_open = np.bincount(face_cid[f_ids[order[s1]]], minlength=len(comps)) if len(s1) > 0 else np.zeros(len(comps), dtype=np.int64)
        comp_bdy, nm_edges = comp_open.copy(), []
        for ei in np.flatnonzero(counts >= 3).tolist():
            efaces = f_ids[order[int(starts[ei]) : int(ends[ei])]]
            e0 = order[int(starts[ei])]
            nm_edges.append((int(u[e0]), int(v[e0]), efaces))
            for cid_val in np.unique(face_cid[efaces]).tolist():
                comp_bdy[cid_val] += 1
        kept_cids = {main_cid}
        if nm_edges:
            fc = verts[faces].mean(axis=1)

            def _perp(p, m_e, e_dir):
                d = p - m_e
                d -= float(np.dot(d, e_dir)) * e_dir
                ln = float(np.linalg.norm(d))
                return d / ln if ln >= 1e-12 else None

            for _ in range(5):
                cand_scores: dict[int, list[float]] = {}
                for eu_i, ev_i, efaces in nm_edges:
                    in_kept = [int(fi) for fi in efaces if int(face_cid[fi]) in kept_cids]
                    if len(in_kept) != 1:
                        continue
                    e_vec = verts[ev_i] - verts[eu_i]
                    e_len = float(np.linalg.norm(e_vec))
                    if e_len < 1e-12:
                        continue
                    e_dir, m_e = e_vec / e_len, 0.5 * (verts[eu_i] + verts[ev_i])
                    d_m = _perp(fc[in_kept[0]], m_e, e_dir)
                    if d_m is None:
                        continue
                    best_cid, best_dot = -1, 1.0
                    for fi in efaces.tolist():
                        cid_f = int(face_cid[fi])
                        if cid_f in kept_cids or comp_open[cid_f] > 0.20 * max(1, comp_bdy[cid_f]):
                            continue
                        d_c = _perp(fc[fi], m_e, e_dir)
                        if d_c is not None:
                            dv = float(np.dot(d_m, d_c))
                            if dv < best_dot:
                                best_dot, best_cid = dv, cid_f
                    if best_cid >= 0 and best_dot < -0.45:
                        cand_scores.setdefault(best_cid, []).append(best_dot)
                added = [c for c, dots in cand_scores.items() if len(dots) >= 2 and float(np.mean(dots)) < -0.50]
                if not added:
                    break
                kept_cids.update(added)
        mesh = clean_mesh(mesh.submesh([np.concatenate([comps[c] for c in sorted(kept_cids)])], append=True))

    mesh = fix_outward_normals(mesh)

    # Stage 2: Iteratively peel dangling ear/strip faces (>=2 open edges).
    for _ in range(25):
        verts, faces = np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64)
        n_v, n_f = len(verts), len(faces)
        if n_f == 0:
            return mesh
        ea, eb = faces[:, [0, 1, 2]].ravel(), faces[:, [1, 2, 0]].ravel()
        _, inv, cnts = np.unique(np.minimum(ea, eb) * n_v + np.maximum(ea, eb), return_inverse=True, return_counts=True)
        keep_mask = (cnts[inv].reshape(n_f, 3) == 1).sum(axis=1) < 2
        if np.all(keep_mask) or not np.any(keep_mask):
            break
        mesh = clean_mesh(mesh.submesh([np.flatnonzero(keep_mask)], append=True))

    if not peel_flaps:
        return fix_outward_normals(mesh)

    # Stage 3: Remove open-border double-wall/interior flaps beside arms and back.
    verts, faces = np.asarray(mesh.vertices, dtype=np.float64), np.asarray(mesh.faces, dtype=np.int64)
    n_v, n_f = len(verts), len(faces)
    if n_f == 0:
        return mesh
    _, _, _, _, f_ids, order, starts, ends = _edge_table(faces, n_v)
    counts = ends - starts
    s1 = starts[counts == 1]
    if len(s1) == 0:
        return mesh
    fc = verts[faces].mean(axis=1)
    neck_sel = (verts[:, 1] > 0.58) & (verts[:, 1] < 0.70) & (np.abs(verts[:, 0]) < 0.10)
    z_neck_mid = 0.5 * (float(np.percentile(verts[neck_sel, 2], 95)) + float(np.percentile(verts[neck_sel, 2], 5))) if int(neck_sel.sum()) >= 20 else -0.065
    # Include back-of-jaw / sub-auricular region (strictly behind front face and below ears).
    sub_jaw_back = (fc[:, 1] >= 0.60) & (fc[:, 1] < 0.695) & (fc[:, 2] < z_neck_mid + 0.010) & ~((fc[:, 1] > 0.685) & (np.abs(fc[:, 0]) > 0.050))
    body_face = ((fc[:, 1] > -0.62) & (fc[:, 1] < 0.60) & ~((np.abs(fc[:, 0]) > 0.24) & (fc[:, 1] < 0.25))) | sub_jaw_back
    open_faces = f_ids[order[s1]]
    if not np.any(body_face[open_faces]):
        return mesh
    fn, _ = compute_mesh_normals(verts, faces)
    s2 = starts[counts == 2]
    f0, f1 = f_ids[order[s2]], f_ids[order[s2 + 1]]
    is_crease = (np.einsum("ij,ij->i", fn[f0], fn[f1]) < 0.25) & body_face[f0] & body_face[f1]
    if not np.any(is_crease):
        return mesh
    comps2 = _uf_groups(n_f, f0[~is_crease].tolist(), f1[~is_crease].tolist())
    if len(comps2) <= 1:
        return mesh

    areas2 = mesh.area_faces
    c_areas2 = [float(areas2[c].sum()) for c in comps2]
    main2 = int(np.argmax(c_areas2))
    fcid2 = np.empty(n_f, dtype=np.int64)
    for cid, cf in enumerate(comps2):
        fcid2[cf] = cid
    free_cnt = np.bincount(fcid2[open_faces], minlength=len(comps2))
    crease_cnt = np.zeros(len(comps2), dtype=np.int64)
    for fa, fb in zip(f0[is_crease].tolist(), f1[is_crease].tolist()):
        ca, cb = int(fcid2[fa]), int(fcid2[fb])
        if ca != cb:
            crease_cnt[ca] += 1
            crease_cnt[cb] += 1
    main_hash = _VoxelHash(verts[np.unique(faces[comps2[main2]])], cell_size=0.032, coarse_cell=0.064)
    keep_list, dropped = [comps2[main2]], False
    for cid, cf in enumerate(comps2):
        if cid == main2:
            continue
        if (
            c_areas2[cid] < 0.08 * c_areas2[main2]
            and free_cnt[cid] > 0
            and free_cnt[cid] >= 0.35 * (free_cnt[cid] + crease_cnt[cid])
            and float(body_face[cf].mean()) > 0.70
            and float((main_hash.query_1(fc[cf])[0] < 0.032).mean()) >= 0.60
        ):
            dropped = True
            continue
        keep_list.append(cf)
    return clean_outer_skin_shell(clean_mesh(mesh.submesh([np.concatenate(keep_list)], append=True)), peel_flaps=False) if dropped else mesh


def _ek(p: int, q: int) -> tuple[int, int]:
    return (p, q) if p < q else (q, p)


def _boundary_half_edges(faces: np.ndarray, n_v: int) -> tuple[np.ndarray, np.ndarray]:
    if len(faces) == 0 or n_v == 0:
        return np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64)
    a, b, _, _, _, order, starts, ends = _edge_table(faces, n_v)
    s1 = starts[(ends - starts) == 1]
    return (a[order[s1]], b[order[s1]]) if len(s1) > 0 else (np.empty(0, dtype=np.int64), np.empty(0, dtype=np.int64))


def _weld_boundary_pass(verts: np.ndarray, faces: np.ndarray, tol: float, allow_mask: np.ndarray, min_normal_dot: float = -1.1, opposite_only: bool = False) -> tuple[np.ndarray, np.ndarray, int]:
    """Manifold-safe spatial welding of close open-boundary vertices."""
    n_v = len(verts)
    bu, bv = _boundary_half_edges(faces, n_v)
    if len(bu) == 0:
        return verts, faces, 0
    bdy_all = np.unique(np.concatenate([bu, bv]))
    cand = bdy_all[allow_mask[bdy_all]]
    if len(cand) < 2:
        return verts, faces, 0

    bdy_tan = None
    if opposite_only:
        bdy_tan = np.zeros((n_v, 3), dtype=np.float64)
        ev = verts[bv] - verts[bu]
        for c in range(3):
            bdy_tan[:, c] = np.bincount(bu, weights=ev[:, c], minlength=n_v) + np.bincount(bv, weights=ev[:, c], minlength=n_v)
        bt_len = np.linalg.norm(bdy_tan, axis=1, keepdims=True)
        bdy_tan = np.divide(bdy_tan, bt_len, out=np.zeros_like(bdy_tan), where=bt_len > 1e-12)

    pts, cells = verts[cand], {}
    for li, c in enumerate(np.floor((pts - pts.min(axis=0)) / tol).astype(np.int64).tolist()):
        cells.setdefault((c[0], c[1], c[2]), []).append(li)
    half_offs = ((0, 0, 0), (1, 0, 0), (-1, 1, 0), (0, 1, 0), (1, 1, 0), (-1, -1, 1), (0, -1, 1), (1, -1, 1), (-1, 0, 1), (0, 0, 1), (1, 0, 1), (-1, 1, 1), (0, 1, 1), (1, 1, 1))
    tol2, vn, pairs = tol * tol, (compute_mesh_normals(verts, faces)[1] if min_normal_dot > -1.0 else None), []
    for (cx, cy, cz), idx_a in cells.items():
        for dx, dy, dz in half_offs:
            idx_b = cells.get((cx + dx, cy + dy, cz + dz))
            if idx_b is None:
                continue
            same = dx == 0 and dy == 0 and dz == 0
            for ia, li in enumerate(idx_a):
                vi, pi = int(cand[li]), pts[li]
                for lj in idx_b[ia + 1 if same else 0 :]:
                    vj, d = int(cand[lj]), pi - pts[lj]
                    d2 = float(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
                    if d2 < tol2 and (vn is None or float(np.dot(vn[vi], vn[vj])) >= min_normal_dot) and (bdy_tan is None or float(np.dot(bdy_tan[vi], bdy_tan[vj])) < 0.2):
                        pairs.append((d2, vi, vj))
    if not pairs:
        return verts, faces, 0
    pairs.sort(key=lambda t: t[0])

    bdy_mask = np.zeros(n_v, dtype=bool)
    bdy_mask[bdy_all] = True
    bdy_fids = np.flatnonzero(bdy_mask[faces[:, 0]] | bdy_mask[faces[:, 1]] | bdy_mask[faces[:, 2]])
    cur_f: dict[int, tuple[int, int, int] | None] = {}
    v_faces: dict[int, set[int]] = {int(v): set() for v in bdy_all.tolist()}
    edge_cnt: dict[tuple[int, int], int] = {}
    for fi in bdy_fids.tolist():
        a, b, c = int(faces[fi, 0]), int(faces[fi, 1]), int(faces[fi, 2])
        cur_f[fi] = (a, b, c)
        for x in (a, b, c):
            if x in v_faces:
                v_faces[x].add(fi)
        for e in (_ek(a, b), _ek(b, c), _ek(c, a)):
            edge_cnt[e] = edge_cnt.get(e, 0) + 1

    parent, v_wt = {int(v): int(v) for v in bdy_all.tolist()}, {int(v): 1.0 for v in bdy_all.tolist()}
    V_new, max_live_d2, merges = verts.copy(), (1.25 * tol) ** 2, 0

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def has_open(r: int) -> bool:
        for fi in v_faces[r]:
            t = cur_f[fi]
            if t is not None and any((p == r or q == r) and edge_cnt.get(_ek(p, q), 0) == 1 for p, q in ((t[0], t[1]), (t[1], t[2]), (t[2], t[0]))):
                return True
        return False

    for _, vi, vj in pairs:
        ru, rv = find(vi), find(vj)
        if ru == rv or (v_wt[ru] + v_wt[rv]) > 4.0 or (opposite_only and _ek(ru, rv) in edge_cnt):
            continue
        dd = V_new[ru] - V_new[rv]
        if float(dd[0] * dd[0] + dd[1] * dd[1] + dd[2] * dd[2]) > max_live_d2 or not (has_open(ru) and has_open(rv)):
            continue
        if len(v_faces[ru]) > len(v_faces[rv]):
            ru, rv = rv, ru

        delta: dict[tuple[int, int], int] = {}
        rv_tris = {frozenset(cur_f[fj]) for fj in v_faces[rv] if fj not in v_faces[ru] and cur_f[fj] is not None}
        new_tris: set[frozenset[int]] = set()
        ok = True
        for fi in v_faces[ru]:
            t = cur_f[fi]
            if t is None:
                continue
            a, b, c = t
            for e in (_ek(a, b), _ek(b, c), _ek(c, a)):
                delta[e] = delta.get(e, 0) - 1
            na, nb, nc = (rv if a == ru else a), (rv if b == ru else b), (rv if c == ru else c)
            if na != nb and nb != nc and nc != na:
                fs = frozenset((na, nb, nc))
                if fs in rv_tris or fs in new_tris:
                    ok = False
                    break
                new_tris.add(fs)
                for e in (_ek(na, nb), _ek(nb, nc), _ek(nc, na)):
                    delta[e] = delta.get(e, 0) + 1
        if not ok or any(dc > 0 and edge_cnt.get(e, 0) + dc > 2 for e, dc in delta.items()):
            continue

        for e, dc in delta.items():
            nv = edge_cnt.get(e, 0) + dc
            if nv <= 0:
                edge_cnt.pop(e, None)
            else:
                edge_cnt[e] = nv
        for fi in list(v_faces[ru]):
            t = cur_f[fi]
            if t is None:
                continue
            a, b, c = t
            na, nb, nc = (rv if a == ru else a), (rv if b == ru else b), (rv if c == ru else c)
            if na == nb or nb == nc or nc == na:
                cur_f[fi] = None
                for x in (a, b, c):
                    if x in v_faces:
                        v_faces[x].discard(fi)
            else:
                cur_f[fi] = (na, nb, nc)
                v_faces[rv].add(fi)
        v_faces[ru].clear()
        wu, wv = v_wt[ru], v_wt[rv]
        V_new[rv], v_wt[rv], parent[ru] = (wu * V_new[ru] + wv * V_new[rv]) / (wu + wv), wu + wv, rv
        merges += 1

    if merges == 0:
        return verts, faces, 0
    lut = np.arange(n_v, dtype=np.int64)
    for vid in bdy_all.tolist():
        lut[vid] = find(vid)
    nf = lut[faces]
    keep = (nf[:, 0] != nf[:, 1]) & (nf[:, 1] != nf[:, 2]) & (nf[:, 2] != nf[:, 0])
    m = clean_mesh(trimesh.Trimesh(vertices=V_new, faces=nf[keep], process=False))
    return np.asarray(m.vertices, dtype=np.float64), np.asarray(m.faces, dtype=np.int64), merges


def _cap_small_boundary_loops(verts: np.ndarray, faces: np.ndarray, max_loop_edges: int = 250, max_chord: float = 0.035) -> tuple[np.ndarray, np.ndarray, int]:
    """Close remaining small open boundary loops/slits via shortest-chord ear clipping."""
    n_v = len(verts)
    bu, bv = _boundary_half_edges(faces, n_v)
    if len(bu) == 0:
        return verts, faces, 0
    out_map: dict[int, list[int]] = {}
    for u_i, v_i in zip(bu.tolist(), bv.tolist()):
        out_map.setdefault(u_i, []).append(v_i)

    loops: list[list[int]] = []
    for start_u in list(out_map):
        while out_map.get(start_u):
            pos, path, cur = {}, [], start_u
            while True:
                if cur in pos:
                    loops.append(path[pos[cur] :])
                    path = path[: pos[cur]]
                    pos = {v: i for i, v in enumerate(path)}
                if not out_map.get(cur):
                    break
                pos[cur] = len(path)
                path.append(cur)
                cur = out_map[cur].pop()

    small_loops = [L for L in loops if 3 <= len(L) <= max_loop_edges]
    if not small_loops:
        return verts, faces, 0
    loop_vset = {v for L in small_loops for v in L}
    in_lv = np.zeros(n_v, dtype=bool)
    in_lv[list(loop_vset)] = True
    existing = {_ek(p, q) for a, b, c in faces[in_lv[faces[:, 0]] | in_lv[faces[:, 1]] | in_lv[faces[:, 2]]].tolist() for p, q in ((a, b), (b, c), (c, a)) if p in loop_vset and q in loop_vset}

    new_v, new_f, capped, max_c2 = [], [], 0, max_chord * max_chord
    for L in small_loops:
        L = list(L)
        if len(L) > 60 and float(np.linalg.norm(verts[L].max(axis=0) - verts[L].min(axis=0))) > 0.14:
            continue
        added, chords = [], []
        while len(L) > 3:
            m, best_i, best_d2 = len(L), -1, max_c2
            for i in range(m):
                a, b = L[i - 1], L[(i + 1) % m]
                if a == b or _ek(a, b) in existing:
                    continue
                d = verts[a] - verts[b]
                d2 = float(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
                if d2 < best_d2:
                    best_d2, best_i = d2, i
            if best_i < 0:
                break
            a, cur_v, b = L[best_i - 1], L[best_i], L[(best_i + 1) % m]
            added.append((b, cur_v, a))
            e = _ek(a, b)
            existing.add(e)
            chords.append(e)
            L.pop(best_i)
        if len(L) == 3:
            added.append((L[2], L[1], L[0]))
            new_f.extend(added)
            capped += 1
        elif len(L) > 3 and float(np.linalg.norm(verts[L].max(axis=0) - verts[L].min(axis=0))) < 0.04:
            c_idx = n_v + len(new_v)
            new_v.append(verts[L].mean(axis=0))
            new_f.extend(added + [(L[(i + 1) % len(L)], L[i], c_idx) for i in range(len(L))])
            capped += 1
        else:
            existing.difference_update(chords)

    if not new_f:
        return verts, faces, 0
    all_v = np.vstack([verts, np.asarray(new_v, dtype=np.float64)]) if new_v else verts
    m = fix_outward_normals(clean_mesh(trimesh.Trimesh(vertices=all_v, faces=np.vstack([faces, np.asarray(new_f, dtype=np.int64)]), process=False)))
    return np.asarray(m.vertices, dtype=np.float64), np.asarray(m.faces, dtype=np.int64), capped


def _weld_and_close_skin_seams(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Weld stitched/open skin seams and cap small remaining slits without distorting fine features."""
    V, F = np.asarray(mesh.vertices, dtype=np.float64).copy(), np.asarray(mesh.faces, dtype=np.int64).copy()
    b0 = len(_boundary_half_edges(F, len(V))[0])
    if b0 == 0:
        print("  [skin] weld+close seams: boundary_edges=0 (already closed)")
        return mesh
    y_min_orig, y_max_orig = float(V[:, 1].min()), float(V[:, 1].max())
    neck_sel = (V[:, 1] > 0.58) & (V[:, 1] < 0.70) & (np.abs(V[:, 0]) < 0.10)
    z_nm = 0.5 * (float(np.percentile(V[neck_sel, 2], 95)) + float(np.percentile(V[neck_sel, 2], 5))) if int(neck_sel.sum()) >= 20 else -0.065

    total_merges = 0
    for tol, use_wide, min_ndot, opp in ((2.0e-4, False, -1.1, False), (1.5e-3, True, -0.35, True), (4.0e-3, True, -0.35, True), (6.0e-3, True, -0.35, True)):
        pin_y = (V[:, 1] > y_min_orig + 0.003) & (V[:, 1] < y_max_orig - 0.003)
        allow = (pin_y & ~((np.abs(V[:, 0]) > 0.235) & (V[:, 1] < 0.265)) & (V[:, 1] > -0.60) & ~((V[:, 1] > 0.625) & (V[:, 2] > z_nm + 0.010)) & ~((V[:, 1] > 0.685) & (np.abs(V[:, 0]) > 0.050)) & (V[:, 1] < 0.705)) if use_wide else pin_y
        V, F, m_cnt = _weld_boundary_pass(V, F, tol=tol, allow_mask=allow, min_normal_dot=min_ndot, opposite_only=opp)
        total_merges += m_cnt
        if len(_boundary_half_edges(F, len(V))[0]) == 0:
            break
    capped = 0
    if len(_boundary_half_edges(F, len(V))[0]) > 0:
        V, F, capped = _cap_small_boundary_loops(V, F, max_loop_edges=250, max_chord=0.035)
    b1 = len(_boundary_half_edges(F, len(V))[0])
    print(f"  [skin] weld+close seams: boundary_edges {b0} -> {b1} (welded={total_merges}, capped_loops={capped})")
    return fix_outward_normals(trimesh.Trimesh(vertices=V, faces=F, process=False))


# ---------------------------------------------------------------------------
# Sampling, HC smoothing, fast voxel-hash push-out & final precise check
# ---------------------------------------------------------------------------


def _sample_outer_points(pts: np.ndarray, z_center: np.ndarray | float, x_center: np.ndarray | float = 0.0, n_y: int = 105, n_az: int = 48, az_range: tuple[float, float] = (-np.pi, np.pi)) -> np.ndarray:
    """Keep the single radially outermost point per (Y-slice, azimuth-bin) cell."""
    if len(pts) == 0:
        return pts
    dx, dz, y = pts[:, 0] - x_center, pts[:, 2] - z_center, pts[:, 1]
    y_min, y_max = float(y.min()), float(y.max())
    iy = np.clip(((y - y_min) / max(y_max - y_min, 1e-6) * n_y).astype(np.int64), 0, n_y - 1)
    az0, az1 = az_range
    iaz = np.clip(((np.arctan2(dx, dz) - az0) / max(az1 - az0, 1e-6) * n_az).astype(np.int64), 0, n_az - 1)
    cell = iy * n_az + iaz
    ord_i = np.lexsort((-(dx * dx + dz * dz), cell))
    return pts[ord_i[_first_of_runs(cell[ord_i])]]


def _voxel_max_reduce(points: np.ndarray, values: np.ndarray, radii: np.ndarray, voxel_size: float = 0.005):
    if len(points) == 0:
        return points, values, radii
    vc = np.floor((points - points.min(axis=0)) / voxel_size).astype(np.int64)
    keys = (vc[:, 0] * 100003 + vc[:, 1]) * 100003 + vc[:, 2]
    ord_k = np.lexsort((-values, keys))
    pick = ord_k[_first_of_runs(keys[ord_k])]
    return points[pick], values[pick], radii[pick]


def _build_unique_edges(n_verts: int, faces: np.ndarray):
    ea, eb = faces[:, [0, 1, 2]].ravel().astype(np.int64), faces[:, [1, 2, 0]].ravel().astype(np.int64)
    eu, ev = np.minimum(ea, eb), np.maximum(ea, eb)
    _, first_idx, cnts = np.unique(eu * n_verts + ev, return_index=True, return_counts=True)
    u, v = eu[first_idx], ev[first_idx]
    deg = np.bincount(u, minlength=n_verts).astype(np.float64) + np.bincount(v, minlength=n_verts).astype(np.float64)
    bdy = np.zeros(n_verts, dtype=bool)
    open_e = cnts == 1
    if np.any(open_e):
        bdy[u[open_e]] = bdy[v[open_e]] = True
    return u, v, deg, bdy


def hc_smooth_masked(verts: np.ndarray, faces: np.ndarray, weights: np.ndarray, iterations: int = 55, alpha: float = 0.004, beta: float = 0.45, edges_full=None) -> np.ndarray:
    """Volume-preserving HC Laplacian smoothing (Vollmer et al. 1999) with C2 mask."""
    n_v = len(verts)
    u, v, deg, bdy = _build_unique_edges(n_v, faces) if edges_full is None else edges_full
    inv_deg = np.where(deg > 0.0, 1.0 / np.maximum(deg, 1.0), 0.0)
    w = weights.astype(np.float64).copy()
    w[deg <= 0.0] = 0.0
    if np.any(bdy):
        w[bdy] = 0.0
    w3, O = w[:, None], verts.astype(np.float64)
    P, avg, b_avg = O.copy(), np.empty_like(O), np.empty_like(O)
    for _ in range(iterations):
        Q = P
        for c in range(3):
            avg[:, c] = (np.bincount(u, weights=Q[v, c], minlength=n_v) + np.bincount(v, weights=Q[u, c], minlength=n_v)) * inv_deg
        P_new = Q + w3 * (avg - Q)
        b = P_new - (alpha * O + (1.0 - alpha) * Q)
        for c in range(3):
            b_avg[:, c] = (np.bincount(u, weights=b[v, c], minlength=n_v) + np.bincount(v, weights=b[u, c], minlength=n_v)) * inv_deg
        P = P_new - w3 * (beta * b + (1.0 - beta) * b_avg)
    return P


def _smooth_push_out_skin(verts: np.ndarray, faces: np.ndarray, target_points: np.ndarray, guard_mask: np.ndarray, kernel_radii: np.ndarray, target_clearance: float = 0.0048, max_iters: int = 3, diff_iters: int = 20, edges_info=None) -> tuple[np.ndarray, float]:
    """Push skin outward with wide C2 kernels + Laplacian-diffused displacement field."""
    V = verts.astype(np.float64).copy()
    if len(target_points) == 0:
        return V, 0.0
    n_v = len(V)
    eu, ev, edeg = _build_unique_edges(n_v, faces)[:3] if edges_info is None else edges_info
    inv_edeg, total_max_disp = np.where(edeg > 0.0, 1.0 / np.maximum(edeg, 1.0), 0.0), 0.0

    for _ in range(max_iters):
        _, vn = compute_mesh_normals(V, faces)
        vn_sm = vn.copy()
        for _ in range(3):
            for c in range(3):
                vn_sm[:, c] = (np.bincount(eu, weights=vn_sm[ev, c], minlength=n_v) + np.bincount(ev, weights=vn_sm[eu, c], minlength=n_v)) * inv_edeg
        vn_len = np.linalg.norm(vn_sm, axis=1, keepdims=True)
        vn_dir = np.divide(vn_sm, vn_len, out=vn.copy(), where=vn_len > 1e-12)

        _, idx = _VoxelHash(V, cell_size=0.025, coarse_cell=0.075).query_1(target_points)
        valid = idx >= 0
        if not np.any(valid):
            break
        scl, iv = np.full(len(target_points), np.inf), idx[valid]
        scl[valid] = np.einsum("ij,ij->i", V[iv] - target_points[valid], vn[iv])
        near_guard = np.zeros(len(target_points), dtype=bool)
        near_guard[valid] = guard_mask[iv] > 0.25
        viol = near_guard & (scl < target_clearance)
        if not np.any(viol):
            break

        need_raw = np.minimum((target_clearance - scl[viol]) * 1.18, 0.028)
        Q_v, need_v, rad_v = _voxel_max_reduce(V[idx[viol]], need_raw, kernel_radii[viol], voxel_size=0.008)
        r_max = float(rad_v.max())
        bb_min, bb_max = Q_v.min(axis=0) - r_max, Q_v.max(axis=0) + r_max
        cand_i = np.flatnonzero(np.all((V >= bb_min) & (V <= bb_max), axis=1) & (guard_mask > 0.0))
        if len(cand_i) == 0:
            break

        V_cand = V[cand_i]
        V_cand_n2, push_cand = np.einsum("ij,ij->i", V_cand, V_cand), np.zeros(len(cand_i), dtype=np.float64)
        for s in range(0, len(Q_v), 128):
            Qc, nc, inv_rc = Q_v[s : s + 128], need_v[s : s + 128], 1.0 / rad_v[s : s + 128]
            Qc_n2 = np.einsum("ij,ij->i", Qc, Qc)
            d = np.sqrt(np.maximum(0.0, V_cand_n2[:, None] + Qc_n2[None, :] - 2.0 * (V_cand @ Qc.T)))
            np.maximum(push_cand, np.max(smoothstep5(1.0 - d * inv_rc[None, :]) * nc[None, :], axis=1), out=push_cand)

        push = np.zeros(n_v, dtype=np.float64)
        push[cand_i] = push_cand
        for _ in range(diff_iters):
            push = (np.bincount(eu, weights=push[ev], minlength=n_v) + np.bincount(ev, weights=push[eu], minlength=n_v)) * inv_edeg

        step_disp = push * guard_mask
        step_max = float(step_disp.max())
        total_max_disp = max(total_max_disp, step_max)
        if step_max < 1e-5:
            break
        V = V + step_disp[:, None] * vn_dir
    return V, total_max_disp


def _build_vertex_to_faces(n_verts: int, faces: np.ndarray):
    f_rep, v_flat = np.repeat(np.arange(len(faces), dtype=np.int64), 3), faces.ravel().astype(np.int64)
    order = np.argsort(v_flat)
    counts = np.bincount(v_flat[order], minlength=n_verts).astype(np.int64)
    starts = np.zeros(n_verts, dtype=np.int64)
    if n_verts > 1:
        starts[1:] = np.cumsum(counts[:-1])
    return starts, counts, f_rep[order]


def _closest_point_on_triangles(P: np.ndarray, A: np.ndarray, B: np.ndarray, C: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Vectorized closest point Q on triangle (A, B, C) to point P (Ericson 5.1.5)."""
    ab, ac, ap, bp, cp = B - A, C - A, P - A, P - B, P - C
    d1, d2 = np.einsum("ij,ij->i", ab, ap), np.einsum("ij,ij->i", ac, ap)
    d3, d4 = np.einsum("ij,ij->i", ab, bp), np.einsum("ij,ij->i", ac, bp)
    d5, d6 = np.einsum("ij,ij->i", ab, cp), np.einsum("ij,ij->i", ac, cp)
    vc, vb, va = d1 * d4 - d3 * d2, d5 * d2 - d1 * d6, d3 * d6 - d5 * d4
    denom = va + vb + vc
    safe_d = np.where(np.abs(denom) > 1e-18, denom, 1.0)
    bary = np.stack([1.0 - (vb + vc) / safe_d, vb / safe_d, vc / safe_d], axis=1)

    for mask, num, den, col_a, col_b in (
        ((va <= 0.0) & ((d4 - d3) >= 0.0) & ((d5 - d6) >= 0.0), d4 - d3, (d4 - d3) + (d5 - d6), 1, 2),
        ((vb <= 0.0) & (d2 >= 0.0) & (d6 <= 0.0), d2, d2 - d6, 0, 2),
        ((vc <= 0.0) & (d1 >= 0.0) & (d3 <= 0.0), d1, d1 - d3, 0, 1),
    ):
        if np.any(mask):
            dm = den[mask]
            t = np.clip(np.divide(num[mask], dm, out=np.zeros_like(dm), where=np.abs(dm) > 1e-18), 0.0, 1.0)
            bary[mask] = 0.0
            bary[mask, col_a], bary[mask, col_b] = 1.0 - t, t

    bary[(d6 >= 0.0) & (d5 <= d6)] = (0.0, 0.0, 1.0)
    bary[(d3 >= 0.0) & (d4 <= d3)] = (0.0, 1.0, 0.0)
    bary[(d1 <= 0.0) & (d2 <= 0.0)] = (1.0, 0.0, 0.0)
    return bary[:, 0:1] * A + bary[:, 1:2] * B + bary[:, 2:3] * C, bary


def _precise_clearance_check(points: np.ndarray, verts: np.ndarray, faces: np.ndarray, fn: np.ndarray, vn: np.ndarray, skin_hash: _VoxelHash, v2f, close_thresh: float = 0.015) -> tuple[np.ndarray, np.ndarray]:
    """Run precise 1-ring point-to-triangle signed clearance on points < close_thresh."""
    n_p = len(points)
    if n_p == 0:
        return np.empty(0), np.empty(0, dtype=np.int64)
    _, idx_near = skin_hash.query_1(points)
    valid, cl_out = idx_near >= 0, np.full(n_p, np.inf)
    if np.any(valid):
        iv = idx_near[valid]
        cl_out[valid] = np.einsum("ij,ij->i", verts[iv] - points[valid], vn[iv])
    act_idx = np.flatnonzero(valid & (cl_out < close_thresh))
    if len(act_idx) == 0:
        return cl_out, idx_near

    v2f_starts, v2f_counts, v2f_faces = v2f
    P_act, v_near = points[act_idx], idx_near[act_idx]
    counts = v2f_counts[v_near]
    total = int(counts.sum())
    if total == 0:
        return cl_out, idx_near

    q_pairs = np.repeat(np.arange(len(P_act), dtype=np.int64), counts)
    cum = np.cumsum(counts)
    g_starts = np.empty_like(cum)
    g_starts[0], g_starts[1:] = 0, cum[:-1]
    f_pairs = v2f_faces[np.repeat(v2f_starts[v_near], counts) + (np.arange(total, dtype=np.int64) - np.repeat(g_starts, counts))]
    fc = faces[f_pairs]
    Qc, bc = _closest_point_on_triangles(P_act[q_pairs], verts[fc[:, 0]], verts[fc[:, 1]], verts[fc[:, 2]])
    d2 = np.einsum("ij,ij->i", P_act[q_pairs] - Qc, P_act[q_pairs] - Qc)

    ord_c = np.lexsort((d2, q_pairs))
    qs = q_pairs[ord_c]
    first = _first_of_runs(qs)
    pick, qu = ord_c[first], qs[first]
    Q_best, bary_best, f_best = Qc[pick], bc[pick], f_pairs[pick]
    fc_best = faces[f_best]
    n_v = bary_best[:, 0:1] * vn[fc_best[:, 0]] + bary_best[:, 1:2] * vn[fc_best[:, 1]] + bary_best[:, 2:3] * vn[fc_best[:, 2]]
    n_sign = np.where((bary_best.min(axis=1) > 1e-5)[:, None], fn[f_best], n_v)
    dist = np.sqrt(d2[pick])
    cl_out[act_idx[qu]] = np.where(np.einsum("ij,ij->i", Q_best - P_act[qu], n_sign) >= 0.0, dist, -dist)
    return cl_out, idx_near


# ---------------------------------------------------------------------------
# Clinical skin reshaping (C2, symmetric, wraps breast fat + clears all organs)
# ---------------------------------------------------------------------------


def _measure_body_profiles(verts: np.ndarray) -> dict[str, np.ndarray | float]:
    ax, y, z = np.abs(verts[:, 0]), verts[:, 1], verts[:, 2]
    y_prof = np.linspace(-0.15, 0.72, 175)
    z_front, z_mid = np.full_like(y_prof, np.nan), np.full_like(y_prof, np.nan)
    for i, yk in enumerate(y_prof):
        sel = (np.abs(y - yk) < 0.018) & (ax < (0.08 if yk > 0.54 else 0.135))
        if int(sel.sum()) >= 20:
            zf, zb = float(np.percentile(z[sel], 95)), float(np.percentile(z[sel], 5))
            z_front[i], z_mid[i] = zf, 0.5 * (zf + zb)

    def _fill(arr, fb, sig):
        ok = ~np.isnan(arr)
        return _gaussian_1d(np.interp(y_prof, y_prof[ok], arr[ok]), sig) if np.any(ok) else np.full_like(arr, fb)

    z_front, z_mid = _fill(z_front, 0.04, 4.0), _fill(z_mid, -0.065, 5.0)
    y_sp, x_sp = np.linspace(-0.10, 0.56, 67), np.full(67, np.nan)
    bins = np.linspace(0.11, 0.32, 53)
    bc = 0.5 * (bins[:-1] + bins[1:])
    for i, yk in enumerate(y_sp):
        if not (0.06 <= yk <= 0.37):
            continue
        sel = (np.abs(y - yk) < 0.015) & (ax >= 0.11) & (ax <= 0.32)
        if int(sel.sum()) < 30:
            continue
        hist, _ = np.histogram(ax[sel], bins=bins)
        best_len, best_mid, cur = 0, np.nan, -1
        for bi in range(len(hist)):
            if hist[bi] <= 1:
                cur = bi if cur < 0 else cur
            elif cur >= 0:
                mx = 0.5 * (bc[cur] + bc[bi - 1])
                if int(hist[:cur].sum()) >= 5 and int(hist[bi:].sum()) >= 5 and 0.14 <= mx <= 0.27 and (bi - cur) > best_len:
                    best_len, best_mid = bi - cur, mx
                cur = -1
        if not np.isnan(best_mid):
            x_sp[i] = best_mid

    ok_sp = ~np.isnan(x_sp)
    if np.any(ok_sp):
        x_sp_fill = _gaussian_1d(np.clip(np.maximum(np.interp(y_sp, y_sp[ok_sp], x_sp[ok_sp]), 0.145 + 0.085 * smoothstep5((0.06 - y_sp) / 0.08)), 0.140, 0.260), 2.5)
    else:
        x_sp_fill = np.clip(0.165 + np.maximum(0.0, 0.37 - y_sp) * 0.22, 0.150, 0.245)

    hip_sel = (y > -0.035) & (y < 0.045) & (ax < 0.23)
    ub_sel = (y > 0.315) & (y < 0.348) & (ax < 0.06)
    return {
        "y_prof": y_prof, "z_mid": z_mid, "y_sp": y_sp, "x_sp": x_sp_fill,
        "hip_hw": float(np.percentile(ax[hip_sel], 97)) if int(hip_sel.sum()) >= 30 else 0.180,
        "z_underbust": float(np.percentile(z[ub_sel], 92)) if int(ub_sel.sum()) >= 15 else float(np.interp(0.33, y_prof, z_front)),
    }


def _measure_arm_axis(verts: np.ndarray, y_sp: np.ndarray, x_sp: np.ndarray, z_mid_fn):
    ax, y, z = np.abs(verts[:, 0]), verts[:, 1], verts[:, 2]
    yg = np.linspace(0.20, 0.52, 33)
    xa, za = np.full_like(yg, np.nan), np.full_like(yg, np.nan)
    for i, yk in enumerate(yg):
        sel = (np.abs(y - yk) < 0.016) & (ax > float(np.interp(yk, y_sp, x_sp)) + 0.005) & (ax < 0.38)
        if int(sel.sum()) >= 15:
            xa[i], za[i] = float(np.mean(ax[sel])), float(np.mean(z[sel]))
    ok = ~np.isnan(xa)
    if np.any(ok):
        return yg, _gaussian_1d(np.interp(yg, yg[ok], xa[ok]), 2.0), _gaussian_1d(np.interp(yg, yg[ok], za[ok]), 2.0)
    return yg, 0.19 + (0.50 - yg) * 0.35, z_mid_fn(yg)


def _dilate4(mask: np.ndarray) -> np.ndarray:
    d = np.zeros_like(mask)
    d[1:, :] |= mask[:-1, :]
    d[:-1, :] |= mask[1:, :]
    d[:, 1:] |= mask[:, :-1]
    d[:, :-1] |= mask[:, 1:]
    return d


def _build_breast_envelope(verts: np.ndarray, fat_sym: np.ndarray, z_rib: float, w_torso_only: np.ndarray, d_target: float = 0.0053):
    """Construct C2 mannequin breast target radius grid r_target(theta, y) around (0, z_rib)."""
    fx, fy, fz = np.abs(fat_sym[:, 0]), fat_sym[:, 1], fat_sym[:, 2] - z_rib
    fr, fth = np.hypot(fx, fz), np.arctan2(fx, np.maximum(fz, 1e-6))
    fat_min_y, fat_max_y = float(fy.min()), float(fy.max())

    t0, t1, nt = 0.0, 1.48, 99
    y0, y1 = min(0.28, fat_min_y - 0.055), max(0.58, fat_max_y + 0.060)
    ny = max(101, int(round((y1 - y0) / 0.003)) + 1)
    t_grid, y_grid = np.linspace(t0, t1, nt), np.linspace(y0, y1, ny)
    dt, dy = t_grid[1] - t_grid[0], y_grid[1] - y_grid[0]

    # 1. Exact 3D spherical dilation of symmetrized fat onto (theta, y) grid.
    r_fat_dil = np.zeros((nt, ny), dtype=np.float64)
    it_base, iy_base = np.round((fth - t0) / dt).astype(np.int64), np.round((fy - y0) / dy).astype(np.int64)
    d2_targ = d_target * d_target
    for off_t in range(-4, 5):
        it = np.clip(it_base + off_t, 0, nt - 1)
        dth2 = (fr * (t_grid[it] - fth)) ** 2
        for off_y in range(-4, 5):
            iy = np.clip(iy_base + off_y, 0, ny - 1)
            s2 = dth2 + (y_grid[iy] - fy) ** 2
            valid = s2 < d2_targ
            if np.any(valid):
                np.maximum.at(r_fat_dil, (it[valid], iy[valid]), fr[valid] + np.sqrt(d2_targ - s2[valid]))
    has_fat = r_fat_dil > 0.0

    # 2. Measure current smooth base chest radius from torso skin + diffuse empty cells.
    sx, sy, sz = np.abs(verts[:, 0]), verts[:, 1], verts[:, 2] - z_rib
    sr, sth = np.hypot(sx, sz), np.arctan2(sx, np.maximum(sz, 1e-6))
    csel = (w_torso_only > 0.5) & (sz > 0.005) & (sy >= y0 - 0.01) & (sy <= y1 + 0.01) & (sth <= t1 + 0.02)
    r_sum, r_cnt = np.zeros((nt, ny)), np.zeros((nt, ny))
    if np.any(csel):
        sit = np.clip(np.round((sth[csel] - t0) / dt).astype(np.int64), 0, nt - 1)
        siy = np.clip(np.round((sy[csel] - y0) / dy).astype(np.int64), 0, ny - 1)
        np.add.at(r_sum, (sit, siy), sr[csel])
        np.add.at(r_cnt, (sit, siy), 1.0)
    r_chest, occ = np.zeros((nt, ny)), r_cnt > 0
    r_chest[occ] = r_sum[occ] / r_cnt[occ]
    if np.any(occ) and not np.all(occ):
        vc = occ.astype(np.float64)
        for _ in range(nt + ny):
            if np.all(vc > 0.5):
                break
            pv, pw = np.pad(r_chest * vc, 1), np.pad(vc, 1)
            num = pv[:-2, 1:-1] + pv[2:, 1:-1] + pv[1:-1, :-2] + pv[1:-1, 2:]
            den = pw[:-2, 1:-1] + pw[2:, 1:-1] + pw[1:-1, :-2] + pw[1:-1, 2:]
            fill = (vc < 0.5) & (den > 0.5)
            r_chest[fill], vc[fill] = num[fill] / den[fill], 1.0
    r_chest = _gaussian_2d(r_chest, 2.2, 2.2, reflect_0_low=True)

    TT, YY = np.meshgrid(t_grid, y_grid, indexing="ij")
    w_imf = smooth_bump(YY, fat_min_y - 0.010, 0.024) * smooth_band(TT, 0.06, 0.22, 0.88, 1.18)
    w_sternum = (1.0 - smoothstep5((TT - 0.02) / 0.14)) * smooth_band(YY, fat_min_y - 0.02, fat_min_y + 0.03, fat_max_y - 0.05, fat_max_y + 0.02)
    r_chest_sc = r_chest - 0.0055 * w_imf - 0.0040 * w_sternum

    # 3. Exact boundary-accelerated 2D distance fields for core_mask and outer blend.
    r_typ = float(np.median(fr)) if len(fr) > 0 else 0.15
    grid_pts = np.stack([(TT * r_typ).ravel(), YY.ravel()], axis=1)
    fat_cells, out_cells = np.flatnonzero(has_fat.ravel()), np.flatnonzero((~has_fat).ravel())
    out_bdy = np.flatnonzero(((~has_fat) & _dilate4(has_fat)).ravel())
    fat_bdy = np.flatnonzero((has_fat & _dilate4(~has_fat)).ravel())

    dist_in = np.zeros(len(grid_pts))
    if len(out_bdy) > 0 and len(fat_cells) > 0:
        ob_pts = grid_pts[out_bdy]
        for s in range(0, len(fat_cells), 1024):
            fi = fat_cells[s : s + 1024]
            diff = grid_pts[fi, None, :] - ob_pts[None, :, :]
            dist_in[fi] = np.sqrt(np.einsum("ijk,ijk->ij", diff, diff).min(axis=1))
    core_mask = smoothstep5((dist_in.reshape(nt, ny) - 0.006) / 0.016)

    # 4. Smooth breast surface inside fat footprint (3-8 mm clearance, zero perimeter trench).
    fat_f = has_fat.astype(np.float64)
    num_f, den_f = _gaussian_2d(r_fat_dil * fat_f, 2.4, 2.4, reflect_0_low=True), _gaussian_2d(fat_f, 2.4, 2.4, reflect_0_low=True)
    r_fat_cl = np.clip(np.divide(num_f, den_f, out=r_chest_sc.copy(), where=den_f > 1e-4), r_fat_dil - 0.0006, r_fat_dil + 0.0014)
    r_upper = (1.0 - core_mask) * np.maximum(r_chest_sc, r_fat_cl) + core_mask * (r_fat_dil + 0.0012)
    r_fat_env = np.where(has_fat, np.maximum(r_fat_cl, np.minimum(r_chest_sc, r_upper)), r_chest_sc)

    # 5. Direction-dependent smooth blend from fat boundary into chest.
    delta_full = (r_fat_env - r_chest_sc).ravel()
    dist_m, nearest_delta = np.zeros(len(grid_pts)), delta_full.copy()
    if len(fat_bdy) > 0 and len(out_cells) > 0:
        fb_pts, fb_delta = grid_pts[fat_bdy], delta_full[fat_bdy]
        for s in range(0, len(out_cells), 1024):
            oi = out_cells[s : s + 1024]
            diff = grid_pts[oi, None, :] - fb_pts[None, :, :]
            d2 = np.einsum("ijk,ijk->ij", diff, diff)
            ai = np.argmin(d2, axis=1)
            dist_m[oi], nearest_delta[oi] = np.sqrt(d2[np.arange(len(oi)), ai]), fb_delta[ai]
    L_blend = np.clip(
        0.032 - 0.012 * smoothstep5((fat_min_y + 0.008 - YY) / 0.025)
        + 0.016 * smoothstep5((YY - (fat_max_y - 0.06)) / 0.06)
        - 0.010 * (1.0 - smoothstep5((TT - 0.05) / 0.18)),
        0.018, 0.052,
    )
    r_target = _gaussian_2d(r_chest_sc + smoothstep5(1.0 - dist_m.reshape(nt, ny) / L_blend) * nearest_delta.reshape(nt, ny), 1.5, 1.5, reflect_0_low=True)
    r_target = _gaussian_2d(np.where(has_fat, np.maximum(r_target, r_fat_dil - 0.0005), r_target), 0.8, 0.8, reflect_0_low=True)
    return r_target, core_mask, t0, dt, y0, dy, y1, fat_min_y, fat_max_y


def _apply_hip_line_correction(
    verts: np.ndarray,
    faces: np.ndarray,
    edges_full,
    v2f,
    orig_ax: np.ndarray,
    orig_y: np.ndarray,
    org_sampled: np.ndarray,
    w_organ_guard: np.ndarray,
) -> np.ndarray:
    """Apply a C2 lateral hip-line S-curve correction preserving L/R offset and organ clearance.

    Runs after the final HC smoothing pass and before the precise 1-ring organ clearance check.
    Modifies only X on lateral hip flanks for y in (-0.130, 0.255), leaving waist (y=0.255),
    breasts, belly midline, back midline, hands, arms, legs, neck, face, and height untouched.
    """
    t_step = time.perf_counter()
    vx, vy = verts[:, 0], verts[:, 1]

    # 1. Per-side torso-vs-arm/hand gap detection on current vertices (accounts for L/R X offset).
    y_gap = np.linspace(-0.20, 0.30, 101)
    bins = np.linspace(0.08, 0.34, 53)
    bc = 0.5 * (bins[:-1] + bins[1:])
    x_lo_sides: dict[float, tuple[np.ndarray, np.ndarray]] = {}
    for side_s in (1.0, -1.0):
        x_t_max = np.full(len(y_gap), np.nan)
        x_a_min = np.full(len(y_gap), 0.240)
        sx = side_s * vx
        for i, yk in enumerate(y_gap):
            sel = (np.abs(vy - yk) < 0.015) & (sx >= 0.08) & (sx <= 0.34)
            if not np.any(sel):
                continue
            hist, _ = np.histogram(sx[sel], bins=bins)
            last_t, empty_run, first_a = -1, 0, -1
            for bi in range(len(hist)):
                if hist[bi] > 0:
                    if empty_run >= 3 and last_t >= 0:
                        first_a = bi
                        break
                    if bc[bi] <= 0.228:
                        last_t = bi
                        empty_run = 0
                    else:
                        if first_a < 0:
                            first_a = bi
                        break
                elif last_t >= 0:
                    empty_run += 1
            if last_t >= 0:
                x_t_max[i] = float(bins[last_t + 1])
            if first_a >= 0:
                x_a_min[i] = float(bins[first_a])
        ok_t = ~np.isnan(x_t_max)
        if np.any(ok_t):
            x_t_max = np.interp(y_gap, y_gap[ok_t], x_t_max[ok_t])
        else:
            x_t_max = np.full_like(y_gap, 0.205)
        x_lo = _gaussian_1d(np.maximum(_gaussian_1d(x_t_max, 2.0), x_t_max) + 0.007, 1.5)
        x_hi_raw = np.minimum(x_lo + 0.022, np.maximum(x_lo + 0.006, np.minimum(x_a_min - 0.004, 0.234)))
        x_hi = np.maximum(np.minimum(_gaussian_1d(x_hi_raw, 1.5), x_hi_raw), x_lo + 0.006)
        x_lo_sides[side_s] = (x_lo, x_hi)

    fade_lo = np.where(vx >= 0.0, np.interp(vy, y_gap, x_lo_sides[1.0][0]), np.interp(vy, y_gap, x_lo_sides[-1.0][0]))
    fade_hi = np.where(vx >= 0.0, np.interp(vy, y_gap, x_lo_sides[1.0][1]), np.interp(vy, y_gap, x_lo_sides[-1.0][1]))
    w_hand_safe = 1.0 - smoothstep5((orig_ax - 0.228) / 0.012) * smoothstep5((0.280 - orig_y) / 0.030)
    w_hip_torso = (1.0 - smoothstep5((np.abs(vx) - fade_lo) / np.maximum(fade_hi - fade_lo, 0.006))) * w_hand_safe

    # 2. Exact horizontal edge-slice silhouette on a fine 2 mm height grid (no vertex-binning noise).
    y_g = np.linspace(-0.20, 0.30, 251)
    y_g0, y_dy = float(y_g[0]), float(y_g[1] - y_g[0])
    eu, ev = edges_full[0], edges_full[1]
    ey_lo, ey_hi = np.minimum(vy[eu], vy[ev]), np.maximum(vy[eu], vy[ev])
    e_keep = (w_hip_torso[eu] > 0.5) & (w_hip_torso[ev] > 0.5) & (ey_hi >= y_g[0]) & (ey_lo <= y_g[-1])
    eu_t, ev_t = eu[e_keep], ev[e_keep]
    if len(eu_t) == 0:
        return verts

    def _measure_sides(v_arr: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        vxa, vya = v_arr[:, 0], v_arr[:, 1]
        swap = vya[eu_t] > vya[ev_t]
        a_e = np.where(swap, ev_t, eu_t)
        b_e = np.where(swap, eu_t, ev_t)
        ey0, ey1 = vya[a_e], vya[b_e]
        ex0, ex1 = vxa[a_e], vxa[b_e]
        edy = ey1 - ey0
        x_p, x_n = np.full(len(y_g), np.nan), np.full(len(y_g), np.nan)
        for i, yk in enumerate(y_g):
            hit = (ey0 <= yk) & (ey1 >= yk)
            if not np.any(hit):
                continue
            dh = edy[hit]
            t = np.divide(yk - ey0[hit], dh, out=np.full(len(dh), 0.5), where=dh > 1e-12)
            xc = ex0[hit] + t * (ex1[hit] - ex0[hit])
            xp_m, xn_m = float(xc.max()), float((-xc).max())
            if xp_m > 0.05:
                x_p[i] = xp_m
            if xn_m > 0.05:
                x_n[i] = xn_m
        for arr in (x_p, x_n):
            ok = ~np.isnan(arr)
            if np.any(ok) and not np.all(ok):
                arr[~ok] = np.interp(y_g[~ok], y_g[ok], arr[ok])
            elif not np.any(ok):
                arr[:] = 0.16
        return x_p, x_n

    x_pos_raw, x_neg_raw = _measure_sides(verts)
    x_pos_sm = _gaussian_1d(x_pos_raw, 2.0)
    x_neg_sm = _gaussian_1d(x_neg_raw, 2.0)
    w_avg_sm = 0.5 * (x_pos_sm + x_neg_sm)
    x_off_raw = 0.5 * (x_pos_sm - x_neg_sm)

    # Smooth the L/R centerline offset while preserving exact values at y=0.255 and y=-0.100.
    x_off_sm = _gaussian_1d(x_off_raw, 12.0)
    off_top = float(np.interp(0.255, y_g, x_off_raw - x_off_sm))
    off_bot = float(np.interp(-0.100, y_g, x_off_raw - x_off_sm))
    t_anc = (y_g - (-0.100)) / (0.255 - (-0.100))
    x_off_targ_g = x_off_sm + (off_bot + (off_top - off_bot) * t_anc)

    # 3. C2 target S-curve half-width (waist 124.8 mm at y=0.255 -> upper thigh 196.5 mm at y=-0.100).
    # Max 10 mm slope change is <= 0.63 mm/10mm (well below the 1.2 mm/10mm limit).
    hip_y_k = np.array([
        -0.140, -0.130, -0.120, -0.110,
        -0.100, -0.090, -0.080, -0.070, -0.060, -0.050, -0.040, -0.030, -0.020, -0.010,
         0.000,  0.010,  0.020,  0.030,  0.040,  0.050,  0.060,  0.070,  0.080,  0.090,
         0.100,  0.110,  0.120,  0.130,  0.140,  0.150,  0.160,  0.170,  0.180,  0.190,
         0.200,  0.210,  0.220,  0.230,  0.240,  0.250,  0.255,  0.260,
    ], dtype=np.float64)
    hip_w_k = np.array([
        195.75, 196.55, 197.00, 196.72,
        196.50, 196.43, 196.37, 196.29, 196.16, 195.95, 195.62, 195.18, 194.60, 193.88,
        193.00, 191.95, 190.65, 189.05, 187.15, 184.95, 182.50, 179.85, 177.05, 174.10,
        171.00, 167.70, 164.25, 160.65, 156.90, 153.00, 149.00, 145.00, 141.10, 137.40,
        134.00, 131.05, 128.60, 126.75, 125.50, 124.88, 124.80, 124.88,
    ], dtype=np.float64) * 1e-3

    w_spline_g = _cubic_spline_1d(hip_y_k, hip_w_k, y_g)
    e_top = float(np.interp(0.255, y_g, w_avg_sm)) - 0.12480
    e_bot = float(np.interp(-0.100, y_g, w_avg_sm)) - 0.19650
    w_targ_g = w_spline_g + (e_bot + (e_top - e_bot) * t_anc)

    x_pos_targ_g = w_targ_g + x_off_targ_g
    x_neg_targ_g = w_targ_g - x_off_targ_g

    # Support ends at y_g=-0.125 and y_g=0.251 so 1D cubic B-spline (+/-4 mm) is identically 0
    # for all y <= -0.130 and y >= 0.255 (waist and legs strictly unchanged).
    w_y_base = smoothstep5((y_g - (-0.125)) / 0.035) * smoothstep5((0.251 - y_g) / 0.030)
    delta_pos_base_g = (x_pos_targ_g - x_pos_sm) * w_y_base
    delta_neg_base_g = (x_neg_targ_g - x_neg_sm) * w_y_base

    # 4. C2 lateral flank falloff: 0 on front/back centerlines (|x_rel| <= 0.18*w), 1 on outer flank (>= 0.84*w).
    x_off_v = _bspline1d_eval(x_off_targ_g, vy, y_g0, y_dy)
    w_avg_v = np.maximum(_bspline1d_eval(w_avg_sm, vy, y_g0, y_dy), 0.10)
    x_rel_v = vx - x_off_v
    s_v = np.where(x_rel_v >= 0.0, 1.0, -1.0)
    w_flank = smoothstep5((np.abs(x_rel_v) / w_avg_v - 0.18) / 0.66)
    w_lat_v = w_flank * w_hip_torso
    active_v = (vy > -0.132) & (vy < 0.257) & (w_lat_v > 0.0)

    def _apply_deltas(d_pos_g: np.ndarray, d_neg_g: np.ndarray) -> np.ndarray:
        v_out = verts.copy()
        if np.any(active_v):
            d_pos = _bspline1d_eval(d_pos_g, vy[active_v], y_g0, y_dy)
            d_neg = _bspline1d_eval(d_neg_g, vy[active_v], y_g0, y_dy)
            d_side = np.where(s_v[active_v] > 0.0, d_pos, d_neg)
            v_out[active_v, 0] += s_v[active_v] * d_side * w_lat_v[active_v]
        return v_out

    # 5. Iterative pelvis/organ clearance via wide smooth curve lifting (sigma=65 mm, no local bulges).
    lift_pos_g = np.zeros_like(y_g)
    lift_neg_g = np.zeros_like(y_g)
    env_lift_g = smoothstep5((0.251 - y_g) / 0.101) * smoothstep5((y_g - (-0.125)) / 0.085)
    verts_cur = _apply_deltas(delta_pos_base_g, delta_neg_base_g)

    if len(org_sampled) > 0:
        hip_org_mask = (org_sampled[:, 1] >= -0.15) & (org_sampled[:, 1] <= 0.27) & (np.abs(org_sampled[:, 0]) < 0.225)
        org_hip = org_sampled[hip_org_mask]
    else:
        org_hip = np.empty((0, 3), dtype=np.float64)

    if len(org_hip) > 0:
        fn_0, vn_0 = compute_mesh_normals(verts, faces)
        hash_0 = _VoxelHash(verts, cell_size=0.025, coarse_cell=0.075)
        cl_0, near_0 = _precise_clearance_check(org_hip, verts, faces, fn_0, vn_0, hash_0, v2f, close_thresh=0.020)
        org_guarded = (near_0 >= 0) & (w_organ_guard[np.maximum(near_0, 0)] > 0.25)

        for _ in range(6):
            fn_t, vn_t = compute_mesh_normals(verts_cur, faces)
            hash_t = _VoxelHash(verts_cur, cell_size=0.025, coarse_cell=0.075)
            cl_t, near_t = _precise_clearance_check(org_hip, verts_cur, faces, fn_t, vn_t, hash_t, v2f, close_thresh=0.015)
            valid_t = org_guarded & (near_t >= 0)
            if not np.any(valid_t):
                break
            iv_t = np.maximum(near_t, 0)
            env_v_t = np.interp(verts_cur[iv_t, 1], y_g, env_lift_g)
            eff_k = (s_v[iv_t] * vn_t[iv_t, 0]) * w_lat_v[iv_t]
            cl_goal = np.where(eff_k >= 0.30, 0.0044, 0.0038)
            cl_goal = np.minimum(cl_goal, np.maximum(0.0038, cl_0 - 0.0001))
            viol = (
                valid_t
                & (env_v_t >= 0.35)
                & (eff_k >= 0.15)
                & (cl_t < cl_goal)
                & ((cl_t < cl_0 - 0.00015) | ((eff_k >= 0.30) & (cl_t < 0.0037)) | ((cl_t < 0.0036) & (cl_t < cl_0)))
            )
            if not np.any(viol):
                break

            updated = False
            for side_s, lift_arr in ((1.0, lift_pos_g), (-1.0, lift_neg_g)):
                sv_mask = viol & (s_v[iv_t] * side_s > 0.0)
                if not np.any(sv_mask):
                    continue
                idx_s = np.flatnonzero(sv_mask)
                deficit = cl_goal[idx_s] - cl_t[idx_s]
                req = np.minimum(deficit / np.maximum(eff_k[idx_s], 0.30), 0.009)
                arg_b = int(np.argmax(req))
                j_best = int(idx_s[arg_b])
                req_best = float(req[arg_b])
                if req_best < 1e-4:
                    continue
                y_c = float(verts_cur[iv_t[j_best], 1])
                env_c = float(env_v_t[j_best])
                amp = min(1.08 * req_best / env_c, 0.009)
                lift_arr += amp * np.exp(-0.5 * ((y_g - y_c) / 0.065) ** 2) * env_lift_g
                updated = True
            if not updated:
                break
            verts_cur = _apply_deltas(delta_pos_base_g + lift_pos_g, delta_neg_base_g + lift_neg_g)

    x_pos_post, x_neg_post = _measure_sides(verts_cur)
    idx_10 = np.arange(40, 226, 5)  # y = -0.12 to +0.25 in 10 mm steps
    d2_pos = float(np.max(np.abs(np.diff(x_pos_post[idx_10], 2)))) * 1000.0
    d2_neg = float(np.max(np.abs(np.diff(x_neg_post[idx_10], 2)))) * 1000.0
    print(
        f"  [skin] hip-line S-curve ({time.perf_counter() - t_step:.2f}s): "
        f"lift_max=(+{lift_pos_g.max()*1000:.2f}, -{lift_neg_g.max()*1000:.2f}) mm, "
        f"max_d2=(+{d2_pos:.2f}, -{d2_neg:.2f}) mm/10mm"
    )
    return verts_cur


def _reshape_skin(skin: trimesh.Trimesh, fat_sym: np.ndarray, organ_verts: np.ndarray | None) -> trimesh.Trimesh:
    """Apply smooth, C2, left-right symmetric clinical reshaping to the outer skin."""
    t_step = time.perf_counter()
    verts, faces = np.asarray(skin.vertices, dtype=np.float64).copy(), np.asarray(skin.faces, dtype=np.int64).copy()
    n_v = len(verts)
    min_y_pre, max_y_pre = float(verts[:, 1].min()), float(verts[:, 1].max())

    prof = _measure_body_profiles(verts)
    y_prof, z_mid_arr, y_sp, x_sp = prof["y_prof"], prof["z_mid"], prof["y_sp"], prof["x_sp"]
    hip_hw, z_underbust = float(prof["hip_hw"]), float(prof["z_underbust"])
    z_mid_at = lambda yv: np.interp(yv, y_prof, z_mid_arr)
    x_split_at = lambda yv: np.interp(yv, y_sp, x_sp)

    orig_x, orig_ax = verts[:, 0].copy(), np.abs(verts[:, 0])
    orig_y, orig_z = verts[:, 1].copy(), verts[:, 2].copy()
    orig_zmid, orig_xsp = z_mid_at(orig_y), x_split_at(orig_y)

    # Immutable-zone C2 masks (0 on hands/wrists, feet/ankles, face features, crown/soles).
    hand_x0 = np.clip(orig_xsp - 0.005, 0.215, 0.225)
    w_no_hand = 1.0 - smoothstep5((orig_ax - hand_x0) / (0.240 - hand_x0)) * smoothstep5((0.280 - orig_y) / 0.030)
    w_no_feet = smoothstep5((orig_y - (-0.58)) / 0.10)
    w_no_face = (1.0 - smoothstep5((orig_y - 0.645) / 0.048)) * (1.0 - smoothstep5((orig_y - 0.615) / 0.030) * smoothstep5((orig_z - (orig_zmid + 0.035)) / 0.030) * (1.0 - smoothstep5((orig_ax - 0.040) / 0.025)))
    w_torso_only = (1.0 - smoothstep5((orig_ax - (orig_xsp - 0.015)) / 0.030)) * w_no_hand
    w_organ_guard = w_no_hand * w_no_feet * (1.0 - smoothstep5((orig_y - 0.660) / 0.035)) * (1.0 - smoothstep5((orig_y - 0.630) / 0.025) * smoothstep5((orig_z - (orig_zmid + 0.030)) / 0.025))

    # Sculpt 1: Slimmer neck + submental softening + slightly softer jaw.
    w_neck = smooth_band(orig_y, 0.525, 0.575, 0.625, 0.665) * (1.0 - smoothstep5((orig_ax - 0.085) / 0.045)) * w_no_hand
    verts[:, 0] -= 0.17 * verts[:, 0] * w_neck
    verts[:, 2] -= 0.13 * (verts[:, 2] - z_mid_at(verts[:, 1])) * w_neck
    verts[:, 2] -= 0.006 * smooth_bump(orig_y, 0.638, 0.026) * (1.0 - smoothstep5((orig_ax - 0.040) / 0.030)) * smooth_band(orig_z - orig_zmid, 0.010, 0.035, 0.065, 0.088) * w_no_face
    w_jaw = smooth_bump(orig_y, 0.642, 0.024) * smoothstep5((orig_ax - 0.028) / 0.025) * (1.0 - smoothstep5((orig_ax - 0.072) / 0.020)) * smooth_band(orig_z - float(np.interp(0.64, y_prof, z_mid_arr)), -0.035, -0.005, 0.038, 0.065) * w_no_face
    verts[:, 0] -= 0.075 * verts[:, 0] * w_jaw

    # Sculpt 2: Slightly narrower, softer shoulders & trapezius slope.
    w_sh = smooth_bump(orig_y, 0.500, 0.085) * smoothstep5((orig_ax - 0.085) / 0.070) * w_no_hand
    verts[:, 0] -= np.sign(orig_x) * 0.013 * w_sh
    verts[:, 2] -= 0.06 * (verts[:, 2] - z_mid_at(verts[:, 1])) * w_sh
    verts[:, 1] -= 0.007 * smooth_band(orig_y, 0.490, 0.530, 0.560, 0.595) * smooth_band(orig_ax, 0.055, 0.095, 0.165, 0.215) * w_no_hand

    # Sculpt 3: Slimmer upper arms.
    y_arm_g, x_arm_g, z_arm_g = _measure_arm_axis(verts, y_sp, x_sp, z_mid_at)
    w_arm = smoothstep5((orig_ax - (orig_xsp - 0.005)) / 0.032) * smooth_band(orig_y, 0.235, 0.295, 0.430, 0.495) * w_no_hand
    verts[:, 0] -= 0.15 * (verts[:, 0] - np.sign(orig_x) * np.interp(orig_y, y_arm_g, x_arm_g)) * w_arm
    verts[:, 2] -= 0.15 * (verts[:, 2] - np.interp(orig_y, y_arm_g, z_arm_g)) * w_arm

    # Sculpt 4: Narrower waist, gradual hip transition, flatter belly & lumbar curve.
    verts[:, 0] -= 0.19 * verts[:, 0] * smooth_band(orig_y, 0.040, 0.180, 0.265, 0.395) * w_torso_only
    hip_scale = float(np.clip((0.180 - hip_hw) / max(hip_hw, 0.12), -0.08, 0.06))
    verts[:, 0] += hip_scale * verts[:, 0] * smooth_bump(orig_y, -0.010, 0.130) * w_torso_only
    if hip_scale < -0.01:
        verts[:, 0] += (0.55 * hip_scale) * verts[:, 0] * smooth_band(orig_y, -0.300, -0.180, -0.090, -0.020) * w_no_feet
    z_rel = verts[:, 2] - z_mid_at(verts[:, 1])
    w_belly = smooth_band(orig_y, -0.040, 0.060, 0.240, 0.345) * smoothstep5(z_rel / 0.045) * (1.0 - smoothstep5((orig_ax - 0.115) / 0.075)) * w_torso_only
    u_ex = verts[:, 2] - (z_underbust - 0.004)
    dz_excess = 0.45 * np.where(u_ex > 0.0, (u_ex * u_ex * u_ex) / (u_ex * u_ex + 0.015 * 0.015), 0.0)
    verts[:, 2] -= (0.26 * np.maximum(0.0, z_rel) + 0.5 * dz_excess) * w_belly
    verts[:, 2] += 0.007 * np.tanh(0.07 * np.maximum(0.0, -z_rel) / 0.007) * smooth_band(orig_y, 0.110, 0.180, 0.260, 0.320) * smoothstep5((-z_rel) / 0.045) * w_torso_only
    print(f"  [skin] sculpts 1-4: {time.perf_counter() - t_step:.2f}s")

    # Sculpt 5: Natural clinical breasts wrapping fat_L + fat_R (3-8 mm clearance).
    t_step = time.perf_counter()
    fat_sym_work, _ = _voxel_downsample_points(fat_sym, voxel_size=0.0020)
    z_rib = min(float(np.interp(0.42, y_prof, z_mid_arr)), float(fat_sym_work[:, 2].min()) - 0.055)
    r_target_grid, core_mask_grid, t0, dt, y0, dy, y1, fat_min_y, fat_max_y = _build_breast_envelope(verts, fat_sym_work, z_rib, w_torso_only, d_target=0.0053)
    vx, vy, vz = verts[:, 0], verts[:, 1], verts[:, 2] - z_rib
    vr, vth = np.hypot(vx, vz), np.arctan2(np.abs(vx), np.maximum(vz, 1e-6))
    r_targ = _bspline2d_eval(r_target_grid, vth, vy, t0, dt, y0, dy, mirror_t0=True)
    w_chest = smooth_band(vy, y0 + 0.005, min(fat_min_y - 0.015, y0 + 0.035), max(fat_max_y + 0.015, y1 - 0.035), y1 - 0.005) * smoothstep5((vz - 0.005) / 0.030) * (1.0 - smoothstep5((vth - 1.24) / 0.16)) * w_torso_only
    dr = w_chest * (r_targ - vr) / np.maximum(vr, 1e-6)
    verts[:, 0] += dr * vx
    verts[:, 2] += dr * vz
    print(f"  [skin] breast envelope: {time.perf_counter() - t_step:.2f}s")

    # Sample outermost organ points (<= 6,000); outer breast fat is sampled for diagnostics only.
    t_step = time.perf_counter()
    fat_outer = _sample_outer_points(fat_sym_work, z_rib, 0.0, n_y=36, n_az=48, az_range=(-1.55, 1.55))
    org_parts: list[np.ndarray] = []
    if organ_verts is not None and len(organ_verts) > 0:
        in_arm = (organ_verts[:, 1] > -0.15) & (np.abs(organ_verts[:, 0]) > x_split_at(organ_verts[:, 1]))
        torso_ov = organ_verts[~in_arm]
        if len(torso_ov) > 0:
            org_parts.append(_sample_outer_points(torso_ov, z_mid_at(torso_ov[:, 1]), 0.0, n_y=105, n_az=48))
        for sign in (-1.0, 1.0):
            arm_ov = organ_verts[in_arm & (organ_verts[:, 0] * sign > 0.0)]
            if len(arm_ov) > 0:
                org_parts.append(_sample_outer_points(arm_ov, np.interp(arm_ov[:, 1], y_arm_g, z_arm_g), sign * np.interp(arm_ov[:, 1], y_arm_g, x_arm_g), n_y=20, n_az=16))
    org_sampled = np.vstack(org_parts)[:6000] if org_parts else np.empty((0, 3))
    # Wide organ push radii: 68 mm upper torso/arms -> 92 mm pelvis/hips/lower-belly (single smooth hip curve).
    org_rads = 0.068 + 0.024 * (1.0 - smoothstep5((org_sampled[:, 1] - 0.14) / 0.14)) if len(org_sampled) > 0 else np.empty(0)
    edges_full = _build_unique_edges(n_v, faces)
    edges_info = edges_full[:3]
    print(f"  [skin] sample targets (org={len(org_sampled)}, fat_diag={len(fat_outer)}): {time.perf_counter() - t_step:.2f}s")

    # Strong low-frequency mannequin HC smoothing (includes neck + back of jaw below ear; 0 on front face, ears, cranium, hands, feet).
    t_step = time.perf_counter()
    w_smooth = (
        smoothstep5((orig_y - (-0.54)) / 0.10)
        * w_no_hand
        * (1.0 - smoothstep5((orig_y - 0.680) / 0.030))
        * (1.0 - smoothstep5((orig_y - 0.612) / 0.023) * smoothstep5((orig_z - (orig_zmid - 0.004)) / 0.018))
        * (1.0 - smoothstep5((orig_y - 0.672) / 0.020) * smoothstep5((orig_ax - 0.042) / 0.015))
    )
    verts = hc_smooth_masked(verts, faces, w_smooth, iterations=60, alpha=0.004, beta=0.45, edges_full=edges_full)
    print(f"  [skin] strong HC smooth (60 passes): {time.perf_counter() - t_step:.2f}s")

    # Smooth re-inflation: (1) breast volume recovery toward C2 r_target_grid, (2) wide >= 68-92 mm organ clearance (organs ONLY, not breast fat).
    t_step = time.perf_counter()
    vx_r, vy_r, vz_r = verts[:, 0], verts[:, 1], verts[:, 2] - z_rib
    vr_r, vth_r = np.hypot(vx_r, vz_r), np.arctan2(np.abs(vx_r), np.maximum(vz_r, 1e-6))
    r_targ_r = _bspline2d_eval(r_target_grid, vth_r, vy_r, t0, dt, y0, dy, mirror_t0=True)
    w_chest_r = smooth_band(vy_r, y0 + 0.005, min(fat_min_y - 0.015, y0 + 0.035), max(fat_max_y + 0.015, y1 - 0.035), y1 - 0.005) * smoothstep5((vz_r - 0.005) / 0.030) * (1.0 - smoothstep5((vth_r - 1.24) / 0.16)) * w_torso_only
    loss_r = np.maximum(0.0, r_targ_r - vr_r)
    dr_rec = w_chest_r * (loss_r * smoothstep5(loss_r / 0.0015)) / np.maximum(vr_r, 1e-6)
    verts[:, 0] += dr_rec * vx_r
    verts[:, 2] += dr_rec * vz_r

    verts, _ = _smooth_push_out_skin(verts, faces, org_sampled, w_organ_guard, org_rads, target_clearance=0.0050, max_iters=3, diff_iters=20, edges_info=edges_info)
    print(f"  [skin] breast recovery + wide organ push-out: {time.perf_counter() - t_step:.2f}s")

    # Final light HC mannequin smoothing pass.
    t_step = time.perf_counter()
    verts = hc_smooth_masked(verts, faces, w_smooth, iterations=10, alpha=0.005, beta=0.45, edges_full=edges_full)
    print(f"  [skin] final light HC smooth (10 passes): {time.perf_counter() - t_step:.2f}s")

    # Smooth C2 lateral hip-line correction (waist to upper thigh), followed by precise 1-ring organ clearance check.
    v2f = _build_vertex_to_faces(n_v, faces)
    verts = _apply_hip_line_correction(verts, faces, edges_full, v2f, orig_ax, orig_y, org_sampled, w_organ_guard)

    # Precise 1-ring point-to-triangle check on organs + safety push if any guarded organ < 3.4 mm.
    t_step = time.perf_counter()

    def _eval_org_cl(v_arr: np.ndarray):
        fn_c, vn_c = compute_mesh_normals(v_arr, faces)
        s_hash = _VoxelHash(v_arr, cell_size=0.025, coarse_cell=0.075)
        if len(org_sampled) == 0:
            return float("inf"), fn_c, vn_c, s_hash
        cl_o, near_vo = _precise_clearance_check(org_sampled, v_arr, faces, fn_c, vn_c, s_hash, v2f, close_thresh=0.015)
        guarded = (near_vo >= 0) & (w_organ_guard[np.maximum(near_vo, 0)] > 0.25)
        return (float(cl_o[guarded].min()) if np.any(guarded) else float(cl_o.min())), fn_c, vn_c, s_hash

    org_min, fn_f, vn_f, skin_hash = _eval_org_cl(verts)
    for _ in range(2):
        if org_min >= 0.0034 or len(org_sampled) == 0:
            break
        verts, _ = _smooth_push_out_skin(verts, faces, org_sampled, w_organ_guard, np.maximum(org_rads, 0.078), target_clearance=0.0050, max_iters=2, diff_iters=20, edges_info=edges_info)
        verts = hc_smooth_masked(verts, faces, w_smooth, iterations=4, alpha=0.005, beta=0.45, edges_full=edges_full)
        org_min, fn_f, vn_f, skin_hash = _eval_org_cl(verts)

    # Verify exact height preservation.
    min_y_post, max_y_post = float(verts[:, 1].min()), float(verts[:, 1].max())
    if abs(min_y_post - min_y_pre) > 1e-6 or abs(max_y_post - max_y_pre) > 1e-6:
        raise RuntimeError(f"Skin height changed! pre=({min_y_pre:.6f}, {max_y_pre:.6f}) post=({min_y_post:.6f}, {max_y_post:.6f})")

    cl_fat, _ = _precise_clearance_check(fat_outer, verts, faces, fn_f, vn_f, skin_hash, v2f, close_thresh=0.015)
    fat_min = float(cl_fat.min()) if len(cl_fat) > 0 else float("inf")
    if len(fat_outer) > 0:
        core_at_f = _bspline2d_eval(core_mask_grid, np.arctan2(np.abs(fat_outer[:, 0]), np.maximum(fat_outer[:, 2] - z_rib, 1e-6)), fat_outer[:, 1], t0, dt, y0, dy, mirror_t0=True)
        mound_cl = cl_fat[core_at_f > 0.3]
        if len(mound_cl) > 0:
            print(f"  [skin] breast-mound fat clearance: min={mound_cl.min()*1000:.2f} mm, median={np.median(mound_cl)*1000:.2f} mm, p95={np.percentile(mound_cl, 95)*1000:.2f} mm")
    print(f"  [skin] precise check ({time.perf_counter() - t_step:.2f}s): fat_min={fat_min*1000:.2f} mm, organs_min={org_min*1000:.2f} mm, height=[{min_y_post:.4f}, {max_y_post:.4f}]")
    return fix_outward_normals(trimesh.Trimesh(vertices=verts, faces=faces, process=False))


# ---------------------------------------------------------------------------
# Per-part builders
# ---------------------------------------------------------------------------


def build_skin(organ_verts: np.ndarray | None = None, breast_parts: dict[str, list[trimesh.Trimesh]] | None = None) -> trimesh.Trimesh:
    t_step = time.perf_counter()
    sub = load_submeshes("VH_F_Skin.glb")
    raw = concat_meshes(list(sub.values())) if len(sub) > 1 else list(sub.values())[0]
    skin = clean_outer_skin_shell(raw, peel_flaps=True)
    print(f"  [skin] load+clean: {time.perf_counter() - t_step:.2f}s")

    t_step = time.perf_counter()
    fc = skin.triangles_center
    detail_mask = (fc[:, 1] > 0.61) | ((np.abs(fc[:, 0]) > 0.24) & (fc[:, 1] < 0.25)) | (fc[:, 1] < -0.64)
    chest_mask = (~detail_mask) & (fc[:, 1] > 0.24) & (fc[:, 1] < 0.58) & (np.abs(fc[:, 0]) < 0.21) & (fc[:, 2] > -0.06)
    body_mask = (~detail_mask) & (~chest_mask)

    def _simp(mask, target):
        return simplify_mesh(clean_mesh(skin.submesh([np.flatnonzero(mask)], append=True)), target, agg=5, preserve_border=True) if np.any(mask) else None

    detail_part, chest_part, body_part = _simp(detail_mask, 44000), _simp(chest_mask, 12000), _simp(body_mask, 29000)
    non_body = (len(detail_part.faces) if detail_part is not None else 0) + (len(chest_part.faces) if chest_part is not None else 0)
    if body_part is not None and (non_body + len(body_part.faces)) > 90000:
        body_part = simplify_mesh(body_part, max(18000, 89000 - non_body), agg=6, preserve_border=True)
    pieces = [p for p in (detail_part, chest_part, body_part) if p is not None and len(p.faces) > 0]
    v_mask = np.zeros(len(skin.vertices), dtype=np.uint8)
    for bit, msk in ((1, detail_mask), (2, chest_mask), (4, body_mask)):
        if np.any(msk):
            v_mask[skin.faces[msk].ravel()] |= bit
    seam_pts = np.asarray(skin.vertices, dtype=np.float64)[(v_mask & (v_mask - 1)) != 0]
    if len(seam_pts) > 0:
        seam_hash = _VoxelHash(seam_pts, cell_size=0.005, coarse_cell=0.020)
        for p in pieces:
            pv = np.asarray(p.vertices, dtype=np.float64).copy()
            bu, bv = _boundary_half_edges(np.asarray(p.faces, dtype=np.int64), len(pv))
            if len(bu) > 0:
                b_idx = np.unique(np.concatenate([bu, bv]))
                d, si = seam_hash.query_1(pv[b_idx])
                snap = (si >= 0) & (d < 5e-4)
                if np.any(snap):
                    pv[b_idx[snap]] = seam_pts[si[snap]]
                    p.vertices = pv
    merged = clean_outer_skin_shell(drop_loose_fragments(concat_meshes(pieces), min_faces=100, min_area=1e-5), peel_flaps=False)
    merged = _weld_and_close_skin_seams(merged)
    print(f"  [skin] simplify+stitch+weld: {time.perf_counter() - t_step:.2f}s")

    if breast_parts is None:
        breast_parts = load_breast_parts()
    fat_meshes = breast_parts.get("fat", [])
    if not fat_meshes:
        raise RuntimeError(f"Could not find 'fat' meshes in {SOURCE_BREAST_DIR}; found keys: {sorted(breast_parts)}")
    fat_pts = [np.asarray(fm.vertices, dtype=np.float64) for fm in fat_meshes] + [np.asarray(fm.vertices, dtype=np.float64)[fm.faces].mean(axis=1) for fm in fat_meshes if len(fm.faces) > 0]
    fat_raw = np.vstack(fat_pts)
    return _reshape_skin(merged, np.vstack([fat_raw, fat_raw * np.array([-1.0, 1.0, 1.0])]), organ_verts)


def _build_from_glbs(glbs: tuple[str, ...], target: int | None = None, agg: int = 5, min_faces: int = 12, min_area: float = 1e-7, largest_each: bool = False, largest_final: bool = False, skip_sub: tuple[str, ...] = (), keep_keys: tuple[str, ...] | None = None, raw_keys: tuple[str, ...] = ()) -> trimesh.Trimesh:
    parts: list[trimesh.Trimesh] = []
    for fn in glbs:
        sub = load_submeshes(fn)
        if keep_keys is not None:
            for k in keep_keys:
                if k in sub:
                    parts.append(sub[k] if k in raw_keys else (keep_largest_area_component(sub[k]) if largest_each else sub[k]))
        else:
            for name, m in sub.items():
                if not any(s in name for s in skip_sub):
                    parts.append(keep_largest_area_component(m) if largest_each else m)
    merged = simplify_mesh(concat_meshes(parts), target, agg=agg) if target is not None else concat_meshes(parts)
    return keep_largest_area_component(merged) if largest_final else drop_loose_fragments(merged, min_faces=min_faces, min_area=min_area)


def build_heart() -> trimesh.Trimesh:
    sub = load_submeshes("VH_F_Heart.glb")
    parts = [drop_loose_fragments(sub["VH_F_right_ventricle"], min_faces=100, min_area=1e-5)] + [
        keep_largest_area_component(sub[k]) for k in ("VH_F_right_cardiac_atrium", "VH_F_left_ventricle", "VH_F_left_cardiac_atrium")
    ]
    return drop_loose_fragments(simplify_mesh(concat_meshes(parts), 22000, agg=5), min_faces=20, min_area=1e-6)


def build_blood_vessels() -> trimesh.Trimesh:
    sub = load_submeshes("VH_F_Blood_Vasculature.glb")
    ocular_sub = ("opthalmic", "ophthalmic", "retina", "ciliary", "cilliary", "choroid", "chorio", "ocular", "orbital", "optic", "lacrimal", "lachrymal", "vorticose", "vortex", "scleral", "conjunctiv", "palpebral", "corneal", "uveal", "iridal", "macular", "eyeball", "eyelid")
    ocular_tok = {"eye", "eyes", "orbit", "iris"}
    major = [drop_loose_fragments(m, min_faces=12, min_area=1e-7) for n, m in sub.items() if not (any(k in n.lower() for k in ocular_sub) or (set(re.split(r"[^a-z0-9]+", n.lower())) & ocular_tok))]
    return drop_loose_fragments(simplify_mesh(concat_meshes(major), 60000, agg=5), min_faces=10, min_area=1e-7)


def build_lungs() -> trimesh.Trimesh:
    sub = load_submeshes("VH_F_Lung.glb")
    airway_keep = {"VH_F_trachea", "VH_F_carina", "VH_F_tracheal_cartilage", "VH_F_cricoid_cartilage", "VH_F_thyroid_cartilage", "VH_F_epiglotic_cartilage", "VH_F_arytenoid_cartilage_L", "VH_F_arytenoid_cartilage_R", "VH_F_corniculate_cartilage_L", "VH_F_corniculate_cartilage_R", "VH_F_right_main_lobar_bronchus", "VH_F_lungs_left_main_bronchus", "VH_F_hilum_R", "VH_F_hilum_L"}
    shells = [m for n, m in sub.items() if "bronchopulmonary" in n or n in ("VH_F_hilum_R", "VH_F_hilum_L")]
    airway = [m for n, m in sub.items() if n in airway_keep and "bronchopulmonary" not in n and n not in ("VH_F_hilum_R", "VH_F_hilum_L")]
    return drop_loose_fragments(concat_meshes([concat_meshes(shells), simplify_mesh(concat_meshes(airway), 14500, agg=5)]), min_faces=12, min_area=1e-7)


def build_mammary_glands(breast_parts: dict[str, list[trimesh.Trimesh]] | None = None) -> trimesh.Trimesh:
    if breast_parts is None:
        breast_parts = load_breast_parts()
    gland_keys = ("mammary_lobes", "main_lactiferous_ducts", "main_lactiferous_sinuses")
    missing = [k for k in gland_keys if not breast_parts.get(k)]
    if missing:
        raise RuntimeError(f"Missing mammary gland meshes {missing} in {SOURCE_BREAST_DIR}; found keys: {sorted(breast_parts)}")
    return drop_loose_fragments(simplify_mesh(concat_meshes([m for k in gland_keys for m in breast_parts[k]]), 40000, agg=5), min_faces=12, min_area=1e-7)


def build_ovaries() -> trimesh.Trimesh:
    ovaries = []
    for fn in ("VH_F_Ovary_L.glb", "VH_F_Ovary_R.glb"):
        m = keep_largest_area_component(list(load_submeshes(fn).values())[0])
        v, f = trimesh.remesh.subdivide_loop(m.vertices, m.faces, iterations=2)
        ovaries.append(simplify_mesh(clean_mesh(trimesh.Trimesh(vertices=v, faces=f, process=False)), 3000, agg=5))
    return concat_meshes(ovaries)


_BRAIN_SKIP = ("ventricle", "white_matter", "nucleus", "nuclei", "nuclear_", "thalamus", "hypothalamus", "_HTH", "hippocampus", "amygdal", "putamen", "caudate", "globus_pallidus", "claustrum", "fornix", "corpus_callosum", "commissure", "zona_incerta", "pineal", "substantia_nigra", "red_nucleus", "colliculus", "pretectal", "aqueduct", "central_canal", "optic_radiation", "mammillothalamic", "basal_forebrain", "cerebellar_deep", "stria_terminalis", "habenular", "inferior_olive")

BUILDERS: dict[str, Callable[[], trimesh.Trimesh]] = {
    "brain": lambda: _build_from_glbs(("Allen_F_Brain.glb",), target=75000, skip_sub=_BRAIN_SKIP),
    "spinal-cord": lambda: _build_from_glbs(("VH_F_Spinal_Cord.glb",), target=14000, agg=6),
    "heart": build_heart,
    "blood-vessels": build_blood_vessels,
    "lungs": build_lungs,
    "thymus": lambda: _build_from_glbs(("VH_F_Thymus.glb",), min_faces=12, min_area=1e-6),
    "liver": lambda: _build_from_glbs(("VH_F_Liver.glb",), target=18000, keep_keys=("VH_F_capsule_of_the_liver", "VH_F_bare_area_of_liver"), largest_final=True),
    "spleen": lambda: _build_from_glbs(("VH_F_Spleen.glb",), target=6500, min_faces=20, min_area=1e-6),
    "pancreas": lambda: _build_from_glbs(("VH_F_Pancreas.glb",), target=8000, min_faces=20, min_area=1e-6),
    "small-intestine": lambda: _build_from_glbs(("VH_F_Small_Intestine.glb",), target=18000, min_faces=20, min_area=1e-6, largest_each=True, skip_sub=("sphincter",)),
    "large-intestine": lambda: _build_from_glbs(("SBU_F_Intestine_Large.glb",), min_faces=20, min_area=1e-6, largest_each=True, skip_sub=("flexure", "valve")),
    "kidneys": lambda: _build_from_glbs(("VH_F_Kidney_L.glb", "VH_F_Kidney_R.glb"), target=12000, min_faces=50, min_area=1e-5, largest_each=True, keep_keys=("VH_F_outer_cortex_of_kidney_L", "VH_F_outer_cortex_of_kidney_R")),
    "ureters": lambda: _build_from_glbs(("VH_F_Ureter_L.glb", "VH_F_Ureter_R.glb"), target=10000, min_faces=20, min_area=1e-6, largest_each=True, keep_keys=("VH_F_left_ureter", "VH_F_renal_pelvis_L", "VH_F_right_ureter", "VH_F_renal_pelvis_R")),
    "bladder": lambda: _build_from_glbs(("VH_F_Urinary_Bladder.glb",), target=8000, min_faces=20, min_area=1e-6, largest_each=True, keep_keys=("VH_F_fundus_of_urinary_bladder_base", "VH_F_fundus_of_urinary_bladder_dome", "VH_F_urinary_bladder_neck_smooth_muscle")),
    "uterus": lambda: _build_from_glbs(("VH_F_Uterus.glb",), target=8000, min_faces=15, min_area=1e-7, largest_each=True, keep_keys=("VH_F_cervix", "VH_F_lower_uterine_segment", "VH_F_body_of_uterus", "VH_F_fundus_of_uterus", "VH_F_cornua"), raw_keys=("VH_F_cornua",)),
    "ovaries": build_ovaries,
    "fallopian-tubes": lambda: _build_from_glbs(("VH_F_Fallopian_Tube_L.glb", "VH_F_Fallopian_Tube_R.glb"), target=10000, largest_each=True),
    "pelvis": lambda: _build_from_glbs(("VH_F_Pelvis.glb",), target=26000, min_faces=30, min_area=1e-6, skip_sub=("spongy_bone",)),
}


# ---------------------------------------------------------------------------
# Compact glTF 2.0 GLB writer (POSITION + uint16/uint32 indices, no normals/UVs)
# ---------------------------------------------------------------------------


def write_glb(parts: list[tuple[str, trimesh.Trimesh]], out_path: Path) -> None:
    bin_chunks, bin_offset = [], 0
    buffer_views, accessors, meshes, nodes, materials = [], [], [], [], []

    def append_bytes(data: bytes, target: int) -> int:
        nonlocal bin_offset
        pad = (4 - (len(data) % 4)) % 4
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": bin_offset, "byteLength": len(data), "target": target})
        bin_chunks.append(data + (b"\x00" * pad if pad else b""))
        bin_offset += len(data) + pad
        return bv_idx

    for idx, (part_id, mesh) in enumerate(parts):
        verts = np.ascontiguousarray(mesh.vertices, dtype=np.float32)
        faces = np.ascontiguousarray(mesh.faces, dtype=np.uint32)
        indices, idx_ct = (faces.astype(np.uint16).ravel(), 5123) if len(verts) < 65535 else (faces.ravel(), 5125)
        pos_acc = len(accessors)
        accessors.append({"bufferView": append_bytes(verts.tobytes(), 34962), "componentType": 5126, "count": int(len(verts)), "type": "VEC3", "min": [float(x) for x in verts.min(axis=0)], "max": [float(x) for x in verts.max(axis=0)]})
        idx_acc = len(accessors)
        accessors.append({"bufferView": append_bytes(indices.tobytes(), 34963), "componentType": idx_ct, "count": int(len(indices)), "type": "SCALAR", "min": [int(indices.min())], "max": [int(indices.max())]})
        mat_cfg = HAIR_MATERIAL if part_id == "skin_1" else MATERIALS[part_id]
        materials.append({"name": mat_cfg.get("name", part_id), "pbrMetallicRoughness": {"baseColorFactor": srgb_to_linear(mat_cfg["hex"], mat_cfg["alpha"]), "roughnessFactor": 0.6, "metallicFactor": 0.0}, "alphaMode": mat_cfg["alphaMode"], "doubleSided": True})
        meshes.append({"name": part_id, "primitives": [{"attributes": {"POSITION": pos_acc}, "indices": idx_acc, "material": idx, "mode": 4}]})
        nodes.append({"name": part_id, "mesh": idx})

    bin_blob = b"".join(bin_chunks)
    gltf = {
        "asset": {"version": "2.0", "generator": "BioEZ female-body work/build.py"},
        "scene": 0, "scenes": [{"name": "female-body", "nodes": list(range(len(nodes)))}],
        "nodes": nodes, "meshes": meshes, "materials": materials,
        "accessors": accessors, "bufferViews": buffer_views, "buffers": [{"byteLength": len(bin_blob)}],
    }
    json_bytes = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    json_bytes += b" " * ((4 - (len(json_bytes) % 4)) % 4)
    total_length = 12 + 8 + len(json_bytes) + 8 + len(bin_blob)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, total_length)
        + struct.pack("<II", len(json_bytes), 0x4E4F534A) + json_bytes
        + struct.pack("<II", len(bin_blob), 0x004E4942) + bin_blob
    )


def main() -> None:
    t_total = time.perf_counter()
    built_map: dict[str, trimesh.Trimesh] = {}
    organ_vert_list: list[np.ndarray] = []

    t0 = time.perf_counter()
    breast_parts = load_breast_parts()
    print(f"  [time] load_breast_parts: {time.perf_counter() - t0:.2f}s")

    # Build all organs first so build_skin keeps every organ >= 3 mm inside the skin.
    # Hair sits outside the skin (named skin_1 in GLB) and is built after skin reshaping.
    for part_id in PART_ORDER:
        if part_id == "skin":
            continue
        t0 = time.perf_counter()
        mesh = build_mammary_glands(breast_parts=breast_parts) if part_id == "mammary-glands" else BUILDERS[part_id]()
        built_map[part_id] = mesh
        organ_vert_list.append(np.asarray(mesh.vertices, dtype=np.float64))
        print(f"  {part_id:16s}  verts={len(mesh.vertices):6d}  tris={len(mesh.faces):6d}  ({time.perf_counter() - t0:.2f}s)")

    all_organ_verts = np.vstack(organ_vert_list) if organ_vert_list else np.empty((0, 3))
    t0 = time.perf_counter()
    built_map["skin"] = build_skin(organ_verts=all_organ_verts, breast_parts=breast_parts)
    print(f"  {'skin':16s}  verts={len(built_map['skin'].vertices):6d}  tris={len(built_map['skin'].faces):6d}  ({time.perf_counter() - t0:.2f}s)")

    t0 = time.perf_counter()
    hair_mesh = make_hair(built_map["skin"])
    print(f"  {'skin_1':16s}  verts={len(hair_mesh.vertices):6d}  tris={len(hair_mesh.faces):6d}  ({time.perf_counter() - t0:.2f}s)")

    built = [("skin", built_map["skin"]), ("skin_1", hair_mesh)] + [(pid, built_map[pid]) for pid in PART_ORDER if pid != "skin"]
    total_verts, total_tris = sum(len(m.vertices) for _, m in built), sum(len(m.faces) for _, m in built)

    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    write_glb(built, OUT_GLB)
    OUT_JSON.write_text(json.dumps(METADATA, indent=1) + "\n", encoding="utf-8")
    print(f"  [time] write GLB+JSON: {time.perf_counter() - t0:.2f}s")

    size_mb = OUT_GLB.stat().st_size / 1e6
    print(f"TOTAL: verts={total_verts}, tris={total_tris}, size={size_mb:.2f} MB, elapsed={time.perf_counter() - t_total:.2f}s")
    if total_tris > 560000:
        print(f"  [WARN] total_tris={total_tris} exceeds 560,000 budget!")
    if size_mb > 9.5:
        print(f"  [WARN] GLB size={size_mb:.2f} MB exceeds 9.5 MB budget!")


if __name__ == "__main__":
    main()
