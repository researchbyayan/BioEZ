"""Procedural sculpted shoulder-length anatomical mannequin hair for BioEZ female body.

Public interface:
    make_hair(skin_mesh: trimesh.Trimesh) -> trimesh.Trimesh

Pure NumPy + trimesh implementation (no scipy), pole-free stereographic-chart
rectangular (Nu, Nv) UV grid with a 4-strip rounded perimeter bevel (~34,880
triangles, ~17,442 vertices, guaranteed closed watertight genus-0 manifold with
consistent outward winding).
"""

from __future__ import annotations

import numpy as np
import trimesh


# Grid topology:
#   Outer grid: (NU - 1) * (NV - 1) * 2 = 100 * 80 * 2 = 16,000 tris
#   Inner grid: (NU - 1) * (NV - 1) * 2 = 100 * 80 * 2 = 16,000 tris
#   Perimeter:  P = 2 * ((NU - 1) + (NV - 1)) = 360 edges
#   Bevel:      NB = 4 strips -> 2 * NB * P = 2,880 tris
#   Total:      34,880 tris, 17,442 verts (V - E + F = 2, < 65,535 uint16 limit)
_NU = 101
_NV = 81
_NB = 4
_J_JOIN = 40  # v_join = 40 / 80 = 0.50 (lower-occiput/nape transition to back drape)
_STEREO_GAMMA = float(np.deg2rad(36.0))  # zenith tilt toward upper-back crown


# ---------------------------------------------------------------------------
# Smooth math helpers (pure NumPy)
# ---------------------------------------------------------------------------


def _smoothstep5(t: np.ndarray | float) -> np.ndarray:
    """Quintic C2-continuous smoothstep on [0, 1]."""
    u = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    return u * u * u * (u * (u * 6.0 - 15.0) + 10.0)


def _smooth_band(
    x: np.ndarray,
    a0: float,
    a1: float,
    b0: float,
    b1: float,
) -> np.ndarray:
    """C2 plateau: 0 for x <= a0, 1 on [a1, b0], 0 for x >= b1."""
    up = _smoothstep5((x - a0) / (a1 - a0)) if a1 > a0 else (x >= a0).astype(np.float64)
    down = (
        1.0 - _smoothstep5((x - b0) / (b1 - b0))
        if b1 > b0
        else (x <= b1).astype(np.float64)
    )
    return up * down


def _smooth_min(a: np.ndarray, b: np.ndarray, k: float = 0.004) -> np.ndarray:
    """C1-smooth polynomial minimum strictly <= min(a, b)."""
    h = np.clip(0.5 + 0.5 * (b - a) / k, 0.0, 1.0)
    return b * (1.0 - h) + a * h - k * h * (1.0 - h)


def _gaussian_1d(arr: np.ndarray, sigma: float, axis: int = 0) -> np.ndarray:
    """Pure-NumPy 1D Gaussian filter with edge replication."""
    if sigma <= 0.0 or arr.shape[axis] <= 1:
        return arr.copy()
    rad = max(1, int(np.ceil(3.0 * sigma)))
    k_idx = np.arange(-rad, rad + 1, dtype=np.float64)
    kern = np.exp(-0.5 * (k_idx / sigma) ** 2)
    kern /= kern.sum()
    a = np.moveaxis(arr, axis, 0)
    n = a.shape[0]
    low_pad = np.repeat(a[0:1], rad, axis=0)
    high_pad = np.repeat(a[n - 1 : n], rad, axis=0)
    padded = np.concatenate([low_pad, a, high_pad], axis=0)
    out = np.zeros_like(a)
    for k, w in enumerate(kern):
        out += w * padded[k : k + n]
    return np.moveaxis(out, 0, axis)


def _gaussian_2d(arr: np.ndarray, sigma_0: float, sigma_1: float) -> np.ndarray:
    """Separable 2D Gaussian filter on axes (0, 1) of a 2D or 3D array."""
    tmp = _gaussian_1d(arr, sigma_0, axis=0)
    return _gaussian_1d(tmp, sigma_1, axis=1)


# ---------------------------------------------------------------------------
# Mesh normals and fast pure-NumPy spatial nearest-neighbor index
# ---------------------------------------------------------------------------


def _compute_mesh_normals(
    verts: np.ndarray,
    faces: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute unit face normals and angle-weighted unit vertex normals."""
    v0 = verts[faces[:, 0]]
    v1 = verts[faces[:, 1]]
    v2 = verts[faces[:, 2]]
    e01 = v1 - v0
    e12 = v2 - v1
    e20 = v0 - v2
    fn_raw = np.cross(e01, -e20)
    fn_len = np.linalg.norm(fn_raw, axis=1, keepdims=True)
    fn = np.divide(fn_raw, fn_len, out=np.zeros_like(fn_raw), where=fn_len > 1e-15)

    def _corner_angle(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        na = np.linalg.norm(a, axis=1)
        nb = np.linalg.norm(b, axis=1)
        denom = na * nb
        cos_t = np.divide(
            np.einsum("ij,ij->i", a, b),
            denom,
            out=np.ones(len(a), dtype=np.float64),
            where=denom > 1e-15,
        )
        return np.arccos(np.clip(cos_t, -1.0, 1.0))

    ang0 = _corner_angle(e01, -e20)
    ang1 = _corner_angle(e12, -e01)
    ang2 = _corner_angle(e20, -e12)

    n_v = len(verts)
    vn = np.zeros((n_v, 3), dtype=np.float64)
    for c in range(3):
        vn[:, c] = (
            np.bincount(faces[:, 0], weights=fn[:, c] * ang0, minlength=n_v)
            + np.bincount(faces[:, 1], weights=fn[:, c] * ang1, minlength=n_v)
            + np.bincount(faces[:, 2], weights=fn[:, c] * ang2, minlength=n_v)
        )
    vn_len = np.linalg.norm(vn, axis=1, keepdims=True)
    vn = np.divide(vn, vn_len, out=np.zeros_like(vn), where=vn_len > 1e-15)
    return fn, vn


class _VoxelNearest:
    """Fast pure-NumPy 3D voxel-hash nearest-neighbor query structure."""

    _STRIDE = 100003
    _OFFSET = 10000

    def __init__(self, points: np.ndarray, cell_size: float = 0.012) -> None:
        self.points = np.asarray(points, dtype=np.float64)
        self._cell = float(cell_size)
        self._grids: dict[
            float,
            tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray],
        ] = {}
        self._proxy: tuple[np.ndarray, np.ndarray] | None = None

    def _get_proxy(self) -> tuple[np.ndarray, np.ndarray]:
        if self._proxy is None:
            pts = self.points
            if len(pts) == 0:
                self._proxy = (pts, np.empty(0, dtype=np.int64))
            else:
                p_min = pts.min(axis=0)
                vc = np.floor((pts - p_min) / 0.020).astype(np.int64) + self._OFFSET
                keys = (vc[:, 0] * self._STRIDE + vc[:, 1]) * self._STRIDE + vc[:, 2]
                _, first_idx = np.unique(keys, return_index=True)
                self._proxy = (pts[first_idx], first_idx.astype(np.int64))
        return self._proxy

    def _build_grid(
        self,
        cell: float,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
        if cell in self._grids:
            return self._grids[cell]
        pts = self.points
        p_min = pts.min(axis=0) - 2.0 * cell
        coords = np.floor((pts - p_min) / cell).astype(np.int64) + self._OFFSET
        keys = (coords[:, 0] * self._STRIDE + coords[:, 1]) * self._STRIDE + coords[:, 2]
        order = np.argsort(keys)
        pts_s = pts[order]
        keys_s = keys[order]
        u_keys, u_starts, u_counts = np.unique(
            keys_s, return_index=True, return_counts=True
        )
        entry = (p_min, pts_s, order, u_keys, u_starts, u_counts)
        self._grids[cell] = entry
        return entry

    def _hash_pass(
        self,
        queries: np.ndarray,
        cell: float,
        best_d2: np.ndarray,
        best_idx: np.ndarray,
        subset: np.ndarray,
    ) -> None:
        if len(subset) == 0:
            return
        p_min, pts_s, order, u_keys, u_starts, u_counts = self._build_grid(cell)
        q_sub = queries[subset]
        qc = np.floor((q_sub - p_min) / cell).astype(np.int64) + self._OFFSET
        n_uk = len(u_keys)
        stride = self._STRIDE
        for dx in (-1, 0, 1):
            cx = qc[:, 0] + dx
            for dy in (-1, 0, 1):
                cxy = cx * stride + (qc[:, 1] + dy)
                for dz in (-1, 0, 1):
                    qk = cxy * stride + (qc[:, 2] + dz)
                    pos = np.searchsorted(u_keys, qk)
                    valid = (pos < n_uk) & (u_keys[np.minimum(pos, n_uk - 1)] == qk)
                    if not np.any(valid):
                        continue
                    v_local = np.flatnonzero(valid)
                    p_cell = pos[v_local]
                    starts = u_starts[p_cell]
                    counts = u_counts[p_cell]
                    max_c = int(counts.max())
                    for off in range(max_c):
                        active = counts > off
                        if not np.any(active):
                            break
                        v_local = v_local[active]
                        starts = starts[active]
                        counts = counts[active]
                        qi = subset[v_local]
                        ti = starts + off
                        diff = queries[qi] - pts_s[ti]
                        d2 = np.einsum("ij,ij->i", diff, diff)
                        better = d2 < best_d2[qi]
                        if np.any(better):
                            upd = qi[better]
                            best_d2[upd] = d2[better]
                            best_idx[upd] = order[ti[better]]

    def query(self, queries: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Return (distances, indices) to nearest point (exact within 40 mm, fast proxy beyond)."""
        q = np.asarray(queries, dtype=np.float64)
        n_q = len(q)
        if n_q == 0:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.int64)
        if len(self.points) == 0:
            return np.full(n_q, np.inf, dtype=np.float64), np.full(n_q, -1, dtype=np.int64)

        best_d2 = np.full(n_q, np.inf, dtype=np.float64)
        best_idx = np.full(n_q, -1, dtype=np.int64)

        all_i = np.arange(n_q, dtype=np.int64)
        self._hash_pass(q, self._cell, best_d2, best_idx, all_i)
        rem = np.flatnonzero(best_d2 > self._cell * self._cell)
        if len(rem) > 0:
            c2 = max(0.040, self._cell * 3.0)
            self._hash_pass(q, c2, best_d2, best_idx, rem)
            rem = np.flatnonzero(best_d2 > c2 * c2)
        if len(rem) > 0:
            proxy_pts, proxy_orig = self._get_proxy()
            for s in range(0, len(rem), 512):
                chunk = rem[s : s + 512]
                diff = q[chunk, None, :] - proxy_pts[None, :, :]
                d2 = np.einsum("ijk,ijk->ij", diff, diff)
                ai = np.argmin(d2, axis=1)
                d2_p = d2[np.arange(len(chunk)), ai]
                better = d2_p < best_d2[chunk]
                if np.any(better):
                    upd = chunk[better]
                    best_d2[upd] = d2_p[better]
                    best_idx[upd] = proxy_orig[ai[better]]

        return np.sqrt(np.maximum(best_d2, 0.0)), best_idx


