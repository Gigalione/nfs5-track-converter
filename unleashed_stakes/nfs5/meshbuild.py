import math
import struct

from .crp import NewArticle, NewPart

_BASE_FLAGS = 0x610
MAX_RP_CORNERS = 252
LEVEL_RECORD = struct.pack('<3I', 1, 0x0FFF0000, 10000 << 16)

def _base(vertices, collision=None, flags=_BASE_FLAGS, distance=10000 << 16):
    xs, ys, zs = zip(*vertices)
    n = len(vertices)
    cx, cy, cz = sum(xs) / n, sum(ys) / n, sum(zs) / n
    r = max(math.dist(v, (cx, cy, cz)) for v in vertices)
    b = bytearray(112)
    struct.pack_into('<5I', b, 0, flags, 0, 0, 1, 1)
    struct.pack_into('<15f', b, 0x14, min(xs), min(ys), min(zs), max(xs), max(ys), max(zs), cx, cy, cz, 1.0, r, r, 0, 0, 0)
    if collision:
        b[0x44:0x48] = collision
    b[0x64:0x64 + 12] = struct.pack('<3I', 1, 0x0FFF0000, distance)
    return bytes(b)

def _rp(material, sphere, n, fdlen, vulen, tvlen, fdoff, vuoff=0, tvoff=0, tpl=None, soup=False):
    w0hi, fdid, vuid, tvid = tpl if tpl else (0x02020000, 9, 0xA, 0xB)
    h = bytearray(0x60)
    struct.pack_into('<2I', h, 0, w0hi | 3, 0x80000000 | material)
    struct.pack_into('<4f', h, 8, *sphere)
    aux = (0, 0xFFFF0000, 0xFFFF0000) if soup else (2, 0x00010000, 0)
    struct.pack_into('<4I', h, 0x20, 0, 0, 3, aux[0])
    struct.pack_into('<4I', h, 0x30, fdid, fdoff, fdlen | (3 << 16), 0xFFFF0000)
    struct.pack_into('<4I', h, 0x40, vuid, vuoff, vulen | (2 << 16), aux[1])
    struct.pack_into('<4I', h, 0x50, tvid, tvoff, tvlen, aux[2])
    if soup:
        return h
    h += bytearray(16)
    struct.pack_into('<4I', h, 0x60, 0x49760001, 0, 0x49750001, n)
    return h

def mesh_article(name, tris, material, collision=None, flags=_BASE_FLAGS, distance=10000 << 16, tpl=None, soup=False):
    if soup:
        vl = [c[0] for tri in tris for c in tri]
        ul = [c[1] for tri in tris for c in tri]
        cols = [c[2] if len(c) > 2 else 0xFFFFFFFF for tri in tris for c in tri]
        vidx = uidx = None
    else:
        verts, uvs, vidx, uidx, cols = {}, {}, [], [], []
        for tri in tris:
            for corner in tri:
                p, uv = corner[0], corner[1]
                vidx.append(verts.setdefault(p, len(verts)))
                uidx.append(uvs.setdefault(uv, len(uvs)))
                cols.append(corner[2] if len(corner) > 2 else 0xFFFFFFFF)
        assert len(verts) <= 256 and len(uvs) <= 256, 'split the mesh: u8 indices'
        vl = sorted(verts, key=verts.get)
        ul = sorted(uvs, key=uvs.get)
    n = len(cols)
    tv = b''.join(struct.pack('<4f', x, y, z, 1.0) for x, y, z in vl)
    vu = b''.join(struct.pack('<2f', u, v) for u, v in ul)
    fd = struct.pack('<%dI' % n, *cols)
    cx = sum(p[0] for p in vl) / len(vl)
    cy = sum(p[1] for p in vl) / len(vl)
    cz = sum(p[2] for p in vl) / len(vl)
    r = max(math.dist(p, (cx, cy, cz)) for p in vl)
    rp = bytes(_rp(material, (cx, cy, cz, r), n, len(fd), len(vu), len(tv), 0, tpl=tpl, soup=soup))
    if vidx:
        rp += bytes(vidx) + bytes(uidx)
    nm = name.encode('latin1') + b'\0'
    parts = [
        NewPart(b'esaB', 0, 0xEA, 0, _base(vl, collision, flags, distance)),
        NewPart(b'emaN', 0, 0xFA, 0, nm),
        NewPart('fd', 0, 0x03, n, fd),
        NewPart('rp', 0, 0x03, n, rp),
        NewPart('vu', 0, 0x03, len(ul), vu),
        NewPart('tv', 0, 0x03, len(vl), tv),
    ]
    return NewArticle(parts)

def light_part(flare, position, index=0):
    key = struct.unpack('<I', flare.encode('latin1')[::-1])[0]
    rec = struct.pack('<2I3fI3f2I', 2, 0, position[0], position[1], position[2],
                      0, 0.0, 1.0, 0.0, key, 0x3F800000)
    return NewPart(b'fe', index, 0xF3, 1, rec)

def animated_article(name, groups, frames, flags=0x610, distance=3000 << 16):
    art = rigid_article(name, groups, 'ANIM', (0, 0, 0), flags, distance)
    parts = [p for p in art.parts if p.tag != 'rt']
    base = next(p for p in parts if p.tag == b'esaB')
    b = bytearray(base.payload)
    b[0x44:0x48] = b'\0\0\0\0'
    base.payload = bytes(b)
    n = len(frames)
    head = [NewPart('nA', 0x696d, 0xEA, 1, struct.pack('<4I', n, 0, 0, 0)),
            NewPart('nA', 0x7174, 0xEA, n, b''.join(struct.pack('<13f', *f) for f in frames))]
    return NewArticle(head + parts)

