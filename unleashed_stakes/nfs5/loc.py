import struct

def parse(data):
    assert data[:4] == b'LOCH'
    hsize, ver, nlang = struct.unpack_from('<3I', data, 4)
    offs = list(struct.unpack_from('<%dI' % nlang, data, 16))
    assert data[hsize:hsize + 4] == b'LOCI'
    isize, count = struct.unpack_from('<2I', data, hsize + 4)
    ids = [struct.unpack_from('<HH', data, hsize + 12 + 4 * i) for i in range(count + 1)]
    langs = []
    for o in offs:
        assert data[o:o + 4] == b'LOCL'
        size, _, cnt = struct.unpack_from('<3I', data, o + 4)
        so = struct.unpack_from('<%dI' % cnt, data, o + 16)
        strs = []
        for s in so:
            e = data.index(b'\0', o + s)
            strs.append(data[o + s:e])
        langs.append(strs)
    return ids, langs

def build(ids, langs):
    count = len(ids) - 1
    out = bytearray()
    nlang = len(langs)
    hsize = 16 + 4 * nlang
    loci = bytearray(b'LOCI' + struct.pack('<2I', 16 + 4 * count, count))
    for a, b in ids:
        loci += struct.pack('<HH', a, b)
    blocks = []
    for strs in langs:
        base = 16 + 4 * count
        body = bytearray()
        offs = []
        for s in strs:
            offs.append(base + len(body))
            body += s + b'\0'
        body += b'\0' * (-(base + len(body)) % 4)
        blk = bytearray(b'LOCL' + struct.pack('<3I', base + len(body), 0, count))
        blk += struct.pack('<%dI' % count, *offs) + body
        blocks.append(bytes(blk))
    pos = hsize + len(loci)
    offs = []
    for b in blocks:
        offs.append(pos)
        pos += len(b)
    out += b'LOCH' + struct.pack('<3I', hsize, 1, nlang) + struct.pack('<%dI' % nlang, *offs)
    out += loci
    for b in blocks:
        out += b
    return bytes(out)

def add_string(ids, langs, sid, texts):
    if isinstance(texts, bytes):
        texts = [texts] * len(langs)
    ordinal = len(langs[0])
    for l, t in zip(langs, texts):
        l.append(t)
    ids.append((sid, ordinal))
    ids.sort()
