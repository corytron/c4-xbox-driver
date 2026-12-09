#!/usr/bin/env python3
# Research tool of this repository (docs/power-design.md, docs/remote-plan.md): never packaged, never run by the checks.
"""Control4 icon set for the game-console driver: an upright black monolith
with a green-lit, perforated vent, drawn as low-poly 3D (planar facets,
chamfered edges, a faceted vent dish and plinth) with crisp details.

Original art drawn procedurally with pycairo, Pillow and numpy.  It carries
no logo, no wordmark and no trademarked mark of any kind: the power button
is a plain circle and there is no text.

        python3 tools/make_icons.py [OUTDIR]

With no argument the files go to src/xbox_series_x/www next to this tool:
        OUTDIR/images/devices_sm/xbox_series_x_16.png
        OUTDIR/images/devices_lg/xbox_series_x_32.png
        OUTDIR/icons/xbox_series_x_{70,90,300,512,1024}.png
Every PNG has an alpha channel and 96 DPI metadata.  The sizes render in
parallel, one process each (ProcessPoolExecutor).
"""

import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import cairo
import numpy as np
from PIL import Image

# ---------------------------------------------------------------- model (cm)
A = 7.85  # half width  (15.7, widened ~4% for tile weight)
B = 15.05  # half height (30.1)
C = 7.85  # half depth
CH = 0.55  # chamfer
PLH = 1.5  # plinth height
PLI = 1.3  # plinth inset
YAW = math.radians(-34)
PITCH = math.radians(28)
DIST = 140.0

# dish profile: (radius, height below top) vertices; kind per band
DISH = [(6.55, 0.0), (6.15, -0.28), (4.95, -0.50), (4.62, -0.86), (3.25, -1.12), (2.92, -1.50)]
DISH_KIND = ["wall", "floor", "wall", "floor", "wall"]
CENTER_H = -1.62
NSEG = 24
DOT_PITCH = 0.58
DOT_R = 0.20

KEY = np.array([-0.52, 0.78, 0.50])
KEY /= np.linalg.norm(KEY)
FILL = np.array([0.85, 0.15, 0.45])
FILL /= np.linalg.norm(FILL)
RIM = np.array([0.95, 0.25, -0.25])
RIM /= np.linalg.norm(RIM)


def norm(v):
    v = np.asarray(v, float)
    return v / (np.linalg.norm(v) or 1)


def rot(p):
    """world -> view (camera at +z looking at -z)."""
    x, y, z = p
    cy, sy = math.cos(YAW), math.sin(YAW)
    x1, z1 = x * cy + z * sy, -x * sy + z * cy
    cp, sp = math.cos(PITCH), math.sin(PITCH)
    return np.array([x1, y * cp - z1 * sp, y * sp + z1 * cp])


def unrot_dir(v):
    x, y, z = v
    cp, sp = math.cos(PITCH), math.sin(PITCH)
    y1, z1 = y * cp + z * sp, -y * sp + z * cp
    cy, sy = math.cos(YAW), math.sin(YAW)
    return np.array([x * cy - z1 * sy, y1, x * sy + z1 * cy])


VIEW_W = norm(unrot_dir((0, 0, 1)))  # direction to camera, world space
HALF = norm(KEY + VIEW_W)


class Cam:
    def __init__(self, scale, ox, oy):
        self.s, self.ox, self.oy = scale, ox, oy

    def pt(self, p):
        v = rot(p)
        k = DIST / (DIST - v[2])
        return (self.ox + self.s * v[0] * k, self.oy - self.s * v[1] * k)

    def depth(self, p):
        return DIST - rot(p)[2]


# ------------------------------------------------------------------ geometry
def chamfered_box(a, b, c, ch):
    """Faces of a chamfered box as (polygon3d, normal, tag)."""
    faces = []
    ax = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]  # noqa: F841
    ext = (a, b, c)

    def mk(sgn):
        # sgn: 3-vector with entries in {-1,0,1}; build the facet for it
        nz = [i for i in range(3) if sgn[i] != 0]
        n = norm(sgn)
        cnt = len(nz)
        free = [i for i in range(3) if sgn[i] == 0]
        pts = []
        if cnt == 1:
            i = nz[0]
            j, k = free
            for sj, sk in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p = [0, 0, 0]
                p[i] = sgn[i] * ext[i]
                p[j] = sj * (ext[j] - ch)
                p[k] = sk * (ext[k] - ch)
                pts.append(p)
        elif cnt == 2:
            i, j = nz
            (k,) = free
            for sk in (-1, 1):
                p = [0, 0, 0]
                p[i] = sgn[i] * ext[i]
                p[j] = sgn[j] * (ext[j] - ch)
                p[k] = sk * (ext[k] - ch)
                q = [0, 0, 0]
                q[i] = sgn[i] * (ext[i] - ch)
                q[j] = sgn[j] * ext[j]
                q[k] = sk * (ext[k] - ch)
                pts.append((p, q))
            pts = [pts[0][0], pts[0][1], pts[1][1], pts[1][0]]
        else:
            for i in range(3):
                p = [sgn[m] * (ext[m] - ch) for m in range(3)]
                p[i] = sgn[i] * ext[i]
                pts.append(p)
        return [np.array(p, float) for p in pts], n

    import itertools

    for sgn in itertools.product((-1, 0, 1), repeat=3):
        if sgn == (0, 0, 0):
            continue
        pts, n = mk(sgn)
        faces.append((pts, n, "main" if sum(map(abs, sgn)) == 1 else "cham"))
    return faces


