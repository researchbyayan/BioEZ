"""Add a smooth, neutral-mannequin short male haircut with a skin fade to the male body GLB.

Run once, after scripts/build-anatomy-models.py has made human-body.glb:
  .venv/bin/python scripts/add-male-hair.py
The hair is a second piece of the skin (skin_1); everything else in the file stays the same.
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

IN_GLB = OUT_GLB = Path(__file__).resolve().parent.parent / "frontend" / "src" / "diagrams" / "models" / "human-body.glb"
_NU, _NV = 51, 51
_SG, _CG = float(np.sin(np.deg2rad(18.0))), float(np.cos(np.deg2rad(18.0)))
_DTYPES = {5120: "<i1", 5121: "<u1", 5122: "<i2", 5123: "<u2", 5125: "<u4", 5126: "<f4"}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def _unit(v: np.ndarray, fb: np.ndarray | None = None, eps: float = 1e-12) -> np.ndarray:
    ln = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.divide(v, ln, out=np.zeros_like(v) if fb is None else fb.copy(), where=ln > eps)

def _ss3(t: np.ndarray | float) -> np.ndarray:
    u = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)

def _s5(x: np.ndarray | float, a: float, b: float) -> np.ndarray:
    t = np.clip((np.asarray(x, dtype=np.float64) - a) / (b - a), 0.0, 1.0)
    return t * t * t * (t * (6.0 * t - 15.0) + 10.0)

def _gauss1d(arr: np.ndarray, sigma: float, axis: int = 0, reflect: bool = False) -> np.ndarray:
    if sigma <= 0.0 or arr.shape[axis] <= 1:
        return arr.copy()
    rad = max(1, int(np.ceil(3.0 * sigma)))
    kern = np.exp(-0.5 * (np.arange(-rad, rad + 1, dtype=np.float64) / sigma) ** 2); kern /= kern.sum()
    a = np.moveaxis(arr, axis, 0); n = a.shape[0]
    lo = a[np.clip(np.arange(rad, 0, -1), 0, n - 1)] if reflect else np.repeat(a[0:1], rad, axis=0)
    hi = a[np.clip(n - 2 - np.arange(rad), 0, n - 1)] if reflect else np.repeat(a[n - 1 : n], rad, axis=0)
    pad, out = np.concatenate([lo, a, hi], axis=0), np.zeros_like(a)
    for k, w in enumerate(kern):
        out += w * pad[k : k + n]
    return np.moveaxis(out, 0, axis)

def _gauss2d(arr: np.ndarray, s0: float, s1: float) -> np.ndarray:
    return _gauss1d(_gauss1d(arr, s0, axis=0), s1, axis=1)

def _parse_glb(path: Path) -> tuple[dict, bytes, list[tuple[int, bytes]]]:
    raw = path.read_bytes(); magic, ver, total = struct.unpack_from("<4sII", raw, 0)
    if magic != b"glTF" or ver != 2: raise ValueError(f"Invalid GLB header in {path}")
    off, end, gltf, bin_b, extra = 12, min(total, len(raw)), None, b"", []
    while off + 8 <= end:
        clen, ctype = struct.unpack_from("<II", raw, off); data, off = raw[off + 8 : off + 8 + clen], off + 8 + clen
        if ctype == 0x4E4F534A: gltf = json.loads(data.decode("utf-8"))
        elif ctype == 0x004E4942: bin_b = data
        else: extra.append((ctype, data))
    if gltf is None: raise ValueError(f"Missing JSON chunk in {path}")
    return gltf, bin_b, extra

def _node_matrix(node: dict) -> np.ndarray:
    if "matrix" in node: return np.asarray(node["matrix"], dtype=np.float64).reshape(4, 4).T
    m = np.eye(4, dtype=np.float64)
    if "scale" in node: m[0, 0], m[1, 1], m[2, 2] = node["scale"]
    if "rotation" in node:
        x, y, z, w = node["rotation"]
        m = np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w), 0.0],
                      [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w), 0.0],
                      [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y), 0.0], [0.0, 0.0, 0.0, 1.0]]) @ m
    if "translation" in node: t = np.eye(4, dtype=np.float64); t[:3, 3] = node["translation"]; m = t @ m
    return m

def _read_accessor(gltf: dict, bin_b: bytes, idx: int) -> np.ndarray:
    acc = gltf["accessors"][idx]; bv = gltf["bufferViews"][acc["bufferView"]]
    dt, nc, cnt = np.dtype(_DTYPES[acc["componentType"]]), _NCOMP[acc["type"]], int(acc["count"])
    if cnt == 0: return np.empty((0, nc) if nc > 1 else (0,), dtype=dt)
    off, esize = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0)), dt.itemsize * nc
    stride = int(bv.get("byteStride", 0)) or esize
    if stride == esize:
        arr = np.frombuffer(bin_b, dtype=dt, count=cnt * nc, offset=off)
        return arr.reshape(cnt, nc) if nc > 1 else arr
    raw = np.frombuffer(bin_b, dtype=np.uint8, count=(cnt - 1) * stride + esize, offset=off)
    arr = np.ascontiguousarray(np.lib.stride_tricks.as_strided(raw, shape=(cnt, esize), strides=(stride, 1))).view(dt).reshape(cnt, nc)
    return arr.ravel() if nc == 1 else arr

def _extract_skin(gltf: dict, bin_b: bytes) -> tuple[np.ndarray, np.ndarray, int, int, int]:
    scene_idx = int(gltf.get("scene", 0)); nodes, roots = gltf["nodes"], gltf["scenes"][scene_idx]["nodes"]
    stack = [(int(r), int(r), np.eye(4, dtype=np.float64)) for r in reversed(roots)]
    skin_idx, root_idx, world = -1, -1, np.eye(4, dtype=np.float64)
    while stack:
        ni, ri, pmat = stack.pop(); node, wmat = nodes[ni], pmat @ _node_matrix(nodes[ni])
        if node.get("name") == "skin":
            skin_idx, root_idx, world = ni, ri, wmat; break
        stack.extend((int(ch), ri, wmat) for ch in reversed(node.get("children", ())))
    if skin_idx < 0: raise ValueError("Node 'skin' not found in active scene")
    vs, fs, voff = [], [], 0
    for prim in gltf["meshes"][nodes[skin_idx]["mesh"]]["primitives"]:
        if prim.get("mode", 4) != 4: continue
        pos = _read_accessor(gltf, bin_b, prim["attributes"]["POSITION"]).astype(np.float64)
        idx = _read_accessor(gltf, bin_b, prim["indices"]).astype(np.int64).ravel() if "indices" in prim else np.arange(len(pos), dtype=np.int64)
        vs.append(pos); fs.append(idx[: (len(idx) // 3) * 3].reshape(-1, 3) + voff); voff += len(pos)
    verts, faces = np.vstack(vs) @ world[:3, :3].T + world[:3, 3], np.vstack(fs)
    if float(np.linalg.det(world[:3, :3])) < 0.0: faces = faces[:, [0, 2, 1]]
    return verts, faces, scene_idx, skin_idx, root_idx

def _patch_glb(gltf: dict, bin_b: bytes, extra: list[tuple[int, bytes]], scene_idx: int, skin_idx: int, root_idx: int, hair_v: np.ndarray, hair_f: np.ndarray, hair_c: np.ndarray, out_path: Path) -> None:
    v32, c32 = np.ascontiguousarray(hair_v, dtype="<f4"), np.ascontiguousarray(hair_c, dtype="<f4")
    idx_arr, idx_ct = (np.ascontiguousarray(hair_f.ravel(), dtype="<u2"), 5123) if len(v32) < 65535 else (np.ascontiguousarray(hair_f.ravel(), dtype="<u4"), 5125)
    pb, cb, ib = v32.tobytes(), c32.tobytes(), idx_arr.tobytes()
    p0, pp, cp, ip = (-len(bin_b)) % 4, (-len(pb)) % 4, (-len(cb)) % 4, (-len(ib)) % 4
    poff = len(bin_b) + p0; coff = poff + len(pb) + pp; ioff = coff + len(cb) + cp
    new_bin = bin_b + b"\x00" * p0 + pb + b"\x00" * pp + cb + b"\x00" * cp + ib + b"\x00" * ip
    gltf.setdefault("buffers", [{"byteLength": 0}])[0]["byteLength"] = len(new_bin)
    bvs, accs, mats = gltf.setdefault("bufferViews", []), gltf.setdefault("accessors", []), gltf.setdefault("materials", [])
    meshes, nodes = gltf.setdefault("meshes", []), gltf.setdefault("nodes", [])
    pbv = len(bvs); bvs.append({"buffer": 0, "byteOffset": poff, "byteLength": len(pb), "target": 34962})
    cbv = len(bvs); bvs.append({"buffer": 0, "byteOffset": coff, "byteLength": len(cb), "target": 34962})
    ibv = len(bvs); bvs.append({"buffer": 0, "byteOffset": ioff, "byteLength": len(ib), "target": 34963})
    pacc = len(accs); accs.append({"bufferView": pbv, "componentType": 5126, "count": int(len(v32)), "type": "VEC3", "min": [float(x) for x in v32.min(axis=0)], "max": [float(x) for x in v32.max(axis=0)]})
    cacc = len(accs); accs.append({"bufferView": cbv, "componentType": 5126, "count": int(len(c32)), "type": "VEC4", "min": [float(x) for x in c32.min(axis=0)], "max": [float(x) for x in c32.max(axis=0)]})
    iacc = len(accs); accs.append({"bufferView": ibv, "componentType": idx_ct, "count": int(len(idx_arr)), "type": "SCALAR", "min": [int(idx_arr.min())], "max": [int(idx_arr.max())]})
    lin = [round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 5) for c in (int("e2b587"[i : i + 2], 16) / 255.0 for i in (0, 2, 4))]
    skin_mat = meshes[nodes[skin_idx]["mesh"]]["primitives"][0]["material"]
    skin_alpha = mats[skin_mat]["pbrMetallicRoughness"]["baseColorFactor"][3]
    midx = len(mats); mats.append({"name": "hair", "pbrMetallicRoughness": {"baseColorFactor": [*lin, skin_alpha], "roughnessFactor": 0.6, "metallicFactor": 0.0}, "alphaMode": "BLEND", "doubleSided": True})
    meidx = len(meshes); meshes.append({"name": "skin_1", "primitives": [{"attributes": {"POSITION": pacc, "COLOR_0": cacc}, "indices": iacc, "material": midx, "mode": 4}]})
    nidx = len(nodes); nodes.append({"name": "skin_1", "mesh": meidx})
    snodes = gltf["scenes"][scene_idx]["nodes"]; anchor = skin_idx if skin_idx in snodes else root_idx
    snodes.insert(snodes.index(anchor) + 1, nidx) if anchor in snodes else snodes.append(nidx)
    jb = json.dumps(gltf, separators=(",", ":")).encode("utf-8"); jb += b" " * ((-len(jb)) % 4)
    chunks = [(0x4E4F534A, jb), (0x004E4942, new_bin), *extra]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(struct.pack("<4sII", b"glTF", 2, 12 + sum(8 + len(d) for _, d in chunks)) + b"".join(struct.pack("<II", len(d), t) + d for t, d in chunks))

def _prepare_head_tris(skin_v: np.ndarray, skin_f: np.ndarray, y_top: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    hf = skin_f[skin_v[skin_f][:, :, 1].max(axis=1) >= y_top - 280.0]
    v0, v1, v2 = skin_v[hf[:, 0]], skin_v[hf[:, 1]], skin_v[hf[:, 2]]
    good = np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1) > 1e-6
    return v0[good], v1[good], v2[good]

def _ray_skin_radius(origin: np.ndarray, dirs: np.ndarray, v0: np.ndarray, v1: np.ndarray, v2: np.ndarray, r_max: float) -> np.ndarray:
    d_in = np.asarray(dirs, dtype=np.float64); out_shape, d_flat = d_in.shape[:-1], _unit(d_in.reshape(-1, 3))
    n_rays, out = len(d_flat), np.full(len(d_flat), np.nan, dtype=np.float64)
    if n_rays == 0 or len(v0) == 0: return out.reshape(out_shape)
    e1, e2 = v1 - v0, v2 - v0; n, s = np.cross(e1, e2), origin[None, :] - v0
    num_t, c_u, c_v, eps = np.einsum("ij,ij->i", s, n), np.cross(e2, s), np.cross(s, e1), 1e-6
    for i0 in range(0, n_rays, 128):
        i1 = min(i0 + 128, n_rays); db = d_flat[i0:i1]
        den = -(db @ n.T); valid = np.abs(den) > 1e-10; sden = np.where(valid, den, 1.0)
        t, u, v = num_t[None, :] / sden, (db @ c_u.T) / sden, (db @ c_v.T) / sden
        hit = valid & (t > 0.0) & (t <= r_max) & (u >= -eps) & (v >= -eps) & (u + v <= 1.0 + eps)
        best = np.where(hit, t, -1.0).max(axis=1); out[i0:i1] = np.where(best > 0.0, best, np.nan)
    return out.reshape(out_shape)

def _contour_radius(psi: np.ndarray, rx: float, ry: float, rz: float) -> np.ndarray:
    s = ry / 105.0; dy = tuple(ry - d * s for d in (46.0, 56.0, 84.0, 122.0, 126.0, 104.0, 148.0, 182.0, 194.0))
    anc = np.array([
        [0.0, dy[0], rz * np.sqrt(max(0.12, 1.0 - (dy[0] / ry) ** 2))], [0.56 * rx, dy[1], rz * np.sqrt(max(0.10, 1.0 - (dy[1] / ry) ** 2 - 0.56 * 0.56))],
        [0.88 * rx, dy[2], 0.40 * rz], [0.88 * rx, dy[3], 0.26 * rz], [0.86 * rx, dy[4], 0.14 * rz],
        [0.95 * rx, dy[5], -0.12 * rz], [0.76 * rx, dy[6], -0.36 * rz], [0.45 * rx, dy[7], -0.56 * rz], [0.0, dy[8], -0.64 * rz],
    ], dtype=np.float64)
    u = _unit(anc); den = np.maximum(1.0 + _CG * u[:, 1] - _SG * u[:, 2], 0.15)
    xs, ys = u[:, 0] / den, (-_SG * u[:, 1] - _CG * u[:, 2]) / den
    th_a = np.arctan2(ys, np.maximum(xs, 0.0)) + 0.5 * np.pi; th_a[0], th_a[-1] = 0.0, np.pi
    oi, th_g = np.argsort(th_a), np.linspace(0.0, np.pi, 257)
    return np.interp(psi + 0.5 * np.pi, th_g, _gauss1d(np.interp(th_g, th_a[oi], np.hypot(xs, ys)[oi]), 4.8, 0, True))

def _fit_ellipsoid(pts: np.ndarray, center: np.ndarray, rx: float, ry: float, rz: float) -> tuple[np.ndarray, np.ndarray]:
    fb_c, fb_a = center.copy(), np.array([rx, ry, rz], dtype=np.float64)
    if len(pts) < 12: return fb_c, fb_a
    xn, yn, zn = (pts[:, 0] - center[0]) / rx, (pts[:, 1] - center[1]) / ry, (pts[:, 2] - center[2]) / rz
    al, be, ga, de_c, ep_c = [float(v) for v in np.linalg.lstsq(np.column_stack([xn * xn, yn * yn, zn * zn, yn, zn]), np.ones(len(pts)), rcond=None)[0]]
    if min(al, be, ga) <= 0.2: return fb_c, fb_a
    dyn, dzn = -de_c / (2.0 * be), -ep_c / (2.0 * ga)
    s_val = 1.0 + be * dyn * dyn + ga * dzn * dzn
    if s_val <= 0.0 or abs(dyn) > 0.45 or abs(dzn) > 0.45: return fb_c, fb_a
    ax_n = np.sqrt(s_val / np.array([al, be, ga], dtype=np.float64))
    if not np.all(np.isfinite(ax_n)) or np.any(ax_n < 0.55) or np.any(ax_n > 1.55): return fb_c, fb_a
    return center + np.array([0.0, dyn * ry, dzn * rz], dtype=np.float64), ax_n * fb_a

def _slice_half_widths(verts: np.ndarray, faces: np.ndarray, ys: np.ndarray) -> np.ndarray:
    out = np.full(len(ys), np.nan, dtype=np.float64)
    if len(faces) == 0: return out
    e = np.sort(np.column_stack([faces[:, [0, 1, 2]].ravel(), faces[:, [1, 2, 0]].ravel()]), axis=1)
    e = e[np.unique(e[:, 0] * len(verts) + e[:, 1], return_index=True)[1]]
    xa, xb, ya, yb = verts[e[:, 0], 0], verts[e[:, 1], 0], verts[e[:, 0], 1], verts[e[:, 1], 1]
    ylo, yhi, dy = np.minimum(ya, yb), np.maximum(ya, yb), yb - ya
    for k, y_s in enumerate(ys):
        m = (ylo <= y_s + 1e-9) & (yhi >= y_s - 1e-9)
        if not np.any(m): continue
        dym = dy[m]; flat = np.abs(dym) <= 1e-12
        t = np.clip(np.divide(y_s - ya[m], dym, out=np.zeros_like(dym), where=~flat), 0.0, 1.0)
        xh = xa[m] + t * (xb[m] - xa[m])
        out[k] = 0.5 * (float(np.where(flat, np.maximum(xa[m], xb[m]), xh).max()) - float(np.where(flat, np.minimum(xa[m], xb[m]), xh).min()))
    return out

def _max_concave_dent(ys: np.ndarray, hw: np.ndarray) -> float:
    ok = np.isfinite(ys) & np.isfinite(hw); t, w = ys[ok], hw[ok]
    if len(t) < 3: return 0.0
    oi = np.argsort(t); t, w = t[oi], w[oi]; hull: list[int] = []
    for k in range(len(t)):
        while len(hull) >= 2 and (t[hull[-1]] - t[hull[-2]]) * (w[k] - w[hull[-2]]) - (w[hull[-1]] - w[hull[-2]]) * (t[k] - t[hull[-2]]) >= 0.0:
            hull.pop()
        hull.append(k)
    max_dent = 0.0
    for m in range(len(hull) - 1):
        a, b = hull[m], hull[m + 1]; dw, dt = w[b] - w[a], t[b] - t[a]; seg = float(np.hypot(dw, dt))
        if b - a > 1 and seg > 1e-12:
            ks = slice(a + 1, b)
            max_dent = max(max_dent, float(np.max((dt * (w[a] - w[ks]) + (t[ks] - t[a]) * dw) / seg)))
    return max_dent


def _build_male_hair(skin_v: np.ndarray, skin_f: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    y_top = float(skin_v[:, 1].max())
    cran = skin_v[(skin_v[:, 1] >= y_top - 105.0) & (skin_v[:, 1] <= y_top - 25.0)]
    cran = cran if len(cran) >= 20 else skin_v[skin_v[:, 1] >= y_top - 220.0]
    x_lo, x_hi = [float(v) for v in np.percentile(cran[:, 0], [1.0, 99.0])]
    z_lo, z_hi = [float(v) for v in np.percentile(cran[:, 2], [1.0, 99.0])]
    rx, rz = float(np.clip(0.5 * (x_hi - x_lo), 60.0, 98.0)), float(np.clip(0.5 * (z_hi - z_lo), 78.0, 118.0))
    ry = float(np.clip(105.0 * (rz / 96.0), 92.0, 118.0))
    center = np.array([0.5 * (x_lo + x_hi), y_top - ry, 0.5 * (z_lo + z_hi)], dtype=np.float64)
    v0, v1, v2 = _prepare_head_tris(skin_v, skin_f, y_top); r_max = 1.45 * max(rx, ry, rz)

    # Squircle-disk stereographic chart and ray-sampled skin radii.
    u_g, v_g = np.meshgrid(np.linspace(-1.0, 1.0, _NU), np.linspace(-1.0, 1.0, _NV), indexing="ij")
    c_sq = 0.42; x0, y0 = u_g * np.sqrt(1.0 - c_sq * v_g * v_g), v_g * np.sqrt(1.0 - c_sq * u_g * u_g)
    t = np.minimum(np.abs(x0), np.abs(y0)) / np.maximum(np.maximum(np.abs(x0), np.abs(y0)), 1e-12)
    rmax = np.sqrt(1.0 + (1.0 - 2.0 * c_sq) * (t * t) / (1.0 - c_sq + c_sq * t * t))
    sc = 1.0 + (np.hypot(x0, y0) / rmax) ** 2 * (1.0 / rmax - 1.0)
    x_d, y_d = x0 * sc, y0 * sc; rho = np.clip(np.hypot(x_d, y_d), 0.0, 1.0); de = 1.0 - rho
    r_bdy = _contour_radius(np.arctan2(y_d, np.abs(x_d)), rx, ry, rz)
    r_base = min(float(np.mean(r_bdy)), 1.25 * float(np.min(r_bdy)))
    r_eff = r_base + (rho * rho) * (r_bdy - r_base); xs, ys = r_eff * x_d, r_eff * y_d
    r2 = xs * xs + ys * ys; inv = 1.0 / (1.0 + r2)
    dirs = np.stack([2.0 * xs * inv, -_SG * 2.0 * ys * inv + _CG * (1.0 - r2) * inv, -_CG * 2.0 * ys * inv - _SG * (1.0 - r2) * inv], axis=-1)
    r_skin = _ray_skin_radius(center, dirs, v0, v1, v2, r_max); miss = ~np.isfinite(r_skin)
    if np.any(miss):
        if np.any(~miss):
            dots = dirs[miss] @ dirs[~miss].T
            w = np.exp((dots - dots.max(axis=1, keepdims=True)) / (2.0 * 0.18 * 0.18))
            r_skin[miss] = (w @ r_skin[~miss]) / np.maximum(w.sum(axis=1), 1e-12)
        else:
            r_skin[:] = float(np.mean([rx, ry, rz]))

    # Step 1: Smooth scalp point p (~8 mm Gaussian, >= r_skin), u, f, and fitted ellipsoid normal n.
    p_raw = center[None, None, :] + r_skin[:, :, None] * dirs
    du = float(np.median(np.linalg.norm(np.diff(p_raw, axis=0), axis=-1)))
    dv = float(np.median(np.linalg.norm(np.diff(p_raw, axis=1), axis=-1)))
    r_p = np.maximum(_gauss2d(r_skin, 8.0 / max(du, 1e-3), 8.0 / max(dv, 1e-3)), r_skin)
    p = center[None, None, :] + r_p[:, :, None] * dirs
    x_mm, z_mm = p[:, :, 0] - center[0], p[:, :, 2] - center[2]
    u, z_n, z_hl_mid = y_top - p[:, :, 1], z_mm / rz, float(p[_NU // 2, 0, 2])
    z_crown, z_front = -0.50 * rz, min(0.45 * rz, max(0.25 * rz, z_hl_mid - center[2] - 25.0))
    f = _s5(z_mm, z_crown, z_front)
    p_fit = p[u <= 1.15 * ry]
    c_ell, axes = _fit_ellipsoid(p_fit if len(p_fit) >= 20 else p.reshape(-1, 3), center, rx, ry, rz)
    n = _unit((p - c_ell[None, None, :]) / (axes[None, None, :] ** 2), dirs)

    # Quadrant-symmetric topology, unchanged skin-fade alpha_g, and visible front hairline arc.
    ng = _NU * _NV; ii, jj = np.meshgrid(np.arange(_NU - 1), np.arange(_NV - 1), indexing="ij")
    same = ((ii < (_NU - 1) // 2) == (jj < (_NV - 1) // 2)).ravel()
    v00, v10, v11, v01 = (ii * _NV + jj).ravel(), ((ii + 1) * _NV + jj).ravel(), ((ii + 1) * _NV + jj + 1).ravel(), (ii * _NV + jj + 1).ravel()
    f_out = np.vstack([
        np.column_stack([v00[same], v10[same], v11[same]]), np.column_stack([v00[same], v11[same], v01[same]]),
        np.column_stack([v00[~same], v10[~same], v01[~same]]), np.column_stack([v10[~same], v11[~same], v01[~same]]),
    ])
    fade_z = 1.0 - _ss3((z_n - 0.34) / 0.36)
    alpha_y = 1.0 - _ss3(np.clip((u - 60.0) / 70.0, 0.0, 1.0) ** 0.75)
    fade_edge = fade_z * _ss3((u - 58.0) / 14.0)
    alpha_g = np.clip((1.0 - fade_z * (1.0 - alpha_y)) * (1.0 - fade_edge * (1.0 - _ss3(de / 0.06))), 0.0, 1.0)
    pi = np.concatenate([np.arange(_NU - 1), np.full(_NV - 1, _NU - 1), np.arange(_NU - 1, 0, -1), np.zeros(_NV - 1, dtype=np.int64)])
    pj = np.concatenate([np.zeros(_NU - 1, dtype=np.int64), np.arange(_NV - 1), np.full(_NU - 1, _NV - 1), np.arange(_NV - 1, 0, -1)])
    r0, nb, a_edge, k_mid = pi * _NV + pj, len(pi), alpha_g[pi, pj], _NU // 2
    d_pos = [k for k in range(1, nb // 2) if a_edge[(k_mid + k) % nb] > 1e-4 or a_edge[(k_mid - k) % nb] > 1e-4]
    d_rim = min((max(d_pos) + 1) if d_pos else k_mid, nb // 2 - 2)
    arc_k = (k_mid + np.arange(-d_rim, d_rim + 1, dtype=np.int64)) % nb
    arc_v, m_arc, ai, aj, a_arc = r0[arc_k], len(arc_k), pi[arc_k], pj[arc_k], a_edge[arc_k]

    # Steps 2-5: Single smooth displacement height h, direction d, front hairline ramp, and texture.
    top, side = 11.0 + 15.0 * f, 1.0 + 3.0 * (1.0 - _s5(u, 45.0, 80.0))
    h = side + (top - side) * (1.0 - _s5(u, 8.0, 62.0))
    w_d = 1.0 - _s5(u, 5.0, 55.0)
    up, front = np.array([0.0, 1.0, 0.0], dtype=np.float64), np.array([0.0, 0.0, 1.0], dtype=np.float64)
    d = _unit(n + (0.55 * w_d)[:, :, None] * up + (0.20 * f * w_d)[:, :, None] * front, n)
    p_hl = p[ai, aj]; hl_a, hl_ab = p_hl[:-1], p_hl[1:] - p_hl[:-1]
    hl_ab2 = np.maximum(np.einsum("ij,ij->i", hl_ab, hl_ab), 1e-12)
    ap = p.reshape(ng, 3)[:, None, :] - hl_a[None, :, :]
    t_seg = np.clip(np.einsum("ijk,jk->ij", ap, hl_ab) / hl_ab2[None, :], 0.0, 1.0)
    dist_hl = np.linalg.norm(ap - t_seg[:, :, None] * hl_ab[None, :, :], axis=-1).min(axis=1).reshape(_NU, _NV)
    front_ramp = _s5(dist_hl, 0.0, 28.0); h_edge = np.minimum(h, 3.0)
    h = h_edge + (h - h_edge) * front_ramp
    h = h + 1.3 * np.sin(2.0 * np.pi * x_mm / 17.0 + 1.2 * np.sin(z_mm / 22.0)) * (1.0 - _s5(u, 15.0, 50.0)) * front_ramp

    # Step 6: Smooth Gaussian-bump clearance guard (>= 0.8 mm); invisible faded lower edge at r_skin + 0.50 mm.
    bdy_fade_k = np.flatnonzero(a_edge <= 1e-4); bdy_fade_v, is_bdy_fade = r0[bdy_fade_k], np.zeros(ng, dtype=bool)
    is_bdy_fade[bdy_fade_v] = True
    p_bdy_fade = center[None, :] + (r_skin[pi[bdy_fade_k], pj[bdy_fade_k]] + 0.50)[:, None] * dirs[pi[bdy_fade_k], pj[bdy_fade_k]]
    def _cl(pts: np.ndarray) -> np.ndarray:
        rel = pts - center[None, :]
        return np.linalg.norm(rel, axis=1) - _ray_skin_radius(center, rel, v0, v1, v2, r_max)
    non_fade_v, chk_f = np.flatnonzero(~is_bdy_fade), f_out[~np.any(is_bdy_fade[f_out], axis=1)]
    ce = np.sort(np.column_stack([chk_f[:, [0, 1, 2]].ravel(), chk_f[:, [1, 2, 0]].ravel()]), axis=1)
    chk_e = ce[np.unique(ce[:, 0] * ng + ce[:, 1], return_index=True)[1]]
    d_flat, dirs_flat = d.reshape(ng, 3), dirs.reshape(ng, 3)
    sg0, sg1 = 5.0 / max(du, 1e-3), 5.0 / max(dv, 1e-3)
    po = (p + d * h[:, :, None]).reshape(ng, 3).copy(); po[bdy_fade_v] = p_bdy_fade
    act_v, act_s = non_fade_v, [chk_f, chk_e]
    for _ in range(10):
        need = np.zeros(ng, dtype=np.float64)
        cos_r = np.maximum(np.einsum("ij,ij->i", d_flat, _unit(po - center[None, :], dirs_flat)), 0.5)
        if len(act_v):
            cv = _cl(po[act_v])
            np.maximum.at(need, act_v, np.where(np.isfinite(cv) & (cv < 0.82), (0.85 - cv) / cos_r[act_v], 0.0))
            act_v = act_v[np.isfinite(cv) & (cv < 3.0)]
        for si, idx in enumerate(act_s):
            if len(idx):
                cs = _cl(po[idx].mean(axis=1)); bad = np.isfinite(cs) & (cs < 0.82)
                if np.any(bad):
                    bi = idx[bad].ravel()
                    np.maximum.at(need, bi, np.repeat(0.85 - cs[bad], idx.shape[1]) / cos_r[bi])
                act_s[si] = idx[np.isfinite(cs) & (cs < 3.0)]
        need[is_bdy_fade] = 0.0
        if float(need.max()) <= 1e-4: break
        need_g = need.reshape(_NU, _NV); mass = _gauss2d((need_g > 0.0).astype(np.float64), sg0, sg1)
        h = h + _gauss2d(np.where(need_g > 0.0, need_g / np.maximum(mass, 1e-6), 0.0), sg0, sg1)
        po = (p + d * h[:, :, None]).reshape(ng, 3).copy(); po[bdy_fade_v] = p_bdy_fade
    p_out = po.reshape(_NU, _NV, 3)

    # Narrow 2-strip rounded rim down to skin along the visible front hairline arc only (single open boundary loop).
    p_a, p_s = po[arc_v], center[None, :] + (r_skin[ai, aj] + 0.05)[:, None] * dirs[ai, aj]
    e_arc = _unit(np.cross((np.roll(po[r0], -1, axis=0) - np.roll(po[r0], 1, axis=0))[arc_k], n[ai, aj]))
    p_q = 0.5 * (p_a + p_s) + (0.28 * a_arc * np.linalg.norm(p_a - p_s, axis=-1))[:, None] * e_arc
    ra, rq, rs = arc_v, ng + np.arange(m_arc, dtype=np.int64), ng + m_arc + np.arange(m_arc, dtype=np.int64)
    rfaces = [tri for rt, rb in ((ra, rq), (rq, rs)) for tri in (np.column_stack([rt[:-1], rb[:-1], rb[1:]]), np.column_stack([rt[:-1], rb[1:], rt[1:]]))]
    verts, faces = np.vstack([po, p_q, p_s]), np.vstack([f_out, *rfaces])
    colors = np.ones((len(verts), 4), dtype=np.float32)
    colors[:, 3] = np.concatenate([alpha_g.ravel(), a_arc, a_arc]).astype(np.float32)

    # Topology & outward-orientation checks: nonmanifold == 0, boundary_loops == 1, all normals outward.
    nv = len(verts); ea, eb = faces[:, [0, 1, 2]].ravel(), faces[:, [1, 2, 0]].ravel()
    uk, uc = np.unique(np.minimum(ea, eb) * nv + np.maximum(ea, eb), return_counts=True)
    nonmanifold, flipped = int(np.sum(uc > 2)), int(np.sum(np.unique(ea * nv + eb, return_counts=True)[1] > 1))
    b_set = set(uk[uc == 1].tolist())
    b_edges = [(int(u_e), int(v_e)) for u_e, v_e in zip(ea.tolist(), eb.tolist()) if (min(u_e, v_e) * nv + max(u_e, v_e)) in b_set]
    nxt: dict[int, list[int]] = {}; in_deg: dict[int, int] = {}
    for u_e, v_e in b_edges: nxt.setdefault(u_e, []).append(v_e); in_deg[v_e] = in_deg.get(v_e, 0) + 1
    b_manifold = all(len(vs) == 1 and in_deg.get(u_e, 0) == 1 for u_e, vs in nxt.items()) and len(nxt) == len(in_deg)
    seen: set[int] = set(); boundary_loops = 0
    for start in (nxt if b_manifold else ()):
        if start not in seen:
            cur = start
            while cur not in seen: seen.add(cur); cur = nxt[cur][0]
            boundary_loops += 1
    fn = np.cross(verts[faces[:, 1]] - verts[faces[:, 0]], verts[faces[:, 2]] - verts[faces[:, 0]])
    outward = bool(np.all(np.einsum("ij,ij->i", fn[: len(f_out)], verts[f_out].mean(axis=1) - center[None, :]) > 0.0)) and (flipped == 0)

    # Clearance, lift, and front-outline diagnostics.
    out_cl = _cl(po).reshape(_NU, _NV)
    cl_chk = np.concatenate([out_cl.ravel()[non_fade_v], _cl(np.vstack([po[chk_f].mean(axis=1), po[chk_e].mean(axis=1)]))])
    outer_cl = float(cl_chk[np.isfinite(cl_chk)].min()) if np.any(np.isfinite(cl_chk)) else float("nan")
    edge_cl = float(out_cl.ravel()[bdy_fade_v][np.isfinite(out_cl.ravel()[bdy_fade_v])].min()) if np.any(np.isfinite(out_cl.ravel()[bdy_fade_v])) else float("nan")
    sz_out, top_fin, y_hair_top = z_hl_mid - p_out[:, :, 2], np.isfinite(out_cl) & (u <= 50.0), float(verts[:, 1].max())
    m_f = (np.abs(x_mm) <= 0.35 * rx) & (sz_out >= 20.0) & (sz_out <= 45.0) & top_fin
    m_m = (np.abs(x_mm) <= 0.25 * rx) & (z_n >= -0.15) & (z_n <= 0.15) & top_fin
    m_c = (np.abs(x_mm) <= 0.25 * rx) & (z_n >= -0.60) & (z_n <= -0.35) & top_fin
    h_f, h_m, h_c = (float(out_cl[m_f].max()) if np.any(m_f) else float("nan"),
                     float(np.median(out_cl[m_m])) if np.any(m_m) else float("nan"),
                     float(np.median(out_cl[m_c])) if np.any(m_c) else float("nan"))
    print(f"[male-hair] tris={len(faces)}, verts={nv}, loops={boundary_loops}, nonmanifold={nonmanifold}, flipped={flipped}, outward={outward}, outer_cl={outer_cl:.2f} mm, edge_cl={edge_cl:.2f} mm")
    print(f"[male-hair] lift: front={h_f:.2f} mm, middle={h_m:.2f} mm, crown={h_c:.2f} mm, top_lift={y_hair_top - y_top:.2f} mm")
    head_f = skin_f[skin_v[skin_f][:, :, 1].max(axis=1) >= y_top - 120.0]
    dy_steps = np.arange(int(np.floor((y_hair_top - y_top) / 10.0)) * 10, -91, -10, dtype=np.float64)
    hair_w, head_w = _slice_half_widths(verts, faces, y_top + dy_steps), _slice_half_widths(skin_v, head_f, y_top + dy_steps)
    parts = [f"y{int(dy):+d}:{hw:.1f}({hd:.1f},{hw - hd:+.1f})" if np.isfinite(hd) else f"y{int(dy):+d}:{hw:.1f}" for dy, hw, hd in zip(dy_steps, hair_w, head_w)]
    print(f"[male-hair] front half-width hair(head,diff) mm: {', '.join(parts)}")
    ys_fine = np.linspace(y_top - 90.0, y_hair_top - 1e-4, 240); hw_fine = _slice_half_widths(verts, faces, ys_fine)
    max_dent, dent_60 = _max_concave_dent(ys_fine, hw_fine), _max_concave_dent(ys_fine[ys_fine >= y_top - 60.0], hw_fine[ys_fine >= y_top - 60.0])
    print(f"[male-hair] front outline max concave dent: {max_dent:.2f} mm (above y_top-60: {dent_60:.2f} mm)")
    if nonmanifold != 0 or flipped != 0 or not b_manifold or boundary_loops != 1 or not outward:
        raise RuntimeError(f"topology/orientation failed: nonmanifold={nonmanifold}, flipped={flipped}, b_manifold={b_manifold}, boundary_loops={boundary_loops}, outward={outward}")
    return verts, faces, colors


def main() -> None:
    gltf, bin_b, extra = _parse_glb(IN_GLB)
    if any(n.get("name") == "skin_1" for n in gltf["nodes"]):
        raise SystemExit("human-body.glb already has hair.")
    skin_v, skin_f, scene_idx, skin_idx, root_idx = _extract_skin(gltf, bin_b)
    hair_v, hair_f, hair_c = _build_male_hair(skin_v, skin_f)
    _patch_glb(gltf, bin_b, extra, scene_idx, skin_idx, root_idx, hair_v, hair_f, hair_c, OUT_GLB)
    print(f"[male-hair] wrote {OUT_GLB} ({OUT_GLB.stat().st_size / 1e6:.2f} MB)")

if __name__ == "__main__":
    main()
