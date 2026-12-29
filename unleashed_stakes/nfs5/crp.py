import struct

from . import refpack

class Part:
    def __init__(self, crp, pos):
        self.crp = crp
        self.pos = pos
        self.w0, self.w1, self.count, self.off = struct.unpack_from('<4I', crp.raw, pos)
        b = crp.raw[pos:pos + 4]
        self.tag = b if b in (b'esaB', b'emaN') else b[2:4].decode('latin1')
        self.index = self.w0 & 0xFFFF
        self.length = self.w1 >> 8
        self.flags = self.w1 & 0xFF

    @property
    def data_pos(self):
        return self.pos + self.off

    @property
    def data(self):
        return self.crp.raw[self.data_pos:self.data_pos + self.length]

    def write(self, payload):
        assert len(payload) == self.length
        self.crp.raw[self.data_pos:self.data_pos + self.length] = payload

class Article:
    def __init__(self, crp, pos):
        self.crp = crp
        self.pos = pos
        self.tag, self.info, nparts, off = struct.unpack_from('<4sIII', crp.raw, pos)
        self.parts = [Part(crp, pos + off * 16 + 16 * k) for k in range(nparts)]

    @property
    def name(self):
        for p in self.parts:
            if p.tag == b'emaN':
                d = p.data
                return d[:d.index(b'\0')].decode('latin1') if b'\0' in d else d.decode('latin1')
        return None

    def parts_of(self, tag):
        return [p for p in self.parts if p.tag == tag]

class Crp:
    @classmethod
    def from_raw(cls, raw):
        self = cls.__new__(cls)
        self._init(bytearray(raw))
        return self

    def __init__(self, data):
        self._init(bytearray(refpack.decompress(data) if data[1:2] == b'\xfb' else data))

    def _init(self, raw):
        self.raw = raw
        self.magic, self.info, self.nmisc, aoff = struct.unpack_from('<4I', self.raw, 0)
        n = self.info >> 5
        self.articles = [Article(self, aoff * 16 + 16 * i) for i in range(n)]

    def tobytes(self, pack=False):
        return refpack.compress(bytes(self.raw)) if pack else bytes(self.raw)

    def vertices(self, part):
        assert part.tag == 'tv'
        return [struct.unpack_from('<4f', part.data, 16 * i) for i in range(part.count)]

def load(path):
    with open(path, 'rb') as f:
        return Crp(f.read())

class NewPart:
    def __init__(self, tag, index, flags, count, payload):
        self.tag, self.index, self.flags, self.count, self.payload = tag, index, flags, count, payload

    def word0(self):
        if self.tag in (b'esaB', b'emaN'):
            return struct.unpack('<I', self.tag)[0]
        t = self.tag if isinstance(self.tag, bytes) else self.tag.encode()
        return self.index | (t[0] << 16) | (t[1] << 24)

class NewArticle:
    def __init__(self, parts, info=0x1A):
        self.parts = parts
        self.info = info

def _align(n, a=16):
    return (n + a - 1) // a * a

