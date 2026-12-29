import struct
from dataclasses import dataclass, field

POLY = struct.Struct('<4HHHB')
CHUNK_NAMES = ['low_track', 'low_misc', 'med_track', 'med_misc', 'high_track', 'high_misc',
               'lanes', 'high_misc1', 'high_misc2', 'high_misc3', 'high_misc4']

@dataclass
class Polygon:
    vertex: tuple
    texture: int
    texflags: int
    anim: int

    @property
    def texture_id(self):
        return self.texture & 0x7FF

@dataclass
class VRoad:
    ref: tuple
    normal: tuple
    forward: tuple
    right: tuple
    left_wall: float
    right_wall: float

@dataclass
class XObject:
    type: int
    index: int
    pt: tuple
    vertices: list
    polygons: list
    shading: list = field(default_factory=list)
    anim: tuple = None
    special: tuple = None

@dataclass
class Light:
    pt: tuple
    type: int
    flags: int

@dataclass
class Block:
    centre: tuple
    vertices: list
    chunks: list
    xobjs: list = field(default_factory=list)
    nbd: list = field(default_factory=list)
    shading: list = field(default_factory=list)
    lights: list = field(default_factory=list)

def read_poly(r):
    a, b, c, d, tex, fl, anim = r.take('<4HHHB')
    return Polygon((a, b, c, d), tex, fl, anim)

class Reader:
    def __init__(self, data):
        self.d = data
        self.p = 0

    def take(self, fmt):
        s = struct.Struct(fmt)
        v = s.unpack_from(self.d, self.p)
        self.p += s.size
        return v

    def skip(self, n):
        self.p += n
        assert self.p <= len(self.d)

def _xobj_chunk(r, n):
    objs = []
    hdrs = [r.take('<3I3f3I2I2I') for _ in range(n)]
    out = []
    for h in hdrs:
        typ, idx, _u1, x, y, z, _size, _u2, nv, _a, _b, npoly, _u4 = h
        anim = special = None
        if typ == 3:
            _unk, _t, _id, nkey, delay = r.take('<HBBHH')
            keys = [r.take('<3i4h') for _ in range(nkey)]
            anim = (delay, [((k[0] / 65536.0, k[1] / 65536.0, k[2] / 65536.0), (k[3] / 16384.0, k[4] / 16384.0, k[5] / 16384.0, k[6] / 16384.0))
                            for k in keys])
        elif typ == 6:
            f = r.take('<16f2I')
            special = (f[3], f[13:16], f[4:13])
            x, y, z = f[0:3]
        verts = [r.take('<3f') for _ in range(nv)]
        if special:
            m = special[2]
            verts = [(m[0] * q[0] + m[3] * q[1] + m[6] * q[2], m[1] * q[0] + m[4] * q[1] + m[7] * q[2],
                      m[2] * q[0] + m[5] * q[1] + m[8] * q[2]) for q in verts]
        shade = list(r.take('<%dI' % nv)) if nv else []
        polys = [read_poly(r) for _ in range(npoly)]
        out.append(XObject(typ, idx, (x, y, z), verts, polys, shade, anim, special))
    return out

def parse(data):
    r = Reader(data)
    r.skip(28)
    (nblk,) = r.take('<I')
    nblk += 1
    (nvroad,) = r.take('<I')
    assert (nvroad + 7) // 8 == nblk, (nvroad, nblk)
    vroad = []
    for _ in range(nvroad):
        f = r.take('<21f')
        vroad.append(VRoad(f[0:3], f[3:6], f[6:9], f[9:12], f[12], f[13]))
    hdrs = []
    for _ in range(nblk):
        h = r.take('<11I')
        r.skip(44)
        nvert, nhi, nlo, nmed, ndup, nobjv = r.take('<6I')
        r.skip(8)
        centre = r.take('<3f')
        r.skip(48)
        nbd = r.take('<300i')
        nobj = [r.take('<2I')[0] for _ in range(4)]
        (npolys,) = r.take('<I')
        r.skip(24)
        (_u3, npos) = r.take('<2I')
        nxobj, _ = r.take('<2I')
        npolyobj, _ = r.take('<2I')
        nsound, _ = r.take('<2I')
        nlight, _ = r.take('<2I')
        r.skip(32)
        hdrs.append(dict(sz=h, nvert=nvert, centre=centre, nbd=nbd, nobj=nobj, npolys=npolys,
                         nxobj=nxobj, npolyobj=npolyobj, nsound=nsound, nlight=nlight))
    blocks = []
    for h in hdrs:
        verts = [r.take('<3f') for _ in range(h['nvert'])]
        shading = list(r.take('<%dI' % h['nvert'])) if h['nvert'] else []
        r.skip(24 * h['npolys'])
        r.skip(20 * h['nxobj'])
        r.skip(20 * h['npolyobj'])
        r.skip(16 * h['nsound'])
        lights = []
        for _ in range(h['nlight']):
            x, y, z, typ, fl = r.take('<3i2H')
            lights.append(Light((x / 65536.0, y / 65536.0, z / 65536.0), typ, fl))
        chunks = []
        for i in range(11):
            chunks.append([read_poly(r) for _ in range(h['sz'][i])])
        xo = []
        for n in h['nobj']:
            xo.append(_xobj_chunk(r, n))
        blocks.append(Block(h['centre'], verts, chunks, xo, [b for b in h['nbd'][::2] if b != -1], shading, lights))
    globs = []
    for _ in range(2):
        (n,) = r.take('<I')
        globs.append(_xobj_chunk(r, n))
    return dict(vroad=vroad, blocks=blocks, globals=globs, nvroad=nvroad, consumed=r.p, size=len(data))
