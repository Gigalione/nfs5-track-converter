import collections
import glob
import heapq
import math
import os
import hashlib
import re
import struct

from nfs4 import frd, occluders, qfs, sky, source
from nfs5 import crp as crplib, fsh as fshlib, lsp as lsplib, meshbuild as mb, sim

Result = collections.namedtuple('Result', 'crp bank lsp')

ROAD_TEMPLATE = 55
GROUND_TEMPLATE = 57
SURFACES = {'grass': (0x0003, -1.0),
            'gravel': (0xc002, -1.0),
            'dirt': (0x0005, -3.25),
            'cobble': (0xc004, -3.25),
            'wood': (0xc007, -3.25),
            'snow': (0x0009, -1.0)}
DECOR_TEMPLATE = 66
RAY_TEMPLATE = 48
RAY_ID = 1000
RAY_ALPHA = 0x60
def _uv_method_ops(c):
    raw, n = c.raw, c.info >> 5
    for i in range(c.nmisc):
        e = 16 + 16 * n + 16 * i
        if raw[e + 2:e + 4] == b'MR':
            _idx, _ta, _tb, fl, _z, pos = struct.unpack_from('<HBBIII', raw, e)
            d = bytes(raw[e + pos:e + pos + (fl >> 8)])
            if d[:9] == b'UVAnimate':
                n_pass, n_ops, _nb = struct.unpack_from('<3I', d, 0x10)
                return [struct.unpack_from('<4I', d, 0x1c + 16 * n_pass + 16 * k) for k in range(n_ops)]
    return None

def _uvflow_template(donor_crp, crp):
    want = _uv_method_ops(crp)
    best = None
    if want is not None:
        for p in sorted(glob.glob(os.path.join(os.path.dirname(os.path.abspath(donor_crp)), '*.crp'))):
            try:
                c = crplib.load(p)
            except Exception:
                continue
            if _uv_method_ops(c) != want:
                continue
            raw, n = c.raw, c.info >> 5
            for i in range(c.nmisc):
                e = 16 + 16 * n + 16 * i
                if raw[e + 2:e + 4] == b'tm':
                    _idx, _ta, _tb, fl, _z, pos = struct.unpack_from('<HBBIII', raw, e)
                    r = bytes(raw[e + pos:e + pos + (fl >> 8)])
                    if r[0x10:0x19] == b'UVAnimate' and len(r) == 112 and (best is None or r[0x2c] > best[0x2c]):
                        best = r
    if best is None:
        raise RuntimeError('no stock track with a UVAnimate material matching this archive\'s render methods was found '
                           'next to %s - the stock GameData/Track folder must be complete' % donor_crp)
    return best

NFS4_SCROLL_SPEED = 9
ANIM_SCROLL = {0xF9: NFS4_SCROLL_SPEED}
UVFLOW_RP = (0x00010000, 6, 7, 8)
FENCE_RP = (0x00010000, 9, 0xA, 0xB)
TREE_RP = (0x00010000, 9, 0xA, 0xB)
PROP_RP = (0x02010000, 9, 0xA, 0xB)
SHADED_RP = (0x00020000, 9, 0xA, 0xB)
SEA_SPEED = 8
SEA_ID = 1003
SEA_MARGIN = 400.0
SEA_TILE = 32.0
SEA_DROP = 3.0
POOL_IDS = (0x59, 0x5a)

def _cluster(points, link):
    out = []
    for p in points:
        near = [c for c in out if any(math.dist(p, q) < link for q in c)]
        if not near:
            out.append([p])
            continue
        near[0].append(p)
        for c in near[1:]:
            near[0].extend(c)
            out.remove(c)
    return out
REFLECT_RADIUS = 30.0
REFLECT_ALPHA = 0.66
REFLECT_RGB = 0.55
APRON_LENGTH = 300.0
APRON_DROP = 6.0
APRON_TEXTURE = 77
OCC_ID = 1002
BARRIER_ID = 1001
BARRIER_BOTTOM, BARRIER_TOP = -0.5, 3.0
ALPHA_TEMPLATE = 100
FAKESORT_TEMPLATE = 101
MIDGROUND_FLAGS = 0x2611
CLEARANCE = 2.5
FENCE_LENGTH = 1.5
FENCE_ASPECT = 0.0
FENCE_HEIGHT_DRIVE = 6.0
FENCE_HEIGHT = 2.6
ROOF_HEIGHT = 1.5
XOBJ_GROUND_REACH = 4.0
LANE_LIFT = 0.03
LANE_ID = 1100
LANE_SLOTS = 10
LANE_STRIP = 0.49
LANE_WIDTH = 0.10
STEEP = 0.7
ROAD_HALF_WIDTH = 14.0
CONVERTED = ('floorx', 'occluder', 'rim')
SOLID_CLASSES = ('road', 'ground', 'snow', 'snowedge')
GAIN_SOLID_CLASSES = ('wall', 'fence', 'alpha', 'overhead')
MARK_CLASSES = GAIN_SOLID_CLASSES + ('uvflow',)
HIDDEN = ('floorx', 'barrier', 'rim')
LIGHT_DEFAULT = 'lmpy'
LIGHT_EFFECT = 100
LIGHT_FLARE = {'TUC': 'tuny'}
LIGHT_MAX_PER_ARTICLE = 8
LIGHT_SKIP_CLASSES = HIDDEN + ('ray', 'occluder')
FLOOR_WIDTH = 0.4
BARRIER_MIN = 9.0
SNOW_BRIGHTNESS = 165
BANK_LIMIT = 250
RIGID_POLYS = 8
POST_HEIGHT = 4.5
MAX_SMACKABLES = 110
SPRITE_HEIGHT = 2.5
SPRITE_MAX = 256
PROP_TAG_NAMES = (('BST', 'HYDR'), ('CRT', 'CRT1'), ('CON', 'CONE'), ('PHN', 'TRSH'), ('PHO', 'TRSH'),
                  ('TBL', 'TABL'))
PROP_DROP_NAMES = ('CRT',)
PROP_TAG_SIGN_NAMES = ('RARR', 'LFT', 'ARW', 'SGN')
PROP_TAG_MASS = ((30, 'CONE'), (125, 'SIGN'), (200, 'DIST'), (350, 'HYDR'), (700, 'PSTV'))
PROP_TAG_HEAVY = 'PILR'

def _prop_tag(xo, tex):
    names = {tex[q.texture_id].name.upper() for q in xo.polygons if q.texture_id in tex}
    for prefix, tag in PROP_TAG_NAMES:
        if any(n.startswith(prefix) for n in names):
            return tag
    if any(n.startswith(p) for n in names for p in PROP_TAG_SIGN_NAMES):
        return 'SIGN'
    he = xo.special[1]
    thin, tall = min(he), max(he)
    if thin <= 0.22 and tall >= 0.6 and thin <= 0.25 * tall:
        return 'SIGN'
    return next((tag for limit, tag in PROP_TAG_MASS if xo.special[0] <= limit), PROP_TAG_HEAVY)

