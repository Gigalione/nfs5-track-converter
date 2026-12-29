import struct

from .crp import misc_entries

SLICE = struct.Struct('<20f')
SLICE_I = struct.Struct('<20I')

def find(crp):
    m = misc_entries(crp)
    return m[b'DmiS'][0], m[b'TmiS'][0]

def read_slices(crp):
    d, _ = find(crp)
    return [list(SLICE.unpack_from(crp.raw, d['data'] + 80 * i)) for i in range(d['length'] // 80)]

def read_groups(crp):
    d, t = find(crp)
    n = d['length'] // 80
    words = list(struct.unpack_from('<%dI' % (t['length'] // 4), crp.raw, t['data'])) if t['length'] >= 4 else []
    return words if words and all(words) and sum(words) == n else [n]

def write_slices(crp, slices):
    d, t = find(crp)
    assert len(slices) * 80 == d['length'], 'slice count change needs table relayout'
    for i, s in enumerate(slices):
        SLICE.pack_into(crp.raw, d['data'] + 80 * i, *s)

def pack_slices(points, flags=0x18000):
    out = bytearray()
    for centre, up, fwd, right, widths in points:
        out += struct.pack('<I3f3f3f3fIII4f', 0, *centre, *up, *fwd, *right, flags, 1, 1, *widths)
    return bytes(out)
