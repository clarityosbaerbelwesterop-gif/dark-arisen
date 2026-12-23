"""People, part 7: what they carry. Hard parts for an Outfit, built in rest pose where they hang and bound to the belt, neck or hip they hang from.

cutlass(o, belt) with scabbard and frog, pistol(o, belt), chain(o, ...) for necklaces and crosses."""
import math

import numpy as np

from tailor import unit


def sweep(path, frame, section, closed_ends=True):
    """A body along a path. frame: (U, V) unit axes per path point (or one pair), section: (m, k, 2) offsets along U and V. Returns vertices, faces."""
    path = np.asarray(path, float)
    m = len(path)
    U, V = (np.broadcast_to(np.asarray(a, float), (m, 3)) for a in frame)
    S = np.asarray(section, float)
    k = S.shape[1]
    P = path[:, None] + S[..., :1] * U[:, None] + S[..., 1:] * V[:, None]
    fs = [(i * k + j, i * k + (j + 1) % k, (i + 1) * k + (j + 1) % k, (i + 1) * k + j) for i in range(m - 1) for j in range(k)]
    if closed_ends:
        fs += [tuple(range(k))[::-1], tuple((m - 1) * k + j for j in range(k))]
    P = P.reshape(-1, 3)
    a = P[list(fs[len(fs) // 2])]                                               # outward winding, whatever the frame's handedness
    if np.cross(a[1] - a[0], a[2] - a[0]) @ (a.mean(0) - path[min(m - 1, (len(fs) // 2) // k)]) < 0:
        fs = [f[::-1] for f in fs]
    return P, fs


def oval(a, b, k=16, power=2.0):
    """Cross sections: half widths a, b per path point; power 2 an ellipse, more a rounded box."""
    t = np.arange(k) / k * 2 * math.pi
    c, s = np.cos(t), np.sin(t)
    e = 2 / power
    q = np.stack([np.sign(c) * np.abs(c) ** e, np.sign(s) * np.abs(s) ** e], 1)
    return np.stack([np.asarray(a, float)[:, None] * q[None, :, 0], np.asarray(b, float)[:, None] * q[None, :, 1]], -1)


def lathe(o, centre, axis, profile, swatch, at=None, seg=18):
    """profile: (radius, height) pairs from bottom to top."""
    axis = unit(np.asarray(axis, float))
    u = unit(np.cross(axis, [0.31, 0.2, 0.93]))
    pr = np.asarray(profile, float)
    path = np.asarray(centre, float) + axis * pr[:, 1:]
    v, f = sweep(path, (u, np.cross(axis, u)), oval(np.maximum(pr[:, 0], 1e-5), np.maximum(pr[:, 0], 1e-5), seg))
    o.solid(v, f, swatch, at=at)


def cutlass(o, belt, side=1, length=0.66, guard='brass', leather='black', front=0.35):
    """A cutlass in its scabbard, hung from the belt in a frog. side 1: the person's left (a right-handed draw). front: how far the hilt sits before
    the hip (radians)."""
    z = belt.at_z
    ang = side * (math.pi / 2 - front)
    x = belt.x[np.abs(belt.x[:, 2] - z) < 0.02]
    c = np.array([x[:, 0].mean(), 0.0])
    d = np.array([math.cos(ang), math.sin(ang)])
    r = ((x[:, :2] - c) @ d).max()
    hip = np.array([*(c + d * r), z])
    out = np.array([d[0], d[1], 0.0])
    throat = hip + out * 0.017 + np.array([-0.012, 0, -0.050])
    down = unit(np.array([-0.52, 0.10 * side, -0.85]))
    flat = unit(out - down * (out @ down))                                     # the blade's flat side faces away from the leg
    edge = np.cross(down, flat) * side
    edge = edge if edge[0] > 0 else -edge                                      # the cutting edge forward and down
    t = np.linspace(0, 1, 26)
    bow = -0.045 * length / 0.66 * (t * t)
    path = throat + down * (t * length)[:, None] + edge * bow[:, None]
    dirn = unit(np.gradient(path, axis=0))
    E = unit(edge - dirn * (dirn @ edge)[:, None])
    F = np.cross(dirn, E)
    a, b = np.interp(t, [0, 0.75, 0.94, 1], [0.0215, 0.0205, 0.016, 0.006]), np.interp(t, [0, 0.9, 1], [0.0078, 0.0062, 0.004])
    v, f = sweep(path, (E, F), oval(a, b, 16))
    o.solid(v, f, leather, at=hip)
    for i0, i1, g, sw in ((0, 2, 0.0016, guard), (22, 25, 0.0014, guard), (9, 10, 0.0013, guard)):      # throat, chape, middle band
        s = np.linspace(i0, i1, 6)
        q = np.stack([np.interp(s, np.arange(26), path[:, k]) for k in range(3)], 1)
        w = np.array([0.4, 1, 0.9, 0.9, 1, 0.4 if i1 < 25 else 0.8]) * g
        k = np.clip(s, 0, 25).astype(int)
        v, f = sweep(q, (E[k], F[k]), oval(np.interp(s, np.arange(26), a) + w, np.interp(s, np.arange(26), b) + w, 16))
        o.solid(v, f, sw, at=hip)
    # the hilt: shell guard, grip with its binding, knuckle bow, cap
    up = -dirn[0]
    E0, F0 = E[0], F[0]
    base = throat + up * 0.004
    g = np.linspace(0, 1, 9)
    v, f = sweep(base + up * np.interp(g, [0, .3, .7, 1], [0.0, 0.003, 0.0045, 0.006])[:, None], (E0, F0), oval(np.interp(g, [0, 0.25, 0.8, 1], [0.030, 0.046, 0.043, 0.012]), np.interp(g, [0, 0.25, 0.8, 1], [0.022, 0.036, 0.033, 0.011]), 22))
    o.solid(v, f, guard, at=hip)
    g = np.linspace(0, 1, 40)
    lean = E0 * 0.012
    grip = base + up * (0.005 + 0.098 * g)[:, None] + lean * (np.sin(g * math.pi) - 0.6 * g)[:, None]
    rib = 0.0006 * np.cos(g * 2 * math.pi * 11)
    v, f = sweep(grip, (E0, F0), oval(np.interp(g, [0, 0.5, 1], [0.0145, 0.0165, 0.0140]) + rib, np.interp(g, [0, 0.5, 1], [0.0110, 0.0125, 0.0110]) + rib, 14))
    o.solid(v, f, 'black' if leather != 'black' else 'wood', at=hip)
    top = grip[-1]
    lathe(o, top - up * 0.003, up, [(0.0150, 0), (0.0172, 0.003), (0.0165, 0.010), (0.0105, 0.015), (0.0055, 0.017), (0.0060, 0.020), (0.0035, 0.023), (0, 0.0235)], guard, at=hip)
    h = np.linspace(0, 1, 14)
    bow = base + up * (0.004 + 0.104 * h)[:, None] + E0 * (0.040 * np.interp(h, [0, 0.12, 0.35, 0.75, 1], [0.95, 1.15, 1.30, 1.0, 0.22]))[:, None]
    v, f = sweep(bow, (E0 * 0.6 + up * 0.8 * 0, F0), oval(np.full(14, 0.0024), np.interp(h, [0, 0.3, 1], [0.0085, 0.0062, 0.0036]), 10, 2.6))
    o.solid(v, f, guard, at=hip)
    # the frog: a strap over the belt that holds the throat, and its loop round the scabbard
    s = np.linspace(0, 1, 9)
    a0, a1 = hip + out * 0.0065 + np.array([0, 0, 0.026]), throat + F0 * (1 if F0 @ out > 0 else -1) * 0.0105 + down * 0.050
    strap = a0 * (1 - s)[:, None] + a1 * s[:, None] + out * (0.004 * np.sin(s * math.pi))[:, None]
    n = unit(out - unit(a1 - a0) * (out @ unit(a1 - a0)))
    v, f = sweep(strap, (np.cross(unit(a1 - a0), n), n), oval(np.interp(s, [0, 0.4, 1], [0.017, 0.019, 0.024]), np.full(9, 0.0017), 12, 5))
    o.solid(v, f, 'belt', at=hip)
    k = np.linspace(1.2, 3.0, 5)
    q = np.stack([np.interp(k, np.arange(26), path[:, i]) for i in range(3)], 1)
    v, f = sweep(q, (E0, F0), oval(np.full(5, 0.0215) + [0.0012, 0.0030, 0.0030, 0.0030, 0.0012], np.full(5, 0.0078) + [0.0012, 0.0030, 0.0030, 0.0030, 0.0012], 16))
    o.solid(v, f, 'belt', at=hip)
    return hip