def _ground_at(grid, x, z, y):
    best = None
    for dx in (-1, 0, 1):
        for dz in (-1, 0, 1):
            for pts in grid.get((int(x // 8) + dx, int(z // 8) + dz), ()):
                for a, b, c in [(pts[0], pts[1], pts[2])] + ([(pts[0], pts[2], pts[3])] if len(pts) > 3 else []):
                    v0x, v0z = c[0] - a[0], c[2] - a[2]
                    v1x, v1z = b[0] - a[0], b[2] - a[2]
                    v2x, v2z = x - a[0], z - a[2]
                    d00 = v0x * v0x + v0z * v0z
                    d01 = v0x * v1x + v0z * v1z
                    d11 = v1x * v1x + v1z * v1z
                    d20 = v2x * v0x + v2z * v0z
                    d21 = v2x * v1x + v2z * v1z
                    den = d00 * d11 - d01 * d01
                    if abs(den) < 1e-9:
                        continue
                    w2 = (d11 * d20 - d01 * d21) / den
                    w1 = (d00 * d21 - d01 * d20) / den
                    w0 = 1 - w2 - w1
                    if w0 < -1e-6 or w1 < -1e-6 or w2 < -1e-6:
                        continue
                    h = w0 * a[1] + w1 * b[1] + w2 * c[1]
                    if h <= y + 0.2 and (best is None or h > best):
                        best = h
    return best

DIST = {'road': 10000, 'lane': 10000, 'snow': 10000, 'snowedge': 10000, 'ground': 10000, 'wall': 10000, 'overhead': 10000,
        'alpha': 10000, 'fence': 10000, 'ray': 10000, 'uvflow': 10000, 'occluder': 10000, 'sea': 10000}
OCC_BOTTOM, OCC_TOP = -120.0, 260.0
START = (221.7, 1.2, 0.0)
HIDE_DY = -300.0
MAX_TRIS, MAX_VERTS, MAX_SPAN = 32, 32, 30.0

def corner_uvs(flags):
    uv = [(1.0, 1.0), (0.0, 1.0), (0.0, 0.0), (1.0, 0.0)]
    if flags & 0x04:
        uv = [(y, 1 - x) for x, y in uv]
    if flags & 0x08:
        uv = [(1 - x, y) for x, y in uv]
    else:
        uv = [(x, 1 - y) for x, y in uv]
    if flags & 0x20:
        uv = [(x, 1 - y) for x, y in uv]
    if flags & 0x10:
        uv = [(1 - x, y) for x, y in uv]
    return uv

SIGN_GAP = 0.05

def _stack_quads(plist, verts, tex):
    groups = {}
    for p in plist:
        if len(p.vertex) != 4:
            continue
        key = frozenset(tuple(round(c, 3) for c in verts[i]) for i in p.vertex)
        if len(key) == 4:
            groups.setdefault(key, []).append(p)
    if not any(len(v) > 1 for v in groups.values()):
        return plist
    drop = set()

    def cyclic(p):
        pts = [tuple(round(c, 3) for c in verts[i]) for i in p.vertex]
        i = pts.index(min(pts))
        return tuple(pts[(i + k) % 4] for k in range(4))

    for ps in groups.values():
        if len(ps) < 2:
            continue
        seen, uniq = set(), []
        for p in ps:
            k = (p.texture_id, cyclic(p))
            if k in seen:
                drop.add(id(p))
                continue
            seen.add(k)
            uniq.append(p)
        if len(uniq) < 2:
            continue

        def cover(q):
            e = tex.get(q.texture_id)
            return sum(1 for c in e.pixels if c[0] > 8) / len(e.pixels) if e else 1.0

        layers = sorted(uniq, key=lambda q: (-cover(q), uniq.index(q)))
        for p in ps:
            p.texflags |= 0x8000
        for i, q in enumerate(layers):
            if not i:
                continue
            v4 = [verts[j] for j in q.vertex]
            n = _cross([v4[1][k] - v4[0][k] for k in range(3)], [v4[2][k] - v4[0][k] for k in range(3)])
            ln = math.sqrt(sum(x * x for x in n))
            if ln < 1e-9:
                continue
            o = [-i * SIGN_GAP * x / ln for x in n]
            q.vertex = tuple(len(verts) + k for k in range(4))
            verts.extend(tuple(v4[k][m] + o[m] for m in range(3)) for k in range(4))
    return [p for p in plist if id(p) not in drop]

class Frame:

    def __init__(self, v0, scale=1.0, start=START, mirror=False):
        self.m = -1.0 if mirror else 1.0
        fx, fz = self.m * v0.forward[0], v0.forward[2]
        n = math.hypot(fx, fz)
        self.c, self.s = fz / n, -fx / n
        self.ref, self.scale, self.start = v0.ref, scale, start

    def vec(self, v):
        x, y, z = self.m * v[0], v[1], v[2]
        return (x * self.c + z * self.s, y, -x * self.s + z * self.c)

    def point(self, p):
        x, y, z = self.vec((p[0] - self.ref[0], p[1] - self.ref[1], p[2] - self.ref[2]))
        k = self.scale
        return (x * k + self.start[0], y * k + self.start[1], z * k + self.start[2])

    def unpoint(self, q):
        k = self.scale
        x, y, z = (q[0] - self.start[0]) / k, (q[1] - self.start[1]) / k, (q[2] - self.start[2]) / k
        vx, vz = x * self.c - z * self.s, x * self.s + z * self.c
        return (self.ref[0] + self.m * vx, self.ref[1] + y, self.ref[2] + vz)

class _Ray:

    def __init__(self, p):
        self.vertex, self.texflags, self.texture_id, self.anim = p.vertex, p.texflags, RAY_ID, p.anim

class _Flat:

    def __init__(self, tid, uv):
        self.vertex, self.texflags, self.texture_id, self.uv, self.anim = (0, 1, 2, 3), 0, tid, uv, 0

class _LaneQuad:

    def __init__(self, p, tid):
        self.vertex, self.texflags, self.texture_id, self.anim = p.vertex, p.texflags, tid, p.anim

def _lane_stub(e):
    return e is None or not e.pixels or e.width * e.height <= 4

def _lane_bitmaps(nfs4_dir, width=LANE_WIDTH):
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(nfs4_dir))), 'GAMEART', 'SFX.FSH')
    if not os.path.exists(path):
        return {}
    src = {t.name.lower(): t for t in qfs.load(path)}
    k = width / (5.0 / 16 * LANE_STRIP)
    side, rep = 64, 4
    out = {}
    for slot in range(LANE_SLOTS):
        e = src.get('lin%d' % slot)
        if e is None or not e.pixels:
            continue
        w, h = e.width, e.height
        a = [[e.pixels[y * w + x][0] for x in range(w)] for y in range(h)]
        col = [max(a[y][x] for y in range(h)) for x in range(w)]
        runs, x = [], 0
        while x < w:
            if not col[x]:
                x += 1
                continue
            x0 = x
            while x < w and col[x]:
                x += 1
            wt = [col[i] for i in range(x0, x)]
            tot = sum(wt)
            runs.append((sum((i + 0.5) * t for i, t in zip(range(x0, x), wt)) / tot, tot / 255.0 / 2 * k, x0, x))
        solid = [p for p in e.pixels if p[0] >= 128]
        rgb = tuple(sum(p[c] for p in solid) // len(solid) for c in (1, 2, 3)) if solid else (230, 230, 230)
        px = []
        for Y in range(h * rep):
            y = Y // rep
            for X in range(side):
                x0_, x1_ = X * w / side, (X + 1) * w / side
                alpha = 0.0
                for c, half, r0, r1 in runs:
                    cov = min(x1_, c + half) - max(x0_, c - half)
                    if cov > 0:
                        alpha = max(alpha, cov / (w / side) * max(a[y][i] for i in range(r0, r1)) / 255.0)
                px.append((min(255, int(round(alpha * 255))),) + rgb)
        out[slot] = qfs.Entry('qln%d' % slot, side, h * rep, px, '')
    return out

def _hash_tri(tri):
    cs = []
    for v in tri:
        q = []
        for k, c in ((0, -v[0]), (1, v[1]), (2, v[2])):
            f = struct.unpack('<f', struct.pack('<f', c))[0]
            q.append('%.3f' % (math.floor(f * 8 + 0.5) / 8))
        cs.append(','.join(q))
    h = 0x811C9DC5
    for ch in ';'.join(sorted(cs)).encode('ascii'):
        h = ((h ^ ch) * 0x01000193) & 0xFFFFFFFF
    return '%08x' % h

def _tri_hashes(pts, cls, frame):
    q = pts if cls in CONVERTED else [frame.point(v) for v in pts]
    if len(q) < 4:
        return (_hash_tri(q),)
    return _hash_tri((q[0], q[1], q[2])), _hash_tri((q[0], q[2], q[3]))

KEY_LEN = 16

def _tex_key(tid, e):
    b = bytearray(struct.pack('<HHH', tid & 0xFFFF, e.width, e.height))
    for px in e.pixels:
        b.extend(struct.pack('<4B', *[min(255, max(0, int(c))) for c in px[:4]]))
    return hashlib.sha256(bytes(b)).hexdigest()[:KEY_LEN]

def _fp_key(h):
    return hashlib.sha256(str(h).encode('ascii')).hexdigest()[:KEY_LEN]

def _is_key(w):
    return isinstance(w, str) and re.fullmatch('[0-9a-f]{%d}' % KEY_LEN, w)

def _listed(hs, listed):
    for h in hs:
        if h in listed or _fp_key(h) in listed:
            return True
    return False

def _resolve_cfg_keys(tex, drop_ids, surfaces, surface_asphalt, reflections, solids, tunnels, anim_scroll=(), anim_speed=None,
                      anim_flowkeep=()):
    tmap = {}
    for tid, e in tex.items():
        try:
            tmap.setdefault(_tex_key(tid, e), tid)
        except (TypeError, ValueError, struct.error):
            continue
    unknown = {}

    def tid_of(t):
        if not _is_key(t):
            return t
        if t in tmap:
            return tmap[t]
        return unknown.setdefault(t, -1 - len(unknown))

    def ids(seq):
        return tuple(tid_of(t) for t in seq)

    def dmap(m):
        return {tid_of(t): v for t, v in (m or {}).items()}

    def pieces(seq):
        out = []
        for ent in seq or ():
            if _is_key(ent[0]):
                out.append((tid_of(ent[0]),) + tuple(ent[1:]))
            else:
                out.append(ent)
        return tuple(out)

    return (ids(drop_ids), dmap(surfaces), ids(surface_asphalt), pieces(reflections), pieces(solids), pieces(tunnels),
            ids(anim_scroll), dmap(anim_speed), ids(anim_flowkeep))

def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

def _quad_normal(q):
    u1 = [q[1][k] - q[0][k] for k in range(3)]
    v1 = [q[2][k] - q[0][k] for k in range(3)]
    v2 = [q[3][k] - q[0][k] for k in range(3)]
    a, b = _cross(u1, v1), _cross(v1, v2)
    return tuple(a[k] + b[k] for k in range(3))

def _green(entry):
    px = [q for q in entry.pixels if len(q) == 4 and q[0] > 8] if entry.pixels else []
    return sum(1 for q in px if q[2] > q[1] + 18 and q[2] > q[3] + 18) / len(px) if px else 0.0

def tunnel_zones(polys, vroad, min_slices=3):
    cell, index = 16.0, collections.defaultdict(list)
    for _p, pts, cls, _road, _dy, _c in polys:
        if cls in ('overhead', 'wall', 'road', 'ground', 'snow', 'snowedge'):
            for gx in range(int(min(q[0] for q in pts) // cell), int(max(q[0] for q in pts) // cell) + 1):
                for gz in range(int(min(q[2] for q in pts) // cell), int(max(q[2] for q in pts) // cell) + 1):
                    index[(gx, gz)].append(pts)
    covered = []
    for v in vroad:
        x, y, z = v.ref[:3]
        hit = False
        for pts in index.get((int(x // cell), int(z // cell)), ()):
            for a, b, c in ((pts[0], pts[1], pts[2]), (pts[0], pts[2], pts[3])):
                d = (b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])
                if -1e-9 < d < 1e-9:
                    continue
                u = ((x - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (z - a[2])) / d
                w_ = ((b[0] - a[0]) * (z - a[2]) - (b[2] - a[2]) * (x - a[0])) / d
                if 0.0 <= u and 0.0 <= w_ and u + w_ <= 1.0 and 2.0 <= a[1] + u * (b[1] - a[1]) + w_ * (c[1] - a[1]) - y <= 30.0:
                    hit = True
                    break
            if hit:
                break
        covered.append(hit)
    zones, run = [], None
    for i, ok in enumerate(list(covered) + [False]):
        if ok:
            run = [i, i] if run is None else [run[0], i]
        elif run:
            if run[1] - run[0] + 1 >= min_slices:
                zones.append(tuple(run))
            run = None
    return zones

def tunnel_marks(polys, vroad, bridge=2):
    cell, index = 16.0, collections.defaultdict(list)
    for q in polys:
        pts = q[1]
        if getattr(q[0], '_tunnel', None) is None:
            continue
        for gx in range(int(min(v[0] for v in pts) // cell), int(max(v[0] for v in pts) // cell) + 1):
            for gz in range(int(min(v[2] for v in pts) // cell), int(max(v[2] for v in pts) // cell) + 1):
                index[(gx, gz)].append(pts)

    def span(pts, x, z, rx, rz):
        t_ = []
        for k in range(len(pts)):
            e, f = pts[k], pts[(k + 1) % len(pts)]
            ex, ez = f[0] - e[0], f[2] - e[2]
            det = ex * rz - ez * rx
            if abs(det) < 1e-9:
                continue
            if 0.0 <= (rx * (e[2] - z) - rz * (e[0] - x)) / det <= 1.0:
                t_.append(((e[0] - x) * -ez + ex * (e[2] - z)) / det)
        return (min(t_), max(t_)) if t_ else None

    covered, reach = [], []
    for v in vroad:
        x, y, z = v.ref[:3]
        rx, rz = v.right[0], v.right[2]
        n_ = math.hypot(rx, rz) or 1.0
        rx, rz = rx / n_, rz / n_
        gx, gz = int(x // cell), int(z // cell)
        hit, seed = False, None
        for pts in index.get((gx, gz), ()):
            for a, b, c in ((pts[0], pts[1], pts[2]), (pts[0], pts[2], pts[3])):
                d = (b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])
                if -1e-9 < d < 1e-9:
                    continue
                u = ((x - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (z - a[2])) / d
                w_ = ((b[0] - a[0]) * (z - a[2]) - (b[2] - a[2]) * (x - a[0])) / d
                if 0.0 <= u and 0.0 <= w_ and u + w_ <= 1.0 and 1.0 <= a[1] + u * (b[1] - a[1]) + w_ * (c[1] - a[1]) - y <= 60.0:
                    hit, seed = True, span(pts, x, z, rx, rz) or (0.0, 0.0)
                    break
            if hit:
                break
        if hit:
            roofs, flats = [], []
            for ix in (gx - 1, gx, gx + 1):
                for iz in (gz - 1, gz, gz + 1):
                    for pts in index.get((ix, iz), ()):
                        ys = [q[1] - y for q in pts]
                        s_ = span(pts, x, z, rx, rz)
                        if not s_:
                            continue
                        if max(ys) >= 1.5 and min(ys) >= -5.0 and sum(ys) / len(ys) <= 60.0:
                            roofs.append(s_)
                        elif max(ys) < 1.5 and min(ys) >= -2.0:
                            flats.append(s_)
            low, high, grown = seed[0], seed[1], True
            while grown:
                grown = False
                flo, fhi, more = low, high, True
                while more:
                    more = False
                    for a_, b_ in flats:
                        if a_ - 1.0 <= fhi and flo <= b_ + 1.0 and (a_ < flo or b_ > fhi):
                            flo, fhi, more = min(flo, a_), max(fhi, b_), True
                for a_, b_ in roofs:
                    if a_ - 1.0 <= fhi and flo <= b_ + 1.0 and (a_ < low or b_ > high):
                        low, high, grown = min(low, a_), max(high, b_), True
            seed = (low, high)
        covered.append(hit)
        reach.append(seed)
    n = len(covered)
    runs, run = [], None
    for i in range(n):
        if covered[i]:
            run = [i, i] if run is None else [run[0], i]
        elif run and i - run[1] - 1 > bridge:
            runs.append(run)
            run = None
    if run:
        runs.append(run)
    if len(runs) > 1 and runs[0][0] == 0 and runs[-1][1] == n - 1:
        runs = runs[1:-1] + [[runs[-1][0], n + runs[0][1]]]
    out = []
    for a, b in runs:
        r = [reach[i % n] or (0.0, 0.0) for i in range(a, b + 1)]
        w = sorted((hi - lo) / 2 for lo, hi in r if hi > lo)
        mid = [(lo + hi) / 2 for lo, hi in r]
        mid = [sorted(mid[max(0, k - 3):k + 4])[len(mid[max(0, k - 3):k + 4]) // 2] for k in range(len(mid))]
        out.append((a, b, max(3.0, min(9.0, w[len(w) // 2])) if w else 6.0, mid))
    return out

def _along(pts, seg, t):
    for a, b, d in zip(pts, pts[1:], seg):
        if t <= d:
            k = t / d if d else 0.0
            return tuple(a[c] + k * (b[c] - a[c]) for c in range(3))
        t -= d
    return pts[-1]

RUMBLE = 832

def tunnel_sound(zones, vroad, frame, patches=(287, 285), rumble=RUMBLE):
    out = []
    for zone in zones:
        n = len(vroad)
        pts = []
        for k, i in enumerate(range(zone[0], zone[1] + 1)):
            v = vroad[i % n]
            off = zone[3][k] if len(zone) > 3 else 0.0
            pts.append(frame.point((v.ref[0] + v.right[0] * off, v.ref[1], v.ref[2] + v.right[2] * off)))
        seg = [math.dist(a, b) for a, b in zip(pts, pts[1:])]
        length = sum(seg)
        spacing = 2.5 * (zone[2] if len(zone) > 2 and zone[2] else 6.0)
        count = max(1, round(length / spacing))
        middle = (_along(pts, seg, length / 2), length / 2)
        if count == 1:
            beads = [middle + (length / 2 + 0.75 * spacing, patches)]
        else:
            beads = [(_along(pts, seg, length * k / count), 0.0, 1.25 * length / count, patches[:1]) for k in range(count + 1)]
            beads.append(middle + (length / 2 + 25.0, patches[1:2]))
        for pos, inner, outer, use in beads:
            for patch in use:
                out.append('AUDIO_ELEMENT 4\r\n%.6f %.6f %.6f\r\n2 %d %.6f %.6f 0 0 0 0 0 -1 100 0\r\nTunnel Hum%d\r\n' % (
                    pos[0], pos[1] + 1.0 + 0.4 * patches.index(patch), pos[2], patch, outer, inner, patches.index(patch) + 1))
        if rumble:
            parts = max(1, math.ceil(length / 200.0))
            for k in range(parts):
                p_ = _along(pts, seg, length * (k + 0.5) / parts)
                inner = max(100.0, length / parts / 2)
                out.append('AUDIO_ELEMENT 4\r\n%.6f %.6f %.6f\r\n2 %d %.6f %.6f 32 56 0 0 0 -1 100 0\r\nTunnel Rumble\r\n' % (
                    p_[0], p_[1] + 2.0, p_[2], rumble, inner + 100.0, inner))
    return ''.join(out)

def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return tuple(x / n for x in v)

def road_slices(F, frame, nblocks, half_width=None, corridor=None, log=print, width_scale=1.0, zones=(), width_floor=0.0, avoid=None,
                grid_width=None, grid_back=12):
    pts = []
    for v in F['vroad'][:nblocks * 8]:
        up = _unit(frame.vec(v.normal))
        fwd = _unit(frame.vec(v.forward))
        right = _unit(_cross(up, fwd))
        wd = min(v.left_wall, v.right_wall, ROAD_HALF_WIDTH)
        if width_floor and wd < width_floor:
            wd = width_floor
        w = ((half_width if half_width is not None else wd) * width_scale) * frame.scale
        pts.append((frame.point(v.ref), up, fwd, right, (w, w, w, w)))
    for first, last, zw in zones:
        zw = zw * width_scale * frame.scale
        for i in range(max(first - 6, 0), min(last + 7, len(pts))):
            r = min(1.0, (i - (first - 6)) / 6.0, ((last + 6) - i) / 6.0)
            base = pts[i][4][0]
            w = base + (zw - base) * max(r, 0.0)
            c, u, f, rr, _ = pts[i]
            pts[i] = (c, u, f, rr, (w, w, w, w))
    if grid_width:
        n = len(pts)
        for i in range(n):
            j = i if i < n // 2 else i - n
            r = min(1.0, (j - (-(grid_back + 6) - 6)) / 6.0, ((14 + 6) - j) / 6.0)
            base = pts[i][4][0]
            w = base + (grid_width * frame.scale - base) * max(r, 0.0)
            pts[i] = pts[i][:4] + ((w, w, w, w),)
    if corridor:
        _dodge(pts, F['vroad'][:nblocks * 8], frame, corridor, log, zones=avoid)
    return pts

class _Corridor:

    SKIP = ('ray', 'lane', 'uvflow', 'sea', 'occluder')
    CELL = (4.0, 64.0)
    EPS = 0.15
    STEP = 0.25
    STEP_UP = 0.3
    CAMBER = 0.10
    BODY = 1.7
    STEEP = 0.82
    MIN_W = 1.5
    CLEAR = 2.0
    EDGE = 1.0
    FAR = 30.0
    AROUND = 4
    ZONE = 5.0
    OPEN = 16.0
    LOOK = 24
    BIG = 1e6

    def __init__(self, polys, frame, whitelist, asphalt=False, verge_ids=(), asphalt_slices=None, boxes=()):
        self.boxes = [tuple(b) for b in boxes if b[3] > b[0] and b[4] > b[1] and b[5] > b[2]]
        self.asphalt = asphalt
        self.asphalt_slices = asphalt_slices
        self.verge = set(verge_ids)
        self.grid, self.coarse = collections.defaultdict(list), collections.defaultdict(list)
        for p, pts, cls, _road, _dy, _c in polys:
            if cls in self.SKIP:
                continue
            solid = getattr(p, '_solid', None) is not None if whitelist else cls in SOLID_CLASSES
            q = pts if cls in CONVERTED else [frame.point(v) for v in pts]
            for k in range(1, len(q) - 1):
                a, b, c = q[0], q[k], q[k + 1]
                nx, ny, nz = _cross([b[j] - a[j] for j in range(3)], [c[j] - a[j] for j in range(3)])
                rec = (solid, abs(ny) >= self.STEEP * math.sqrt(nx * nx + ny * ny + nz * nz),
                       cls == 'road' and p.texture_id not in self.verge, a, b, c)
                x0, x1 = min(a[0], b[0], c[0]) - self.EPS, max(a[0], b[0], c[0]) + self.EPS
                z0, z1 = min(a[2], b[2], c[2]) - self.EPS, max(a[2], b[2], c[2]) + self.EPS
                cell = self.CELL[1] if max(x1 - x0, z1 - z0) > 4 * self.CELL[0] else self.CELL[0]
                grid = self.coarse if cell == self.CELL[1] else self.grid
                for gx in range(int(math.floor(x0 / cell)), int(math.floor(x1 / cell)) + 1):
                    for gz in range(int(math.floor(z0 / cell)), int(math.floor(z1 / cell)) + 1):
                        grid[(gx, gz)].append(rec)

    def _on_road(self, px, pz, cy):
        faces = []
        for _solid, _flat, is_road, a, b, c in (self.grid.get((int(px // self.CELL[0]), int(pz // self.CELL[0])), [])
                                                + self.coarse.get((int(px // self.CELL[1]), int(pz // self.CELL[1])), [])):
            d = (b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])
            if abs(d) < 1e-9:
                continue
            u = ((px - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (pz - a[2])) / d
            v = ((b[0] - a[0]) * (pz - a[2]) - (b[2] - a[2]) * (px - a[0])) / d
            if u >= 0.0 and v >= 0.0 and u + v <= 1.0 and abs(a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1]) - cy) <= 1.6:
                faces.append((a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1]), is_road))
        if not faces:
            return False
        top = max(h for h, _r in faces)
        return all(r for h, r in faces if h >= top - 0.05)

    def _clear(self, px, pz, cy, lat):
        e = self.EPS * self.EPS
        spans = []
        for solid, flat, asphalt, a, b, c in (self.grid.get((int(px // self.CELL[0]), int(pz // self.CELL[0])), [])
                                              + self.coarse.get((int(px // self.CELL[1]), int(pz // self.CELL[1])), [])):
            d = (b[0] - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (b[2] - a[2])
            lo = hi = None
            if d > 1e-9 or d < -1e-9:
                u = ((px - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (pz - a[2])) / d
                v = ((b[0] - a[0]) * (pz - a[2]) - (b[2] - a[2]) * (px - a[0])) / d
                if u >= 0.0 and v >= 0.0 and u + v <= 1.0:
                    lo = hi = a[1] + u * (b[1] - a[1]) + v * (c[1] - a[1])
            if lo is None:
                for p_, q_ in ((a, b), (b, c), (c, a)):
                    vx, vz = q_[0] - p_[0], q_[2] - p_[2]
                    ll = vx * vx + vz * vz
                    if ll < 1e-12:
                        ys = (p_[1], q_[1]) if (px - p_[0]) ** 2 + (pz - p_[2]) ** 2 <= e else ()
                    else:
                        t_ = min(max(((px - p_[0]) * vx + (pz - p_[2]) * vz) / ll, 0.0), 1.0)
                        ys = ((p_[1] + (q_[1] - p_[1]) * t_,)
                              if (px - (p_[0] + vx * t_)) ** 2 + (pz - (p_[2] + vz * t_)) ** 2 <= e else ())
                    for y in ys:
                        lo = y if lo is None else min(lo, y)
                        hi = y if hi is None else max(hi, y)
            if lo is not None:
                spans.append((solid, flat, lo, hi))
        ground = None
        for solid, flat, lo, hi in spans:
            if solid and flat and lo >= cy - 3.0 and hi <= cy + self.STEP_UP + self.CAMBER * lat and (ground is None or hi > ground):
                ground = hi
        if ground is None:
            return False
        e = self.EPS
        for x0, y0, z0, x1, y1, z1 in self.boxes:
            if x0 - e <= px <= x1 + e and z0 - e <= pz <= z1 + e and y1 > ground + self.STEP_UP and y0 < ground + self.BODY:
                return False
        return not any(hi > ground + self.STEP_UP and lo < ground + self.BODY for _s, _f, lo, hi in spans)

    def gap(self, i, centre, right, cy, near, far):
        road = self.asphalt and (self.asphalt_slices is None or i < self.asphalt_slices)
        def flags(half):
            n = int(round(2 * half / self.STEP)) + 1
            return [self._clear(centre[0] + right[0] * (k - n // 2) * self.STEP,
                                centre[2] + right[2] * (k - n // 2) * self.STEP, cy, abs((k - n // 2) * self.STEP))
                    and (not road or self._on_road(centre[0] + right[0] * (k - n // 2) * self.STEP,
                                                   centre[2] + right[2] * (k - n // 2) * self.STEP, cy))
                    for k in range(n)]

        f = flags(near)
        if all(f):
            return None
        f = flags(far)
        mid, runs, run = len(f) // 2, [], []
        for k, ok in enumerate(f):
            if ok:
                run.append(k)
            elif run:
                runs.append(run)
                run = []
        if run:
            runs.append(run)
        if not runs:
            return ()
        here = next((r for r in runs if r[0] <= mid <= r[-1]), None)
        line_ok = here is not None
        if here is None:
            left = [r for r in runs if r[-1] < mid]
            right_ = [r for r in runs if r[0] > mid]
            dl = mid - left[-1][-1] if left else self.BIG
            dr = right_[0][0] - mid if right_ else self.BIG
            wider = not right_ or (left and left[-1][-1] - left[-1][0] >= right_[0][-1] - right_[0][0])
            here = left[-1] if dl < dr or (dl == dr and wider) else right_[0]
        lo = -self.BIG if here[0] == 0 else (here[0] - mid) * self.STEP - self.STEP / 2
        hi = self.BIG if here[-1] == len(f) - 1 else (here[-1] - mid) * self.STEP + self.STEP / 2
        return (lo, hi, line_ok)

def _penta(e, c, d, a1, a2, b):
    n = len(d)
    piv, u1, u2, r = [0.0] * n, [0.0] * n, [0.0] * n, list(b)
    for i in range(n):
        m0, m1, m2, m3, m4 = e[i], c[i], d[i], a1[i], a2[i]
        if m0:
            f = m0 / piv[i - 2]
            m1 -= f * u1[i - 2]
            m2 -= f * u2[i - 2]
            r[i] -= f * r[i - 2]
        if m1:
            f = m1 / piv[i - 1]
            m2 -= f * u1[i - 1]
            m3 -= f * u2[i - 1]
            r[i] -= f * r[i - 1]
        piv[i], u1[i], u2[i] = m2, m3, m4
    x = [0.0] * n
    for i in range(n - 1, -1, -1):
        v = r[i]
        if i + 1 < n:
            v -= u1[i] * x[i + 1]
        if i + 2 < n:
            v -= u2[i] * x[i + 2]
        x[i] = v / piv[i]
    return x

def _smooth_line(lo, hi, target, weight):
    n = len(target)
    lo, hi, target, weight = lo * 3, hi * 3, target * 3, weight * 3
    N = 3 * n
    held = [0] * N
    line = [min(max(t, l), h) for t, l, h in zip(target, lo, hi)]
    for _ in range(400):
        e, c, a1, a2 = [1.0] * N, [-4.0] * N, [-4.0] * N, [1.0] * N
        d = [6.0 + w for w in weight]
        r = [w * t for w, t in zip(weight, target)]
        e[0] = e[1] = c[0] = 0.0
        a1[N - 1] = a2[N - 1] = a2[N - 2] = 0.0
        for j in range(N):
            if held[j]:
                v = lo[j] if held[j] < 0 else hi[j]
                e[j] = c[j] = a1[j] = a2[j] = 0.0
                d[j], r[j] = 1.0, v
                if j >= 2 and not held[j - 2]:
                    a2[j - 2] = 0.0
                    r[j - 2] -= v
                if j >= 1 and not held[j - 1]:
                    a1[j - 1] = 0.0
                    r[j - 1] += 4.0 * v
                if j + 1 < N and not held[j + 1]:
                    c[j + 1] = 0.0
                    r[j + 1] += 4.0 * v
                if j + 2 < N and not held[j + 2]:
                    e[j + 2] = 0.0
                    r[j + 2] -= v
        y = _penta(e, c, d, a1, a2, r)
        changed = False
        for i in range(n):
            j = i + n
            grad = y[j - 2] - 4.0 * y[j - 1] + 6.0 * y[j] - 4.0 * y[j + 1] + y[j + 2] + weight[j] * (y[j] - target[j])
            h = held[j]
            if h == 0 and (y[j] < lo[j] - 1e-9 or y[j] > hi[j] + 1e-9):
                held[j] = -1 if y[j] < lo[j] else 1
                changed = True
            elif (h < 0 and grad < 0.0) or (h > 0 and grad > 0.0):
                held[j] = 0
                changed = True
        if not changed:
            break
    line = y[n:2 * n]
    return [min(max(v, lo[i + n]), hi[i + n]) for i, v in enumerate(line)]

def _dodge(pts, vroad, frame, corridor, log, zones=None):
    n, C = len(pts), corridor

    def scan(i, near):
        centre, _up, _fwd, right, _widths = pts[i]
        v = vroad[i]
        far = max(near, C.STEP * round(min(max(v.left_wall, v.right_wall) * frame.scale, C.FAR) / C.STEP))
        return C.gap(i, centre, right, centre[1], near, far)

    def span(i, shift):
        return C.STEP * math.ceil((abs(shift) + pts[i][4][0] + C.CLEAR) / C.STEP)

    gaps = [scan(i, span(i, 0.0)) for i in range(n)]
    hit = [i for i, g in enumerate(gaps) if g]
    blind = sum(1 for g in gaps if g == ())
    if blind:
        log('sim_avoid: %d slices have no clear ground anywhere near the line (left as they are)' % blind)
    if not hit:
        log('sim_avoid: nothing in the AI line\'s way')
        return
    if zones:
        gaps = [g if any(a <= i <= b for a, b in zones) else False for i, g in enumerate(gaps)]
        hit = [i for i, g in enumerate(gaps) if g]
        if not hit:
            log('sim_avoid: no obstacle on slices %s' % (zones,))
            return
    blocked = sum(1 for g in gaps if g and g != () and not g[2])
    if blocked > n // 2:
        log('sim_avoid: the line itself is inside solid on %d of %d slices - the solid set looks wrong, dodge disabled' % (blocked, n))
        return

    def fit():
        lo, hi, aim, weight, zone = [], [], [], [], [False] * n
        for i in range(n):
            a, z = -C.BIG, C.BIG
            for j in range(i - C.AROUND, i + C.AROUND + 1):
                g = gaps[j % n]
                if g:
                    a, z = max(a, g[0]), min(z, g[1])
            if a == -C.BIG and z == C.BIG:
                zone[i] = False
                lo.append(-C.FAR)
                hi.append(C.FAR)
                aim.append(0.0)
                weight.append(C.OPEN ** -4)
                if zones and not any(gaps[(i + k) % n] for k in range(-C.LOOK, C.LOOK + 1)):
                    lo[-1] = hi[-1] = 0.0
                continue
            zone[i] = True
            a, z = max(a, -C.FAR), min(z, C.FAR)
            box = (a + C.MIN_W + C.EDGE, z - C.MIN_W - C.EDGE)
            if box[0] > box[1]:
                box = ((a + z) / 2,) * 2
            lo.append(box[0])
            hi.append(box[1])
            w = pts[i][4][0]
            p, q = a + w + C.CLEAR, z - w - C.CLEAR
            aim.append(min(max(0.0, p), q) if p <= q else (a + z) / 2)
            weight.append(C.ZONE ** -4)
        lead_w = (0.6 * C.ZONE) ** -4
        for i in range(n):
            if zone[i]:
                continue
            j, k = i, 0
            while not zone[j] and k <= C.LOOK:
                j = (j + 1) % n
                k += 1
            fwd = (k, j) if zone[j] and k <= C.LOOK else None
            j, k = i, 0
            while not zone[j] and k <= C.LOOK:
                j = (j - 1) % n
                k += 1
            back = (k, j) if zone[j] and k <= C.LOOK else None
            if back and (not fwd or back[0] <= fwd[0]):
                aim[i], weight[i] = aim[back[1]], lead_w
            elif fwd:
                aim[i], weight[i] = aim[fwd[1]], lead_w
        return _smooth_line(lo, hi, aim, weight)

    line = fit()
    for _ in range(6):
        moved = False
        for i in range(n):
            if gaps[i] is None and span(i, line[i]) > span(i, 0.0):
                g = scan(i, span(i, line[i]))
                if g:
                    gaps[i] = g
                    moved = True
        if not moved:
            break
        line = fit()
    width = []
    for i, g in enumerate(gaps):
        w = pts[i][4][0]
        if g:
            lo, hi = g[0], g[1]
            w = min(w, C.BIG if lo <= -C.BIG else line[i] - lo - C.EDGE, C.BIG if hi >= C.BIG else hi - line[i] - C.EDGE)
        width.append(max(w, C.MIN_W))
    width = [min(width[(i + k) % n] for k in range(-2, 3)) for i in range(n)]
    moved = sum(1 for i in range(n) if abs(line[i]) > 0.25)
    log('sim_avoid: %d of %d slices moved off their obstacles, %d narrowed' % (
        moved, n, sum(1 for i in range(n) if width[i] < pts[i][4][0] - 0.05)))
    for i in range(n):
        centre, up, fwd, right, _w = pts[i]
        c = (centre[0] + right[0] * line[i], centre[1], centre[2] + right[2] * line[i])
        pts[i] = (c, up, fwd, right, (width[i],) * 4)

def _fix_orientation_flags(F):
    import collections

    def lies(b, p):
        q = [b.vertices[i] for i in p.vertex]
        e = ([q[1][k] - q[0][k] for k in range(3)], [q[2][k] - q[1][k] for k in range(3)])
        return tuple(abs(v[1]) > math.hypot(v[0], v[2]) for v in e)

    cnt = collections.defaultdict(collections.Counter)
    for b in F['blocks']:
        for ch in b.chunks:
            for p in ch:
                if not p.texflags & 0x8000:
                    cnt[p.texture][p.texflags & 0x04] += 1
    dom = {t: c[4] for t, c in cnt.items() if c[4] >= 20 and c[4] >= 0.9 * (c[0] + c[4])}
    ori = collections.defaultdict(collections.Counter)
    shape = collections.defaultdict(collections.Counter)
    if dom:
        for b in F['blocks']:
            for ch in b.chunks:
                for p in ch:
                    if p.texture in dom and p.texflags & 0x04:
                        ori[p.texture][p.texflags & 0x3C] += 1
                        shape[p.texture][lies(b, p)] += 1
    n = 0
    for b in F['blocks']:
        for ch in b.chunks:
            for p in ch:
                if p.texture in dom and not p.texflags & 0x3C:
                    if lies(b, p) != shape[p.texture].most_common(1)[0][0]:
                        continue
                    p.texflags = (p.texflags & ~0x3C) | ori[p.texture].most_common(1)[0][0]
                    n += 1
    return n

def _fix_reversed_quads(F):
    import collections

    def tier(b, p):
        q = [b.vertices[i] for i in p.vertex]
        dy = max(v[1] for v in q) - min(v[1] for v in q)
        hz = max(max(v[0] for v in q) - min(v[0] for v in q), max(v[2] for v in q) - min(v[2] for v in q))
        return 2 if dy > 1.5 * hz else 1 if dy > max(2.0, 0.5 * hz) else 0

    def climbs(b, p):
        q = [b.vertices[i] for i in p.vertex]
        a, b_ = q[1][1] - q[0][1], q[2][1] - q[1][1]
        return (a if abs(a) >= abs(b_) else b_) > 0

    LIMIT = {2: (20, 0.10), 1: (40, 0.03)}
    cnt = collections.defaultdict(collections.Counter)
    for b in F['blocks']:
        for ch in b.chunks:
            for p in ch:
                if len(p.vertex) == 4 and tier(b, p):
                    cnt[(p.texture_id, p.texflags & 0x3C, tier(b, p))][climbs(b, p)] += 1
    odd = {k: c.most_common(1)[0][0] for k, c in cnt.items()
           if sum(c.values()) >= LIMIT[k[2]][0] and 0 < min(c[0], c[1]) <= LIMIT[k[2]][1] * sum(c.values())}
    n = 0
    for b in F['blocks']:
        for ch in b.chunks:
            for p in ch:
                if len(p.vertex) == 4 and tier(b, p):
                    k = (p.texture_id, p.texflags & 0x3C, tier(b, p))
                    if k in odd and climbs(b, p) != odd[k]:
                        uv = corner_uvs(p.texflags)
                        p.uv = uv[2:] + uv[:2]
                        n += 1
    return n

def convert(nfs4_dir, donor_crp, donor_fsh, name, nblocks=6, lateral=500.0, scale=1.0,
            hide_donor=True, replace_sim=True, skip_classes=(), strip_donor=False, invisible='skip', rays='blend',
            apron=False, start=START, ray_template=RAY_TEMPLATE, drop_ids=(), barriers=False,
            alpha_template=ALPHA_TEMPLATE, alpha_flags=None, log=print, trace=None, floors='sink', skip_prefixes=('HZ',), mirror=False, fence_flags=0x20, fence_strips=True, snow_template=None, rigid=True, prop_tags=None, anim_drop=(), ground_lift=(), sim_width_floor=0.0, sim_width=None, sim_width_scale=1.0, sim_width_zones=(), sim_avoid=False, sim_asphalt=False, sim_asphalt_slices=None, dist_scale=1.0, dist_far=(), edge_walls=False, ground_flags=0x20, wall_margin=0.5, wall_mode='fence', vroad_extra=4.0, overrides=None, occlude=False, occluder_alpha=0x30, occluder_color=(160, 165, 175), drive=False, drive_margin=20.0, drive_rise=None, drive_roof=3.5, drive_steep=0.35, drive_reach=30.0, wall_textures=(), billboard_textures=(), reflections=(), solids=(), reach=True, global_objects=True, animate=True, anim_scale=1.0, composite_additive=False, sea=None, sea_art=None, overhead_static=False, lanes=True, lane_width=LANE_WIDTH, fence_template=None, sea_raise=(), surfaces=None, surface_asphalt=(), lights=True, special_objects=False, alpha_two_sided=True, alpha_cutout=False, tunnels=(), sprite_cross=False, alpha_upsample=1, filter_templates=True,
             prop_lift=True, vis_segments=(), sim_boxes=(), anim_scroll=(), anim_speed=None, anim_flowkeep=(), sprite_textures=None,
             grid_width=None):
    F = frd.parse(open(source.path(nfs4_dir, 'TR.FRD'), 'rb').read())
    n_ori = _fix_orientation_flags(F)
    if n_ori:
        log('orientation flags: %d polygons without any take their texture\'s commonest ones' % n_ori)
    n_rev = _fix_reversed_quads(F)
    if n_rev:
        log('wound backwards: %d quads wound backwards take their texture two corners round (their texture\'s other quads all climb the other way)' % n_rev)
    tex = qfs.by_id(qfs.load(source.path(nfs4_dir, 'TR0.QFS')))
    drop_ids, surfaces, surface_asphalt, reflections, solids, tunnels, anim_scroll, anim_speed, anim_flowkeep = _resolve_cfg_keys(
        tex, drop_ids, surfaces, surface_asphalt, reflections, solids, tunnels, anim_scroll, anim_speed, anim_flowkeep)
    if composite_additive:
        earth = sky.parse_earth(source.path(nfs4_dir, 'TR.INI'))[0]
        if earth:
            for tid, t in list(tex.items()):
                if t.text == '<additive>' and t.pixels:
                    tex[tid] = qfs.Entry(t.name, t.width, t.height,
                                        [(a, min(255, earth[0] + r_), min(255, earth[1] + g), min(255, earth[2] + b_))
                                         for a, r_, g, b_ in t.pixels], t.text)
    tex[RAY_ID] = qfs.Entry('ray0', 4, 4, [(255, 255, 255, 255)] * 16, '')
    lane_bit = _lane_bitmaps(nfs4_dir, lane_width) if lanes else {}
    for slot, e in lane_bit.items():
        tex[LANE_ID + slot] = e
    tex[BARRIER_ID] = qfs.Entry('bar0', 1, 1, [(0, 0, 0, 0)], '')
    tex[OCC_ID] = qfs.Entry('occ0', 4, 4, [(255, 255, 255, 255)] * 16, '')
    frame = Frame(F['vroad'][0], scale, start, mirror)
    crp = crplib.load(donor_crp)
    bank = fshlib.Fsh.load(donor_fsh)
    anim_tags = set()
    if strip_donor:
        ap = os.path.join(os.path.dirname(donor_crp), 'animdefs.txt')
        if os.path.exists(ap):
            for line in open(ap, errors='replace'):
                s = line.strip()
                if s.startswith('tag='):
                    anim_tags.add(s[4:].strip().rstrip(';').strip())
        tmpl = [a for a in crp.articles
                if struct.unpack_from('<I', a.parts_of(b'esaB')[0].data, 0)[0] & 0x8000
                and (not anim_tags or not filter_templates
                     or bytes(a.parts_of(b'esaB')[0].data[0x44:0x48]).decode('latin1', 'replace') in anim_tags)]
        crp = crplib.strip_articles(crp)
        if tmpl:
            crp = crplib.add_articles(crp, [crplib.copy_article_translated(a, 0.0, 0.0, 0.0) for a in tmpl])
    elif hide_donor:
        for a in crp.articles:
            crplib.translate_in_place(a, 0.0, HIDE_DY, 0.0)
    sea_name = None
    if sea is not None:
        art = None
        if sea_art:
            try:
                sb = fshlib.Fsh.load(sea_art)
                art = next((e for e in sb.entries if e[0] in (b'wtr3', b'wtr4')), None)
            except OSError:
                pass
        if art is not None:
            blob = bytearray(art[1])
            if blob[0] == 0x7D:
                w_, h_, off_ = struct.unpack_from('<H', blob, 4)[0], struct.unpack_from('<H', blob, 6)[0], 16
                for _ in range((blob[15] >> 4) + 1):
                    for i in range(off_ + 3, off_ + w_ * h_ * 4, 4):
                        blob[i] = 255
                    off_ += w_ * h_ * 4
                    w_, h_ = max(w_ // 2, 1), max(h_ // 2, 1)
            art = (art[0], bytes(blob))
            sea_name = art[0].decode('latin1')
            if art[0] not in bank.names():
                bank.entries.append(art)
            tex[SEA_ID] = qfs.Entry(sea_name, 4, 4, [(255, 255, 255, 255)] * 16, '')
        else:
            wt_ = tex.get(sea)
            earth_ = sky.parse_earth(source.path(nfs4_dir, 'TR.INI'))[0] if wt_ is not None and wt_.pixels else None
            if wt_ is not None and wt_.pixels and earth_:
                tex[SEA_ID] = qfs.Entry('sea0', wt_.width, wt_.height,
                                        [(255, min(255, earth_[0] + p[1]), min(255, earth_[1] + p[2]), min(255, earth_[2] + p[3]))
                                         for p in wt_.pixels], '')
    mm = crplib.misc_entries(crp)
    tpl = {}
    for cls, idx in (('road', ROAD_TEMPLATE), ('ground', GROUND_TEMPLATE), ('overhead', DECOR_TEMPLATE),
                     ('wall', DECOR_TEMPLATE), ('lane', ALPHA_TEMPLATE), ('ray', ray_template), ('barrier', ALPHA_TEMPLATE),
                     ('fence', ALPHA_TEMPLATE), ('alpha', ALPHA_TEMPLATE if alpha_cutout else FAKESORT_TEMPLATE),
                     ('floorx', GROUND_TEMPLATE), ('occluder', RAY_TEMPLATE), ('rim', GROUND_TEMPLATE)):
        e = mm[bytes([idx]) + b'\x00tm'][0]
        tpl[cls] = bytes(crp.raw[e['data']:e['data'] + e['length']])
    if snow_template:
        tpl['snow'] = snow_template
        tpl['snowedge'] = struct.pack('<I', ground_flags) + snow_template[4:]
    if drive:
        tpl['ground'] = struct.pack('<I', ground_flags) + tpl['ground'][4:]
        tpl['rim'] = tpl['ground']
        barriers, floors, fence_strips = False, None, False
    if edge_walls:
        tpl['ground'] = struct.pack('<I', ground_flags) + tpl['ground'][4:]
        tpl['rim'] = tpl['ground']
        barriers, floors, fence_strips = False, None, False
    if fence_template:
        tpl['fence'] = fence_template
    tpl['fence'] = struct.pack('<I', fence_flags) + tpl['fence'][4:]
    tpl['uvflow'] = _uvflow_template(donor_crp, crp)
    tpl['sea'] = tpl['uvflow']

    CHUNKS = tuple(c for c in (4, 5, 6, 7, 8, 9, 10) if lanes or c != 6)
    polys = []
    rigid_objs = []
    seen = set()
    cand, fence_at = [], []
    flow_polys = []
    anim_word = {}
    reach_cand = {}
    rigid_raw = []
    reach_ramp = {}
    reach_roof = {}
    barriers_2d = []
    data_ground = {}
    if rigid:
        for b_ in F['blocks']:
            V_ = b_.vertices
            for chunk_ in b_.chunks:
                for p_ in chunk_:
                    q_ = [tuple(V_[i][k] for k in range(3)) for i in p_.vertex]
                    if len(q_) < 3:
                        continue
                    cells_ = {(int(v[0] // 8), int(v[2] // 8)) for v in q_}
                    for cell_ in {(cx_, cz_) for cx_ in range(min(c[0] for c in cells_), max(c[0] for c in cells_) + 1)
                                  for cz_ in range(min(c[1] for c in cells_), max(c[1] for c in cells_) + 1)}:
                        data_ground.setdefault(cell_, []).append(q_)
    glob_at = collections.defaultdict(list)
    if global_objects:
        for lst in F['globals']:
            for x in lst:
                if (x.type in (1, 2) or (special_objects and x.type == 6)) and x.vertices:
                    cx_ = sum(q[0] for q in x.vertices) / len(x.vertices) + x.pt[0]
                    cz_ = sum(q[2] for q in x.vertices) / len(x.vertices) + x.pt[2]
                    k_ = min(range(len(F['vroad'])), key=lambda n: (F['vroad'][n].ref[0] - cx_) ** 2 + (F['vroad'][n].ref[2] - cz_) ** 2)
                    x.is_global = True
                    glob_at[min(k_ // 8, nblocks - 1)].append(x)
    refl_map = {}
    refl_fp = {}
    if reflections:
        for ent in reflections:
            tid, x, y, z, grp = ent[:5]
            if len(ent) > 7 and ent[7]:
                refl_fp.setdefault(tid, []).append((grp, ent[7]))
                continue
            hs = (ent[5] / 2 + 5.0, ent[6] / 2 + 5.0) if len(ent) > 6 else None
            refl_map.setdefault(tid, []).append((x, z, grp, hs))
    refl_by_group = collections.defaultdict(list)
    GEN_SOLID = '__gen__'
    solid_map = {}
    if solids:
        for ent in solids:
            tid, x, y, z, grp = ent[:5]
            if len(ent) > 7 and ent[7]:
                continue
            hs = (ent[5] / 2 + 1.0, ent[6] / 2 + 1.0) if len(ent) > 6 else None
            solid_map.setdefault(tid, []).append((x, z, grp, hs))
    solid_hash = set()
    solid_tex = set()
    for ent in solids:
        if len(ent) > 7:
            solid_hash.update(ent[7])
            solid_tex.add(ent[0])
    tunnel_hash = set()
    tunnel_tex = set()
    for ent in tunnels:
        if len(ent) > 7 and ent[7]:
            tunnel_hash.update(ent[7])
            tunnel_tex.add(ent[0])

    def pick_piece(tl, cx_, cz_):
        best = None
        for fx, fz, grp, hs in tl:
            d = (fx - cx_) ** 2 + (fz - cz_) ** 2
            if hs is None or (abs(fx - cx_) <= hs[0] and abs(fz - cz_) <= hs[1]):
                if best is None or d < best[0]:
                    best = (d, grp)
        return best[1] if best is not None else None
    light_jobs = []
    for bi, b in enumerate(F['blocks'][:nblocks]):
        v = F['vroad'][min(bi * 8 + 4, len(F['vroad']) - 1)]
        road = frame.point(v.ref)
        sources = [(ci, b.vertices, b.chunks[ci], (0, 0, 0), b.shading, None) for ci in CHUNKS]
        for lst in b.xobjs:
            for x in lst:
                if x.type == 3 and animate:
                    continue
                sources.append(('x', x.vertices, x.polygons, x.pt, x.shading, x))
        for x in glob_at.get(bi, ()):
            sources.append(('x', x.vertices, x.polygons, x.pt, x.shading, x))
        for si, (ci, verts_, plist_, off_, shading_, xo_) in enumerate(sources):
            sources[si] = (ci, verts_, _stack_quads(plist_, verts_, tex), off_, shading_, xo_)
        for L in b.lights:
            best = (1e18, None)
            for ci, verts, plist, off, shading, xo in sources:
                for p in plist:
                    for vi in p.vertex:
                        if vi < len(verts):
                            vx, vy, vz = verts[vi]
                            d = ((vx + off[0] - L.pt[0]) ** 2 + (vy + off[1] - L.pt[1]) ** 2 +
                                 (vz + off[2] - L.pt[2]) ** 2)
                            if d < best[0]:
                                best = (d, p)
            if L.type < LIGHT_EFFECT:
                light_jobs.append((L, best[1]))
        twins = collections.Counter(
            frozenset(tuple(round(verts_[i][k] + off_[k], 3) for k in range(3)) for i in p.vertex)
            for _c, verts_, plist_, off_, _s, _x in sources for p in plist_)
        for ci, verts, plist, off, shading, xo in sources:
            for p in plist:
                p.chunk = ci
                p.one_sided = twins[frozenset(tuple(round(verts[i][k] + off[k], 3) for k in range(3))
                                              for i in p.vertex)] > 1
            if rigid and xo is not None and xo.type == 6 and xo.special:
                ent = []
                for p in plist:
                    if (p.texture_id not in tex or p.texture_id in drop_ids
                            or tex[p.texture_id].name.upper().startswith(PROP_DROP_NAMES)):
                        continue
                    loc = [frame.vec(verts[i]) for i in p.vertex]
                    loc = [(a * scale, b_ * scale, c_ * scale) for a, b_, c_ in loc] if scale != 1.0 else loc
                    a_ = [px[0] for px in tex[p.texture_id].pixels]
                    ent.append((p, loc, 'alpha' if min(a_) < 255 else 'overhead',
                                [shading[i] if i < len(shading) else 0xFFFFFFFF for i in p.vertex]))
                if ent:
                    base_ = min(xo.vertices[i][1] for p_ in plist for i in p_.vertex) + off[1]
                    dgap_ = _ground_at(data_ground, off[0], off[2], base_)
                    dgap_ = None if dgap_ is None else base_ - dgap_
                    rigid_objs.append((frame.point(off), ent, _prop_tag(xo, tex), dgap_))
                continue
            if (rigid and xo is not None and xo.type == 4 and len(plist) <= RIGID_POLYS
                    and not any(p.texture_id in wall_textures or p.texture_id in drop_ids for p in plist)):
                lat0 = (off[0] - v.ref[0]) * v.right[0] + (off[2] - v.ref[2]) * v.right[2]
                if abs(lat0) <= lateral:
                    ent = []
                    for p in plist:
                        if (p.texture_id not in tex or p.texture_id in drop_ids
                                or tex[p.texture_id].name.upper().startswith(skip_prefixes)):
                            continue
                        loc = [frame.vec(verts[i]) for i in p.vertex]
                        rigid_raw.append((p.texture_id, [tuple(verts[i][k] + off[k] for k in range(3)) for i in p.vertex]))
                        loc = [(a * scale, b_ * scale, c_ * scale) for a, b_, c_ in loc] if scale != 1.0 else loc
                        a_ = [px[0] for px in tex[p.texture_id].pixels]
                        ent.append((p, loc, 'alpha' if min(a_) < 255 else 'overhead',
                                    [shading[i] if i < len(shading) else 0xFFFFFFFF for i in p.vertex]))
                    if ent:
                        base_ = min(verts[i][1] for p_ in plist for i in p_.vertex) + off[1]
                        dgap_ = _ground_at(data_ground, off[0], off[2], base_)
                        dgap_ = None if dgap_ is None else base_ - dgap_
                        rigid_objs.append((frame.point(off), ent, None, dgap_))
                continue
            for p in plist:
                if p.texture_id not in tex or p.texture_id in drop_ids:
                    continue
                if ci != 6 and tex[p.texture_id].name.upper().startswith(skip_prefixes):
                    continue
                pts = [tuple(verts[i][k] + off[k] for k in range(3)) for i in p.vertex]
                dk = (p.texture_id, ci == 10, frozenset(tuple(round(c, 2) for c in q) for q in pts))
                if dk in seen:
                    continue
                seen.add(dk)
                lat = [(q[0] - v.ref[0]) * v.right[0] + (q[2] - v.ref[2]) * v.right[2] for q in pts]
                if any(abs(x) > lateral for x in lat) and not getattr(xo, 'is_global', False):
                    continue
                nn = _cross([pts[2][k] - pts[0][k] for k in range(3)], [pts[3][k] - pts[1][k] for k in range(3)])
                nlen = math.sqrt(sum(x * x for x in nn))
                if nlen < 1e-4:
                    continue
                steep = abs(nn[1]) / nlen < (drive_steep if drive else STEEP)
                if p.anim and ci != 'x' and p.texture_id not in anim_drop:
                    cols_ = [shading[i] if i < len(shading) else 0xFFFFFFFF for i in p.vertex]
                    polys.append((p, pts, 'uvflow', road, 0.0, cols_))
                    flow_polys.append(len(polys) - 1)
                    anim_word[p.texture_id] = ((anim_speed or {}).get(p.texture_id, ANIM_SCROLL.get(p.anim, NFS4_SCROLL_SPEED))
                                               if (p.texflags & 0x2000 or p.texture_id in anim_scroll) else 0)
                    if trace is not None:
                        p._wl = _tri_hashes(pts, 'uvflow', frame)
                    hs_ = _tri_hashes(pts, 'uvflow', frame) if ((solid_hash and p.texture_id in solid_tex) or (
                        tunnel_hash and p.texture_id in tunnel_tex)) else ()
                    if solid_hash and p.texture_id in solid_tex and _listed(hs_, solid_hash):
                        p._solid = 'hash'
                    else:
                        tl = solid_map.get(p.texture_id)
                        if tl:
                            wx, _wy, wz = frame.point((sum(q[0] for q in pts) / 4, 0.0, sum(q[2] for q in pts) / 4))
                            grp = pick_piece(tl, wx, wz)
                            if grp is not None:
                                p._solid = grp
                    if tunnel_hash and p.texture_id in tunnel_tex and _listed(hs_, tunnel_hash):
                        p._tunnel = 'hash'
                        if getattr(p, '_solid', None) is None:
                            p._solid = 'tunnel'
                    continue
                ramp = bool(drive and reach and not steep and abs(nn[1]) / nlen < RAMP_NY)
                cx_, cz_ = sum(q[0] for q in pts) / 4, sum(q[2] for q in pts) / 4
                road_y = min(F['vroad'][bi * 8:bi * 8 + 8] or [v], key=lambda r: (r.ref[0] - cx_) ** 2 + (r.ref[2] - cz_) ** 2).ref[1]
                roof = drive_roof if drive else ROOF_HEIGHT
                above = sum(q[1] for q in pts) / 4 > road_y + roof
                half_ = max(math.hypot(a[0] - b_[0], a[2] - b_[2]) for a in pts for b_ in pts) / 2 + 2.0
                under = any(r.ref[1] < min(q[1] for q in pts) - drive_roof and math.hypot(r.ref[0] - cx_, r.ref[2] - cz_) <= half_
                            for r in F['vroad'][max(bi - 1, 0) * 8:(bi + 2) * 8])
                dy = 0.0
                alphas = [px[0] for px in tex[p.texture_id].pixels]
                ys_ = [q[1] for q in pts]
                reach = max(math.hypot(a[0] - b_[0], a[2] - b_[2]) for a in pts for b_ in pts)
                if ci == 10:
                    if rays == 'skip':
                        continue
                    polys.append((_Ray(p), pts, 'ray', road, 0.0, [(RAY_ALPHA << 24) | 0xFFFFFF] * 4))
                    continue
                if ci == 6:
                    cls, dy = 'lane', LANE_LIFT
                    if p.texture_id < LANE_SLOTS and _lane_stub(tex[p.texture_id]) and p.texture_id in lane_bit:
                        p = _LaneQuad(p, LANE_ID + p.texture_id)
                elif p.texture_id in wall_textures:
                    cls = 'fence' if min(alphas) < 255 else 'wall'
                elif not any(alphas):
                    if invisible == 'skip':
                        continue
                    cls = 'wall'
                elif min(alphas) < 255:
                    cls = 'fence' if (max(ys_) - min(ys_) <= FENCE_HEIGHT and reach >= FENCE_LENGTH
                                      and reach >= FENCE_ASPECT * max(max(ys_) - min(ys_), 0.3)) else 'alpha'
                elif min(ys_) > road_y + (drive_roof if drive else CLEARANCE) and (steep or not (drive and reach)):
                    cls = 'overhead'
                elif steep:
                    cls = 'wall'
                elif (ci == 'x' or (above and not (drive and reach)) or (drive and reach and under)) and not (
                        not steep and min(ys_) <= road_y + CLEARANCE and reach >= XOBJ_GROUND_REACH):
                    cls = 'overhead'
                else:
                    inside = all(abs(x) <= ROAD_HALF_WIDTH for x in lat) if not edge_walls else True
                    if drive:
                        inside = _drivable(F['vroad'], bi, pts, drive_margin, drive_rise)
                        if reach:
                            reach_cand[len(polys)] = (pts, inside, abs(sum(lat) / 4) <= REACH_SEED)
                            if ramp:
                                reach_ramp[len(polys)] = max(ys_) - min(ys_)
                            reach_roof[len(polys)] = above or min(ys_) > road_y + drive_roof
                            inside = False
                    cls = 'road' if inside else 'ground'
                    if edge_walls:
                        along_ = sum((q[0] - v.ref[0]) * v.forward[0] + (q[2] - v.ref[2]) * v.forward[2] for q in pts) / 4
                        cand.append((len(polys), bi * 8 + 4 + along_ / 4.6, max(lat), min(lat), v.right_wall, v.left_wall))
                if snow_template and cls in ('road', 'ground') and _bright(tex[p.texture_id]) > SNOW_BRIGHTNESS:
                    cls = 'snow' if cls == 'road' else 'snowedge'
                if cls in skip_classes:
                    continue
                cols = [shading[i] if i < len(shading) else 0xFFFFFFFF for i in p.vertex]
                if cls == 'fence':
                    along_ = sum((q[0] - v.ref[0]) * v.forward[0] + (q[2] - v.ref[2]) * v.forward[2] for q in pts) / 4
                    fence_at.append((bi * 8 + 4 + along_ / 4.6, min(lat), max(lat)))
                polys.append((p, pts, cls, road, dy, cols))
                if trace is not None:
                    p._wl = _tri_hashes(pts, cls, frame)
                if (p.texture_id in refl_map or p.texture_id in refl_fp or p.texture_id in solid_map or (solid_hash and p.texture_id in solid_tex)
                        or (tunnel_hash and p.texture_id in tunnel_tex)):
                    wx, _wy, wz = frame.point((cx_, 0.0, cz_))
                    tl = refl_map.get(p.texture_id)
                    if tl:
                        grp = pick_piece(tl, wx, wz)
                        if grp is not None:
                            refl_by_group[grp].append((p, pts, cols, road))
                            p._refl = grp
                    for grp, hs in refl_fp.get(p.texture_id, ()):
                        if _listed(_tri_hashes(pts, cls, frame), hs):
                            refl_by_group[grp].append((p, pts, cols, road))
                            p._refl = grp
                            break
                    hs_ = _tri_hashes(pts, cls, frame) if (solid_hash and p.texture_id in solid_tex) or (
                        tunnel_hash and p.texture_id in tunnel_tex) else ()
                    if solid_hash and p.texture_id in solid_tex and _listed(hs_, solid_hash):
                        p._solid = 'hash'
                    else:
                        tl = solid_map.get(p.texture_id)
                        if tl:
                            grp = pick_piece(tl, wx, wz)
                            if grp is not None:
                                p._solid = grp
                    if tunnel_hash and p.texture_id in tunnel_tex and _listed(hs_, tunnel_hash):
                        p._tunnel = 'hash'
                        if getattr(p, '_solid', None) is None:
                            p._solid = 'tunnel'
    if drive and reach:
        fence_tex = {q[0].texture_id for q in polys if q[2] == 'fence'}
        for i, q in enumerate(polys):
            if q[2] == 'alpha' and q[0].texture_id in fence_tex:
                ys_ = [x[1] for x in q[1]]
                if max(ys_) - min(ys_) <= FENCE_HEIGHT_DRIVE and max(math.hypot(a[0] - b_[0], a[2] - b_[2]) for a in q[1] for b_ in q[1]) >= FENCE_LENGTH:
                    nn_ = _cross([q[1][2][k] - q[1][0][k] for k in range(3)], [q[1][3][k] - q[1][1][k] for k in range(3)])
                    if abs(nn_[1]) / (math.sqrt(sum(x * x for x in nn_)) or 1) < 0.5:
                        polys[i] = (q[0], q[1], 'fence', q[3], q[4], q[5])
        barriers_2d = [sorted(q[1], key=lambda x: x[1])[:2] for q in polys if q[2] in ('fence', 'wall')]
        for tid, rp_ in rigid_raw:
            if tid in fence_tex and len(rp_) == 4:
                nn_ = _cross([rp_[2][k] - rp_[0][k] for k in range(3)], [rp_[3][k] - rp_[1][k] for k in range(3)])
                if abs(nn_[1]) / (math.sqrt(sum(x * x for x in nn_)) or 1) < 0.5:
                    barriers_2d.append(sorted(rp_, key=lambda x: x[1])[:2])
        blocked = _barrier_test(barriers_2d)
        pieces_of = set()
        for i, (pts_, ok_, seed_) in list(reach_cand.items()):
            if seed_ or not ok_ or not any(blocked(pts_[k], pts_[(k + 1) % 4]) for k in range(4)):
                continue
            q = polys[i]
            uv_ = getattr(q[0], 'uv', None) or corner_uvs(q[0].texflags)
            pieces = _cut(pts_, [tuple(u) for u in uv_], list(q[5]), blocked, 3)
            polys[i] = None
            del reach_cand[i]
            roof_ = reach_roof.pop(i)
            ramp_ = reach_ramp.get(i)
            for pp, uu, cc in pieces:
                reach_cand[len(polys)] = (pp, True, False)
                pieces_of.add(len(polys))
                reach_roof[len(polys)] = roof_
                if ramp_ is not None:
                    reach_ramp[len(polys)] = ramp_
                polys.append((_SubPoly(q[0], uu), pp, q[2], q[3], q[4], cc))
        solid = _reachable(reach_cand, blocked, pieces_of, reach_ramp, drive_reach, F['vroad'][:nblocks * 8])
        for i, (pts_, _ok, _seed) in reach_cand.items():
            q = polys[i]
            if i in solid:
                polys[i] = (q[0], q[1], 'snow' if q[2] == 'snowedge' else 'road' if q[2] == 'ground' else q[2], q[3], q[4], q[5])
            elif i in reach_ramp:
                polys[i] = (q[0], q[1], 'wall', q[3], q[4], q[5])
            elif reach_roof.get(i) and q[2] in ('ground', 'snowedge'):
                polys[i] = (q[0], q[1], 'overhead', q[3], q[4], q[5])
        polys = [q for q in polys if q is not None]
        log('reachable ground: %d of %d candidates' % (len(solid), len(reach_cand)))
    if edge_walls:
        polys = _cut_to_fences(polys, cand, fence_at if wall_mode in ('fence', 'both') else [], snow_template is not None,
                               vroad_extra if wall_mode in ('vroad', 'both') else None)
        polys = polys + _rims(polys, frame, [frame.point(vr.ref) for vr in F['vroad'][:nblocks * 8]])
    polys = _lift_decals(polys)
    for lst in refl_by_group.values():
        plane = min(min(q[1] for q in pts) for _p, pts, _c, _r in lst)
        for p, pts, cols, road in lst:
            uv_ = list(getattr(p, 'uv', None) or corner_uvs(p.texflags))
            rcols = [int((c >> 24) * REFLECT_ALPHA) << 24
                     | int(((c >> 16 & 0xFF) * REFLECT_RGB)) << 16
                     | int(((c >> 8 & 0xFF) * REFLECT_RGB)) << 8
                     | int((c & 0xFF) * REFLECT_RGB) for c in cols]
            sp = _SubPoly(p, uv_[::-1])
            sp._solid = None
            polys.append((sp, [(q[0], 2.0 * plane - q[1], q[2]) for q in pts][::-1],
                          'alpha', road, 0.0, rcols))
    if occlude and not apron:
        centre = [(frame.point(vr.ref)[0], frame.point(vr.ref)[2]) for vr in F['vroad'][:nblocks * 8]]
        if occluders.is_closed(centre):
            geo = [frame.point(q) for _p, pts_, _c, _r, _d, _cl in polys for q in pts_]
            walls = occluders.inner_walls(centre, geo)
            log('%d occluder walls' % len(walls))
            for (x1, z1), (x2, z2) in walls:
                quad = [(x1, OCC_BOTTOM, z1), (x2, OCC_BOTTOM, z2), (x2, OCC_TOP, z2), (x1, OCC_TOP, z1)]
                polys.append((_OccQuad(), quad, 'occluder', (x1, 0.0, z1), 0.0, [(occluder_alpha << 24) | (occluder_color[0] << 16) | (occluder_color[1] << 8) | occluder_color[2]] * 4))
    if barriers:
        polys += _barriers(F, frame, nblocks)
    if floors:
        polys = _floors(polys, frame, floors, mirror, fence_strips, bool(solids))
    if apron and APRON_TEXTURE in tex:
        polys += _apron(F, frame, nblocks, tex)
    if sea is not None and SEA_ID in tex:
        vr = [r.ref for r in F['vroad'][:nblocks * 8]]
        pools = []
        for c in _cluster([(q[0], q[1], q[2]) for p, pts_, *_ in polys
                           if p.texture_id in POOL_IDS for q in pts_ if q[1] < -3.0], 60.0):
            if len(c) >= 50:
                pcx, pcz = sum(x for x, _y, _z in c) / len(c), sum(z for _x, _y, z in c) / len(c)
                rim = max(y for _x, y, _z in c)
                pools.append((pcx, pcz, max(math.dist((pcx, pcz), (x, z)) for x, _y, z in c) + 120.0,
                              rim - 0.05))
        y_lo = (min(w for *_r, w in pools) if pools else min(r[1] for r in vr) - 0.55) - SEA_DROP
        raise_ = {(int(a), int(b)): float(yv) for a, b, yv in (sea_raise or ())}
        log('%d pool basin(s) at their rims + %d raised cells: %s'
            % (len(pools), len(raise_), [(round(x), round(z), round(w, 1)) for x, z, _r, w in pools]))
        step = 128.0
        xs = [r[0] for r in vr]; zs = [r[2] for r in vr]
        lim2 = (SEA_MARGIN + step) ** 2
        for gx in range(int((min(xs) - SEA_MARGIN) // step), int((max(xs) + SEA_MARGIN) // step) + 1):
            for gz in range(int((min(zs) - SEA_MARGIN) // step), int((max(zs) + SEA_MARGIN) // step) + 1):
                ax, az = gx * step, gz * step
                bx, bz = ax + step, az + step
                cx, cz = ax + step / 2, az + step / 2
                if min((cx - r[0]) ** 2 + (cz - r[2]) ** 2 for r in vr) > lim2:
                    continue
                d_, w_ = min(((math.dist((cx, cz), (px, pz)) - pr, pw) for px, pz, pr, pw in pools),
                             default=(1e9, y_lo))
                y_ = w_ if d_ <= 0.0 else (w_ - SEA_DROP / 2 if d_ < 160.0 else y_lo)
                y_ = raise_.get((gx, gz), y_)
                f = _Flat(SEA_ID, [(ax / SEA_TILE, az / SEA_TILE), (bx / SEA_TILE, az / SEA_TILE), (bx / SEA_TILE, bz / SEA_TILE), (ax / SEA_TILE, bz / SEA_TILE)])
                f.texflags = 0x8000
                polys.append((f, [(ax, y_, az), (bx, y_, az), (bx, y_, bz), (ax, y_, bz)], 'sea',
                              (frame.start[0], 1e9, frame.start[2]), 0.0, [0xFFFFFFFF] * 4))
    for gx, gz, gradius, gbase, gdy in ground_lift:
        yc = frame.start[1] - frame.ref[1]
        for i, (p, pts, cls, ref, dy, cols) in enumerate(polys):
            if cls != 'ground':
                continue
            cx = sum(v[0] for v in pts) / len(pts)
            cz = sum(v[2] for v in pts) / len(pts)
            wx, _, wz = frame.point((cx, 0.0, cz))
            d = math.hypot(wx - gx, wz - gz)
            if d > gradius:
                continue
            fall = max(0.0, 1.0 - d / gradius)
            polys[i] = (p, [(v[0], v[1] + gdy * fall * min(1.0, max(0.0, (v[1] + yc - gbase) / 2.0)), v[2]) for v in pts],
                        cls, ref, dy, cols)
    if trace is not None:
        for q_ in polys:
            if getattr(q_[0], '_foot', False):
                q_[0]._wl = _tri_hashes(q_[1], q_[2], frame)
        trace.extend(polys)
    anim_objs = _collect_animated(F, tex, skip_prefixes, scale) if animate else []
    keys = sorted({(p.texture_id, cls) for p, _, cls, _r, _d, _c in polys}
                  | {(p.texture_id, cls) for _pos, ent, *_tag in rigid_objs for p, _l, cls, _c in ent}
                  | {(p.texture_id, cls) for ent, _a in anim_objs for p, _l, cls, _c in ent})
    records = []
    vkeys = []
    flow_marked = {p.texture_id for p, _pts, cls, _r, _d, _c in polys
                   if cls == 'uvflow' and (getattr(p, '_solid', None) is not None or getattr(p, '_tunnel', None) is not None)}
    if solids:
        for t, cls in keys:
            if cls in SOLID_CLASSES:
                vkeys.append((t, cls, 0))
                if struct.unpack_from('<I', tpl[cls], 0)[0] & 0xF == 0:
                    vkeys.append((t, cls, 1))
            elif cls in MARK_CLASSES and (cls != 'uvflow' or t in flow_marked):
                vkeys.append((t, cls, 1))
    tunnel_keys = {(p.texture_id, cls) for p, _pts, cls, _r, _d, _c in polys
                   if getattr(p, '_tunnel', None) is not None}
    for t, cls in sorted(tunnel_keys):
        vkeys.append((t, cls, 'tun'))
    sprites = {q[0].texture_id for q in polys if q[2] == 'alpha' and _upright_card(q[1])
               and max(v[1] for v in q[1]) - min(v[1] for v in q[1]) >= SPRITE_HEIGHT
               and (sprite_textures is None or q[0].texture_id in sprite_textures)} \
        if sprite_cross or alpha_upsample > 1 else set()
    soft_tex = {key_[0] for key_ in keys + vkeys if key_[1] == 'alpha'}
    bbox_cache = {}

    def opaque_bbox(t):
        if t not in bbox_cache:
            _, w, h, px, _m = tex[t]
            pairs = [(i % w, i // w) for i, p in enumerate(px) if p[0] >= 128] if px else []
            if not pairs:
                bbox_cache[t] = (0.0, 0.0, 1.0, 1.0)
            else:
                xs = [p[0] for p in pairs]
                ys = [p[1] for p in pairs]
                bbox_cache[t] = (max(min(xs) - 1, 0) / w, max(min(ys) - 1, 0) / h,
                                 min(max(xs) + 2, w) / w, min(max(ys) + 2, h) / h)
        return bbox_cache[t]

    for key_ in keys + vkeys:
        t, cls = key_[0], key_[1]
        _, w, h, px, _m = tex[t]
        tname = sea_name if (t == SEA_ID and sea_name) else ('qln%d' % (t - LANE_ID) if t >= LANE_ID else 'q%03x' % t)
        if tname.encode() not in bank.names():
            if w != h or w & (w - 1):
                side = _pow2(max(w, h))
                px = [px[(y * h // side) * w + (x * w // side)] for y in range(side) for x in range(side)]
                w = h = side
            px = _blend_safe(px, w, h)
            if alpha_upsample > 1 and t in sprites and any(p[0] < 255 for p in px):
                px, w, h = _upsample(px, w, h, alpha_upsample)
            bank.add(tname, w, h, px, soft=t in soft_tex, keyed=True)
        surfaced = cls in SOLID_CLASSES and surfaces and t in surfaces
        asphalt = cls in SOLID_CLASSES and t in (surface_asphalt or ())
        r = bytearray(tpl['road'] if (surfaced or asphalt) else tpl[cls])
        if surfaced:
            struct.pack_into('<I', r, 0, SURFACES[surfaces[t]][0])
            struct.pack_into('<f', r, 0x40, SURFACES[surfaces[t]][1])
        if len(key_) > 2:
            f = struct.unpack_from('<I', r, 0)[0]
            if key_[2] == 'tun':
                f = (f & ~0xE000) | 0xC000
            else:
                f = (f | 1) if key_[2] else (f & ~0xF)
            struct.pack_into('<I', r, 0, f & 0xFFFFFFFF)
        r[0x28:0x2c] = tname.encode()
        if cls == 'uvflow':
            struct.pack_into('<i', r, 0x60, int(round(anim_word.get(t, 0))))
        elif cls == 'sea':
            struct.pack_into('<i', r, 0x60, SEA_SPEED)
        records.append(bytes(r))
    uniq = {}
    index = [uniq.setdefault(rec, len(uniq)) for rec in records]
    records = [rec for rec, _ in sorted(uniq.items(), key=lambda kv: kv[1])]
    if len(bank.entries) > BANK_LIMIT:
        ours = {n for n in bank.names() if n.startswith(b'q')} | ({sea_name.encode('latin1')} if sea_name else set())
        bank.remove_unused(ours)
    crp, first = crplib.add_materials(crp, records)
    mat_of = {k: first + index[i] for i, k in enumerate(keys + vkeys)}

    groups = {}
    for p, pts, cls, ref, dy, cols in polys:
        groups.setdefault((p.texture_id, cls), []).append((p, pts, ref, dy, cols))
    arts = []
    art_of = {}
    anchors = []
    for key, items in sorted(groups.items()):
        tris, used, first_c, k = [], set(), None, 0
        batch_items = []
        sum_c, n_c = [0.0, 0.0, 0.0], 0
        batch_solid = True
        batch_tunnel = False
        splits = ((bool(solids) or (key[0], key[1]) in tunnel_keys)
                  and key[1] in SOLID_CLASSES + MARK_CLASSES)
        if splits:
            items.sort(key=lambda it: (getattr(it[0], '_solid', None) is not None,
                                       getattr(it[0], '_tunnel', None) is not None))

        def flush():
            nonlocal tris, used, first_c, k, sum_c, n_c, batch_items
            if tris:
                mk = key
                bflags = _flags(key[1], alpha_flags, overhead_static)
                if splits:
                    if key[1] in MARK_CLASSES:
                        if batch_solid:
                            if key[1] != 'uvflow':
                                bflags = 0x10610
                            if (key[0], key[1], 1) in mat_of:
                                mk = (key[0], key[1], 1)
                    elif not batch_solid:
                        if (key[0], key[1], 0) in mat_of:
                            mk = (key[0], key[1], 0)
                    elif (key[0], key[1], 1) in mat_of:
                        mk = (key[0], key[1], 1)
                    if batch_tunnel:
                        mk = (key[0], key[1], 'tun')
                art = mb.mesh_article('N4%03x%s%03d' % (key[0], key[1][0], k), tris, mat_of[mk],
                                      flags=bflags,
                                      distance=(2 << 16) if key[1] in HIDDEN else
                                      (10000 << 16 if key[1] == 'sea' or key[1] in dist_far else
                                       int(DIST.get(key[1], 10000) * dist_scale) << 16),
                                      tpl=UVFLOW_RP if key[1] in ('uvflow', 'sea') else
                                      (FENCE_RP if key[1] == 'fence' else
                                       (SHADED_RP if key[1] == 'lane' else
                                        (TREE_RP if key[1] == 'alpha' else None))),
                                      soup=key[1] in ('uvflow', 'sea'))
                arts.append(art)
                if key[1] not in LIGHT_SKIP_CLASSES:
                    anchors.append((art, tuple(c / n_c for c in sum_c)))
                    for bp in batch_items:
                        art_of[id(bp)] = art
                k += 1
            tris, used, first_c = [], set(), None
            batch_items = []
            sum_c, n_c = [0.0, 0.0, 0.0], 0
        for p, pts, road, dy, cols in items:
            if splits:
                marked = getattr(p, '_solid', None) is not None
                marked_t = getattr(p, '_tunnel', None) is not None
                if (marked != batch_solid or marked_t != batch_tunnel) and tris:
                    flush()
                batch_solid = marked
                batch_tunnel = marked_t
            road_xz = (road[0], road[2])
            q = pts if key[1] in CONVERTED else [frame.point(v) for v in pts]
            if dy:
                q = [(v[0], v[1] + dy, v[2]) for v in q]
            cen = (sum(v[0] for v in q) / 4, sum(v[2] for v in q) / 4)
            cen3 = sum(v[1] for v in q) / 4
            bb = p.texture_id in billboard_textures or (
                sprite_cross and key[1] == 'alpha' and _upright_card(q) and p.texture_id in sprites
                and max(v[1] for v in q) - min(v[1] for v in q) >= SPRITE_HEIGHT)
            if tris and (len(tris) >= MAX_TRIS - (8 if bb else 0) or len(used | set(q)) > MAX_VERTS
                         or math.dist(cen, first_c) > MAX_SPAN):
                flush()
            if first_c is None:
                first_c = cen
            used |= set(q)
            batch_items.append(p)
            sum_c[0] += cen[0]; sum_c[1] += cen3; sum_c[2] += cen[1]; n_c += 1
            uv = getattr(p, 'uv', None) or corner_uvs(p.texflags)
            if key[1] == 'uvflow' and p.texture_id not in anim_flowkeep:
                uv = _flow_uv(uv, q)
            if key[1] == 'alpha' and _upright_card(q):
                u0, v0, u1, v1 = opaque_bbox(p.texture_id)
                if u0 > 0.001 or v0 > 0.001 or u1 < 0.999 or v1 < 0.999:
                    try:
                        p00 = q[next(i for i, (a, b_) in enumerate(uv) if a <= 0 and b_ <= 0)]
                        p10 = q[next(i for i, (a, b_) in enumerate(uv) if a >= 1 and b_ <= 0)]
                        p11 = q[next(i for i, (a, b_) in enumerate(uv) if a >= 1 and b_ >= 1)]
                        p01 = q[next(i for i, (a, b_) in enumerate(uv) if a <= 0 and b_ >= 1)]
                    except StopIteration:
                        p00 = None
                    if p00 is not None:
                        nuv, nq = [], []
                        for a, b_ in uv:
                            U = u0 + a * (u1 - u0)
                            V = v0 + b_ * (v1 - v0)
                            nuv.append((U, V))
                            nq.append(tuple(
                                p00[k] * (1 - U) * (1 - V) + p10[k] * U * (1 - V)
                                + p01[k] * (1 - U) * V + p11[k] * U * V for k in range(3)))
                        q = nq
                        uv = nuv
            two_sided = bool(p.texflags & 0x8000 or getattr(p, 'anim', 0) & 0x10) or (
                key[1] in ('alpha', 'ray', 'uvflow') and not getattr(p, 'one_sided', False))
            two_sided = two_sided and key[1] not in HIDDEN + ('fence',)
            if key[1] == 'alpha' and not alpha_two_sided:
                two_sided = False
            if bb:
                two_sided = True

            def _emit(qq):
                if two_sided:
                    tris.extend(mb.quad(qq[0], qq[1], qq[2], qq[3], uvs=uv, double_sided=True, colors=cols))
                elif mirror:
                    tris.extend(mb.quad(qq[0], qq[3], qq[2], qq[1], uvs=(uv[0], uv[3], uv[2], uv[1]),
                                        double_sided=False, colors=(cols[0], cols[3], cols[2], cols[1])))
                else:
                    tris.extend(mb.quad(qq[0], qq[1], qq[2], qq[3], uvs=uv, double_sided=False, colors=cols))
            _emit(q)
            if bb:
                mx = sum(v[0] for v in q) / 4.0
                mz = sum(v[2] for v in q) / 4.0
                _emit([(mx + (v[2] - mz), v[1], mz - (v[0] - mx)) for v in q])
        flush()
    prop_ground = {}
    if rigid_objs:
        syn = {'ray0', 'occ0', 'bar0'}
        tvparts = {}
        for a in arts:
            for p in a.parts:
                if str(p.tag) == 'tv':
                    tvparts.setdefault(id(a), []).append(p)
        for a in arts:
            tvl = tvparts.get(id(a))
            if not tvl:
                continue
            adist = struct.unpack_from('<I', bytes(next(p for p in a.parts if p.tag == b'esaB').payload), 0x6C)[0] >> 16
            if adist <= 10:
                continue
            tvpool, tris = {}, []
            for p in a.parts:
                if str(p.tag) != 'rp':
                    continue
                d = p.payload
                if len(d) < 0x70:
                    continue
                mi = struct.unpack_from('<I', d, 4)[0] & 0xFFFF
                mi -= first
                if 0 <= mi < len(records) and records[mi][0x28:0x2c].decode('latin1', 'replace') in syn:
                    continue
                n = struct.unpack_from('<I', d, 0x6c)[0]
                if n % 3 or len(d) < 0x70 + n:
                    continue
                ti = struct.unpack_from('<I', d, 0x5c)[0]
                if ti >= len(tvl):
                    continue
                if ti not in tvpool:
                    tvpool[ti] = [struct.unpack_from('<4f', bytes(tvl[ti].payload), 16 * i) for i in range(tvl[ti].count)]
                V = tvpool[ti]
                vbase = struct.unpack_from('<I', d, 0x54)[0] // 16
                vidx = d[0x70:0x70 + n]
                for t in range(0, n, 3):
                    tris.append(tuple((V[vbase + vidx[t + k]][0], V[vbase + vidx[t + k]][1], V[vbase + vidx[t + k]][2]) for k in range(3)))
            for tr in tris:
                cells = {(int(p[0] // 8), int(p[2] // 8)) for p in tr}
                for cell in {(cx_, cz_) for cx_ in range(min(c[0] for c in cells), max(c[0] for c in cells) + 1)
                             for cz_ in range(min(c[1] for c in cells), max(c[1] for c in cells) + 1)}:
                    prop_ground.setdefault(cell, []).append(tr)
    n_snap, snap_max = 0, 0.0
    defer = [] if sum(1 for _pos, _ent, t, _gap in rigid_objs if t != 'PILR') > MAX_SMACKABLES else None
    for k, (pos, ent, tag, dgap) in enumerate(rigid_objs):
        lifted = _lift_decals([(p, loc, cls, None, 0.0, cols) for p, loc, cls, cols in ent])
        ent = [(p, pts_, cls, cols) for p, pts_, cls, _r, _d, cols in lifted]
        min_local = min(v[1] for _p, loc, _c, _cl in ent for v in loc) if prop_lift else 0.0
        base = min_local + pos[1]
        if prop_ground and dgap is not None and dgap <= 0.25:
            h = _ground_at(prop_ground, pos[0], pos[2], base)
            if h is not None and 0.005 < base - h <= 0.6:
                snap_max = max(snap_max, base - h)
                base = h
                n_snap += 1
        if prop_lift:
            ent = [(p, [(q[0], q[1] - min_local, q[2]) for q in loc], cls, cols) for p, loc, cls, cols in ent]
            pos = (pos[0], base, pos[2])
        groups = {}
        for p, loc, cls, cols in ent:
            uv = getattr(p, 'uv', None) or corner_uvs(p.texflags)
            two = bool(p.texflags & 0x8000 or getattr(p, 'anim', 0) & 0x10) or (cls == 'alpha' and not p.one_sided)
            two = two and not (cls == 'alpha' and not alpha_two_sided)
            if tag:
                two = not p.one_sided
            if two:
                t = mb.quad(loc[0], loc[1], loc[2], loc[3], uvs=uv, double_sided=True, colors=cols)
            elif mirror:
                t = mb.quad(loc[0], loc[3], loc[2], loc[1], uvs=(uv[0], uv[3], uv[2], uv[1]), double_sided=False,
                            colors=(cols[0], cols[3], cols[2], cols[1]))
            else:
                t = mb.quad(loc[0], loc[1], loc[2], loc[3], uvs=uv, double_sided=False, colors=cols)
            groups.setdefault(mat_of[(p.texture_id, cls)], []).extend(t)
        top = max(v[1] for _p, loc, _c, _cl in ent for v in loc)
        items = [(m, tris, PROP_RP) for m, tris in sorted(groups.items())]
        t = tag if tag else ('PILR' if top > POST_HEIGHT else 'SIGN')
        tagged = not ((prop_tags is not None and t not in prop_tags) or (anim_tags and t not in anim_tags))
        if not tagged:
            t = ''
        article = ('N4R%05d' % k, items, t, pos, 0x601 if tagged else 0x610)
        if defer is None:
            arts.append(mb.rigid_article(*article, distance=10000 << 16))
        else:
            defer.append(list(article))
    if defer:
        road = [(frame.point(vr.ref)[0], frame.point(vr.ref)[2]) for vr in F['vroad']]

        def road_dist(rec):
            return min((rx - rec[3][0]) ** 2 + (rz - rec[3][2]) ** 2 for rx, rz in road)
        smack = [rec for rec in defer if rec[2] and rec[2] != 'PILR']
        far = sorted(smack, key=road_dist, reverse=True)[:max(0, len(smack) - MAX_SMACKABLES)]
        for rec in far:
            rec[2] = 'PILR'
        for aname, aitems, atag, apos, aflags in defer:
            arts.append(mb.rigid_article(aname, aitems, atag, apos, flags=aflags, distance=10000 << 16))
        if far:
            log('hittable props: %d, the game holds %d (its fullest stock track): the %d farthest from the road '
                'ride the PILR tag - drawn as they are, solid instead of knockable' % (len(smack), MAX_SMACKABLES, len(far)))
    if n_snap:
        log('props: %d snapped onto the converted ground (up to %.0f cm)' % (n_snap, snap_max * 100))
    for k, (ent, anim) in enumerate(anim_objs):
        groups = {}
        for p, loc, cls, cols in ent:
            uv = getattr(p, 'uv', None) or corner_uvs(p.texflags)
            two = bool(p.texflags & 0x8000 or getattr(p, 'anim', 0) & 0x10) or cls == 'alpha'
            two = two and not (cls == 'alpha' and not alpha_two_sided)
            t = mb.quad(loc[0], loc[1], loc[2], loc[3], uvs=uv, double_sided=two, colors=cols)
            groups.setdefault(mat_of[(p.texture_id, cls)], []).extend(t)
        arts.extend(_split_animated('N4A%03d' % k, groups, _anim_frames(anim, frame, anim_scale)))
    if flow_polys:
        log('%d animated-texture polygons (UVAnimate materials: %d scrolling, %d flip-books standing still)' % (
        len(flow_polys), sum(1 for i in flow_polys if anim_word.get(polys[i][0].texture_id)),
        sum(1 for i in flow_polys if not anim_word.get(polys[i][0].texture_id))))
    n_light = 0
    for L, p_near in (light_jobs if lights else []):
        flare = LIGHT_DEFAULT
        if p_near is not None and p_near.texture_id in tex:
            nm = tex[p_near.texture_id].name.upper()
            flare = next((k for pre, k in LIGHT_FLARE.items() if nm.startswith(pre)), LIGHT_DEFAULT)
        host = art_of.get(id(p_near)) if p_near is not None else None
        pos = frame.point(L.pt)
        if host is not None and sum(1 for q in host.parts if q.tag == b'fe') >= LIGHT_MAX_PER_ARTICLE:
            host = None
        if host is None:
            cands = sorted(anchors, key=lambda a: math.dist(a[1], pos))
            host = next((a[0] for a in cands
                         if sum(1 for q in a[0].parts if q.tag == b'fe') < LIGHT_MAX_PER_ARTICLE), None)
        if host is not None:
            def _t(q):
                return q.tag if isinstance(q.tag, (bytes, bytearray)) else q.tag.encode('latin1')
            if not any(_t(q) == b'fe' for q in host.parts):
                base = next(q for q in host.parts if _t(q) == b'esaB')
                base.payload = (base.payload[:100] + struct.pack('<I', 0x101) + base.payload[104:108]
                                + struct.pack('<I', 10000 << 16) + base.payload[112:])
            part = mb.light_part(flare, pos, index=sum(1 for q in host.parts if _t(q) == b'fe'))
            i = max((j for j, q in enumerate(host.parts) if _t(q) == b'fe'),
                    default=max((j for j, q in enumerate(host.parts) if _t(q) == b'fd'),
                                default=len(host.parts) - 1)) + 1
            host.parts.insert(i, part)
            n_light += 1
    if not lights and light_jobs:
        log('street lights: none (lights=False)')
    elif light_jobs:
        log('%d of %d street lights placed as flare effects' % (n_light, len(light_jobs)))
    crp = crplib.add_articles(crp, arts)
    verge_ids = {t for t, s in (surfaces or {}).items() if s == 'grass'}
    slices = road_slices(F, frame, nblocks, sim_width, _Corridor(polys, frame, bool(solids), asphalt=sim_asphalt, verge_ids=verge_ids, asphalt_slices=sim_asphalt_slices, boxes=sim_boxes) if sim_avoid else None, log,
                         width_scale=sim_width_scale, zones=sim_width_zones, width_floor=sim_width_floor, grid_width=grid_width,
                         avoid=sim_avoid if isinstance(sim_avoid, tuple) else None)
    if replace_sim:
        crp = crplib.replace_misc(crp, b'DmiS', sim.pack_slices(slices), count=len(slices))
        crp = crplib.replace_misc(crp, b'TmiS', struct.pack('<I', len(slices)), count=1)
    crp = crplib.set_fsh_name(crp, name + '.fsh')
    crp = crplib.compact(crp)
    log('%d textures, %d materials, %d articles, %d polygons, %d animated objects' % (len({k[0] for k in keys}), len(keys), len(arts), len(polys), len(anim_objs)))
    if surfaces:
        done = sorted({t for t, cls in keys if cls in SOLID_CLASSES and t in surfaces})
        log('surfaces: ' + ', '.join('%s=%s' % ('q%03x' % t, surfaces[t]) for t in done))
        def drivable(q_):
            p_, _pts, cls = q_[0], q_[1], q_[2]
            return getattr(p_, '_solid', None) is not None if solids else cls in SOLID_CLASSES
        missed = sorted({q_[0].texture_id for q_ in polys if drivable(q_)} - set(surfaces))
        missed = [t for t in missed if _green(tex[t]) >= 0.5]
        if missed:
            log('surfaces: still on asphalt although mostly green: ' + ' '.join('q%03x' % t for t in missed))
    lsp = lsplib.pack([(sl[0][0], sl[0][2]) for sl in slices])
    if vis_segments:
        segs = list(vis_segments)[:4096]
        payload = bytearray()
        for seg in segs:
            ax, az, bx, bz = seg[0], seg[1], seg[2], seg[3]
            ay = seg[4] if len(seg) > 4 else 1.0
            by = seg[5] if len(seg) > 5 else 1.0
            payload += struct.pack('<6f', ax, ay, az, bx, by, bz)
        crp = crplib.add_misc(crp, 0x56697320, bytes(payload), len(segs))
        log('vis: %d occluder segments placed' % len(segs))
    return Result(crp, bank, lsp)

def _collect_animated(F, tex, skip_prefixes, scale):
    found = []
    for b in F['blocks']:
        found += [x for lst in b.xobjs for x in lst if x.type == 3]
    found += [x for lst in F['globals'] for x in lst if x.type == 3]
    out = []
    for x in found:
        if not x.anim or not x.anim[1]:
            continue
        k0 = x.anim[1][0][0]
        plist = _stack_quads(x.polygons, x.vertices, tex)
        ent = []
        for p in plist:
            if p.texture_id not in tex or tex[p.texture_id].name.upper().startswith(skip_prefixes):
                continue
            p.one_sided, p.chunk = False, 'x'
            alphas = [px[0] for px in tex[p.texture_id].pixels]
            loc = [tuple(c * scale for c in x.vertices[i]) for i in p.vertex]
            cols = [x.shading[i] if i < len(x.shading) else 0xFFFFFFFF for i in p.vertex]
            ent.append((p, loc, 'alpha' if min(alphas) < 255 else 'overhead', cols))
        if ent:
            out.append((ent, x.anim))
    return out

def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz)

ANIM_TICK_RATE = 60.0
ANIM_FRAME_RATE = 10.0

def _anim_frames(anim, frame, speed=1.0):
    delay, keys = anim
    total = delay * (len(keys) - 1) + 1
    n = max(2, round(total / speed * ANIM_FRAME_RATE / ANIM_TICK_RATE))
    per = total / n
    phi = math.atan2(frame.s, frame.c)
    qf = (0.0, math.sin(phi / 2), 0.0, math.cos(phi / 2))
    out = []
    for j in range(n + 1):
        tick = j * per
        k = min(int(tick // delay), len(keys) - 1)
        p0, q0 = keys[k]
        p1, q1 = keys[k + 1] if k + 1 < len(keys) else (p0, q0)
        if sum(a * b for a, b in zip(q0, q1)) < 0:
            q1 = tuple(-c for c in q1)
        t = min(1.0, (tick - k * delay) / delay)
        p = tuple(p0[i] + (p1[i] - p0[i]) * t for i in range(3))
        q = tuple(q0[i] + (q1[i] - q0[i]) * t for i in range(4))
        nrm = math.sqrt(sum(c * c for c in q)) or 1.0
        q = _qmul(qf, tuple(c / nrm for c in q))
        w = frame.point(p)
        out.append((q[0], q[1], q[2], q[3], w[0], w[1], w[2], 1.0, 1.0, 1.0, 1.0, 0.0, 0.0))
    return out

def _split_animated(name, groups, frames):
    return [mb.animated_article(name, sorted(groups.items()), frames)]

class _OccQuad:
    def __init__(self):
        self.vertex, self.texflags, self.texture_id, self.anim = (0, 1, 2, 3), 0x8000, OCC_ID, 0

def _lift_decals(polys, gap=0.012):
    cells = {}
    for i, (p, pts, cls, road, dy, cols) in enumerate(polys):
        if cls in ('barrier', 'floorx', 'occluder', 'ray') or len(pts) < 4:
            continue
        c = tuple(sum(q[k] for q in pts) / 4 for k in range(3))
        nrm = _quad_normal(pts)
        ln = math.sqrt(sum(x * x for x in nrm))
        if ln < 1e-6:
            continue
        cells.setdefault(tuple(round(x / 0.1) for x in c), []).append((i, c, tuple(x / ln for x in nrm)))
    lift, twin = {}, set()
    for items in cells.values():
        for a in range(len(items)):
            for b in range(a + 1, len(items)):
                (i, ci, ni), (j, cj, nj) = items[a], items[b]
                if polys[i][0].texture_id == polys[j][0].texture_id or math.dist(ci, cj) > 0.15:
                    continue
                dot = sum(x * y for x, y in zip(ni, nj))
                if abs(sum((cj[k] - ci[k]) * ni[k] for k in range(3))) > 0.03:
                    continue
                if dot <= -0.98:
                    twin.update((i, j))
                    continue
                if dot < 0.98:
                    continue
                lift[j] = lift.get(j, 0) + 1
    out = list(polys)
    for t_ in twin:
        lift[t_] = max(lift.get(t_, 0), SIGN_GAP / 2 / gap)
    for j, k in lift.items():
        p, pts, cls, road, dy, cols = out[j]
        nrm = _quad_normal(pts)
        ln = math.sqrt(sum(x * x for x in nrm)) or 1.0
        o = [-gap * k * x / ln for x in nrm]
        out[j] = (p, [tuple(q[m] + o[m] for m in range(3)) for q in pts], cls, road, dy, cols)
    return out

class _Rim:
    def __init__(self):
        self.vertex, self.texflags, self.texture_id, self.anim = (0, 1, 2, 3), 0, BARRIER_ID, 0

def _rims(polys, frame, centre, width=0.6):
    key = lambda a: tuple(round(c / 0.02) for c in a)
    COLL = ('road', 'snow', 'ground', 'snowedge', 'wall', 'fence')
    quads = []
    count = {}
    cell = 6.0
    grid = {}
    for p, pts, cls, road, dy, cols in polys:
        if cls not in COLL:
            continue
        q = [frame.point(x) for x in pts]
        quads.append((cls, q, road))
        i = len(quads) - 1
        for a, b in zip(q, q[1:] + q[:1]):
            e = frozenset((key(a), key(b)))
            count[e] = count.get(e, 0) + 1
        xs = [v[0] for v in q]
        zs = [v[2] for v in q]
        for gx in range(int(min(xs) // cell), int(max(xs) // cell) + 1):
            for gz in range(int(min(zs) // cell), int(max(zs) // cell) + 1):
                grid.setdefault((gx, gz), []).append(i)

    def covered(x, z):
        for i in grid.get((int(x // cell), int(z // cell)), ()):
            q = quads[i][1]
            for t in ((0, 1, 2), (0, 2, 3)):
                a, b, c = q[t[0]], q[t[1]], q[t[2]]
                d1 = (x - b[0]) * (a[2] - b[2]) - (a[0] - b[0]) * (z - b[2])
                d2 = (x - c[0]) * (b[2] - c[2]) - (b[0] - c[0]) * (z - c[2])
                d3 = (x - a[0]) * (c[2] - a[2]) - (c[0] - a[0]) * (z - a[2])
                if not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0)):
                    return True
        return False

    chash = {}
    for cpt in centre:
        chash.setdefault((int(cpt[0] // cell), int(cpt[2] // cell)), []).append(cpt)

    def crosses_road(a, b):
        for gx in range(int(min(a[0], b[0]) // cell) - 1, int(max(a[0], b[0]) // cell) + 2):
            for gz in range(int(min(a[2], b[2]) // cell) - 1, int(max(a[2], b[2]) // cell) + 2):
                for cpt in chash.get((gx, gz), ()):
                    ex, ez = b[0] - a[0], b[2] - a[2]
                    t = max(0.0, min(1.0, ((cpt[0] - a[0]) * ex + (cpt[2] - a[2]) * ez) / (ex * ex + ez * ez or 1.0)))
                    if math.hypot(a[0] + ex * t - cpt[0], a[2] + ez * t - cpt[2]) < 9.0:
                        return True
        return False

    out = []
    for cls, q, road in quads:
        if cls not in ('road', 'snow'):
            continue
        cx = sum(v[0] for v in q) / 4
        cz = sum(v[2] for v in q) / 4
        for a, b in zip(q, q[1:] + q[:1]):
            if count[frozenset((key(a), key(b)))] != 1:
                continue
            ex, ez = b[0] - a[0], b[2] - a[2]
            ln = math.hypot(ex, ez)
            if ln < 0.3:
                continue
            nx, nz = ez / ln, -ex / ln
            if (cx - a[0]) * nx + (cz - a[2]) * nz > 0:
                nx, nz = -nx, -nz
            mx, mz = (a[0] + b[0]) / 2, (a[2] + b[2]) / 2
            if covered(mx + nx * 0.8, mz + nz * 0.8) or covered(mx + nx * 2.5, mz + nz * 2.5) or crosses_road(a, b):
                continue
            c = (b[0] + nx * width, b[1], b[2] + nz * width)
            d = (a[0] + nx * width, a[1], a[2] + nz * width)
            out.append((_Rim(), [a, b, c, d], 'rim', road, 0.0, [0xFFFFFFFF] * 4))
    return out

BUMP_JUMP = 2.5
BUMP_LENGTH = 8
RAMP_NY = 0.87
RAMP_RISE = 3.5
FOOT_EXTEND = 0.5
REACH_SEED = 4.0

class _SubPoly:
    def __init__(self, p, uv):
        self.vertex, self.texture_id, self.uv = (0, 1, 2, 3), p.texture_id, uv
        self.texflags, self.anim = p.texflags, getattr(p, 'anim', 0)
        self.one_sided, self.chunk = getattr(p, 'one_sided', False), getattr(p, 'chunk', 4)
        s = getattr(p, '_solid', None)
        if s is not None:
            self._solid = s
        s = getattr(p, '_tunnel', None)
        if s is not None:
            self._tunnel = s

def _bilerp(c, s, t):
    return tuple((1 - s) * (1 - t) * c[0][k] + s * (1 - t) * c[1][k] + s * t * c[2][k] + (1 - s) * t * c[3][k] for k in range(len(c[0])))

def _cut(pts, uv, cols, blocked, depth):
    if depth == 0 or not any(blocked(pts[k], pts[(k + 1) % 4]) for k in range(4)):
        return [(pts, uv, cols)]
    out = []
    ch = [[(s0, t0), (s1, t0), (s1, t1), (s0, t1)] for s0, s1 in ((0, .5), (.5, 1)) for t0, t1 in ((0, .5), (.5, 1))]
    chan = [[(c >> sh) & 255 for sh in (24, 16, 8, 0)] for c in cols]
    for cs in ch:
        npts = [_bilerp(pts, *c) for c in cs]
        nuv = [_bilerp(uv, *c) for c in cs]
        ncol = [sum(int(round(v)) << sh for v, sh in zip(_bilerp(chan, *c), (24, 16, 8, 0))) for c in cs]
        out += _cut(npts, nuv, ncol, blocked, depth - 1)
    return out

def _barrier_test(barriers):
    grid = collections.defaultdict(list)
    for a, b in barriers:
        for cx in range(int(min(a[0], b[0]) // 8), int(max(a[0], b[0]) // 8) + 1):
            for cz in range(int(min(a[2], b[2]) // 8), int(max(a[2], b[2]) // 8) + 1):
                grid[(cx, cz)].append((a, b))

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[2] - o[2]) - (a[2] - o[2]) * (b[0] - o[0])

    def blocked(p, q, ext=0.0):
        for cx in range(int(min(p[0], q[0]) // 8), int(max(p[0], q[0]) // 8) + 1):
            for cz in range(int(min(p[2], q[2]) // 8), int(max(p[2], q[2]) // 8) + 1):
                for a, b in grid.get((cx, cz), ()):
                    if ext:
                        dx, dz = b[0] - a[0], b[2] - a[2]
                        ln = math.hypot(dx, dz) or 1.0
                        a, b = (a[0] - dx / ln * ext, a[1], a[2] - dz / ln * ext), (b[0] + dx / ln * ext, b[1], b[2] + dz / ln * ext)
                    if (cross(p, q, a) * cross(p, q, b) < 0 and cross(a, b, p) * cross(a, b, q) < 0
                            and abs((a[1] + b[1]) / 2 - p[1]) < 4.0):
                        return True
        return False
    return blocked

def _reachable(cand, blocked, loose=(), ramps={}, reach_max=30.0, vroad=()):
    ids = [i for i, c in cand.items() if c[1] and (c[2] or i in loose or not any(blocked(c[0][k], c[0][(k + 1) % 4]) for k in range(4)))]
    centre = {i: tuple(sum(q[k] for q in cand[i][0]) / 4 for k in range(3)) for i in ids}
    by_vertex = collections.defaultdict(list)
    for i in ids:
        for q in cand[i][0]:
            by_vertex[tuple(round(x * 10) for x in q)].append(i)
    count = collections.Counter()
    for lst in by_vertex.values():
        for i in set(lst):
            for j in set(lst):
                if i != j:
                    count[(i, j)] += 1
    shared = collections.defaultdict(set)
    for (i, j), n in count.items():
        if n >= 2 or (n and (i in loose or j in loose)):
            shared[i].add(j)
    idset = set(ids)

    def flood(start, allowed):
        dist = dict(start)
        heap = [(d, i) for i, d in dist.items()]
        heapq.heapify(heap)
        while heap:
            d, i = heapq.heappop(heap)
            if d > dist.get(i, 1e18):
                continue
            for j in shared[i]:
                if j not in allowed:
                    continue
                nd = d + math.dist(centre[i], centre[j])
                if nd < dist.get(j, 1e18) and nd <= reach_max and not blocked(centre[i], centre[j], FOOT_EXTEND):
                    dist[j] = nd
                    heapq.heappush(heap, (nd, j))
        return dist

    flats = idset - set(ramps)
    seeds = {i: 0.0 for i in ids if cand[i][2]}
    first = flood(seeds, flats | set(seeds))
    accepted = {r for r in ramps if r in idset and ramps[r] <= RAMP_RISE and sum(1 for j in shared[r] if j in flats) >= 2 and any(j in first for j in shared[r])}
    second = flood(first, flats | accepted | set(seeds))
    if vroad and accepted:
        pos = [(r.ref[0], r.ref[2]) for r in vroad]
        where = {}

        def locate(i):
            if i not in where:
                x, z = centre[i][0], centre[i][2]
                k = min(range(len(pos)), key=lambda n: (pos[n][0] - x) ** 2 + (pos[n][1] - z) ** 2)
                v = vroad[k]
                ext = [(q[0] - v.ref[0]) * v.right[0] + (q[2] - v.ref[2]) * v.right[2] for q in cand[i][0]]
                side = 1 if sum(ext) >= 0 else -1
                where[i] = (side, k, max(e * side for e in ext))
            return where[i]

        def outline(members):
            out = {}
            for i in members:
                side, k, e = locate(i)
                out[(side, k)] = max(out.get((side, k), 0.0), e)
            return out
        out_with, out_without = outline(second), outline(first)
        bumped = set()
        for side in (1, -1):
            gain = {k: out_with.get((side, k), 0.0) - out_without.get((side, k), 0.0) for k in range(len(pos))}
            k = 0
            while k < len(pos):
                if gain[k] > BUMP_JUMP:
                    k1 = k
                    while k1 + 1 < len(pos) and gain[k1 + 1] > BUMP_JUMP:
                        k1 += 1
                    if k1 - k + 1 <= BUMP_LENGTH and gain.get(k - 1, 0) <= 1.0 and gain.get(k1 + 1, 0) <= 1.0:
                        bumped.update((side, n) for n in range(k, k1 + 1))
                    k = k1 + 1
                else:
                    k += 1
        drop = {r for r in accepted if (locate(r)[0], locate(r)[1]) in bumped}
        if drop:
            accepted -= drop
            second = flood(first, flats | accepted | set(seeds))
    return set(second)

def _drivable(vroad, bi, pts, margin, rise):
    cand = vroad[max(bi - 1, 0) * 8:(bi + 2) * 8]
    for q in pts:
        v = min(cand, key=lambda r: (r.ref[0] - q[0]) ** 2 + (r.ref[2] - q[2]) ** 2)
        lat = (q[0] - v.ref[0]) * v.right[0] + (q[2] - v.ref[2]) * v.right[2]
        if not -(v.left_wall + margin) <= lat <= v.right_wall + margin or (rise is not None and abs(q[1] - v.ref[1]) > rise):
            return False
    return True

def _cut_to_fences(polys, cand, fence_at, snow, vroad_extra=None):
    right = [(s_, lo) for s_, lo, hi in fence_at if lo > 0.5]
    left = [(s_, -hi) for s_, lo, hi in fence_at if hi < -0.5]
    out = list(polys)
    for idx, s_, hi, lo, rw, lw in cand:
        beyond = False
        if vroad_extra is not None:
            beyond = lo > 0 and lo > rw + vroad_extra or hi < 0 and -hi > lw + vroad_extra
        if hi > 0.5:
            near = [d for f, d in right if abs(f - s_) <= 3.0]
            beyond |= bool(near) and hi > min(near) + 0.4 and lo >= min(near) - 0.5
        if lo < -0.5:
            near = [d for f, d in left if abs(f - s_) <= 3.0]
            beyond |= bool(near) and -lo > min(near) + 0.4 and hi <= -min(near) + 0.5
        if beyond:
            p, pts, cls, road, dy, cols = out[idx]
            out[idx] = (p, pts, {'road': 'ground', 'snow': 'snowedge'}.get(cls, cls), road, dy, cols)
    return out

def _bright(e):
    px = [q for q in e.pixels if q[0] > 128]
    return sum(q[1] + q[2] + q[3] for q in px) / (3.0 * len(px)) if px else 0.0

def _pow2(n):
    lo = 1 << (n.bit_length() - 1)
    return lo if n - lo <= 2 * lo - n else 2 * lo

def _apron(F, frame, nblocks, tex):
    out = []
    edges = {1: [], -1: []}
    for k in range(min(nblocks * 8, len(F['vroad']))):
        v = F['vroad'][k]
        b = F['blocks'][k // 8]
        rx, rz = v.right[0], v.right[2]
        fx, fz = v.forward[0], v.forward[2]
        near = []
        for q in b.vertices:
            along = (q[0] - v.ref[0]) * fx + (q[2] - v.ref[2]) * fz
            if abs(along) <= 3.5:
                near.append(((q[0] - v.ref[0]) * rx + (q[2] - v.ref[2]) * rz, q))
        for side in (1, -1):
            c = [(lat * side, q) for lat, q in near if lat * side > ROAD_HALF_WIDTH]
            if c:
                lat, q = max(c, key=lambda t: t[0])
                edges[side].append((k, q, (rx * side, rz * side)))
            else:
                edges[side].append((k, None, None))
    t = tex[APRON_TEXTURE]
    for side in (1, -1):
        e = edges[side]
        for a, b in zip(e, e[1:]):
            if a[1] is None or b[1] is None or b[0] != a[0] + 1:
                continue
            def outer(edge):
                _, q, d = edge
                n = math.hypot(*d) or 1.0
                return (q[0] + d[0] / n * APRON_LENGTH, q[1] - APRON_DROP, q[2] + d[1] / n * APRON_LENGTH)
            pts = [a[1], b[1], outer(b), outer(a)]
            seg = math.dist(a[1], b[1]) / 8.0
            uv = [(0.0, 0.0), (seg, 0.0), (seg, APRON_LENGTH / 8.0), (0.0, APRON_LENGTH / 8.0)]
            ref = frame.point(F['vroad'][a[0]].ref)
            out.append((_Flat(APRON_TEXTURE, uv), pts, 'ground', (ref[0], 1e9, ref[2]), 0.0, [0xFFFFFFFF] * 4))
    return out

class _Barrier:

    def __init__(self):
        self.vertex, self.texflags, self.texture_id, self.anim = (0, 1, 2, 3), 0x8000, BARRIER_ID, 0

def _barriers(F, frame, nblocks):
    out = []
    vr = F['vroad'][:nblocks * 8]
    for side in (-1, 1):
        for a, b in zip(vr, vr[1:]):
            def edge(v):
                d = max(v.left_wall if side < 0 else v.right_wall, BARRIER_MIN)
                return (v.ref[0] + v.right[0] * d * side, v.ref[1], v.ref[2] + v.right[2] * d * side)
            pa, pb = edge(a), edge(b)
            pts = [(pa[0], pa[1] + BARRIER_BOTTOM, pa[2]), (pb[0], pb[1] + BARRIER_BOTTOM, pb[2]),
                   (pb[0], pb[1] + BARRIER_TOP, pb[2]), (pa[0], pa[1] + BARRIER_TOP, pa[2])]
            ref = frame.point(a.ref)
            out.append((_Barrier(), pts, 'barrier', (ref[0], ref[1], ref[2]), 0.0, [0xFFFFFFFF] * 4))
    return out

class _Floor:

    _solid = '__gen__'

    def __init__(self, uv, texture):
        self.vertex, self.texflags, self.texture_id, self.anim, self.uv = (0, 1, 2, 3), 0, texture, 0, uv

def _foot(q, road):
    i = min(range(4), key=lambda k: q[k][1] + q[(k + 1) % 4][1])
    a, b = q[i], q[(i + 1) % 4]
    ex, ez = b[0] - a[0], b[2] - a[2]
    n = math.hypot(ex, ez)
    if n < 1e-3:
        return None
    nx, nz = -ez / n, ex / n
    if (road[0] - a[0]) * nx + (road[2] - a[2]) * nz < 0:
        nx, nz = -nx, -nz
    return a, b, nx, nz

class _Order:

    def __init__(self, p, idx):
        uv = getattr(p, 'uv', None) or corner_uvs(p.texflags)
        self.vertex = tuple(p.vertex[i] for i in idx)
        self.uv = [uv[i] for i in idx]
        self.texflags, self.texture_id, self.anim = p.texflags, p.texture_id, getattr(p, 'anim', 0)
        s = getattr(p, '_solid', None)
        if s is not None:
            self._solid = s
        s = getattr(p, '_tunnel', None)
        if s is not None:
            self._tunnel = s
        s = getattr(p, '_wl', None)
        if s is not None:
            self._wl = s

def _floors(polys, frame, mode, mirror, fence_strips, white_solid=False):
    out = []
    for item in polys:
        p, pts, cls, road, dy, cols = item
        if cls not in ('fence', 'barrier'):
            out.append(item)
            continue
        if cls == 'fence' and white_solid and getattr(p, '_solid', None) is None:
            out.append(item)
            continue
        q = [frame.point(x) for x in pts]
        if cls == 'fence':
            e = (0, 1, 2) if not mirror else (0, 3, 2)
            n = _cross([q[e[1]][k] - q[e[0]][k] for k in range(3)], [q[e[2]][k] - q[e[0]][k] for k in range(3)])
            c = [sum(x[k] for x in q) / 4 for k in range(3)]
            if -sum(n[k] * (road[k] - c[k]) for k in (0, 2)) < 0:
                p, pts, cols = _Order(p, (0, 3, 2, 1)), [pts[i] for i in (0, 3, 2, 1)], [cols[i] for i in (0, 3, 2, 1)]
                q = [q[i] for i in (0, 3, 2, 1)]
            out.append((p, pts, 'fence', road, dy, cols))
            if not fence_strips or min(x[1] for x in q) > road[1] + CLEARANCE:
                continue
        else:
            out.append(item)
        f = _foot(q, road)
        if f is None:
            continue
        a, b, nx, nz = f
        if mode == 'away':
            nx, nz = -nx, -nz
        w = FLOOR_WIDTH
        drop = -0.3 if mode == 'sink' else 0.0
        c = (b[0] + nx * w, b[1] + drop, b[2] + nz * w)
        d = (a[0] + nx * w, a[1] + drop, a[2] + nz * w)
        fl = _Floor([(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], BARRIER_ID)
        fl._foot = True
        out.append((fl, [a, b, c, d], 'floorx', road, 0.0, [0xFFFFFFFF] * 4))
    return out

def _blend_safe(px, w, h):
    if not (any(p[0] == 0 for p in px) and any(p[0] >= 128 for p in px)):
        return px
    out = list(px)
    seen = {i for i, p in enumerate(px) if p[0] >= 128}
    frontier = list(seen)
    while frontier:
        nxt = []
        for i in frontier:
            x, y = i % w, i // w
            for j in (i - 1 if x else -1, i + 1 if x + 1 < w else -1,
                      i - w if y else -1, i + w if y + 1 < h else -1):
                if 0 <= j < len(out) and j not in seen:
                    seen.add(j)
                    out[j] = (out[j][0], out[i][1], out[i][2], out[i][3])
                    nxt.append(j)
        frontier = nxt
    return out

def _upsample(px, w, h, n):
    while n > 1 and max(w, h) * n > SPRITE_MAX:
        n //= 2
    if n == 1:
        return px, w, h
    out = []
    for y in range(h):
        line = [p for p in px[y * w:(y + 1) * w] for _ in range(n)]
        for _ in range(n):
            out.extend(line)
    return out, w * n, h * n

def _flow_uv(uv, q):
    y0 = [q[k][1] for k in range(4) if uv[k][1] <= 0.0]
    y1 = [q[k][1] for k in range(4) if uv[k][1] >= 1.0]
    if y0 and y1 and sum(y0) / len(y0) > sum(y1) / len(y1) + 0.01:
        return [(a, 1.0 - b) for a, b in uv]
    return uv

def _upright_card(q):
    xz = [(v[0], v[2]) for v in q]
    (ax, az), (bx, bz) = max(((xz[i], xz[j]) for i in range(4) for j in range(i + 1, 4)),
                             key=lambda t: math.dist(*t))
    span = math.hypot(bx - ax, bz - az)
    return span >= 0.3 and all(abs((bx - ax) * (z - az) - (bz - az) * (x - ax)) <= 0.2 * span for x, z in xz)

def _flags(cls, alpha_flags, overhead_static=False):
    if cls in ('alpha', 'ray', 'uvflow') and alpha_flags is not None:
        return alpha_flags
    if cls == 'fence':
        return 0x611
    if cls == 'alpha':
        return 0x601
    if cls == 'uvflow':
        return 0x601
    if cls == 'sea':
        return 0x4601
    if cls == 'overhead' and overhead_static:
        return 0x10610
    return MIDGROUND_FLAGS if cls in ('overhead', 'ray', 'occluder') else 0x10610