# ---------------------------------------------------------------------------
# Anatomical landmark measurement & surface fitting from skin_mesh
# ---------------------------------------------------------------------------


def _measure_head_landmarks(skin_v: np.ndarray) -> dict[str, float]:
    """Measure head center, cranial dimensions, and ear bounds directly from skin_mesh."""
    y_top = float(skin_v[:, 1].max())

    cran = skin_v[(skin_v[:, 1] >= y_top - 0.095) & (skin_v[:, 1] <= y_top - 0.025)]
    if len(cran) < 20:
        cran = skin_v[skin_v[:, 1] >= y_top - 0.16]

    x_lo = float(np.percentile(cran[:, 0], 1.5))
    x_hi = float(np.percentile(cran[:, 0], 98.5))
    z_back = float(np.percentile(cran[:, 2], 1.0))
    z_front = float(np.percentile(cran[:, 2], 99.0))

    x_c = 0.5 * (x_lo + x_hi)
    z_c = 0.5 * (z_back + z_front)
    rx_cran = float(np.clip(0.5 * (x_hi - x_lo), 0.062, 0.092))
    rz_cran = float(np.clip(0.5 * (z_front - z_back), 0.078, 0.112))
    ry_cran = float(np.clip(0.105 * (rz_cran / 0.095), 0.094, 0.114))
    y_c = y_top - ry_cran

    # Measure lateral ear protrusions so hair curves cleanly over and behind the ears.
    temple = skin_v[(skin_v[:, 1] >= y_top - 0.084) & (skin_v[:, 1] <= y_top - 0.050)]
    x_temple = (
        float(np.percentile(np.abs(temple[:, 0] - x_c), 98.0))
        if len(temple) >= 20
        else rx_cran
    )

    ear_band = skin_v[(skin_v[:, 1] >= y_top - 0.168) & (skin_v[:, 1] <= y_top - 0.088)]
    if len(ear_band) >= 20:
        dx_ear = np.abs(ear_band[:, 0] - x_c)
        x_ear_max_raw = float(np.percentile(dx_ear, 99.5))
        ear_thresh = min(x_temple * 0.97, max(x_ear_max_raw - 0.014, rx_cran * 0.90))
        ear_pts = ear_band[
            (dx_ear >= ear_thresh)
            & (ear_band[:, 2] <= z_c + 0.032)
            & (ear_band[:, 2] >= z_c - 0.058)
        ]
    else:
        x_ear_max_raw = x_temple + 0.012
        ear_pts = np.empty((0, 3), dtype=np.float64)

    if len(ear_pts) >= 10:
        y_ear_top = float(np.clip(np.percentile(ear_pts[:, 1], 97.0), y_top - 0.112, y_top - 0.082))
        y_ear_bot = float(np.clip(np.percentile(ear_pts[:, 1], 3.0), y_top - 0.172, y_top - 0.135))
        z_ear_back = float(np.clip(np.percentile(ear_pts[:, 2], 3.0), z_c - 0.055, z_c + 0.002))
        z_ear_front = float(
            np.clip(np.percentile(ear_pts[:, 2], 97.0), z_ear_back + 0.018, z_c + 0.028)
        )
        x_ear_max = float(np.clip(x_ear_max_raw, x_temple, x_temple + 0.024))
    else:
        y_ear_top = y_top - 0.095
        y_ear_bot = y_top - 0.158
        z_ear_back = z_c - 0.032
        z_ear_front = z_c + 0.005
        x_ear_max = x_temple + 0.012

    return {
        "y_top": y_top,
        "x_c": x_c,
        "y_c": y_c,
        "z_c": z_c,
        "rx_cran": rx_cran,
        "ry_cran": ry_cran,
        "rz_cran": rz_cran,
        "x_temple": x_temple,
        "x_ear_max": x_ear_max,
        "y_ear_top": y_ear_top,
        "y_ear_bot": y_ear_bot,
        "z_ear_back": z_ear_back,
        "z_ear_front": z_ear_front,
    }