def orient(pts, n, cam):
    """Return polygon in screen order, or None when back-facing."""
    c = sum(pts) / len(pts)  # noqa: F841
    if np.dot(n, VIEW_W) <= 0.02:
        return None
    return pts


# -------------------------------------------------------------------- shading
def shade(n, albedo=0.078, key_gain=1.0):
    n = norm(n)
    amb = 0.55
    d = max(0.0, np.dot(n, KEY))
    f = max(0.0, np.dot(n, FILL))
    spec = max(0.0, np.dot(n, HALF)) ** 22
    rim = max(0.0, np.dot(n, RIM)) ** 2.2
    v = albedo * (amb + 2.5 * key_gain * d + 0.9 * f)
    col = np.array([v * 1.01, v, v * 0.99])
    col += spec * 0.40 * np.array([0.95, 0.95, 0.97])
    col += rim * 0.10 * np.array([0.62, 0.68, 0.78])
    return np.clip(col, 0, 1)


def rgb(c, k=1.0):
    return tuple(float(min(1, max(0, x * k))) for x in c)


def poly_path(ctx, pts):
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.close_path()


def fill_facet(ctx, pts2, col, grad=0.18, S=1.0, seam=0.7):
    """Flat facet with a soft light falloff (upper-left bright)."""
    xs = [p[0] for p in pts2]
    ys = [p[1] for p in pts2]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    ex, ey = (max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2
    if grad > 0 and (ex + ey) > 1e-3:
        dx, dy = -0.55, -0.83
        r = abs(dx) * ex + abs(dy) * ey
        g = cairo.LinearGradient(cx + dx * r, cy + dy * r, cx - dx * r, cy - dy * r)
        g.add_color_stop_rgb(0, *rgb(col, 1 + grad))
        g.add_color_stop_rgb(1, *rgb(col, 1 - grad))
        ctx.set_source(g)
    else:
        ctx.set_source_rgb(*rgb(col))
    poly_path(ctx, pts2)
    ctx.fill_preserve()
    ctx.set_line_width(seam * S)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.stroke()


# -------------------------------------------------------------------- details
def circle3(center, u, v, r, n=40):
    return [
        center + u * (r * math.cos(2 * math.pi * i / n)) + v * (r * math.sin(2 * math.pi * i / n)) for i in range(n)
    ]


def draw_full(S, cam, ctx, W):
    """Detailed render (sizes >= 70). S = pixels per canvas unit helper."""
    s = cam.s  # noqa: F841
    top = np.array([0, B, 0.0])  # noqa: F841
    ground_y = -B - PLH

    # ---- contact shadow: tight, layered, slightly darker under the base
    for i in range(12):
        t = i / 11.0
        m = 0.5 + (1 - t) * 3.4
        al = 0.040 + 0.030 * t
        quad = [
            np.array(p)
            for p in (
                (-(A - PLI) - m, ground_y, -(C - PLI) - m * 0.5),
                ((A - PLI) + m, ground_y, -(C - PLI) - m * 0.5),
                ((A - PLI) + m, ground_y, (C - PLI) + m * 0.8),
                (-(A - PLI) - m, ground_y, (C - PLI) + m * 0.8),
            )
        ]
        quad = [q + np.array([0.7, 0, -0.2]) for q in quad]
        poly_path(ctx, [cam.pt(q) for q in quad])
        ctx.set_source_rgba(0.02, 0.01, 0.015, al)
        ctx.fill()
    for i in range(3):
        m = 0.15 + i * 0.35
        quad = [
            (-(A - PLI) - m, ground_y, -(C - PLI) - m),
            ((A - PLI) + m, ground_y, -(C - PLI) - m),
            ((A - PLI) + m, ground_y, (C - PLI) + m),
            (-(A - PLI) - m, ground_y, (C - PLI) + m),
        ]
        poly_path(ctx, [cam.pt(np.array(q)) for q in quad])
        ctx.set_source_rgba(0, 0, 0, 0.30)
        ctx.fill()

    # ---- plinth (faceted, inset, slightly lighter than the void under the body)
    pl = chamfered_box(A - PLI, PLH / 2, C - PLI, 0.45)
    items = []
    for pts, n, tag in pl:  # noqa: B007
        pp = [p + np.array([0, -B - PLH / 2, 0]) for p in pts]
        if np.dot(n, VIEW_W) <= 0.02:
            continue
        cen = sum(pp) / len(pp)
        items.append((cam.depth(cen), pp, n))
    for _, pp, n in sorted(items, key=lambda t: -t[0]):
        col = shade(n, albedo=0.17) * 1.0 + (0.045 if abs(n[1]) < 0.5 and n[0] + n[2] > 0.9 else 0.0)
        # darken toward the body (ambient occlusion)
        fill_facet(ctx, [cam.pt(p) for p in pp], col, grad=0.3, S=1.0)
    # gap shadow under the body
    ys = -B
    ring = [  # noqa: F841
        (-(A - PLI + 0.2), ys, (C - PLI + 0.2)),
        ((A - PLI + 0.2), ys, (C - PLI + 0.2)),
        ((A - PLI + 0.2), ys, -(C - PLI + 0.2)),
    ]
    # ---- body
    body = chamfered_box(A, B, C, CH)
    items = []
    for pts, n, tag in body:
        if np.dot(n, VIEW_W) <= 0.02:
            continue
        cen = sum(pts) / len(pts)
        items.append((cam.depth(cen), pts, n, tag))
    for _, pts, n, tag in sorted(items, key=lambda t: -t[0]):
        col = shade(n)
        if tag == "cham":
            col = col * 1.0 + np.array([0.035, 0.04, 0.05])
            fill_facet(ctx, [cam.pt(p) for p in pts], col, grad=0.28, S=1.0)
            continue
        if n[1] != 0:  # top face: flat, shaded by the dish
            fill_facet(ctx, [cam.pt(p) for p in pts], col, grad=0.16, S=1.0)
            continue
        # side faces: 4 planar facets round a slightly raised centre
        cen = sum(pts) / 4 + n * 2.0
        for i in range(4):
            tri = [pts[i], pts[(i + 1) % 4], cen]
            tn = norm(np.cross(tri[1] - tri[0], tri[2] - tri[0]))
            if np.dot(tn, n) < 0:
                tn = -tn
            tcol = shade(tn, key_gain=1.25) * 1.0
            fill_facet(ctx, [cam.pt(p) for p in tri], tcol, grad=0.0, S=1.0, seam=0.9)
            ctx.set_source_rgba(0.9, 0.9, 0.92, 0.07)
            ctx.set_line_width(max(0.6, 0.6 * 1.0))
            ctx.move_to(*cam.pt(tri[0]))
            ctx.line_to(*cam.pt(tri[2]))
            ctx.stroke()
        p2 = [cam.pt(p) for p in pts]
        ys_ = [p[1] for p in p2]
        xs_ = [p[0] for p in p2]  # noqa: F841
        ctx.save()
        poly_path(ctx, p2)
        ctx.clip()
        g = cairo.LinearGradient(0, min(ys_), 0, max(ys_))
        g.add_color_stop_rgba(0, 1, 1, 1, 0.05 if n[2] == 1 else 0.02)
        g.add_color_stop_rgba(0.45, 0, 0, 0, 0.0)
        g.add_color_stop_rgba(1, 0, 0, 0, 0.30)
        ctx.set_source(g)
        ctx.paint()
        ctx.restore()
    # soft contact darkening on the lowest part of the visible faces
    for pts, n, tag in body:
        if tag != "main" or np.dot(n, VIEW_W) <= 0.02 or n[1] != 0:
            continue
        p2 = [cam.pt(p) for p in pts]
        ys_ = [p[1] for p in p2]
        g = cairo.LinearGradient(0, max(ys_), 0, max(ys_) - 0.22 * (max(ys_) - min(ys_)))
        g.add_color_stop_rgba(0, 0, 0, 0, 0.45)
        g.add_color_stop_rgba(1, 0, 0, 0, 0.0)
        ctx.set_source(g)
        poly_path(ctx, p2)
        ctx.fill()
    # broad matte sheen on front face
    for pts, n, tag in body:
        if tag == "main" and n[2] == 1:
            p2 = [cam.pt(p) for p in pts]
            ctx.save()
            poly_path(ctx, p2)
            ctx.clip()
            xs = [p[0] for p in p2]
            ys_ = [p[1] for p in p2]
            g = cairo.LinearGradient(min(xs), min(ys_), max(xs), min(ys_) + (max(xs) - min(xs)) * 0.9)
            g.add_color_stop_rgba(0.0, 1, 1, 1, 0.0)
            g.add_color_stop_rgba(0.22, 1, 1, 1, 0.075)
            g.add_color_stop_rgba(0.5, 1, 1, 1, 0.0)
            ctx.set_source(g)
            ctx.paint()
            ctx.restore()

    # ---- top face recolour: leave flat (drawn) -> now the dish
    draw_dish(ctx, cam, S)
    # ---- front face details
    draw_front(ctx, cam, S)
    # thin crisp edge catch lights along main chamfer edges
    edge_lights(ctx, cam, S)


def edge_lights(ctx, cam, S):
    """Continuous rim-light catches: front-right vertical chamfer, the top
    rim (front and right) and the plinth's front-right edge."""
    s = cam.s
    lw = max(0.8, s * 0.055)
    a, b, c, ch = A, B, C, CH
    ctx.set_line_cap(cairo.LINE_CAP_BUTT)

    def line(p0, p1, c0, c1, w):
        p0 = cam.pt(np.array(p0))
        p1 = cam.pt(np.array(p1))
        g = cairo.LinearGradient(*p0, *p1)
        g.add_color_stop_rgba(0, *c0)
        g.add_color_stop_rgba(1, *c1)
        ctx.set_source(g)
        ctx.set_line_width(w)
        ctx.move_to(*p0)
        ctx.line_to(*p1)
        ctx.stroke()

    line(
        (a - ch * 0.5, b - ch * 0.8, c - ch * 0.5),
        (a - ch * 0.5, -b + ch * 0.6, c - ch * 0.5),
        (0.97, 0.97, 1.0, 0.95),
        (0.82, 0.84, 0.9, 0.38),
        lw * 1.2,
    )
    line(
        (-a + ch, b - ch * 0.5, c - ch * 0.5),
        (a - ch * 0.5, b - ch * 0.5, c - ch * 0.5),
        (0.95, 0.96, 0.98, 0.70),
        (1.0, 1.0, 1.0, 0.85),
        lw * 0.9,
    )
    line(
        (a - ch * 0.5, b - ch * 0.5, c - ch * 0.5),
        (a - ch * 0.5, b - ch * 0.5, -c + ch),
        (1.0, 1.0, 1.0, 0.80),
        (0.85, 0.87, 0.92, 0.45),
        lw * 0.9,
    )
    line(
        (-a + ch * 0.5, b - ch, c - ch * 0.5),
        (-a + ch * 0.5, -b + ch, c - ch * 0.5),
        (1, 1, 1, 0.28),
        (1, 1, 1, 0.03),
        lw * 0.7,
    )
    # plinth: lit front-right vertical edge and top step
    pa, pc = A - PLI, C - PLI
    line(
        (pa - 0.2, -B - 0.1, pc - 0.2),
        (pa - 0.2, -B - PLH + 0.4, pc - 0.2),
        (0.85, 0.86, 0.9, 0.55),
        (0.7, 0.72, 0.78, 0.30),
        lw * 0.9,
    )
    line(
        (-pa + 0.3, -B - PLH + 0.25, pc - 0.1),
        (pa - 0.2, -B - PLH + 0.25, pc - 0.1),
        (0.6, 0.62, 0.68, 0.30),
        (0.6, 0.62, 0.68, 0.30),
        lw * 0.6,
    )


def dish_surface_h(r):
    """height (below top) at radius r, following the profile."""
    if r >= DISH[0][0]:
        return 0.0
    for (r0, h0), (r1, h1) in zip(DISH, DISH[1:]):  # noqa: B905
        if r1 <= r <= r0:
            t = (r0 - r) / (r0 - r1)
            return h0 + (h1 - h0) * t
    return CENTER_H


def draw_dish(ctx, cam, S):
    s = cam.s
    top_y = B
    ring_pts = lambda r, h: [  # noqa: E731
        np.array([r * math.cos(2 * math.pi * i / NSEG), top_y + h, r * math.sin(2 * math.pi * i / NSEG)])
        for i in range(NSEG)
    ]
    rings = [ring_pts(r, h) for r, h in DISH]
    items = []  # (depth, kind, data)
    for k in range(len(DISH) - 1):
        for i in range(NSEG):
            j = (i + 1) % NSEG
            quad = [rings[k][i], rings[k][j], rings[k + 1][j], rings[k + 1][i]]
            n = norm(np.cross(quad[1] - quad[0], quad[3] - quad[0]))
            if n[1] < 0:
                n = -n
            cen = sum(quad) / 4
            items.append((cam.depth(cen), "q", (quad, n, k, i)))
    # centre disc: triangles
    cpt = np.array([0, top_y + CENTER_H, 0.0])
    for i in range(NSEG):
        j = (i + 1) % NSEG
        tri = [rings[-1][i], rings[-1][j], cpt]
        n = np.array([0, 1.0, 0])
        items.append((cam.depth(sum(tri) / 3), "t", (tri, n, i)))
    # dots (hex grid), skipped on walls
    pitch = DOT_PITCH
    dots = []
    rr = DISH[0][0] - 0.55
    rows = int(rr / (pitch * 0.866)) + 1
    for rj in range(-rows, rows + 1):
        for ci in range(-int(rr / pitch) - 2, int(rr / pitch) + 3):
            x = ci * pitch + (pitch / 2 if rj % 2 else 0)
            z = rj * pitch * 0.866
            r = math.hypot(x, z)
            if r > rr:
                continue
            # skip rim walls
            band = None
            for k, ((r0, _), (r1, _)) in enumerate(zip(DISH, DISH[1:])):  # noqa: B905
                if r1 <= r <= r0:
                    band = k
            if band is not None and DISH_KIND[band] == "wall" and r > 3.4 and False:
                continue
            h = dish_surface_h(r)
            dots.append((r, x, h, z))
    # painter order: far (large depth) first
    gfaces = sorted(items, key=lambda t: -t[0])  # noqa: F841
    # base dish: first the whole dish floor silhouette in dark green-black
    dishpoly = [cam.pt(p) for p in rings[0]]
    # draw facets
    dot_items = []
    for r, x, h, z in dots:
        dot_items.append((cam.depth(np.array([x, top_y + h, z])) - 0.05, "d", (r, x, h, z)))
    for _, kind, data in sorted(items + dot_items, key=lambda t: -t[0]):
        if kind == "d":
            r, x, h, z = data
            t = max(0.0, 1 - r / DISH[0][0])
            gcol = (0.10 + 0.55 * t**0.9, 0.55 + 0.45 * t**0.8, 0.20 + 0.28 * t)
            dr = DOT_R
            c3 = np.array([x, top_y + h + 0.01, z])
            ring = circle3(c3, np.array([1, 0, 0]), np.array([0, 0, 1]), dr * 1.28, 14)
            poly_path(ctx, [cam.pt(p) for p in ring])
            ctx.set_source_rgba(0.0, 0.015, 0.0, 0.9)
            ctx.fill()
            ring = circle3(c3, np.array([1, 0, 0]), np.array([0, 0, 1]), dr, 14)
            poly_path(ctx, [cam.pt(p) for p in ring])
            ctx.set_source_rgb(*gcol)
            ctx.fill()
            continue
        if kind == "q":
            quad, n, k, i = data
            col = shade(n, albedo=0.065) * 1.1
            if DISH_KIND[k] == "wall":
                col = shade(n, albedo=0.075) * 1.2
            # inner walls tinted by the green below
            t = 1 - (DISH[k][0] / DISH[0][0])
            col = col + np.array([0.0, 0.05 * t + 0.02, 0.0])
            col = col * (1.0 + (0.20 if i % 2 == 0 else -0.14) * (1.0 if DISH_KIND[k] == "wall" else 0.45))
            fill_facet(ctx, [cam.pt(p) for p in quad], col, grad=0.0, S=1.0, seam=0.5)
        else:
            tri, n, i = data
            col = shade(n, albedo=0.09) * 1.05 + np.array([0.0, 0.05, 0.0])
            fill_facet(ctx, [cam.pt(p) for p in tri], col, grad=0.1, S=1.0, seam=0.5)
    # green glow rising out of the dish
    cx, cy = cam.pt(np.array([0, top_y + CENTER_H, 0.0]))
    xs = [p[0] for p in dishpoly]
    ys_ = [p[1] for p in dishpoly]
    rx = (max(xs) - min(xs)) / 2
    ry = (max(ys_) - min(ys_)) / 2
    ctx.save()
    poly_path(ctx, dishpoly)
    ctx.clip()
    ctx.translate(cx, cy)
    ctx.scale(1, ry / rx)
    g = cairo.RadialGradient(0, 0, 0, 0, 0, rx * 1.05)
    g.add_color_stop_rgba(0, 0.45, 1.0, 0.55, 0.55)
    g.add_color_stop_rgba(0.3, 0.15, 0.9, 0.30, 0.28)
    g.add_color_stop_rgba(0.7, 0.05, 0.6, 0.15, 0.10)
    g.add_color_stop_rgba(1, 0.0, 0.4, 0.1, 0.0)
    ctx.set_source(g)
    ctx.paint()
    ctx.restore()
    # bright lip highlight on the rim (far half catches light)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    for i in range(NSEG):
        j = (i + 1) % NSEG
        mid = (rings[0][i] + rings[0][j]) / 2
        n = norm(np.array([-mid[0], 1.2 * 6, -mid[2]]))
        v = max(0, np.dot(norm(np.array([-mid[0], 0.6, -mid[2]])), KEY))
        al = 0.05 + 0.22 * v**2
        ctx.set_source_rgba(0.85, 0.9, 1.0, al)
        ctx.set_line_width(max(0.7, s * 0.03))
        ctx.move_to(*cam.pt(rings[0][i]))
        ctx.line_to(*cam.pt(rings[0][j]))
        ctx.stroke()
    # faint green spill on the top face around the dish
    ctx.save()
    ctx.translate(cx, cy)
    ctx.scale(1, ry / rx)
    g = cairo.RadialGradient(0, 0, rx * 0.9, 0, 0, rx * 1.5)
    g.add_color_stop_rgba(0, 0.1, 0.9, 0.3, 0.09)
    g.add_color_stop_rgba(1, 0.1, 0.9, 0.3, 0.0)
    ctx.set_source(g)
    ctx.arc(0, 0, rx * 1.5, 0, 2 * math.pi)
    ctx.arc_negative(0, 0, rx * 0.9, 2 * math.pi, 0)
    ctx.fill()
    ctx.restore()


def front_pt(u, v):
    return np.array([-A + u, -B + v, C])


def draw_front(ctx, cam, S):
    s = cam.s
    ex, ey = np.array([1.0, 0, 0]), np.array([0, 1.0, 0])

    # --- disc slot (upright, left)
    def rect(u0, v0, u1, v1):
        return [cam.pt(front_pt(u0, v0)), cam.pt(front_pt(u1, v0)), cam.pt(front_pt(u1, v1)), cam.pt(front_pt(u0, v1))]

    su, sv0, sv1, sw = 2.5, 6.0, 22.8, 0.42
    # bevel lip (lighter, slightly larger)
    poly_path(ctx, rect(su - sw - 0.14, sv0 - 0.14, su + sw + 0.14, sv1 + 0.14))
    ctx.set_source_rgba(0.02, 0.02, 0.025, 1)
    ctx.fill()
    p = rect(su - sw, sv0, su + sw, sv1)
    g = cairo.LinearGradient(*p[0], *p[1])
    g.add_color_stop_rgb(0, 0.0, 0.0, 0.0)
    g.add_color_stop_rgb(1, 0.045, 0.045, 0.05)
    poly_path(ctx, p)
    ctx.set_source(g)
    ctx.fill()
    # lit right-hand lip and bottom lip
    lw = max(0.8, s * 0.04)
    ctx.set_line_width(lw)
    ctx.set_source_rgba(0.55, 0.6, 0.7, 0.5)
    q0 = cam.pt(front_pt(su + sw + 0.14, sv0 - 0.14))
    q1 = cam.pt(front_pt(su + sw + 0.14, sv1 + 0.14))
    ctx.move_to(*q0)
    ctx.line_to(*q1)
    ctx.stroke()
    ctx.set_source_rgba(0.5, 0.55, 0.65, 0.35)
    q0 = cam.pt(front_pt(su - sw - 0.14, sv0 - 0.14))
    ctx.move_to(*q0)
    ctx.line_to(*cam.pt(front_pt(su + sw + 0.14, sv0 - 0.14)))
    ctx.stroke()
    ctx.set_source_rgba(0, 0, 0, 0.8)
    ctx.move_to(*cam.pt(front_pt(su - sw - 0.14, sv1 + 0.14)))
    ctx.line_to(*cam.pt(front_pt(su + sw + 0.14, sv1 + 0.14)))
    ctx.stroke()

    # --- power button, soft white glow
    pu, pv, pr = 2.9, 2 * B - 3.4, 1.05
    pc = front_pt(pu, pv)
    cx, cy = cam.pt(pc)
    glow_r = s * pr * 2.3
    g = cairo.RadialGradient(cx, cy, 0, cx, cy, glow_r)
    g.add_color_stop_rgba(0, 1, 1, 1, 0.26)
    g.add_color_stop_rgba(0.4, 0.95, 0.96, 1, 0.07)
    g.add_color_stop_rgba(1, 0.9, 0.95, 1, 0.0)
    ctx.set_source(g)
    ctx.arc(cx, cy, glow_r, 0, 2 * math.pi)
    ctx.fill()
    for rad, col in ((pr * 1.25, (0.015, 0.015, 0.018, 1)), (pr * 1.0, None)):
        poly_path(ctx, [cam.pt(p) for p in circle3(pc, ex, ey, rad, 40)])
        if col:
            ctx.set_source_rgba(*col)
        else:
            gg = cairo.LinearGradient(cx - s * pr, cy - s * pr, cx + s * pr, cy + s * pr)
            gg.add_color_stop_rgb(0, 0.36, 0.37, 0.40)
            gg.add_color_stop_rgb(1, 0.10, 0.10, 0.115)
            ctx.set_source(gg)
        ctx.fill()
    # lit disc face + glowing ring
    poly_path(ctx, [cam.pt(p) for p in circle3(pc, ex, ey, pr * 0.78, 40)])
    gg = cairo.RadialGradient(cx, cy, 0, cx, cy, s * pr)
    gg.add_color_stop_rgb(0, 0.98, 0.98, 1.0)
    gg.add_color_stop_rgb(0.7, 0.62, 0.64, 0.70)
    gg.add_color_stop_rgb(1, 0.38, 0.39, 0.43)
    ctx.set_source(gg)
    ctx.fill()
    poly_path(ctx, [cam.pt(p) for p in circle3(pc, ex, ey, pr * 0.78, 40)])
    ctx.set_source_rgba(1, 1, 1, 0.9)
    ctx.set_line_width(max(0.8, s * 0.04))
    ctx.stroke()

    # --- pairing button (tiny) and USB-A port (near bottom-left)
    bu, bv = 2.9, 4.2
    bc = front_pt(bu, bv)
    bx, by = cam.pt(bc)
    poly_path(ctx, [cam.pt(p) for p in circle3(bc, ex, ey, 0.6, 28)])
    ctx.set_source_rgba(0.015, 0.015, 0.018, 1)
    ctx.fill()
    poly_path(ctx, [cam.pt(p) for p in circle3(bc, ex, ey, 0.42, 28)])
    gg = cairo.LinearGradient(bx - s * 0.4, by - s * 0.4, bx + s * 0.4, by + s * 0.4)
    gg.add_color_stop_rgb(0, 0.34, 0.35, 0.38)
    gg.add_color_stop_rgb(1, 0.12, 0.12, 0.14)
    ctx.set_source(gg)
    ctx.fill()
    # USB-A: recessed rectangle with a tongue
    uu, uv, uw, uh = 5.6, 4.2, 0.95, 0.4
    poly_path(ctx, rect(uu - uw - 0.12, uv - uh - 0.12, uu + uw + 0.12, uv + uh + 0.12))
    ctx.set_source_rgba(0.5, 0.55, 0.62, 0.35)
    ctx.fill()
    poly_path(ctx, rect(uu - uw, uv - uh, uu + uw, uv + uh))
    ctx.set_source_rgb(0.015, 0.015, 0.02)
    ctx.fill()
    poly_path(ctx, rect(uu - uw * 0.78, uv - uh * 0.28, uu + uw * 0.78, uv + uh * 0.05))
    ctx.set_source_rgb(0.30, 0.31, 0.35)
    ctx.fill()


# ---------------------------------------------------------------- full render
def bbox_scale(size):
    """Fit the whole object (plus shadow margin) into the canvas."""
    cam = Cam(1.0, 0, 0)
    pts = []
    for sx in (-1, 1):
        for sz in (-1, 1):
            pts.append(np.array([sx * A, B, sz * C]))
            pts.append(np.array([sx * (A - PLI), -B - PLH, sz * (C - PLI)]))
            pts.append(np.array([sx * A, -B, sz * C]))
    q = np.array([cam.pt(p) for p in pts])
    w = q[:, 0].max() - q[:, 0].min()
    h = q[:, 1].max() - q[:, 1].min()
    s = min(size * 0.86 / h, size * 0.80 / w)
    cx = (q[:, 0].max() + q[:, 0].min()) / 2
    cy = (q[:, 1].max() + q[:, 1].min()) / 2
    return s, size / 2 - s * cx, size * 0.495 - s * cy


def surface_to_image(surf):
    w, h = surf.get_width(), surf.get_height()
    buf = np.frombuffer(surf.get_data(), np.uint8).reshape(h, surf.get_stride() // 4, 4)[:, :w]
    b, g, r, a = [buf[..., i].astype(np.float32) for i in range(4)]
    af = np.maximum(a, 1)
    out = np.stack([r, g, b], -1) * (255.0 / af)[..., None]
    out = np.clip(out, 0, 255).astype(np.uint8)
    return Image.fromarray(np.dstack([out, a.astype(np.uint8)]), "RGBA")


def render_big(size, ss):
    global DOT_PITCH, DOT_R
    if size <= 70:
        DOT_PITCH, DOT_R = 1.45, 0.46
    elif size <= 90:
        DOT_PITCH, DOT_R = 1.15, 0.40
    else:
        DOT_PITCH, DOT_R = 0.58, 0.20
    N = size * ss
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, N, N)
    ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_BEST)
    s, ox, oy = bbox_scale(N)
    cam = Cam(s, ox, oy)
    draw_full(1.0, cam, ctx, N)
    img = surface_to_image(surf)
    if ss != 1:
        # premultiplied-safe downscale
        arr = np.asarray(img).astype(np.float32)
        a = arr[..., 3:4] / 255.0
        pre = np.concatenate([arr[..., :3] * a, arr[..., 3:4]], -1)
        im2 = Image.fromarray(pre.astype(np.float32)[..., 0], "F")  # noqa: F841
        chans = []
        for c in range(4):
            chans.append(np.asarray(Image.fromarray(pre[..., c], "F").resize((size, size), Image.LANCZOS)))
        pre = np.stack(chans, -1)
        al = np.clip(pre[..., 3:4], 0, 255)
        rgb_ = np.where(al > 0.5, pre[..., :3] / np.maximum(al / 255.0, 1e-4), 0)
        img = Image.fromarray(np.clip(np.dstack([rgb_, al]), 0, 255).astype(np.uint8), "RGBA")
    return img


