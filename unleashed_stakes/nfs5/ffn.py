import struct

class Font:
    def __init__(self, path):
        d = open(path, 'rb').read()
        assert d[:4] == b'FNTF', path
        n = struct.unpack_from('<H', d, 8)[0]
        self.height = d[0x13]
        sheet = struct.unpack_from('<I', d, 0x1C)[0]
        self.glyphs = {}
        for i in range(n):
            ch, w, h, x, y, adv, xo, yo = struct.unpack_from('<HBBHHBbb', d, 0x20 + 11 * i)
            self.glyphs[chr(ch)] = (w, h, x, y, adv, xo, yo)
        self.sw, self.sh = struct.unpack_from('<HH', d, sheet + 4)
        self.bits = d[sheet + 16:sheet + 16 + self.sw * self.sh // 2]

    def coverage(self, x, y):
        i = y * self.sw + x
        b = self.bits[i >> 1]
        return (b & 15) if i & 1 else (b >> 4)

    def render(self, text, spacing=0):
        out, pen = [], 0
        for ch in text:
            g = self.glyphs.get(ch) or self.glyphs.get(ch.upper()) or self.glyphs.get(' ')
            if g is None:
                continue
            w, h, sx, sy, adv, xo, yo = g
            if ch != ' ':
                for yy in range(h):
                    for xx in range(w):
                        c = self.coverage(sx + xx, sy + yy)
                        if c:
                            out.append((pen + xo + xx, yo + yy, c * 17))
            pen += adv + spacing
        return out, (max(pen - spacing, 1), self.height)