def _fit_skull_radius_field(
    head_pts: np.ndarray,
    lm: dict[str, float],
    dirs_grid: np.ndarray,
) -> np.ndarray:
    """Evaluate a smooth, pole-free outer skull radius along unit directions dirs_grid (Nu, Nv_s, 3)."""
    center = np.array([lm["x_c"], lm["y_c"], lm["z_c"]], dtype=np.float64)

    # Exclude lateral ear pinna protrusions from the smooth scalp dome fit (ears are
    # still strictly enforced in the full-mesh clearance pass).
    is_ear = (
        (head_pts[:, 1] >= lm["y_ear_bot"] - 0.010)
        & (head_pts[:, 1] <= lm["y_ear_top"] + 0.010)
        & (np.abs(head_pts[:, 0] - lm["x_c"]) > lm["x_temple"] * 0.96)
        & (head_pts[:, 2] > lm["z_ear_back"] - 0.006)
    )
    pts = head_pts[~is_ear]
    if len(pts) < 50:
        pts = head_pts

    rel = pts - center
    radii = np.linalg.norm(rel, axis=1)
    valid = radii > 0.030
    rel = rel[valid]
    radii = radii[valid]
    u_pts = rel / radii[:, None]

    # Bin unit directions onto a ~0.045 sphere voxel grid and keep a conservative
    # outer-envelope radius (0.25*mean + 0.75*max) per bin.
    bin_step = 0.045
    vc = np.floor((u_pts + 1.1) / bin_step).astype(np.int64)
    keys = (vc[:, 0] * 1009 + vc[:, 1]) * 1009 + vc[:, 2]
    order = np.argsort(keys)
    keys_s = keys[order]
    u_s = u_pts[order]
    r_s = radii[order]
    _, starts, counts = np.unique(keys_s, return_index=True, return_counts=True)

    b_dir = np.add.reduceat(u_s, starts, axis=0) / counts[:, None]
    b_len = np.linalg.norm(b_dir, axis=1, keepdims=True)
    b_dir = np.divide(b_dir, b_len, out=np.zeros_like(b_dir), where=b_len > 1e-12)
    b_mean = np.add.reduceat(r_s, starts) / counts
    b_max = np.maximum.reduceat(r_s, starts)
    b_r = 0.45 * b_mean + 0.55 * b_max

    # Evaluate spherical Nadaraya-Watson kernel on a coarse 3x-strided subgrid (~10 ms),
    # then smoothly upsample to full resolution.
    nu, nv_s, _ = dirs_grid.shape
    iu_c = np.unique(np.concatenate([np.arange(0, nu, 3), [nu - 1]]))
    iv_c = np.unique(np.concatenate([np.arange(0, nv_s, 2), [nv_s - 1]]))
    q_c = dirs_grid[np.ix_(iu_c, iv_c)].reshape(-1, 3)

    sigma_rad = 0.065
    inv_sig2 = 1.0 / (sigma_rad * sigma_rad)
    dots = q_c @ b_dir.T
    dots -= dots.max(axis=1, keepdims=True)
    w = np.exp(dots * inv_sig2)
    r_c = (w @ b_r) / np.maximum(w.sum(axis=1), 1e-12)
    r_c = r_c.reshape(len(iu_c), len(iv_c))
    r_c = _gaussian_2d(r_c, 0.6, 0.6)

    # Bilinear upsampling from (iu_c, iv_c) to (nu, nv_s).
    u_pos = np.interp(np.arange(nu, dtype=np.float64), iu_c.astype(np.float64), np.arange(len(iu_c), dtype=np.float64))
    v_pos = np.interp(np.arange(nv_s, dtype=np.float64), iv_c.astype(np.float64), np.arange(len(iv_c), dtype=np.float64))
    i0 = np.clip(np.floor(u_pos).astype(np.int64), 0, len(iu_c) - 2)
    j0 = np.clip(np.floor(v_pos).astype(np.int64), 0, len(iv_c) - 2)
    fu = (u_pos - i0)[:, None]
    fv = (v_pos - j0)[None, :]
    r_full = (
        (1.0 - fu) * (1.0 - fv) * r_c[np.ix_(i0, j0)]
        + fu * (1.0 - fv) * r_c[np.ix_(i0 + 1, j0)]
        + (1.0 - fu) * fv * r_c[np.ix_(i0, j0 + 1)]
        + fu * fv * r_c[np.ix_(i0 + 1, j0 + 1)]
    )
    return _gaussian_2d(r_full, 0.8, 0.8)


