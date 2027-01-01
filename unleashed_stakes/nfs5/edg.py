import math
import struct

from .crp import misc_entries

COINCIDE = 0.02
MAX_EXTENT = 100.0

class Segment:
    __slots__ = ('word', 'p1', 'p2')

    def __init__(self, word, p1, p2):
        self.word = word
        self.p1 = tuple(float(v) for v in p1)
        self.p2 = tuple(float(v) for v in p2)

    def __eq__(self, o):
        return isinstance(o, Segment) and (self.word, self.p1, self.p2) == (o.word, o.p1, o.p2)

    def __repr__(self):
        return 'Segment(0x%02x, %r, %r)' % (self.word, self.p1, self.p2)

class EdgeFile:

    def __init__(self, segments=(), header=None):
        self.segments = list(segments)
        self.header = len(self.segments) if header is None else header

    @classmethod
    def parse(cls, data):
        if (len(data) - 4) % 28:
            raise ValueError('%d bytes after the header: not whole 28-byte records' % (len(data) - 4))
        header = struct.unpack_from('<I', data, 0)[0]
        out = []
        for o in range(4, len(data) - 27, 28):
            word, ax, ay, az, bx, by, bz = struct.unpack_from('<I6f', data, o)
            out.append(Segment(word & 0xFF, (ax, ay, az), (bx, by, bz)))
        return cls(out, header)

    def tobytes(self):
        return struct.pack('<I', len(self.segments)) + b''.join(
            struct.pack('<I6f', s.word, *s.p1, *s.p2) for s in self.segments)

    def __len__(self):
        return len(self.segments)

def _pool_at(parts, off, stride):
    pos = 0
    for k, p in enumerate(parts):
        if off < pos + p.count * stride:
            return k, (off - pos) // stride
        pos += p.count * stride
    return len(parts) - 1, 0

def faces(crp):
    mats = {}
    out = []

    def flags_of(mi):
        key = bytes([mi & 255, mi >> 8]) + b'tm'
        if key not in mats:
            mats[key] = None
            for e in misc_entries(crp).get(key, ()):
                mats[key] = struct.unpack_from('<I', crp.raw, e['data'])[0]
                break
        return mats[key]

    for ai, a in enumerate(crp.articles):
        if not a.parts_of('tv') or not a.parts_of('rp') or a.parts_of('rt'):
            continue
        base = bytes(a.parts_of(b'esaB')[0].data)
        if struct.unpack_from('<I', base, 0)[0] & (0x8000 | 0x2000):
            continue
        pose = None
        na = a.parts_of('nA')
        if len(na) == 2 and len(na[1].data) >= 52:
            pose = struct.unpack_from('<7f', bytes(na[1].data), 0)
        tvs = {}
        for rp in a.parts_of('rp'):
            d = bytes(rp.data)
            soup = len(d) == 0x60
            if not soup:
                if len(d) < 0x70:
                    continue
                n = struct.unpack_from('<I', d, 0x6c)[0]
                if len(d) < 0x70 + n or n % 3:
                    continue
                ti = struct.unpack_from('<I', d, 0x5c)[0]
                vbase = struct.unpack_from('<I', d, 0x54)[0] // 16
                vidx = d[0x70:0x70 + n]
            else:
                n = rp.count
                if n % 3:
                    continue
                ti, vbase = _pool_at(a.parts_of('tv'), struct.unpack_from('<I', d, 0x54)[0], 16)
                vidx = range(n)
            if ti >= len(a.parts_of('tv')):
                continue
            if ti not in tvs:
                tvs[ti] = crp.vertices(a.parts_of('tv')[ti])
            V = tvs[ti]
            if pose:
                qx, qy, qz, qw, px, py, pz = pose
                cache = {}

                def vert(i, cache=cache, pose=pose):
                    if i not in cache:
                        x, y, z = V[i][:3]
                        tx = 2 * (qy * z - qz * y)
                        ty = 2 * (qz * x - qx * z)
                        tz = 2 * (qx * y - qy * x)
                        cache[i] = (x + qw * tx + (qy * tz - qz * ty) + px,
                                    y + qw * ty + (qz * tx - qx * tz) + py,
                                    z + qw * tz + (qx * ty - qy * tx) + pz)
                    return cache[i]
            else:
                def vert(i, V=V):
                    return V[i][:3]
            fl = flags_of(struct.unpack_from('<I', d, 4)[0] & 0xFFFF)
            if fl is None:
                continue
            for t in range(0, n, 3):
                out.append(((vert(vbase + vidx[t]), vert(vbase + vidx[t + 1]), vert(vbase + vidx[t + 2])), fl))
    return out

def from_track(crp):
    solid = [f for f in faces(crp) if f[1] & 0xF]
    non = [f for f in faces(crp) if not f[1] & 0xF]
    k = 1.0 / COINCIDE
    grid = {}
    for j, (tri, _fl) in enumerate(non):
        for c in tri:
            key = (math.floor(c[0] * k), math.floor(c[1] * k), math.floor(c[2] * k))
            grid.setdefault(key, []).append((j, c))
    segs, seen = [], set()
    for tri, fl in solid:
        hit = {}
        for i in range(3):
            c = tri[i]
            bx, by, bz = math.floor(c[0] * k), math.floor(c[1] * k), math.floor(c[2] * k)
            for dx in (bx - 1, bx, bx + 1):
                for dy in (by - 1, by, by + 1):
                    for dz in (bz - 1, bz, bz + 1):
                        for j, o in grid.get((dx, dy, dz), ()):
                            if (abs(o[0] - c[0]) < COINCIDE and abs(o[1] - c[1]) < COINCIDE
                                    and abs(o[2] - c[2]) < COINCIDE):
                                hit.setdefault(j, set()).add(i)
        for j, corners in hit.items():
            if len(corners) != 2:
                continue
            i0, i1 = sorted(corners)
            a, b, c = tri
            forward = ((b[0] - a[0]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[0] - a[0])) > 0.0
            if (i0, i1) == (0, 2):
                forward = not forward
            a, b = (tri[i0], tri[i1]) if forward else (tri[i1], tri[i0])
            if abs(a[0] - b[0]) > MAX_EXTENT or abs(a[2] - b[2]) > MAX_EXTENT:
                continue
            key = (a, b)
            if key in seen:
                continue
            seen.add(key)
            segs.append(Segment(fl & 0xFF, a, b))
    return EdgeFile(segs)