# ------------------------------------------------------------- small (16/32)
# Hand-placed vertices on the pixel grid (same model, simplified): vertical
# edges and the base fall on whole pixels so they stay straight and crisp;
# the 2:1-ish diagonals are anti-aliased.  No perforations: a green vent disc.
SMALL = {
    32: dict(
        FL=(9, 8),
        FR=(18, 10),
        BR=(23, 7),
        H=19,
        plinth=2,
        slot=(11, 14, 10),
        power=(11.6, 12.0),
        dish=(0.40, 0.30, 0.13),
        usb=(14, 26),
    ),
    16: dict(
        FL=(4, 2), FR=(9, 3), BR=(12, 1), H=11, plinth=1, slot=(5, 5, 6), power=None, dish=(0.40, 0.30, 0.13), usb=None
    ),
}


def render_small(size):
    cfg = SMALL[size]
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_BEST)
    FL, FR, BR = cfg["FL"], cfg["FR"], cfg["BR"]
    BL = (FL[0] + BR[0] - FR[0], FL[1] + BR[1] - FR[1])
    H = cfg["H"]

    def down(p, h=H):
        return (p[0], p[1] + h)

    def poly(pts, col, a=1.0):
        poly_path(ctx, pts)
        ctx.set_source_rgba(col[0], col[1], col[2], a)
        ctx.fill()

    def top(a, b):
        """Point on the top face from (a, b) in 0..1 along FR-FL and BL-FL."""
        return (FL[0] + a * (FR[0] - FL[0]) + b * (BL[0] - FL[0]), FL[1] + a * (FR[1] - FL[1]) + b * (BL[1] - FL[1]))

    # soft contact shadow under the plinth
    sy = FR[1] + H + cfg["plinth"]
    ctx.save()
    ctx.translate((FL[0] + BR[0]) / 2 + 1, sy - 0.5)
    ctx.scale(1, 0.26)
    g = cairo.RadialGradient(0, 0, 0, 0, 0, (BR[0] - FL[0]) * 0.62)
    g.add_color_stop_rgba(0, 0, 0, 0, 0.55)
    g.add_color_stop_rgba(1, 0, 0, 0, 0.0)
    ctx.set_source(g)
    ctx.arc(0, 0, (BR[0] - FL[0]) * 0.62, 0, 2 * math.pi)
    ctx.fill()
    ctx.restore()
    # plinth: a dark inset step under the front-right corner
    pl = cfg["plinth"]
    poly(
        [
            (FL[0] + 2, FL[1] + H + 0.6),
            (FR[0] - 0.5, FR[1] + H + 0.1),
            (FR[0] - 0.5, FR[1] + H + pl),
            (FL[0] + 2, FL[1] + H + pl - 0.2),
        ],
        (0.075, 0.075, 0.08),
    )
    poly(
        [
            (FR[0] - 0.5, FR[1] + H + 0.1),
            (BR[0] - 2.5, BR[1] + H - 0.4),
            (BR[0] - 2.5, BR[1] + H + pl - 1.0),
            (FR[0] - 0.5, FR[1] + H + pl),
        ],
        (0.05, 0.05, 0.055),
    )
    # three flat faces
    poly([FL, FR, down(FR), down(FL)], (0.205, 0.205, 0.215))
    poly([FR, BR, down(BR), down(FR)], (0.085, 0.085, 0.09))
    poly([FL, FR, BR, BL], (0.30, 0.30, 0.315))
    # lit front-right vertical edge: one pixel column, snapped
    x = FR[0]
    poly(
        [
            (x - 1, FR[1] - 0.5 + 0.5 * (FR[1] - FL[1]) / (FR[0] - FL[0]) * 0),
            (x, FR[1]),
            (x, FR[1] + H),
            (x - 1, FR[1] + H - 0.2),
        ],
        (0.80, 0.82, 0.88),
        0.95,
    )
    # lit top rim along the front and right edges
    poly([FL, FR, (FR[0], FR[1] + 1), (FL[0], FL[1] + 1)], (0.62, 0.63, 0.68), 0.9)
    poly([FR, BR, (BR[0], BR[1] + 1), (FR[0], FR[1] + 1)], (0.75, 0.77, 0.82), 0.8)
    # vent: dark rim, green disc, bright centre, one highlight pixel
    ro, rg, rc = cfg["dish"]

    def ell(r, col, a=1.0):
        pts = [
            top(0.5 + r * math.cos(2 * math.pi * k / 24), 0.5 + r * math.sin(2 * math.pi * k / 24)) for k in range(24)
        ]
        poly(pts, col, a)

    ell(ro + 0.06, (0.015, 0.05, 0.025))
    ell(ro, (0.10, 0.62, 0.22))
    ell(rg, (0.20, 0.88, 0.36))
    ell(rc, (0.70, 1.0, 0.75))
    # slot: 1 px dark line, inset 2 px from the left edge, with a faint lit lip
    sx, sy0, sh = cfg["slot"]
    dy = (FR[1] - FL[1]) * (sx - FL[0]) / (FR[0] - FL[0])
    poly(
        [
            (sx, FL[1] + dy + sy0 - FL[1] + 0.0),
            (sx + 1, FL[1] + dy + sy0 - FL[1] + 0.1),
            (sx + 1, FL[1] + dy + sy0 - FL[1] + sh),
            (sx, FL[1] + dy + sy0 - FL[1] + sh),
        ],
        (0.0, 0.0, 0.0),
        0.95,
    )
    poly(
        [
            (sx + 1, FL[1] + dy + sy0 - FL[1] + 0.2),
            (sx + 2, FL[1] + dy + sy0 - FL[1] + 0.3),
            (sx + 2, FL[1] + dy + sy0 - FL[1] + sh),
            (sx + 1, FL[1] + dy + sy0 - FL[1] + sh),
        ],
        (0.8, 0.82, 0.88),
        0.10,
    )
    if cfg["power"]:
        px, py = cfg["power"]
        ctx.arc(px, py, 1.0, 0, 2 * math.pi)
        ctx.set_source_rgba(0.78, 0.80, 0.86, 0.75)
        ctx.fill()
    if cfg["usb"]:
        ux, uy = cfg["usb"]
        poly([(ux, uy), (ux + 2, uy + 0.3), (ux + 2, uy + 1.3), (ux, uy + 1)], (0.42, 0.43, 0.48), 0.75)
    return surface_to_image(surf)


def job(args):
    size, path = args
    img = render_small(size) if size <= 32 else render_big(size, 2 if size >= 300 else 4)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    img.save(path, dpi=(96, 96))
    return path


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "src", "xbox_series_x", "www")
    jobs = [
        (16, f"{out}/images/devices_sm/xbox_series_x_16.png"),
        (32, f"{out}/images/devices_lg/xbox_series_x_32.png"),
    ]
    for s in (1024, 512, 300, 90, 70):
        jobs.append((s, f"{out}/icons/xbox_series_x_{s}.png"))
    jobs.sort(key=lambda j: -j[0])
    with ProcessPoolExecutor() as ex:
        for p in ex.map(job, jobs):
            print(p)


if __name__ == "__main__":
    main()