def rigid_article(name, groups, tag, position, flags=0x601, distance=250 << 16):
    verts, uvs, parts_ = {}, {}, []
    for group in groups:
        material, tris = group[0], group[1]
        tpl = group[2] if len(group) > 2 else None
        vidx, uidx, cols = [], [], []
        for tri in tris:
            for corner in tri:
                vidx.append(verts.setdefault(corner[0], len(verts)))
                uidx.append(uvs.setdefault(corner[1], len(uvs)))
                cols.append(corner[2] if len(corner) > 2 else 0xFFFFFFFF)
        parts_.append((material, tpl, vidx, uidx, struct.pack('<%dI' % len(cols), *cols)))
    parts_ = [(material, tpl, vidx[c0:c0 + MAX_RP_CORNERS], uidx[c0:c0 + MAX_RP_CORNERS],
               struct.pack('<%dI' % (len(cols_c)), *cols_c))
              for material, tpl, vidx, uidx, g_fd in parts_
              for cols in (struct.unpack('<%dI' % (len(g_fd) // 4), g_fd),)
              for c0 in range(0, len(vidx), MAX_RP_CORNERS)
              for cols_c in (cols[c0:c0 + MAX_RP_CORNERS],)]
    assert len(verts) <= 256 and len(uvs) <= 256, 'split the object: u8 indices'
    vl = sorted(verts, key=verts.get)
    ul = sorted(uvs, key=uvs.get)
    tv = b''.join(struct.pack('<4f', x, y, z, 1.0) for x, y, z in vl)
    vu = b''.join(struct.pack('<2f', u, v) for u, v in ul)
    fd, rps = b'', []
    for k, (material, tpl, vidx, uidx, g_fd) in enumerate(parts_):
        used = sorted(set(vidx))
        cx, cy, cz = (sum(vl[i][c] for i in used) / len(used) for c in range(3))
        r = max(math.dist(vl[i], (cx, cy, cz)) for i in used)
        head = _rp(material, (cx, cy, cz, r), len(vidx), len(g_fd), (max(uidx) + 1) * 8, (max(vidx) + 1) * 16,
                   len(fd), 0, 0, tpl=tpl)
        rps.append(NewPart('rp', k, 0x03, len(vidx), bytes(head) + bytes(vidx) + bytes(uidx)))
        fd += g_fd
    nm = name.encode('latin1') + b'\0'
    matrix = struct.pack('<16f', 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, position[0], position[1], position[2], 1)
    parts = [NewPart(b'esaB', 0, 0xEA, 0, _base(vl, tag.encode('latin1'), flags, distance)),
             NewPart(b'emaN', 0, 0xFA, 0, nm),
             NewPart('fd', 0, 0x03, len(fd) // 4, fd)] + rps + [
             NewPart('rt', 0, 0x03, 1, matrix),
             NewPart('vu', 0, 0x03, len(vu) // 8, vu),
             NewPart('tv', 0, 0x03, len(tv) // 16, tv)]
    return NewArticle(parts)

def multi_article(name, groups, flags=_BASE_FLAGS, distance=10000 << 16):
    art = rigid_article(name, groups, '\0\0\0\0', (0, 0, 0), flags, distance)
    parts = [p for p in art.parts if p.tag != 'rt']
    base = next(p for p in parts if p.tag == b'esaB')
    b = bytearray(base.payload)
    b[0x44:0x48] = b'\0\0\0\0'
    base.payload = bytes(b)
    return NewArticle(parts)

def quad(a, b, c, d, uvs=((0, 0), (1, 0), (1, 1), (0, 1)), double_sided=True, colors=None):
    k = colors or (None,) * 4
    pt = lambda p, u, col: (p, u) if col is None else (p, u, col)
    A, B, C, D = (pt(a, uvs[0], k[0]), pt(b, uvs[1], k[1]), pt(c, uvs[2], k[2]), pt(d, uvs[3], k[3]))
    t = [(A, B, C), (A, C, D)]
    if double_sided:
        t += [tuple(reversed(x)) for x in t]
    return t

def box(x0, y0, z0, x1, y1, z1, tile=4.0):
    p = lambda x, y, z: (x, y, z)
    c = [p(x0, y0, z0), p(x1, y0, z0), p(x1, y0, z1), p(x0, y0, z1),
         p(x0, y1, z0), p(x1, y1, z0), p(x1, y1, z1), p(x0, y1, z1)]
    t = []
    for q in ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)):
        t += quad(c[q[0]], c[q[3]], c[q[2]], c[q[1]], uvs=((0, 0), (0, 1), (1, 1), (1, 0)), double_sided=False)
    return t

def ramp(x0, z0, x1, z1, y0, y1):
    a, b = (x0, y0, z0), (x1, y0, z0)
    c, d = (x1, y1, z1), (x0, y1, z1)
    t = quad(a, b, c, d, uvs=((0, 0), (1, 0), (1, 4), (0, 4)))
    low_l, low_r = (x0, y0, z1), (x1, y0, z1)
    t += quad(d, c, low_r, low_l, uvs=((0, 0), (1, 0), (1, 1), (0, 1)))
    return t
