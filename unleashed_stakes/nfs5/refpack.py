import struct

def decompress(data):
    flags = data[0]
    assert data[1] == 0xFB, 'not RefPack'
    p = 2
    if flags & 0x01:
        p += 3 if not flags & 0x80 else 4
    if flags & 0x80:
        size = int.from_bytes(data[p:p + 4], 'big'); p += 4
    else:
        size = int.from_bytes(data[p:p + 3], 'big'); p += 3
    out = bytearray()
    n = len(data)
    while p < n:
        c = data[p]
        if c < 0x80:
            b1 = data[p + 1]
            lit = c & 3
            ln = ((c >> 2) & 7) + 3
            off = ((c & 0x60) << 3) + b1 + 1
            p += 2
        elif c < 0xC0:
            b1, b2 = data[p + 1], data[p + 2]
            lit = b1 >> 6
            ln = (c & 0x3F) + 4
            off = ((b1 & 0x3F) << 8) + b2 + 1
            p += 3
        elif c < 0xE0:
            b1, b2, b3 = data[p + 1], data[p + 2], data[p + 3]
            lit = c & 3
            ln = ((c >> 2) & 3) * 256 + b3 + 5
            off = ((c & 0x10) << 12) + (b1 << 8) + b2 + 1
            p += 4
        elif c < 0xFC:
            lit = ((c & 0x1F) << 2) + 4
            ln = 0
            off = 0
            p += 1
        else:
            lit = c & 3
            ln = 0
            off = 0
            p += 1
            out += data[p:p + lit]
            p += lit
            break
        out += data[p:p + lit]
        p += lit
        if ln:
            s = len(out) - off
            for i in range(ln):
                out.append(out[s + i])
    assert len(out) == size, (len(out), size)
    return bytes(out)

def compress(raw):
    if len(raw) >= 1 << 24:
        return bytes(raw)
    out = bytearray(b'\x10\xfb')
    out += len(raw).to_bytes(3, 'big')
    p = 0
    while len(raw) - p >= 4:
        n = min(112, (len(raw) - p) & ~3)
        out.append(0xE0 + (n - 4) // 4)
        out += raw[p:p + n]
        p += n
    rest = len(raw) - p
    out.append(0xFC + rest)
    out += raw[p:]
    return bytes(out)