def add_articles(crp, new_articles):
    raw = crp.raw
    n = crp.info >> 5
    k = len(new_articles)
    T = 16 + 16 * n
    base = _align(len(raw))
    blob = bytearray()
    tables = []
    for art in new_articles:
        tpos = len(blob)
        blob += b'\0' * (16 * len(art.parts))
        placed = []
        for p in art.parts:
            blob += b'\0' * (_align(len(blob)) - len(blob))
            placed.append(len(blob))
            blob += p.payload
        for i, p in enumerate(art.parts):
            q = tpos + 16 * i
            struct.pack_into('<4I', blob, q, p.word0(), p.flags | (len(p.payload) << 8), p.count, placed[i] - q)
        blob += b'\0' * (_align(len(blob)) - len(blob))
        tables.append(tpos)
    out = bytearray(raw)
    if len(out) < base:
        out += b'\0' * (base - len(out))
    out += blob
    for i in range(n):
        p = 16 + 16 * i
        o = struct.unpack_from('<I', out, p + 12)[0]
        struct.pack_into('<I', out, p + 12, o + k)
    entries = bytearray()
    for i, art in enumerate(new_articles):
        pos_after = T + 16 * i
        tbl_after = base + 16 * k + tables[i]
        assert (tbl_after - pos_after) % 16 == 0
        entries += struct.pack('<4sIII', b'itrA', art.info, len(art.parts), (tbl_after - pos_after) // 16)
    out[T:T] = entries
    magic, info, nmisc, aoff = struct.unpack_from('<4I', out, 0)
    struct.pack_into('<I', out, 4, info + (k << 5))
    return Crp.from_raw(out)

def copy_article_translated(article, dx, dy, dz, name=None):
    parts = []
    for p in article.parts:
        tag = bytes(p.tag) if isinstance(p.tag, (bytes, bytearray)) else p.tag
        data = bytearray(p.data)
        if tag == b'esaB':
            f = list(struct.unpack_from('<9f', data, 0x14))
            for i in range(0, 9, 3):
                f[i] += dx
                f[i + 1] += dy
                f[i + 2] += dz
            struct.pack_into('<9f', data, 0x14, *f)
        elif tag == 'tv':
            for i in range(p.count):
                x, y, z, w = struct.unpack_from('<4f', data, 16 * i)
                struct.pack_into('<4f', data, 16 * i, x + dx, y + dy, z + dz, w)
        elif tag == 'rp':
            x, y, z = struct.unpack_from('<3f', data, 8)
            struct.pack_into('<3f', data, 8, x + dx, y + dy, z + dz)
        elif tag == b'emaN' and name:
            data = bytearray(name.encode('latin1') + b'\0')
        parts.append(NewPart(tag, p.index, p.flags, p.count, bytes(data)))
    return NewArticle(parts)

def misc_entries(crp):
    n = crp.info >> 5
    base = 16 + 16 * n
    out = {}
    for i in range(crp.nmisc):
        q = base + 16 * i
        w0, w1, w2, w3 = struct.unpack_from('<4I', crp.raw, q)
        out.setdefault(bytes(crp.raw[q:q + 4]), []).append(dict(pos=q, index=w0 & 0xFFFF, flags=w1 & 0xFF,
                                                               length=w1 >> 8, count=w2, data=q + w3))
    return out

def translate_in_place(article, dx, dy, dz):
    for p in article.parts:
        tag = bytes(p.tag) if isinstance(p.tag, (bytes, bytearray)) else p.tag
        data = bytearray(p.data)
        if tag == b'esaB':
            f = list(struct.unpack_from('<9f', data, 0x14))
            for i in range(0, 9, 3):
                f[i] += dx
                f[i + 1] += dy
                f[i + 2] += dz
            struct.pack_into('<9f', data, 0x14, *f)
        elif tag == 'tv':
            for i in range(p.count):
                x, y, z, w = struct.unpack_from('<4f', data, 16 * i)
                struct.pack_into('<4f', data, 16 * i, x + dx, y + dy, z + dz, w)
        elif tag == 'rp':
            x, y, z = struct.unpack_from('<3f', data, 8)
            struct.pack_into('<3f', data, 8, x + dx, y + dy, z + dz)
        else:
            continue
        p.write(bytes(data))

def add_materials(crp, records):
    raw = crp.raw
    n = crp.info >> 5
    T = 16 + 16 * n
    nmisc = crp.nmisc
    last = max(i for i in range(nmisc) if raw[T + 16 * i + 2:T + 16 * i + 4] == b'tm')
    first_index = struct.unpack_from('<H', raw, T + 16 * last)[0] + 1
    ins = T + 16 * (last + 1)
    k = len(records)
    out = bytearray(raw)
    out += b'\0' * (_align(len(out)) - len(out))
    entries = bytearray()
    for i, rec in enumerate(records):
        data_pos = len(out)
        out += rec
        out += b'\0' * (_align(len(out)) - len(out))
        entry_pos_after = ins + 16 * i
        entries += struct.pack('<HBBIII', first_index + i, ord('t'), ord('m'), 0xFB | (len(rec) << 8), 0,
                               data_pos + 16 * k - entry_pos_after)
    for i in range(n):
        p = 16 + 16 * i
        struct.pack_into('<I', out, p + 12, struct.unpack_from('<I', out, p + 12)[0] + k)
    for i in range(last + 1):
        p = T + 16 * i
        struct.pack_into('<I', out, p + 12, struct.unpack_from('<I', out, p + 12)[0] + 16 * k)
    out[ins:ins] = entries
    struct.pack_into('<I', out, 8, nmisc + k)
    return Crp.from_raw(out), first_index

def add_misc(crp, word0, data, count, flags=0xFA):
    raw = crp.raw
    n = crp.info >> 5
    T = 16 + 16 * n
    nmisc = crp.nmisc
    words = [struct.unpack_from('<I', raw, T + 16 * i)[0] for i in range(nmisc)]
    assert word0 not in words, 'entry already present'
    k = sum(1 for w in words if w < word0)
    ins = T + 16 * k
    out = bytearray(raw)
    out += b'\0' * (_align(len(out)) - len(out))
    data_pos = len(out)
    out += data
    out += b'\0' * (_align(len(out)) - len(out))
    for i in range(n):
        p = 16 + 16 * i
        struct.pack_into('<I', out, p + 12, struct.unpack_from('<I', out, p + 12)[0] + 1)
    for i in range(k):
        p = T + 16 * i
        struct.pack_into('<I', out, p + 12, struct.unpack_from('<I', out, p + 12)[0] + 16)
    out[ins:ins] = struct.pack('<4I', word0, flags | (len(data) << 8), count, data_pos + 16 - ins)
    struct.pack_into('<I', out, 8, nmisc + 1)
    return Crp.from_raw(out)

def set_fsh_name(crp, name):
    e = misc_entries(crp)[b'\x00\x00ns'][0]
    data = name.encode('latin1') + b'\0'
    if len(data) > 16:
        return replace_misc(crp, b'\x00\x00ns', data, e['count'])
    raw = bytearray(crp.raw)
    raw[e['data']:e['data'] + max(e['length'], 16)] = data.ljust(max(e['length'], 16), b'\0')
    struct.pack_into('<I', raw, e['pos'] + 4, 0xFB | (len(data) << 8))
    return Crp.from_raw(raw)

def replace_misc(crp, key, data, count=None):
    e = misc_entries(crp)[key][0]
    out = bytearray(crp.raw)
    out += b'\0' * (_align(len(out)) - len(out))
    pos = len(out)
    out += data
    out += b'\0' * (_align(len(out)) - len(out))
    flags = e['flags']
    struct.pack_into('<I', out, e['pos'] + 4, flags | (len(data) << 8))
    if count is not None:
        struct.pack_into('<I', out, e['pos'] + 8, count)
    struct.pack_into('<I', out, e['pos'] + 12, pos - e['pos'])
    return Crp.from_raw(out)

def compact(crp, replacements=None):
    raw = crp.raw
    n = crp.info >> 5
    T = 16 + 16 * n
    misc = [struct.unpack_from('<4I', raw, T + 16 * i) for i in range(crp.nmisc)]
    out = bytearray(raw[:16]) + bytearray(16 * n) + bytearray(16 * crp.nmisc)
    struct.pack_into('<I', out, 12, 1)
    for i, art in enumerate(crp.articles):
        parts = (replacements or {}).get(i)
        tpos = len(out)
        out += bytearray(16 * (len(parts) if parts else len(art.parts)))
        if parts:
            for k, p in enumerate(parts):
                out += b'\0' * (_align(len(out)) - len(out))
                q = tpos + 16 * k
                struct.pack_into('<4I', out, q, p.word0(), p.flags | (len(p.payload) << 8), p.count, len(out) - q)
                out += p.payload
        else:
            for k, p in enumerate(art.parts):
                out += b'\0' * (_align(len(out)) - len(out))
                q = tpos + 16 * k
                struct.pack_into('<4I', out, q, p.w0, p.w1, p.count, len(out) - q)
                out += raw[p.data_pos:p.data_pos + p.length]
        out += b'\0' * (_align(len(out)) - len(out))
        e = 16 + 16 * i
        struct.pack_into('<4sIII', out, e, raw[art.pos:art.pos + 4], art.info,
                         len(parts) if parts else len(art.parts), (tpos - e) // 16)
    for i, (w0, w1, cnt, off) in enumerate(misc):
        q = T + 16 * i
        size = max(w1 >> 8, 16) if (w1 >> 8) else 0
        out += b'\0' * (_align(len(out)) - len(out))
        pos = len(out)
        out += raw[q + off:q + off + size]
        struct.pack_into('<4I', out, q, w0, w1, cnt, pos - q)
    out += b'\0' * (_align(len(out)) - len(out))
    return Crp.from_raw(out)

def strip_articles(crp):
    n = crp.info >> 5
    out = bytearray(crp.raw[:16]) + bytearray(crp.raw[16 + 16 * n:])
    struct.pack_into('<I', out, 4, crp.info & 0x1F)
    return Crp.from_raw(out)
