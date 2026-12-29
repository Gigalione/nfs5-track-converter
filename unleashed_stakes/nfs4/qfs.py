import struct
from typing import NamedTuple

from nfs5 import refpack

class Entry(NamedTuple):
    name: str
    width: int
    height: int
    pixels: list
    text: str

def _argb1555(v):
    a = 255 if v & 0x8000 else 0
    c = lambda x: (x << 3) | (x >> 2)
    return (a, c((v >> 10) & 31), c((v >> 5) & 31), c(v & 31))

def _rgb565(v):
    return (255, ((v >> 11) << 3) | (v >> 13), (((v >> 5) & 63) << 2) | ((v >> 9) & 3), ((v & 31) << 3) | ((v & 31) >> 2))

def _palette(code, data):
    if code == 0x2D:
        return [_argb1555(v) for v in struct.unpack('<%dH' % (len(data) // 2), data)]
    if code == 0x29:
        return [_rgb565(v) for v in struct.unpack('<%dH' % (len(data) // 2), data)]
    if code == 0x2A:
        return [(data[i + 3], data[i + 2], data[i + 1], data[i]) for i in range(0, len(data) - 3, 4)]
    if code == 0x24:
        return [(255, data[i + 2], data[i + 1], data[i]) for i in range(0, len(data) - 2, 3)]
    raise ValueError('palette code %02x' % code)

def load(path):
    r = refpack.decompress(open(path, 'rb').read()) if open(path, 'rb').read(2)[1] == 0xFB else open(path, 'rb').read()
    assert r[:4] == b'SHPI'
    n = struct.unpack_from('<I', r, 8)[0]
    out = []
    for i in range(n):
        name = r[16 + 8 * i:20 + 8 * i].decode('latin1')
        off = struct.unpack_from('<I', r, 20 + 8 * i)[0]
        pix = None
        pal = None
        text = ''
        while True:
            code = r[off]
            nxt = int.from_bytes(r[off + 1:off + 4], 'little')
            w, h = struct.unpack_from('<HH', r, off + 4)
            body = r[off + 16:off + (nxt if nxt else len(r) - off)]
            if code == 0x7B:
                pix = (w, h, 'idx', body[:w * h])
            elif code == 0x78:
                pix = (w, h, 'px', [_rgb565(v) for v in struct.unpack_from('<%dH' % (w * h), body)])
            elif code == 0x7E:
                pix = (w, h, 'px', [_argb1555(v) for v in struct.unpack_from('<%dH' % (w * h), body)])
            elif code == 0x7D:
                pix = (w, h, 'px', [(body[4 * k + 3], body[4 * k + 2], body[4 * k + 1], body[4 * k]) for k in range(w * h)])
            elif code == 0x7F:
                pix = (w, h, 'px', [(255, body[3 * k + 2], body[3 * k + 1], body[3 * k]) for k in range(w * h)])
            elif code == 0x6F:
                text = r[off + 8:off + 8 + w].split(b'\0')[0].decode('latin1').strip()
            elif code in (0x2D, 0x29, 0x2A, 0x24):
                pal = _palette(code, body[:{0x2D: 512, 0x29: 512, 0x2A: 1024, 0x24: 768}[code]])
            if not nxt:
                break
            off += nxt
        if pix is None:
            out.append(Entry(name, 0, 0, [], text))
            continue
        w, h, kind, data = pix
        if kind == 'idx':
            data = [pal[b] if pal and b < len(pal) else (255, b, b, b) for b in data]
        out.append(Entry(name, w, h, data, text))
    return out

def _mirrored(t):
    w, h = t.width, t.height
    return [t.pixels[y * w + (w - 1 - x)] for y in range(h) for x in range(w)]

def mirror_copies(textures):
    if any(t.text for t in textures):
        return {i for i, t in enumerate(textures) if t.text == '<mirrored>'}
    flagged = [i for i, t in enumerate(textures) if t.text]
    skip, used = set(), set()
    for j in flagged:
        for i in flagged:
            if i < j and i not in used and j not in skip and textures[i].name == textures[j].name \
                    and textures[i].width == textures[j].width and textures[j].pixels == _mirrored(textures[i]):
                skip.add(j)
                used.update((i, j))
                break
    for j in flagged:
        if j in used:
            continue
        for i in flagged:
            if i < j and i not in used and textures[i].name == textures[j].name:
                skip.add(j)
                used.update((i, j))
                break
    return skip

def by_id(textures):
    skip = mirror_copies(textures)
    out = {}
    for i, t in enumerate(textures):
        if i not in skip:
            out[len(out)] = t
    return out