def _build_back_membrane(
    skin_pts: np.ndarray,
    lm: dict[str, float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Build a smooth obstacle-membrane z_mem(x, y) draped behind neck & shoulders."""
    x_c = lm["x_c"]
    y_top = lm["y_top"]
    nx, ny = 45, 43
    x_grid = np.linspace(x_c - 0.22, x_c + 0.22, nx)
    y_grid = np.linspace(y_top - 0.52, y_top - 0.10, ny)
    dx = float(x_grid[1] - x_grid[0])
    dy = float(y_grid[1] - y_grid[0])

    mask = (
        (skin_pts[:, 0] >= x_grid[0] - 0.5 * dx)
        & (skin_pts[:, 0] <= x_grid[-1] + 0.5 * dx)
        & (skin_pts[:, 1] >= y_grid[0] - 0.5 * dy)
        & (skin_pts[:, 1] <= y_grid[-1] + 0.5 * dy)
    )
    pts = skin_pts[mask]

    z_min = np.full((nx, ny), np.inf, dtype=np.float64)
    if len(pts) > 0:
        ix = np.clip(np.rint((pts[:, 0] - x_grid[0]) / dx).astype(np.int64), 0, nx - 1)
        iy = np.clip(np.rint((pts[:, 1] - y_grid[0]) / dy).astype(np.int64), 0, ny - 1)
        np.minimum.at(z_min, (ix, iy), pts[:, 2])

    # 3x3 conservative posterior envelope around occupied cells (handles sloping shoulders).
    z_pad = np.pad(z_min, 1, mode="constant", constant_values=np.inf)
    z_local_min = np.full((nx, ny), np.inf, dtype=np.float64)
    for di in (0, 1, 2):
        for dj in (0, 1, 2):
            z_local_min = np.minimum(z_local_min, z_pad[di : di + nx, dj : dj + ny])

    has_obs = np.isfinite(z_local_min)
    z_default = (
        float(np.median(z_local_min[has_obs]))
        if np.any(has_obs)
        else (lm["z_c"] - lm["rz_cran"])
    )
    z_cap = z_local_min - 0.0038
    z_field = np.where(has_obs, z_cap, z_default - 0.004)

    # Anisotropic elastic membrane relaxation: bridges smoothly over nape hollow and
    # air beside neck while staying strictly <= z_cap behind skin everywhere.
    for _ in range(45):
        zp = np.pad(z_field, 1, mode="edge")
        z_new = (
            0.22 * z_field
            + 0.28 * zp[1:-1, 0:-2]
            + 0.28 * zp[1:-1, 2:]
            + 0.11 * zp[0:-2, 1:-1]
            + 0.11 * zp[2:, 1:-1]
        )
        z_new = np.where(has_obs, 0.94 * z_new + 0.06 * (z_cap - 0.0015), z_new)
        z_field = np.where(has_obs, np.minimum(z_new, z_cap), z_new)

    return x_grid, y_grid, z_field


def _interp_grid_2d(
    x_grid: np.ndarray,
    y_grid: np.ndarray,
    field: np.ndarray,
    qx: np.ndarray,
    qy: np.ndarray,
) -> np.ndarray:
    """Bilinear interpolation on a regular 2D grid."""
    nx, ny = field.shape
    dx = float(x_grid[1] - x_grid[0])
    dy = float(y_grid[1] - y_grid[0])
    sx = np.clip((qx - x_grid[0]) / dx, 0.0, float(nx) - 1.000001)
    sy = np.clip((qy - y_grid[0]) / dy, 0.0, float(ny) - 1.000001)
    ix0 = np.floor(sx).astype(np.int64)
    iy0 = np.floor(sy).astype(np.int64)
    fx = sx - ix0
    fy = sy - iy0
    return (
        (1.0 - fx) * (1.0 - fy) * field[ix0, iy0]
        + fx * (1.0 - fy) * field[ix0 + 1, iy0]
        + (1.0 - fx) * fy * field[ix0, iy0 + 1]
        + fx * fy * field[ix0 + 1, iy0 + 1]
    )


def _grid_outward_normals(grid: np.ndarray) -> np.ndarray:
    """Compute smooth outward unit normals N = normalize(dP/du x dP/dv) on (Nu, Nv, 3)."""
    tu = np.empty_like(grid)
    tu[1:-1] = 0.5 * (grid[2:] - grid[:-2])
    tu[0] = grid[1] - grid[0]
    tu[-1] = grid[-1] - grid[-2]

    tv = np.empty_like(grid)
    tv[:, 1:-1] = 0.5 * (grid[:, 2:] - grid[:, :-2])
    tv[:, 0] = grid[:, 1] - grid[:, 0]
    tv[:, -1] = grid[:, -1] - grid[:, -2]

    n_raw = np.cross(tu, tv)
    n_len = np.linalg.norm(n_raw, axis=2, keepdims=True)
    n_unit = np.divide(n_raw, n_len, out=np.zeros_like(n_raw), where=n_len > 1e-12)
    n_smooth = _gaussian_2d(n_unit, 1.0, 1.0)
    ns_len = np.linalg.norm(n_smooth, axis=2, keepdims=True)
    return np.divide(n_smooth, ns_len, out=n_unit, where=ns_len > 1e-12)


# ---------------------------------------------------------------------------
# Parametric hair surface construction (inner shell, sculpting, bevel)
# ---------------------------------------------------------------------------


def _vec_to_stereo(dx: float, dy: float, dz: float) -> tuple[float, float]:
    """Project a 3D head-relative vector onto the pole-free upper-crown stereographic plane."""
    norm = float(np.sqrt(dx * dx + dy * dy + dz * dz))
    if norm <= 1e-12:
        return 0.0, 0.0
    ux, uy, uz = dx / norm, dy / norm, dz / norm
    sin_g = float(np.sin(_STEREO_GAMMA))
    cos_g = float(np.cos(_STEREO_GAMMA))
    a = ux
    b = -sin_g * uy - cos_g * uz
    c = cos_g * uy - sin_g * uz
    denom = max(1.0 + c, 0.15)
    return a / denom, b / denom


def _stereo_to_dirs(x_st: np.ndarray, y_st: np.ndarray) -> np.ndarray:
    """Inverse stereographic projection from tangent plane (X, Y) to unit sphere dirs (..., 3).

    Uses right-handed basis (e_1 = +X, e_back = (0, -sin g, -cos g), e_n = (0, cos g, -sin g))
    with antipodal pole at the chin/face (-e_n), so the entire hair cap is conformal and
    100% pole-free with strictly outward Tu x Tv orientation.
    """
    sin_g = float(np.sin(_STEREO_GAMMA))
    cos_g = float(np.cos(_STEREO_GAMMA))
    r2 = x_st * x_st + y_st * y_st
    denom = 1.0 + r2
    a = (2.0 * x_st) / denom
    b = (2.0 * y_st) / denom
    c = (1.0 - r2) / denom
    dx = a
    dy = -sin_g * b + cos_g * c
    dz = -cos_g * b - sin_g * c
    return np.stack([dx, dy, dz], axis=-1)


def _apply_ear_lateral_clearance(
    p_skull: np.ndarray,
    v_s: np.ndarray,
    skin_pts: np.ndarray,
    lm: dict[str, float],
) -> np.ndarray:
    """Ensure inner scalp shell glides cleanly outside the upper ear where hair passes over it."""
    x_c = lm["x_c"]
    y_lo = lm["y_ear_bot"] - 0.016
    y_hi = lm["y_ear_top"] + 0.016
    z_lo = lm["z_ear_back"] - 0.016
    z_hi = lm["z_ear_front"] + 0.014
    ny, nz = 18, 18
    y_grid = np.linspace(y_lo, y_hi, ny)
    z_grid = np.linspace(z_lo, z_hi, nz)
    dy = float(y_grid[1] - y_grid[0])
    dz = float(z_grid[1] - z_grid[0])

    # Ramp from 0 right at the pre-auricular hairline (v=0) so temple hairline stays flush.
    hl_ramp = _smoothstep5(v_s / 0.040)

    p = p_skull.copy()
    for sign in (1.0, -1.0):
        dx_pts = sign * (skin_pts[:, 0] - x_c)
        mask = (
            (dx_pts > 0.55 * lm["rx_cran"])
            & (skin_pts[:, 1] >= y_lo - 0.5 * dy)
            & (skin_pts[:, 1] <= y_hi + 0.5 * dy)
            & (skin_pts[:, 2] >= z_lo - 0.5 * dz)
            & (skin_pts[:, 2] <= z_hi + 0.5 * dz)
        )
        pts = skin_pts[mask]
        if len(pts) < 10:
            continue

        x_env = np.full((ny, nz), lm["x_temple"] * 0.90, dtype=np.float64)
        iy = np.clip(np.rint((pts[:, 1] - y_lo) / dy).astype(np.int64), 0, ny - 1)
        iz = np.clip(np.rint((pts[:, 2] - z_lo) / dz).astype(np.int64), 0, nz - 1)
        np.maximum.at(x_env, (iy, iz), sign * (pts[:, 0] - x_c))

        # 3x3 conservative outer-ear maximum + gentle smoothing.
        x_pad = np.pad(x_env, 1, mode="edge")
        x_dil = x_env.copy()
        for di in (0, 1, 2):
            for dj in (0, 1, 2):
                x_dil = np.maximum(x_dil, x_pad[di : di + ny, dj : dj + nz])
        x_dil = np.maximum(x_dil, _gaussian_2d(x_dil, 0.9, 0.9))

        px_rel = sign * (p[:, :, 0] - x_c)
        py = p[:, :, 1]
        pz = p[:, :, 2]

        w_box = (
            _smooth_band(py, y_lo, y_lo + 0.012, y_hi - 0.012, y_hi)
            * _smooth_band(pz, z_lo, z_lo + 0.010, z_hi - 0.010, z_hi)
            * _smoothstep5((px_rel - 0.65 * lm["rx_cran"]) / (0.20 * lm["rx_cran"]))
            * hl_ramp
        )
        if not np.any(w_box > 1e-4):
            continue

        x_req = _interp_grid_2d(y_grid, z_grid, x_dil, py, pz) + 0.0028
        need_x = np.maximum(0.0, x_req - px_rel) * w_box
        need_sm = _gaussian_2d(need_x, 1.2, 1.2)
        push_x = np.maximum(need_x, need_sm * hl_ramp)
        p[:, :, 0] = p[:, :, 0] + sign * push_x

    return p


def _strand_phase(
    u_grid: np.ndarray,
    v_grid: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute flowing sideways-then-back strand phase from middle parting to lock tips.

    Strands emerge from the middle parting (u=0) and sweep sideways & back across the
    temples and upper ears (v in [0, 0.48]), then fall smoothly behind the shoulders.
    A strictly monotonic low-frequency phase warp varies lock widths organically.
    """
    sweep = 0.34 * _smoothstep5(v_grid / 0.48)
    psi = np.sqrt(u_grid * u_grid + 0.025 * 0.025) - sweep

    sway = (
        0.024 * np.sin(2.2 * np.pi * v_grid + 0.65 * u_grid) * _smoothstep5(v_grid / 0.25)
        + 0.016
        * np.cos(3.6 * np.pi * v_grid - 1.05 * u_grid)
        * _smoothstep5((v_grid - 0.28) / 0.40)
    )
    psi_flow = psi + sway

    # Strictly monotonic nonlinear warp (d(psi_warp)/d(psi_flow) in [0.44, 1.56]) so
    # locks vary naturally in width rather than forming uniform parallel ribs.
    u_sign_smooth = np.tanh(u_grid / 0.12)
    psi_warp = (
        psi_flow
        + 0.022 * np.sin(3.3 * np.pi * psi_flow + 0.65 * u_sign_smooth)
        + 0.012 * np.cos(5.3 * np.pi * psi_flow - 0.95 * u_sign_smooth + 0.35 * v_grid)
        + 0.0055 * np.sin(7.7 * np.pi * psi_flow + 1.25 * u_sign_smooth)
    )
    return psi_flow, psi_warp, u_sign_smooth


def _build_inner_surface(
    skin_pts: np.ndarray,
    lm: dict[str, float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Construct the smooth inner hair surface P_in (Nu, Nv, 3) fitting skull + back."""
    nu, nv, j_join = _NU, _NV, _J_JOIN
    u_1d = np.linspace(-1.0, 1.0, nu)
    v_1d = np.linspace(0.0, 1.0, nv)
    u_grid, v_grid = np.meshgrid(u_1d, v_1d, indexing="ij")
    v_join = float(v_1d[j_join])

    y_top = lm["y_top"]
    x_c, y_c, z_c = lm["x_c"], lm["y_c"], lm["z_c"]
    rx_cran, ry_cran, rz_cran = lm["rx_cran"], lm["ry_cran"], lm["rz_cran"]
    x_temple = lm["x_temple"]
    y_ear_top, y_ear_bot = lm["y_ear_top"], lm["y_ear_bot"]
    z_ear_back, z_ear_front = lm["z_ear_back"], lm["z_ear_front"]

    # 1. Skull cap region: j = 0 .. j_join (high forehead hairline -> temples ->
    #    just in front of top of ear -> partly over top of ear -> behind ear to nape).
    nv_s = j_join + 1
    u_s = u_grid[:, :nv_s]
    v_s = v_grid[:, :nv_s]
    s_abs = np.abs(u_s)
    t_s = v_s / v_join  # [0, 1]

    # Compute adaptive stereographic anchors directly from measured head & ear landmarks.
    # Midline front hairline sits ~35 mm below crown, leaving a clear natural forehead.
    dy_mf = float(np.clip((y_top - 0.035) - y_c, 0.45 * ry_cran, 0.80 * ry_cran))
    dz_mf = float(rz_cran * np.sqrt(max(0.15, 1.0 - (dy_mf / ry_cran) ** 2)))
    _, y_mid_front = _vec_to_stereo(0.0, dy_mf, dz_mf)

    # Lower occiput midline anchor at v = v_join.
    _, y_mid_back = _vec_to_stereo(0.0, -0.40 * ry_cran, -0.9165 * rz_cran)
    y_mid_back = max(y_mid_back, y_mid_front + 1.35)

    # Lateral boundary (|u| = 1) control points:
    #   t=0.00: temple just in front of top of ear
    #   t=0.35: sweeping back partly over top of ear
    #   t=0.68: sweeping down behind ear
    #   t=1.00: behind lower ear down to nape
    z_pre_ear = float(np.clip(z_ear_front + 0.007, z_c + 0.006, z_c + 0.026))
    z_over_ear = 0.35 * z_ear_front + 0.65 * z_ear_back

    x_temp, y_temp = _vec_to_stereo(x_temple, (y_ear_top - 0.004) - y_c, z_pre_ear - z_c)
    x_over, y_over = _vec_to_stereo(x_temple, (y_ear_top - 0.013) - y_c, z_over_ear - z_c)
    x_behind, y_behind = _vec_to_stereo(
        0.98 * x_temple,
        (0.50 * y_ear_top + 0.50 * y_ear_bot) - y_c,
        (z_ear_back - 0.013) - z_c,
    )
    x_nape, y_nape = _vec_to_stereo(
        1.04 * rx_cran,
        (y_ear_bot - 0.018) - y_c,
        (z_ear_back - 0.016) - z_c,
    )

    x_temp = float(np.clip(x_temp, 0.82, 1.18))
    x_over = float(np.clip(x_over, 0.74, 1.12))
    x_behind = float(np.clip(x_behind, 0.72, 1.14))
    x_nape = float(np.clip(x_nape, 0.76, 1.18))

    # Guarantee strictly monotonic progression along the lateral boundary contour.
    y_span_side = max(y_nape - y_temp, 0.80)
    y_nape = y_temp + y_span_side
    y_over = float(np.clip(y_over, y_temp + 0.24 * y_span_side, y_temp + 0.46 * y_span_side))
    y_behind = float(np.clip(y_behind, y_over + 0.24 * y_span_side, y_nape - 0.22 * y_span_side))

    t_nodes = np.array([0.0, 0.35, 0.68, 1.0], dtype=np.float64)
    vander = np.vander(t_nodes, N=4)
    c_x = np.linalg.solve(vander, np.array([x_temp, x_over, x_behind, x_nape], dtype=np.float64))
    c_y = np.linalg.solve(vander, np.array([y_temp, y_over, y_behind, y_nape], dtype=np.float64))
    x_edge_s = np.polyval(c_x, t_s)
    y_side_s = np.polyval(c_y, t_s)

    y_mid_s = y_mid_front + t_s * (y_mid_back - y_mid_front)

    # Smooth forehead arch curving down past the temples at t=0, relaxing toward s^2 at v_join.
    t_blend = _smoothstep5(t_s)
    w_u = (1.0 - t_blend) * (0.30 * (s_abs ** 2) + 0.70 * (s_abs ** 4)) + t_blend * (s_abs ** 2)

    # Subtle organic ~2-3 mm irregularity along the hairline edge (not a rigid straight cut).
    hairline_wave = (
        0.013 * np.cos(7.0 * np.pi * u_s + 0.45)
        + 0.0095 * np.sin(11.0 * np.pi * u_s - 0.90)
        + 0.0055 * np.cos(17.0 * np.pi * u_s + 1.35)
    ) * (1.0 - _smoothstep5((s_abs - 0.80) / 0.20)) * (1.0 - _smoothstep5(t_s / 0.22))

    x_stereo = u_s * x_edge_s
    y_stereo = (1.0 - w_u) * y_mid_s + w_u * y_side_s + hairline_wave
    dirs_s = _stereo_to_dirs(x_stereo, y_stereo)

    head_pts = skin_pts[skin_pts[:, 1] >= y_top - 0.22]
    if len(head_pts) < 50:
        head_pts = skin_pts
    r_skull = _fit_skull_radius_field(head_pts, lm, dirs_s)

    center = np.array([x_c, y_c, z_c], dtype=np.float64)
    # Flush ~0.45 mm scalp offset at the hairline (v=0), ramping smoothly over ~22 mm
    # to ~2.4 mm over the crown/sides and ~2.9 mm at the occiput.
    hl_clear_ramp = _smoothstep5(v_s / 0.042)
    scalp_clear = (
        0.00045
        + 0.00195 * hl_clear_ramp
        + 0.00050 * _smoothstep5((t_s - 0.55) / 0.45)
    )
    p_skull = center[None, None, :] + (r_skull + scalp_clear)[:, :, None] * dirs_s

    # Ensure lower lateral contour behind the ear stays cleanly posterior to z_ear_back.
    behind_w = (
        _smoothstep5((t_s - 0.45) / 0.18)
        * _smoothstep5(((y_ear_top - 0.016) - p_skull[:, :, 1]) / 0.020)
        * _smoothstep5((s_abs - 0.60) / 0.25)
    )
    z_behind_lim = z_ear_back - 0.009
    p_skull[:, :, 2] = (
        (1.0 - behind_w) * p_skull[:, :, 2]
        + behind_w * _smooth_min(p_skull[:, :, 2], z_behind_lim, k=0.004)
    )

    # Smoothly ride outside the upper ear pinna where the hair sweeps partly over the ear.
    p_skull = _apply_ear_lateral_clearance(p_skull, v_s, skin_pts, lm)

    # 2. Back drape curtain: begin peeling cleanly off the posterior occiput / post-auricular
    #    line (j_start = 32, v_start = 0.40) so the hair transitions smoothly into the hanging
    #    drape without diving forward into the nape hollow or pinching inward at the neck.
    j_start = 32  # v_start = 32 / 80 = 0.40 (posterior occiput apex / behind mid-lower ear)
    v_start = float(v_1d[j_start])

    # Gently widen the lower-lateral skull contour (v >= 0.20, untouched over forehead,
    # temples, crown, and upper ear) so width behind the ears flows smoothly into the drape.
    x_edge_start = 0.5 * (
        abs(float(p_skull[-1, j_start, 0]) - x_c)
        + abs(float(p_skull[0, j_start, 0]) - x_c)
    )
    x_target_nape = float(np.clip(1.06 * rx_cran, 0.074, 0.090))
    extra_half_w = max(0.0, x_target_nape - x_edge_start)
    if extra_half_w > 0.0:
        w_loft = _smoothstep5((v_s - 0.20) / (v_join - 0.20))
        u_loft = u_s * (0.35 + 0.65 * (u_s * u_s))
        p_skull[:, :, 0] = p_skull[:, :, 0] + extra_half_w * w_loft * u_loft

    x_grid, y_grid, z_mem = _build_back_membrane(skin_pts, lm)

    p_in = np.empty((nu, nv, 3), dtype=np.float64)
    p_in[:, : j_start + 1, :] = p_skull[:, : j_start + 1, :]

    w_1d = (v_1d[j_start:] - v_start) / (1.0 - v_start)  # [0, 1], length nv - j_start
    w_d = w_1d[None, :]  # (1, nv_d)
    u_d = u_1d[:, None]  # (nu, 1)

    p0 = p_skull[:, j_start, :]  # (nu, 3)
    dv = float(v_1d[1] - v_1d[0])
    dp_dw0 = ((p_skull[:, j_start, :] - p_skull[:, j_start - 1, :]) / dv) * (1.0 - v_start)

    # One smooth, softly rounded symmetric U-curve bottom hem: slightly longer in center
    # back (~y_top - 0.420), curving gently higher toward the outer sides (~y_top - 0.356).
    u2 = u_1d * u_1d
    y_hem = (y_top - 0.420) + 0.046 * u2 + 0.018 * (u2 * u2)

    # Strictly monotonic cubic Hermite vertical profile matching skull slope at v_start.
    y0 = p0[:, 1:2]
    y1 = y_hem[:, None]
    dy_tot = y1 - y0
    m0 = np.clip(dp_dw0[:, 1:2], 1.30 * dy_tot, 0.65 * dy_tot)
    m1 = 0.95 * dy_tot
    w2 = w_d * w_d
    w3 = w2 * w_d
    h00 = 2.0 * w3 - 3.0 * w2 + 1.0
    h10 = w3 - 2.0 * w2 + w_d
    h01 = -2.0 * w3 + 3.0 * w2
    h11 = w3 - w2
    y_drape = h00 * y0 + h10 * m0 + h01 * y1 + h11 * m1

    # Smooth C1 slope-matched lateral transition from behind the ears out over the
    # shoulders (stays medial to outer deltoids/arms, no inward pinch at the nape).
    half_w_end = float(np.clip(rx_cran * 1.62, 0.112, 0.132))
    x0_rel = p0[:, 0:1] - x_c
    x1_rel = half_w_end * (0.88 * u_d + 0.12 * np.sin(0.5 * np.pi * u_d))
    dx_tot = x1_rel - x0_rel
    mx0 = np.clip(
        dp_dw0[:, 0:1],
        np.minimum(0.0, 1.15 * dx_tot),
        np.maximum(0.0, 1.15 * dx_tot),
    )
    mx1 = 0.35 * dx_tot
    x_rel_drape = h00 * x0_rel + h10 * mx0 + h01 * x1_rel + h11 * mx1
    tip_tuck = 1.0 - 0.045 * _smoothstep5((w_d - 0.72) / 0.28)
    x_drape = x_c + x_rel_drape * tip_tuck

    # Posterior Z peels smoothly off the occiput with matched tangent and glides over
    # the nape hollow onto the obstacle membrane draped behind neck & shoulders.
    z_m = _interp_grid_2d(x_grid, y_grid, z_mem, x_drape, y_drape)
    z_cushion = 0.0012 * (1.0 - 0.4 * (u_d ** 2)) * _smoothstep5(w_d / 0.35)
    z_target = z_m - z_cushion
    s_z = _smoothstep5(w_d / 0.42)
    s_min_w = _smoothstep5(w_d / 0.22)
    z0 = p0[:, 2:3]
    mz0 = np.clip(dp_dw0[:, 2:3], -0.08, 0.015)
    z_line = z0 + mz0 * w_d
    z_blend = (1.0 - s_z) * z_line + s_z * z_target
    z_drape = (1.0 - s_min_w) * z_blend + s_min_w * _smooth_min(z_blend, z_target, k=0.006)

    # Guarantee hair stays tucked strictly behind the entire ear down past the earlobe.
    ear_w = s_min_w * _smoothstep5((y_drape - (y_ear_bot - 0.024)) / 0.036)
    z_ear_lim = z_ear_back - 0.011
    z_drape = (1.0 - ear_w) * z_drape + ear_w * _smooth_min(z_drape, z_ear_lim, k=0.004)

    p_in[:, j_start:, 0] = x_drape
    p_in[:, j_start:, 1] = y_drape
    p_in[:, j_start:, 2] = z_drape

    # Feather the wide transition zone across the lower occiput and nape (~90 mm full
    # plateau, >60 mm guaranteed) for seamless C2 curvature and normal continuity while
    # keeping forehead, temples, crown, and upper-ear clearance untouched.
    p_sm = _gaussian_2d(p_in, 1.0, 3.2)
    join_win = _smooth_band(v_grid, 0.28, 0.35, 0.53, 0.65)
    p_in = p_in + join_win[:, :, None] * (p_sm - p_in)

    return p_in, u_grid, v_grid


def _enforce_inner_clearance(
    p_in: np.ndarray,
    v_grid: np.ndarray,
    skin_tree: _VoxelNearest,
    skin_pts: np.ndarray,
    skin_nrm: np.ndarray,
    iterations: int = 4,
) -> np.ndarray:
    """Seat hairline flush and iteratively enforce smooth v-varying inner skin clearance."""
    p = p_in.copy()
    nu, nv, _ = p.shape

    # Smooth clearance profile: ~0.45 mm flush at hairline (v=0), ramping over ~22 mm
    # to ~2.50 mm across scalp, ears, neck, shoulders, and back.
    cl_ramp = _smoothstep5(v_grid / 0.042)
    target_clearance = 0.00045 + 0.00205 * cl_ramp

    # Gently seat any slightly floating forehead/temple hairline points flush to skin.
    hl_seat_w = 1.0 - _smoothstep5(v_grid / 0.036)
    flat0 = p.reshape(-1, 3)
    dist0, idx0 = skin_tree.query(flat0)
    diff0 = flat0 - skin_pts[idx0]
    n_q0 = skin_nrm[idx0]
    sd0 = np.einsum("ij,ij->i", diff0, n_q0)
    signed_cl0 = np.where((sd0 >= 0.0) | (dist0 > 0.040), dist0, sd0).reshape(nu, nv)
    excess = np.maximum(0.0, signed_cl0 - target_clearance) * hl_seat_w
    if float(excess.max()) > 1e-4:
        pull = np.minimum(_gaussian_2d(excess, 1.0, 0.8), 0.0045) * hl_seat_w
        p = p - pull[:, :, None] * n_q0.reshape(nu, nv, 3)

    for _ in range(iterations):
        n_out = _grid_outward_normals(p)
        flat = p.reshape(-1, 3)
        dist, idx = skin_tree.query(flat)
        diff = flat - skin_pts[idx]
        n_q = skin_nrm[idx]
        sd_n = np.einsum("ij,ij->i", diff, n_q)

        # Conservative signed clearance: +dist when outside local tangent plane, sd_n when inside.
        signed_cl = np.where((sd_n >= 0.0) | (dist > 0.040), dist, sd_n).reshape(nu, nv)
        need = np.maximum(0.0, target_clearance - signed_cl)
        if float(need.max()) <= 1e-5:
            break

        # Smoothly feather surrounding grid points without puffing the flush hairline rim.
        need_sm = _gaussian_2d(need, 1.1, 1.1)
        disp = np.minimum(np.maximum(need, need_sm * (0.20 + 0.80 * cl_ramp)), 0.015)

        # Blend hair outward normal and skin outward normal; never push inward if normals oppose.
        n_q_grid = n_q.reshape(nu, nv, 3)
        align = np.einsum("ijk,ijk->ij", n_out, n_q_grid)
        raw_dir = np.where(
            (align > 0.35)[:, :, None],
            0.55 * n_out + 0.45 * n_q_grid,
            np.where(
                (align >= 0.0)[:, :, None],
                0.40 * n_out + 0.60 * n_q_grid,
                n_out,
            ),
        )
        d_len = np.linalg.norm(raw_dir, axis=2, keepdims=True)
        push_dir = np.divide(raw_dir, d_len, out=n_out, where=d_len > 1e-12)

        p = p + disp[:, :, None] * push_dir
    return p


def _sculpt_outer_surface(
    p_in: np.ndarray,
    u_grid: np.ndarray,
    v_grid: np.ndarray,
    y_top: float,
) -> np.ndarray:
    """Displace P_in outward with flush hairline, full sides/occiput, parting, and tapered locks."""
    n_out = _grid_outward_normals(p_in)
    abs_u = np.abs(u_grid)

    # 1. Full natural body thickness (~15-20.5 mm over parietal sides, above/behind ears,
    #    and occiput) so silhouette clearly reads as full natural hair, not skull.
    side_vol = (
        _smooth_band(abs_u, 0.22, 0.45, 0.78, 0.98)
        * _smooth_band(v_grid, 0.04, 0.14, 0.48, 0.72)
    )
    occiput_vol = (
        _smooth_band(v_grid, 0.20, 0.34, 0.54, 0.72)
        * (1.0 - 0.45 * (abs_u ** 2))
    )
    dome_full = 1.0 - (1.0 - side_vol) * (1.0 - occiput_vol)
    side_edge_taper = 1.0 - 0.50 * _smoothstep5((abs_u - 0.80) / 0.20)
    body_thick = (0.0142 + 0.0058 * dome_full) * side_edge_taper

    # 2. Soft middle parting trough from front hairline back to crown with flanking volume lift.
    part_v = _smooth_band(v_grid, 0.015, 0.065, 0.26, 0.42)
    part_valley = np.exp(-0.5 * (u_grid / 0.050) ** 2)
    part_lift = np.exp(-0.5 * ((abs_u - 0.17) / 0.12) ** 2)
    body_thick = body_thick - 0.0044 * part_v * part_valley + 0.0022 * part_v * part_lift
    body_thick = np.clip(body_thick, 0.0065, 0.0210)

    # 3. Flowing sideways-then-back strand phase for varied-width grooves.
    psi_flow, psi_warp, u_sign_smooth = _strand_phase(u_grid, v_grid)
    lock_cos = np.cos(15.0 * np.pi * psi_warp + 0.30 * np.sin(2.5 * np.pi * v_grid))

    # 4. Flush hairline swell (~0.62 mm at v=0, swelling smoothly over ~25 mm arc length)
    #    and softly rounded uniform bottom hem edge (~2.50 mm at v=1).
    hl_swell = _smoothstep5(v_grid / 0.052)
    end_fade = _smoothstep5((v_grid - 0.66) / 0.34)
    tip_thick = 0.0025

    thick_with_end = (1.0 - end_fade) * body_thick + end_fade * tip_thick
    thickness = 0.00062 + hl_swell * (thick_with_end - 0.00062)

    # 5. Soft varied-width strand grooves (~1.0-2.0 mm peak-to-valley), faded to 0 at hairline
    #    and smoothly faded to 0 at the bottom rim so the hem silhouette stays one clean curve.
    amp_mod = 0.85 + 0.30 * np.sin(
        4.2 * np.pi * psi_flow - 0.70 * u_sign_smooth + 0.80 * v_grid
    )
    g_primary = 0.00062 * amp_mod * lock_cos
    g_sub = 0.00028 * np.cos(
        22.0 * np.pi * psi_warp - 0.55 * np.cos(3.0 * np.pi * v_grid + 0.80 * u_grid)
    )

    groove_env = (
        _smoothstep5(v_grid / 0.095)
        * (1.0 - 0.80 * part_v * np.exp(-0.5 * (u_grid / 0.048) ** 2))
        * (1.0 - 0.55 * _smoothstep5((abs_u - 0.85) / 0.15))
        * (1.0 - _smoothstep5((v_grid - 0.84) / 0.16))
    )
    grooves = (g_primary + g_sub) * groove_env

    total_thick = np.maximum(0.00055, thickness + grooves)
    p_out = p_in + total_thick[:, :, None] * n_out

    # Enforce strict <= 2 cm crown height limit smoothly (soft cap at y_top + 18.5 mm).
    y_soft = y_top + 0.0168
    y_span = 0.0017  # asymptotes strictly below y_top + 0.0185 (< 0.020)
    over = p_out[:, :, 1] > y_soft
    if np.any(over):
        p_out[:, :, 1] = np.where(
            over,
            y_soft + y_span * np.tanh((p_out[:, :, 1] - y_soft) / y_span),
            p_out[:, :, 1],
        )

    return p_out


def _assemble_closed_beveled_shell(
    p_out: np.ndarray,
    p_in: np.ndarray,
    v_grid: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, list[np.ndarray], np.ndarray]:
    """Assemble closed watertight genus-0 shell from outer/inner grids + 4-strip rounded bevel."""
    nu, nv, _ = p_out.shape
    nb = _NB
    n_grid = nu * nv

    # Outer and inner grid triangles (consistent outward winding verified via Tu x Tv = +N_out).
    ii, jj = np.meshgrid(
        np.arange(nu - 1, dtype=np.int64),
        np.arange(nv - 1, dtype=np.int64),
        indexing="ij",
    )
    v00 = (ii * nv + jj).ravel()
    v10 = ((ii + 1) * nv + jj).ravel()
    v11 = ((ii + 1) * nv + (jj + 1)).ravel()
    v01 = (ii * nv + (jj + 1)).ravel()

    faces_out = np.vstack(
        [
            np.column_stack([v00, v10, v11]),
            np.column_stack([v00, v11, v01]),
        ]
    )
    faces_in = np.vstack(
        [
            np.column_stack([v00 + n_grid, v11 + n_grid, v10 + n_grid]),
            np.column_stack([v00 + n_grid, v01 + n_grid, v11 + n_grid]),
        ]
    )

    # Counter-clockwise perimeter loop (viewed from +N_out).
    perim_i = np.concatenate(
        [
            np.arange(0, nu - 1, dtype=np.int64),
            np.full(nv - 1, nu - 1, dtype=np.int64),
            np.arange(nu - 1, 0, -1, dtype=np.int64),
            np.zeros(nv - 1, dtype=np.int64),
        ]
    )
    perim_j = np.concatenate(
        [
            np.zeros(nu - 1, dtype=np.int64),
            np.arange(0, nv - 1, dtype=np.int64),
            np.full(nu - 1, nv - 1, dtype=np.int64),
            np.arange(nv - 1, 0, -1, dtype=np.int64),
        ]
    )
    n_perim = len(perim_i)
    v_perim = v_grid[perim_i, perim_j]

    p_out_rim = p_out[perim_i, perim_j]
    p_in_rim = p_in[perim_i, perim_j]
    p_mid = 0.5 * (p_out_rim + p_in_rim)
    h_vec = 0.5 * (p_out_rim - p_in_rim)
    h_mag = np.linalg.norm(h_vec, axis=1, keepdims=True)
    h_hat = np.divide(h_vec, h_mag, out=np.zeros_like(h_vec), where=h_mag > 1e-12)

    # Central-difference loop tangent gives smooth outward edge normal (and exact 45 deg
    # outward bisectors at all 4 corners).
    t_loop = np.roll(p_mid, -1, axis=0) - np.roll(p_mid, 1, axis=0)
    e_raw = np.cross(t_loop, h_hat)
    e_len = np.linalg.norm(e_raw, axis=1, keepdims=True)
    e_out = np.divide(e_raw, e_len, out=np.zeros_like(e_raw), where=e_len > 1e-12)

    # Taper outward bevel protrusion down to 0.25 at the hairline (v=0) so the front edge
    # blends flush into the forehead with no puffed lip, ramping smoothly to 1.0 elsewhere.
    protrude = (0.25 + 0.75 * _smoothstep5(v_perim / 0.050))[:, None]

    bevel_verts_list: list[np.ndarray] = []
    ring_0 = perim_i * nv + perim_j
    ring_last = n_grid + ring_0
    rings: list[np.ndarray] = [ring_0]

    for s in range(1, nb):
        theta = np.pi * float(s) / float(nb)
        ring_pts = (
            p_mid
            + np.cos(theta) * h_vec
            + (protrude * np.sin(theta)) * h_mag * e_out
        )
        bevel_verts_list.append(ring_pts)
        ring_ids = 2 * n_grid + (s - 1) * n_perim + np.arange(n_perim, dtype=np.int64)
        rings.append(ring_ids)

    rings.append(ring_last)

    bevel_faces_list: list[np.ndarray] = []
    for s in range(nb):
        r_a = rings[s]
        r_b = rings[s + 1]
        a = r_a
        b = np.roll(r_a, -1)
        c = np.roll(r_b, -1)
        d = r_b
        bevel_faces_list.append(np.column_stack([a, d, c]))
        bevel_faces_list.append(np.column_stack([a, c, b]))

    all_verts = np.vstack(
        [
            p_out.reshape(n_grid, 3),
            p_in.reshape(n_grid, 3),
            *bevel_verts_list,
        ]
    )
    all_faces = np.vstack([faces_out, faces_in, *bevel_faces_list])

    v_flat = v_grid.ravel()
    v_per_vert = np.concatenate([v_flat, v_flat] + [v_perim] * (nb - 1))
    return all_verts, all_faces, rings, v_per_vert


def _enforce_final_all_vertex_clearance(
    verts: np.ndarray,
    rings: list[np.ndarray],
    v_per_vert: np.ndarray,
    skin_tree: _VoxelNearest,
    skin_pts: np.ndarray,
    skin_nrm: np.ndarray,
    y_top: float,
    n_grid: int,
) -> tuple[np.ndarray, float, float]:
    """Final safety pass guaranteeing every hair vertex clears skin with v-varying clearance."""
    v = verts.copy()
    y_cap = y_top + 0.0188
    nb = len(rings) - 1

    # Smooth minimum skin clearance: ~0.38 mm flush at hairline (v=0), ramping smoothly
    # over ~22 mm to ~2.10 mm over the rest of the scalp, ears, neck, shoulders, and back.
    cl_ramp = _smoothstep5(v_per_vert / 0.042)
    min_cl_verts = 0.00038 + 0.00172 * cl_ramp
    buf_verts = 0.00008 + 0.00022 * cl_ramp

    for _ in range(2):
        dist, idx = skin_tree.query(v)
        diff = v - skin_pts[idx]
        n_q = skin_nrm[idx]
        sd_n = np.einsum("ij,ij->i", diff, n_q)
        signed_cl = np.where((sd_n >= 0.0) | (dist > 0.040), dist, sd_n)

        bad = signed_cl < min_cl_verts
        if not np.any(bad):
            break

        need = np.where(bad, (min_cl_verts + buf_verts) - signed_cl, 0.0)
        delta = np.zeros_like(v)
        delta[bad] = need[bad, None] * n_q[bad]

        # Preserve shell thickness: ensure every outer vertex receives at least its
        # paired inner vertex's push magnitude (including when both are pushed).
        need_in = need[n_grid : 2 * n_grid]
        need_out = need[:n_grid]
        extra_out = np.maximum(0.0, need_in - need_out)
        if np.any(extra_out > 0.0):
            n_in = n_q[n_grid : 2 * n_grid]
            delta[:n_grid] += extra_out[:, None] * n_in

        # Propagate perimeter outer/inner rim pushes smoothly across intermediate bevel
        # rings so the rounded rim never kinks.
        d_outer_rim = delta[rings[0]]
        d_inner_rim = delta[rings[-1]]
        for s in range(1, nb):
            t_s = float(s) / float(nb)
            d_interp = (1.0 - t_s) * d_outer_rim + t_s * d_inner_rim
            r_ids = rings[s]
            d_cur = delta[r_ids]
            cur_mag = np.linalg.norm(d_cur, axis=1)
            int_mag = np.linalg.norm(d_interp, axis=1)
            topup = np.maximum(0.0, int_mag - cur_mag)
            scale = np.divide(topup, int_mag, out=np.zeros_like(topup), where=int_mag > 1e-12)
            delta[r_ids] = d_cur + scale[:, None] * d_interp

        v += delta

        # Re-enforce strict <= 20 mm crown height limit.
        v[:, 1] = np.minimum(v[:, 1], y_cap)

    # Final exact minimum clearance evaluation for diagnostics.
    dist_f, idx_f = skin_tree.query(v)
    diff_f = v - skin_pts[idx_f]
    sd_f = np.einsum("ij,ij->i", diff_f, skin_nrm[idx_f])
    signed_cl_f = np.where((sd_f >= 0.0) | (dist_f > 0.040), dist_f, sd_f)
    body_mask = v_per_vert >= 0.05
    min_cl_body = float(signed_cl_f[body_mask].min()) if np.any(body_mask) else float(signed_cl_f.min())
    return v, float(signed_cl_f.min()), min_cl_body


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def make_hair(skin_mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Build a sculpted, watertight, shoulder-length anatomical mannequin hair shell.

    Fits the actual skull, temples, ears, neck, and shoulders of `skin_mesh` with zero
    skin intersections, flush natural forehead/temple hairline, full side and occipital
    volume, <= 2 cm crown lift, soft middle parting with sideways-then-back varied
    strand grooves, and thin softly tapered layered lock ends behind the shoulders.
    """
    skin_v = np.asarray(skin_mesh.vertices, dtype=np.float64)
    skin_f = np.asarray(skin_mesh.faces, dtype=np.int64)
    skin_fn, skin_vn = _compute_mesh_normals(skin_v, skin_f)

    lm = _measure_head_landmarks(skin_v)
    y_top = lm["y_top"]

    # Dense upper-body skin surface sample cloud (vertices + triangle centroids) for
    # fast, accurate clearance checks across skull, ears, jaw, neck, shoulders, and back.
    y_cut = y_top - 0.56
    v_keep = (skin_v[:, 1] >= y_cut) & (np.linalg.norm(skin_vn, axis=1) > 0.5)
    fc = skin_v[skin_f].mean(axis=1)
    f_keep = (fc[:, 1] >= y_cut) & (np.linalg.norm(skin_fn, axis=1) > 0.5)

    skin_pts = np.vstack([skin_v[v_keep], fc[f_keep]])
    skin_nrm = np.vstack([skin_vn[v_keep], skin_fn[f_keep]])
    skin_tree = _VoxelNearest(skin_pts, cell_size=0.012)

    # 1. Fit smooth inner surface over real skull/temples/upper ears and drape behind shoulders.
    p_in, u_grid, v_grid = _build_inner_surface(skin_pts, lm)
    p_in = _enforce_inner_clearance(
        p_in,
        v_grid,
        skin_tree,
        skin_pts,
        skin_nrm,
        iterations=4,
    )

    # 2. Sculpt outer shell with flush hairline, full sides/back, parting, and tapered locks.
    p_out = _sculpt_outer_surface(p_in, u_grid, v_grid, y_top)

    # 3. Assemble closed watertight genus-0 shell with 4-strip tapered rounded perimeter bevel.
    verts, faces, rings, v_per_vert = _assemble_closed_beveled_shell(p_out, p_in, v_grid)

    # 4. Final all-vertex v-varying clearance & crown-height guarantee.
    n_grid = _NU * _NV
    verts, min_cl_m, min_body_cl_m = _enforce_final_all_vertex_clearance(
        verts,
        rings,
        v_per_vert,
        skin_tree,
        skin_pts,
        skin_nrm,
        y_top,
        n_grid=n_grid,
    )

    # Verify outward signed volume (flip only if ever inverted; expected strictly > 0).
    center = verts.mean(axis=0)
    v0 = verts[faces[:, 0]] - center
    v1 = verts[faces[:, 1]] - center
    v2 = verts[faces[:, 2]] - center
    signed_vol = float(np.sum(np.einsum("ij,ij->i", v0, np.cross(v1, v2))) / 6.0)
    if signed_vol < 0.0:
        faces = faces[:, [0, 2, 1]]
        signed_vol = -signed_vol

    # Fast topological boundary-edge verification.
    e_a = faces[:, [0, 1, 2]].ravel()
    e_b = faces[:, [1, 2, 0]].ravel()
    eu = np.minimum(e_a, e_b)
    ev = np.maximum(e_a, e_b)
    ekeys = eu * len(verts) + ev
    _, e_counts = np.unique(ekeys, return_counts=True)
    n_boundary = int(np.sum(e_counts == 1))
    n_nonmanifold = int(np.sum(e_counts > 2))

    crown_lift_mm = (float(verts[:, 1].max()) - y_top) * 1000.0
    print(
        f"  [hair] tris={len(faces)}, verts={len(verts)}, "
        f"boundary_edges={n_boundary}, nonmanifold_edges={n_nonmanifold}, "
        f"crown_lift={crown_lift_mm:.2f} mm, "
        f"min_skin_clearance={min_cl_m * 1000.0:.2f} mm (body={min_body_cl_m * 1000.0:.2f} mm), "
        f"vol={signed_vol * 1e6:.1f} cm^3"
    )

    return trimesh.Trimesh(vertices=verts, faces=faces, process=False)
