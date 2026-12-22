"""Compiled kernels for the forge (numba): noise, rasterising a UV layout, sampling and blurring images, over millions of points.

The slow parts of texture synthesis, hair and cloth are loops numpy cannot express well; these are the same few primitives, parallel.
Needs numba beside bpy: pip install numba.
"""
import numba as nb
import numpy as np


@nb.njit(inline='always')
def _hash(x, y, z, s):
    h = (x * 374761393 + y * 668265263 + z * 1274126177 + s * 974634777) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h = ((h ^ (h >> 16)) * 2654435761) & 0xFFFFFFFF
    return (h ^ (h >> 15)) & 0xFFFFFFFF


@nb.njit(inline='always')
def _h01(x, y, z, s):
    return _hash(x, y, z, s) * (1.0 / 4294967296.0)


@nb.njit(inline='always')
def _noise(px, py, pz, s):
    """Smooth value noise in [0, 1]."""
    fx, fy, fz = np.floor(px), np.floor(py), np.floor(pz)
    ix, iy, iz = int(fx), int(fy), int(fz)
    x, y, z = px - fx, py - fy, pz - fz
    u = x * x * x * (x * (x * 6 - 15) + 10)
    v = y * y * y * (y * (y * 6 - 15) + 10)
    w = z * z * z * (z * (z * 6 - 15) + 10)
    r = 0.0
    for k in range(2):
        wk = w if k else 1 - w
        for j in range(2):
            wj = v if j else 1 - v
            a = _h01(ix, iy + j, iz + k, s)
            b = _h01(ix + 1, iy + j, iz + k, s)
            r += wk * wj * (a + (b - a) * u)
    return r


@nb.njit(parallel=True, fastmath=True, cache=True)
def fbm(p, scale, octaves=4, gain=0.5, seed=0):
    """Fractal noise in about [0, 1], mean 0.5. scale: float32[3], cells per unit on each axis."""
    n = len(p)
    out = np.empty(n, np.float32)
    for i in nb.prange(n):
        x, y, z = p[i, 0] * scale[0], p[i, 1] * scale[1], p[i, 2] * scale[2]
        a, t, r = 1.0, 0.0, 0.0
        for o in range(octaves):
            r += a * _noise(x + 17.3 * o, y - 9.1 * o, z + 5.7 * o, seed + o)
            t += a
            a *= gain
            x *= 2.03
            y *= 2.03
            z *= 2.03
        out[i] = r / t
    return out


@nb.njit(parallel=True, fastmath=True, cache=True)
def worley(p, scale, jitter=1.0, seed=0):
    """Cellular noise: distance to the nearest and the second nearest feature point (in cells) and the nearest one's random id."""
    n = len(p)
    f1 = np.empty(n, np.float32)
    f2 = np.empty(n, np.float32)
    ident = np.empty(n, np.float32)
    for i in nb.prange(n):
        x, y, z = p[i, 0] * scale[0], p[i, 1] * scale[1], p[i, 2] * scale[2]
        ix, iy, iz = int(np.floor(x)), int(np.floor(y)), int(np.floor(z))
        a, b, w = 1e9, 1e9, 0.0
        for dz in range(-1, 2):
            for dy in range(-1, 2):
                for dx in range(-1, 2):
                    cx, cy, cz = ix + dx, iy + dy, iz + dz
                    qx = cx + 0.5 + jitter * (_h01(cx, cy, cz, seed) - 0.5) - x
                    qy = cy + 0.5 + jitter * (_h01(cx, cy, cz, seed + 1) - 0.5) - y
                    qz = cz + 0.5 + jitter * (_h01(cx, cy, cz, seed + 2) - 0.5) - z
                    d = qx * qx + qy * qy + qz * qz
                    if d < a:
                        b = a
                        a = d
                        w = _h01(cx, cy, cz, seed + 3)
                    elif d < b:
                        b = d
        f1[i] = np.sqrt(a)
        f2[i] = np.sqrt(b)
        ident[i] = w
    return f1, f2, ident


@nb.njit(parallel=True, fastmath=True, cache=True)
def raster(tri, w, h):
    """Which triangle covers each texel centre. tri: float64[n, 3, 2] in texels (x right, y as the caller likes).
    Returns ids int32[h, w] (-1 outside) and the first two barycentric coordinates float32[h, w, 2]."""
    ids = np.full((h, w), -1, np.int32)
    bary = np.zeros((h, w, 2), np.float32)
    for t in nb.prange(len(tri)):
        ax, ay = tri[t, 0, 0], tri[t, 0, 1]
        bx, by = tri[t, 1, 0], tri[t, 1, 1]
        cx, cy = tri[t, 2, 0], tri[t, 2, 1]
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        x0 = max(0, int(np.floor(min(ax, bx, cx) - 0.5)))
        x1 = min(w - 1, int(np.ceil(max(ax, bx, cx) - 0.5)))
        y0 = max(0, int(np.floor(min(ay, by, cy) - 0.5)))
        y1 = min(h - 1, int(np.ceil(max(ay, by, cy) - 0.5)))
        for y in range(y0, y1 + 1):
            py = y + 0.5
            for x in range(x0, x1 + 1):
                px = x + 0.5
                u = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
                v = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
                if u >= -1e-6 and v >= -1e-6 and u + v <= 1.0 + 1e-6:
                    ids[y, x] = t
                    bary[y, x, 0] = u
                    bary[y, x, 1] = v
    return ids, bary


