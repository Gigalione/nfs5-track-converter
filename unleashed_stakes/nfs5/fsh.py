import struct

from . import refpack

class Fsh:
    def __init__(self, entries, pad=b''):
        self.entries = entries
        self.pad = pad

    @classmethod
    def load(cls, path):
        raw = open(path, 'rb').read()
        if raw[1] == 0xFB:
            raw = refpack.decompress(raw)
        assert raw[:4] == b'SHPI'
        n = struct.unpack_from('<I', raw, 8)[0]
        dirs = [(raw[16 + 8 * i:20 + 8 * i], struct.unpack_from('<I', raw, 20 + 8 * i)[0]) for i in range(n)]
        order = sorted(range(n), key=lambda i: dirs[i][1])
        ends = {order[j]: (dirs[order[j + 1]][1] if j + 1 < n else len(raw)) for j in range(n)}
        pad = bytes(raw[16 + 8 * n:min(off for _, off in dirs)])
        return cls([(nm, bytes(raw[off:ends[i]])) for i, (nm, off) in enumerate(dirs)], pad)

    def replace(self, name, width, height, argb, mips=None):
        key = name.encode('latin1')
        idx = [i for i, (n, _) in enumerate(self.entries) if n == key][0]
        tail = self.entries[idx + 1:]
        del self.entries[idx:]
        self.add(name, width, height, argb, mips)
        self.entries.extend(tail)

    def remove_unused(self, keep):
        self.entries = [(n, b) for n, b in self.entries if n in keep]

    def names(self):
        return {nm for nm, _ in self.entries}

    def add(self, name, width, height, argb, mips=None, fmt=0x7D, soft=False, keyed=False, reduce4=None):
        assert len(name) == 4 and name.encode('latin1') not in self.names()
        if mips is None:
            mips = max(width, height).bit_length() - 1
        if reduce4 is None:
            def reduce4(px):
                return tuple(sum(c[k] for c in px) // 4 for k in range(4))
        blob = bytearray(struct.pack('<B3xHH', fmt, width, height)
                         + bytes([1 if soft else 0]) + bytes(6) + bytes([mips << 4]))
        level, w, h = list(argb), width, height
        for m in range(mips + 1):
            if keyed and fmt == 0x7D:
                emit = [(255 if a >= 128 else 0, r, g, b) for a, r, g, b in level]
            else:
                emit = level
            if fmt == 0x7E:
                blob += b''.join(struct.pack('<H', (0x8000 if a >= 128 else 0) | (r >> 3) << 10 | (g >> 3) << 5 | b >> 3)
                                 for a, r, g, b in emit)
            else:
                for a, r, g, b in emit:
                    blob += bytes((b, g, r, a))
            nw, nh = max(w // 2, 1), max(h // 2, 1)
            nxt = []
            for y in range(nh):
                for x in range(nw):
                    px = [level[min(2 * y + dy, h - 1) * w + min(2 * x + dx, w - 1)] for dy in (0, 1) for dx in (0, 1)]
                    nxt.append(reduce4(px))
            level, w, h = nxt, nw, nh
        blob += b'\0' * (-len(blob) % 16)
        self.entries.append((name.encode('latin1'), bytes(blob)))

    def tobytes(self):
        head = (16 + 8 * len(self.entries) + 15) & ~15
        out = bytearray(head)
        room = head - (16 + 8 * len(self.entries))
        if len(self.pad) == room:
            out[16 + 8 * len(self.entries):head] = self.pad
        offs = []
        for _, blob in self.entries:
            offs.append(len(out))
            out += blob
        struct.pack_into('<4sII4s', out, 0, b'SHPI', len(out), len(self.entries), b'GIMX')
        for i, (nm, _) in enumerate(self.entries):
            struct.pack_into('<4sI', out, 16 + 8 * i, nm, offs[i])
        return bytes(out)

    def save(self, path, compress=False):
        data = self.tobytes()
        open(path, 'wb').write(refpack.compress(data) if compress else data)