@nb.njit(inline='always')
def _cub(t):
    """Catmull-Rom weights."""
    return (-0.5 * t + t * t - 0.5 * t * t * t, 1 - 2.5 * t * t + 1.5 * t * t * t, 0.5 * t + 2 * t * t - 1.5 * t * t * t, -0.5 * t * t + 0.5 * t * t * t)


@nb.njit(parallel=True, fastmath=True, cache=True)
def sample(img, u, v, wrap=False):
    """Bicubic lookup of a float32 image [h, w, c] at u right, v down in [0, 1] units."""
    h, w, c = img.shape
    n = len(u)
    out = np.empty((n, c), np.float32)
    for i in nb.prange(n):
        x, y = u[i] * w - 0.5, v[i] * h - 0.5
        fx, fy = np.floor(x), np.floor(y)
        ix, iy = int(fx), int(fy)
        wx, wy = _cub(x - fx), _cub(y - fy)
        for k in range(c):
            r = 0.0
            for b in range(4):
                yy = iy - 1 + b
                yy = yy % h if wrap else min(max(yy, 0), h - 1)
                s = 0.0
                for a in range(4):
                    xx = ix - 1 + a
                    xx = xx % w if wrap else min(max(xx, 0), w - 1)
                    s += wx[a] * img[yy, xx, k]
                r += wy[b] * s
            out[i, k] = r
    return out


@nb.njit(parallel=True, fastmath=True, cache=True)
def interp(ids, bary, tris, attr):
    """Vertex attributes at texels: ids int32[n] (>= 0), bary float32[n, 2], tris int64[m, 3], attr float32[v, c]."""
    n, c = len(ids), attr.shape[1]
    out = np.empty((n, c), np.float32)
    for i in nb.prange(n):
        t = ids[i]
        a, b, d = tris[t, 0], tris[t, 1], tris[t, 2]
        u, v = bary[i, 0], bary[i, 1]
        w = 1 - u - v
        for k in range(c):
            out[i, k] = u * attr[a, k] + v * attr[b, k] + w * attr[d, k]
    return out


@nb.njit(parallel=True, fastmath=True, cache=True)
def _grow(img, mask, out, omask):
    h, w, c = img.shape
    for y in nb.prange(h):
        for x in range(w):
            if mask[y, x]:
                omask[y, x] = 1
                for k in range(c):
                    out[y, x, k] = img[y, x, k]
                continue
            s = 0
            for k in range(c):
                out[y, x, k] = 0
            for dy in range(-1, 2):
                for dx in range(-1, 2):
                    yy, xx = y + dy, x + dx
                    if 0 <= yy < h and 0 <= xx < w and mask[yy, xx]:
                        s += 1
                        for k in range(c):
                            out[y, x, k] += img[yy, xx, k]
            if s:
                omask[y, x] = 1
                for k in range(c):
                    out[y, x, k] /= s
            else:
                omask[y, x] = 0


def dilate(img, mask, px):
    """Grow the covered texels of a float32 image [h, w, c] outward by px, so filtering and mip levels never pull in the background."""
    a, m = img.astype(np.float32, copy=True), mask.astype(np.uint8)
    b, n = np.empty_like(a), np.empty_like(m)
    for _ in range(px):
        _grow(a, m, b, n)
        a, b = b, a
        m, n = n, m
    return a, m.astype(bool)


@nb.njit(parallel=True, fastmath=True, cache=True)
def _blur1(a, k, axis):
    h, w = a.shape
    r = len(k) // 2
    out = np.empty_like(a)
    for y in nb.prange(h):
        for x in range(w):
            s = 0.0
            for i in range(-r, r + 1):
                if axis:
                    s += k[i + r] * a[y, min(max(x + i, 0), w - 1)]
                else:
                    s += k[i + r] * a[min(max(y + i, 0), h - 1), x]
            out[y, x] = s
    return out


def blur(a, sigma):
    """Gaussian blur of a float32 image [h, w] or [h, w, c]."""
    r = max(1, int(np.ceil(sigma * 3)))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2).astype(np.float32)
    k /= k.sum()
    if a.ndim == 3:
        return np.stack([blur(a[..., c], sigma) for c in range(a.shape[2])], -1)
    return _blur1(_blur1(np.ascontiguousarray(a, np.float32), k, 1), k, 0)


def blur_masked(a, mask, sigma):
    """Gaussian blur that ignores texels outside mask."""
    m = mask.astype(np.float32)
    w = np.maximum(blur(m, sigma), 1e-6)
    return blur(a * (m if a.ndim == 2 else m[..., None]), sigma) / (w if a.ndim == 2 else w[..., None])
