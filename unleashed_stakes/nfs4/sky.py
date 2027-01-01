import math
import os
import re
import shutil
import struct

from nfs4 import qfs, source
from nfs5 import donors, fsh as fshlib

def panorama(nfs4_dir, prefix='HDC'):
    tiles = {t.name: t for t in qfs.load(os.path.join(nfs4_dir, 'SKY.QFS'))}
    W, H = 64 * 8, 64
    px = [(0, 0, 0, 0)] * (W * H)
    for k in range(8):
        t = tiles['%s%d' % (prefix, k)]
        for y in range(64):
            for x in range(64):
                px[y * W + k * 64 + x] = t.pixels[y * 64 + x]
    return W, H, px

def resample(w, h, px, nw, nh):
    out = []
    for y in range(nh):
        for x in range(nw):
            out.append(px[(y * h // nh) * w + (x * w // nw)])
    return out

def horz(nfs4_dir, mode='ring', rows=(0, 128), fit=None, own=False, sky=None, bake=False, sky_col=None, wrap=None):
    w, h, px = panorama(nfs4_dir)
    mirror = 1
    mm = re.search(r'hrzMirror\s*=\s*(\d)', open(source.path(nfs4_dir, 'TR.INI'), 'r', errors='replace').read())
    if mm:
        mirror = int(mm.group(1))
    wrap = wrap or ('mirror' if mirror else 'stretch')
    ring = []
    for y in range(h):
        row = px[y * w:(y + 1) * w]
        ring.append(resample(w, 1, row, 2 * w, 1) if wrap == 'stretch' else row + (row[::-1] if wrap == 'mirror' else row))
    full = [c for row in ring for c in row]
    pan = resample(2 * w, h, full, 512, 128)
    sky_col = sky_col or (87, 91, 105)
    r0, r1 = rows
    src = [min(r0 + y * (r1 - r0) // 128, 127) for y in range(128)]
    if fit:
        top, ground, dest = fit
        s_raw = [top + y * (ground - top) / dest for y in range(128)]
        src = [min(max(int(v), 0), 127) for v in s_raw]
    else:
        s_raw = None
    top = [pan[src[y] * 512 + x] for y in range(128) for x in range(256)]
    bottom = [pan[src[y] * 512 + 256 + x] for y in range(128) for x in range(256)]
    sea = None
    if s_raw:
        def rule(c):
            return tuple((sky_col[k] * 55) // 100 for k in range(3)) if (c[1] + c[2] + c[3] < 36 and c[1] < 14) else c[1:4]
        per = [[rule(pan[r * 512 + x]) for r in range(120, 128) if pan[r * 512 + x][0] >= 128] for x in range(512)]
        every = [v for vals in per for v in vals]
        gm = tuple(sum(v[k] for v in every) // max(len(every), 1) for k in range(3)) if every else (60, 60, 70)
        own = [tuple(sum(v[k] for v in vals) // len(vals) for k in range(3)) if vals else gm for vals in per]
        sea = [(255,) + tuple(sum(own[(x + dx) % 512][k] for dx in range(-6, 7)) // 13 for k in range(3)) for x in range(512)]
    keep_until = int(fit[2]) if (bake and fit) else 128
    for strip_i, strip in enumerate((top, bottom)):
        for x in range(256):
            col = [strip[y * 256 + x] for y in range(128)]
            if s_raw:
                far = sea[strip_i * 256 + x]
                for y in range(128):
                    v = s_raw[y]
                    if v < 0:
                        col[y] = (0, 0, 0, 0)
                    elif v > 127:
                        f_ = min((v - 127) / 1.5, 1.0)
                        col[y] = (255,) + tuple(int(col[y][k] * (1.0 - f_) + far[k] * f_) for k in (1, 2, 3))
            known = [y for y in range(128) if col[y][0] >= 8]
            good = [y for y in known if col[y][1] + col[y][2] + col[y][3] >= 36]
            first_op = min(known) if known else 128
            for y in range(128):
                if bake and y < keep_until:
                    c = col[y]
                    a = c[0]
                    col[y] = (255, (a * c[1] + (255 - a) * sky_col[0]) // 255,
                              (a * c[2] + (255 - a) * sky_col[1]) // 255,
                              (a * c[3] + (255 - a) * sky_col[2]) // 255)
                    continue
                c = col[y]
                if c[0] < 8:
                    if sky is not None and y < first_op:
                        col[y] = sky[min(y, len(sky) - 1)][strip_i]
                        continue
                    if own and c[1] + c[2] + c[3] >= 45:
                        col[y] = (255, c[1], c[2], c[3])
                        continue
                    src_y = min(good or known, key=lambda k: abs(k - y)) if (good or known) else None
                    col[y] = (255, 60, 60, 70) if src_y is None else (255,) + col[src_y][1:]
                elif c[1] + c[2] + c[3] < 36 and c[1] < 14:
                    col[y] = (255, (sky_col[0] * 55) // 100, (sky_col[1] * 55) // 100, (sky_col[2] * 55) // 100)
                elif c[0] < 255:
                    col[y] = (255,) + c[1:]
            for y in range(128):
                strip[y * 256 + x] = col[y]
    return top + bottom

def donor_sky_rows(bank, count=48):
    ent = [b for n, b in bank.entries if n == b'horz']
    if not ent:
        return None
    blob = ent[0]
    w, h = struct.unpack_from('<2H', blob, 4)
    half = h // 2
    n = min(count, half)
    out = []
    for y in range(n):
        cols = []
        for base in (y, half + y):
            r = g = b = 0
            for x in range(w):
                i = 16 + (base * w + x) * (2 if blob[0] == 0x78 else 4)
                if blob[0] == 0x78:
                    (v,) = struct.unpack_from('<H', blob, i)
                    r += (v >> 11 & 31) * 255 // 31
                    g += (v >> 5 & 63) * 255 // 63
                    b += (v & 31) * 255 // 31
                else:
                    r, g, b = r + blob[i + 2], g + blob[i + 1], b + blob[i]
            cols.append((255, r // w, g // w, b // w))
        out.append(tuple(cols))
    return out

def calibration(mode):
    cols = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255), (255, 0, 255), (255, 255, 255), (255, 128, 0)]
    bands, ramp = [], []
    for y in range(128):
        for x in range(256):
            if y in (0, 127):
                bands.append((0, 0, 0, 0))
                ramp.append((0, 0, 0, 0))
                continue
            c = cols[x // 32]
            edge = x % 32 < 2
            shade = 0.5 if y % 16 == 0 else 1.0
            bands.append((255, 0, 0, 0) if edge else (255, int(c[0] * shade), int(c[1] * shade), int(c[2] * shade)))
            v = int(255 * x / 255)
            ramp.append((255, v, v, v))
    return bands + ramp if mode == 'top' else ramp + bands

def _bank_pixels(blob):
    code = blob[0]
    w, h = struct.unpack_from('<2H', blob, 4)
    if code == 0x78:
        return w, h, [qfs._rgb565(v) for v in struct.unpack_from('<%dH' % (w * h), blob, 16)]
    if code == 0x7E:
        return w, h, [qfs._argb1555(v) for v in struct.unpack_from('<%dH' % (w * h), blob, 16)]
    if code == 0x7D:
        return w, h, [(blob[16 + 4 * k + 3], blob[16 + 4 * k + 2], blob[16 + 4 * k + 1], blob[16 + 4 * k])
                      for k in range(w * h)]
    return None

def relay_band(bank, old, new):
    ent = [b for n, b in bank.entries if n == b'horz']
    dec = _bank_pixels(ent[0]) if ent else None
    if not dec or old[1] <= 0 or new[1] <= old[1]:
        return None
    w, h, px = dec
    half = h // 2

    def tex(r, x):
        return px[r * w + x], px[(half + r) * w + x]
    first = next((r for r in range(half)
                  if sum(p[0] for x in range(w) for p in tex(r, x)) >= 250 * 2 * w), None)
    if first is None:
        return None
    top_row = [p for x in range(w) for p in tex(first, x)]
    mean = tuple(sum(p[k] for p in top_row) // len(top_row) for k in (1, 2, 3))
    per_column = first == 0
    old_step, new_step = old[1] / (half - 1), new[1] / (half - 1)
    top_old, top_new = old[0] + old[1], new[0] + new[1]
    strips = [[], []]
    for half_i in (0, 1):
        for r in range(half):
            y = top_new - r * new_step
            for x in range(w):
                f = (top_old - y) / old_step
                if f < 0:
                    c = tex(first, x)[half_i][1:] if per_column else mean
                    a = 255
                else:
                    f = min(f, half - 1)
                    lo = min(int(f), half - 2)
                    k = f - lo
                    p0, p1 = tex(lo, x)[half_i], tex(lo + 1, x)[half_i]
                    a = p0[0] + (p1[0] - p0[0]) * k
                    c = (p0[1] + (p1[1] - p0[1]) * k, p0[2] + (p1[2] - p0[2]) * k, p0[3] + (p1[3] - p0[3]) * k)
                    if not per_column:
                        c = tuple((a * c[j] + (255 - a) * mean[j]) / 255.0 for j in range(3))
                        a = 255
                strips[half_i].append((255,) + tuple(min(255, int(v + 0.5)) for v in c))
    bank.replace('horz', w, h, strips[0] + strips[1], mips=0)
    return mean

def sky_edge(bank, mapname):
    ent = [b for n, b in bank.entries if n == mapname.encode('latin1')]
    dec = _bank_pixels(ent[0]) if ent else None
    if not dec:
        return (120, 130, 150)
    w, h, px = dec
    band = max(h // 10, 1)
    sel = [p for y in list(range(band)) + list(range(h - band, h)) for p in px[y * w:(y + 1) * w] if p[0] >= 128]
    if not sel:
        sel = px
    return tuple(sum(p[k] for p in sel) // len(sel) for k in (1, 2, 3))

def write_sky(nfs4_dir, donor_sky_dir, out_dir, donor, name, mode, rows=(0, 128), fit=None, band=None, fog_scale=None, earth=False, dome=None, max_y=0.0, fog_floor=0.0, designed=False, water=None, world_col=False, dome_flat=False, band_top=None, art_shift=0.0, band_wrap=None):
    for ext in ('txt', 'bin'):
        shutil.copy(donors.file(donor_sky_dir, '%s.%s' % (donor, ext)), os.path.join(out_dir, '%s.%s' % (name, ext)))
    sky_qfs = source.path(nfs4_dir, 'SKY.QFS')
    has_panorama = mode and os.path.isfile(sky_qfs) and any(t.name == 'HDC0' for t in qfs.load(sky_qfs))
    strip = parse_strip(source.path(nfs4_dir, 'TR.INI'))
    sky_low = None
    if designed and has_panorama:
        _w, _h, pan = panorama(nfs4_dir)
        tops = [c for c in pan[:8 * _w] if c[0] < 8 and c[1] + c[2] + c[3] >= 45
                and not (c[1] < 80 and c[2] > 180 and c[3] < 80)
                and not (c[1] > 180 and c[2] < 80 and c[3] > 180)]
        if tops:
            sky_low = tuple(sum(c[k + 1] for c in tops) // len(tops) for k in range(3))
        else:
            fog_col, _, _ = parse_fog(source.path(nfs4_dir, 'TR.INI'))
            sky_low = fog_col
    if band is None and strip and has_panorama:
        pbot, ptop, mid, rad = strip
        b = 400.0 * (pbot - mid) / rad
        t = 400.0 * (ptop - mid) / rad
        if t > b:
            floor = -170.0 if designed else -40.0
            b = min(b, floor)
            band = (b, max(t - b, 60.0))
    lifted = None
    if dome is None:
        width = 2600.0 if designed else 1100.0
        curv = struct.unpack('<f', b'\x9a\x99\x59\x39')[0] if designed else 0.0
        raw = bytearray(open(os.path.join(out_dir, name + '.bin'), 'rb').read())
        b5, h6 = struct.unpack_from('<2f', raw, 0x14)

        def bowl(band):
            top = (band[0] + band[1]) if band else (b5 + h6)
            for _ in range(3):
                rim = min(max(0.55 * math.atan(top / 400.0), math.radians(3.0)), math.radians(12.0))
                height = max(550.0 * math.tan(rim), max_y + 8.0)
                need = (3.0 * max_y + 8.0 * height) / 11.0
                if top >= need:
                    break
                band = (b5, need - b5) if band is None else (band[0], need - band[0])
                top = need
            return band, height

        band, height = bowl(band)
        if band_top and (band is None or band[0] + band[1] < band_top):
            bottom = b5 if band is None else band[0]
            lifted = (band or (b5, h6), (bottom, band_top - bottom))
            band, height = bowl(lifted[1])
            lifted = (lifted[0], band)
        for off in (0x40, 0xB40):
            struct.pack_into('<3f', raw, off, width, curv, height)
        struct.pack_into('<f', raw, 0xCE4, 1.0)
        open(os.path.join(out_dir, name + '.bin'), 'wb').write(raw)
    if band or dome is not None:
        path = os.path.join(out_dir, name + '.bin')
        raw = bytearray(open(path, 'rb').read())
        if band:
            struct.pack_into('<2f', raw, 20, band[0], band[1])
        if dome is not None:
            struct.pack_into('<f', raw, 0x48, dome)
        open(path, 'wb').write(raw)
    if earth:
        top, bot = parse_earth(source.path(nfs4_dir, 'TR.INI'))
        if top and bot:
            path = os.path.join(out_dir, name + '.bin')
            data = apply_earth(open(path, 'rb').read(), top, bot)
            open(path, 'wb').write(data)
    if fog_scale:
        base_col, base_den, keys = parse_fog(source.path(nfs4_dir, 'TR.INI'))
        path = os.path.join(out_dir, name + '.bin')
        data = pack_fog(open(path, 'rb').read(), keys, base_col, max(base_den, fog_floor), fog_scale,
                        col=sky_low if designed else None,
                        world_col=base_col if (designed and world_col) else None)
        open(path, 'wb').write(data)
    bank = fshlib.Fsh.load(donors.file(donor_sky_dir, donor + '.fsh'))
    if mode in ('top_bands', 'bottom_bands'):
        bank.replace('horz', 256, 256, calibration(mode.split('_')[0]), mips=0)
    elif designed and not has_panorama:
        maps = parse_skymaps(donors.file(donor_sky_dir, donor + '.txt'))
        sky_top = parse_skytop(source.path(nfs4_dir, 'TR.INI'))
        earth_top, earth_bot = parse_earth(source.path(nfs4_dir, 'TR.INI'))
        fog_col = parse_fog(source.path(nfs4_dir, 'TR.INI'))[0]
        wt = qfs.by_id(qfs.load(os.path.join(nfs4_dir, 'TR0.QFS'))).get(water) if water is not None else None
        if maps and sky_top and earth_top and earth_bot:
            if lifted:
                retint_dome_sea(bank, maps[0], sky_top, sky_top, earth_top, earth_bot, wt)
            else:
                retint_dome_sea(bank, maps[0], sky_top, fog_col or sky_top, earth_top, earth_bot, wt)
            if band:
                retint_horz_sea(bank, band, sky_top, fog_col or sky_top, earth_top, earth_bot)
    elif has_panorama:
        skyrows = None
        if designed:
            if sky_low:
                maps = parse_skymaps(donors.file(donor_sky_dir, donor + '.txt'))
                if maps:
                    sky_top = None if dome_flat else parse_skytop(source.path(nfs4_dir, 'TR.INI'))
                    if sky_top:
                        plateau = 0.09
                        if lifted:
                            plateau = max(plateau, math.degrees(math.atan2(lifted[1][0] + lifted[1][1], 400.0)) / 180.0 + 0.085)
                        retint_dome_gradient(bank, maps[0], sky_low, sky_top, plateau=plateau)
                    else:
                        for mapname in (maps if dome_flat else maps[:1]):
                            retint_skymap(bank, mapname, sky_low, sky_low)
            else:
                skyrows = donor_sky_rows(bank)
        if designed and strip and band:
            pbot, ptop, mid, rad = strip
            hrow = (ptop - mid) / (ptop - pbot) * 63.5
            m_row = 400.0 * (ptop - pbot) / 63.5 / rad
            bottom_, band_h = band
            top_ = bottom_ + band_h
            dest = top_ / ((top_ - bottom_) / 127.0)
            fit = (2.0 * hrow - (top_ - bottom_) / 127.0 / (m_row / 2.0) * dest, 2.0 * hrow, dest)
            if art_shift:
                s_ = (fit[1] - fit[0]) / fit[2]
                k = art_shift / ((top_ - bottom_) / 127.0)
                fit = (fit[0] - k * s_, fit[1], fit[2] + k)
        bank.replace('horz', 256, 256, horz(nfs4_dir, mode, rows, fit, own=designed, sky=skyrows, bake=designed,
                                            sky_col=sky_low if designed else None, wrap=band_wrap), mips=0)
        path = os.path.join(out_dir, name + '.bin')
        raw = bytearray(open(path, 'rb').read())
        struct.pack_into('<I', raw, 0x10, 2)
        struct.pack_into('<16H', raw, 0x1C, *(list(range(8)) * 2))
        open(path, 'wb').write(raw)
    elif lifted:
        fill = relay_band(bank, lifted[0], lifted[1])
        maps = parse_skymaps(donors.file(donor_sky_dir, donor + '.txt'))
        if fill and maps:
            retint_dome_gradient(bank, maps[0], fill, sky_edge(bank, maps[0]), plateau=0.30)
    bank.save(os.path.join(out_dir, name + '.fsh'), compress=False)

def parse_skymaps(txt_path):
    import re
    text = open(txt_path, errors='replace').read()
    m = re.search(r'#\s*sky map[^\n]*\n(.*?)(?=\n#|\Z)', text, re.S)
    if not m:
        return []
    names = []
    for line in m.group(1).splitlines():
        s = line.strip()
        if s and not s.startswith('#'):
            if s.lower() != 'none':
                names.append(s)
            if len(names) >= 3:
                break
    return names

def parse_skytop(ini_path):
    import re
    m = re.search(r'hrzSkyTopColor=\[(\d+),(\d+),(\d+)', open(ini_path, errors='replace').read())
    return tuple(int(x) for x in m.groups()) if m else None

def retint_dome_gradient(bank, name, low, high, plateau=0.09):
    key = name.encode('latin1')
    ent = [b for n, b in bank.entries if n == key]
    if not ent:
        return False
    w, h = struct.unpack_from('<2H', ent[0], 4)
    argb = []
    span = max(0.5 - plateau, 1e-3)
    for y in range(h):
        t = min(max(abs(y / max(h - 1, 1) - 0.5) - plateau, 0.0) / span, 1.0)
        t = t * t * (3.0 - 2.0 * t)
        c = tuple(int(low[k] + (high[k] - low[k]) * t) for k in range(3))
        for x in range(w):
            i = 16 + (y * w + x) * 4
            a = ent[0][i + 3] if len(ent[0]) >= i + 4 else 255
            argb.append((a, c[0], c[1], c[2]))
    bank.replace(name, w, h, argb, mips=0)
    return True

def retint_dome_sea(bank, name, sky_top, horizon, earth_top, earth_bot, water=None):
    key = name.encode('latin1')
    ent = [b for n, b in bank.entries if n == key]
    if not ent:
        return False
    w, h = struct.unpack_from('<2H', ent[0], 4)
    cell = [None] * (w * h)
    if water is not None and water.pixels and water.width >= w and water.height >= h:
        for y in range(h):
            for x in range(w):
                blk = [water.pixels[(y * water.height // h + dy) * water.width
                                    + x * water.width // w + dx]
                       for dy in range(max(water.height // h, 1))
                       for dx in range(max(water.width // w, 1))]
                op = [p for p in blk if p[0] > 127]
                if op:
                    cell[y * w + x] = tuple(sum(p[k] for p in op) // len(op) for k in (1, 2, 3))
    argb = []
    for y in range(h):
        t = (y + 0.5) / h
        if t < 0.5:
            k = t / 0.5
            base = tuple(int(sky_top[c] + (horizon[c] - sky_top[c]) * k) for c in range(3))
        else:
            k = (t - 0.5) / 0.5
            base = tuple(int(earth_top[c] + (earth_bot[c] - earth_top[c]) * k) for c in range(3))
        for x in range(w):
            s = cell[y * w + x] if t >= 0.5 else None
            c = base if s is None else tuple(min(255, base[k] + s[k]) for k in range(3))
            argb.append((255, c[0], c[1], c[2]))
    bank.replace(name, w, h, argb, mips=0)
    return True

def retint_horz_sea(bank, band, sky_top, horizon, earth_top, earth_bot):
    bottom, height = band
    ent = [b for n, b in bank.entries if n == b'horz']
    if not ent or height <= 0:
        return False
    w, h = struct.unpack_from('<2H', ent[0], 4)
    rows = h // 2
    argb = []
    for r in range(rows):
        y = (bottom + height) - height * r / max(rows - 1, 1)
        if y >= 0:
            t = min(y / (bottom + height), 1.0)
            c = tuple(int(horizon[k] + (sky_top[k] - horizon[k]) * t) for k in range(3))
        else:
            t = min(-y / max(-bottom, 1.0), 1.0)
            c = tuple(int(earth_top[k] + (earth_bot[k] - earth_top[k]) * t) for k in range(3))
        argb.extend((255, c[0], c[1], c[2]) for _ in range(w))
    bank.replace('horz', w, h, argb + argb, mips=0)
    return True

def retint_skymap(bank, name, low, high):
    key = name.encode('latin1')
    ent = [b for n, b in bank.entries if n == key]
    if not ent:
        return False
    w, h = struct.unpack_from('<2H', ent[0], 4)
    argb = []
    for y in range(h):
        t = y / max(h - 1, 1)
        c = tuple(int(low[k] + (high[k] - low[k]) * t) for k in range(3))
        for x in range(w):
            i = 16 + (y * w + x) * 4
            a = ent[0][i + 3] if len(ent[0]) >= i + 4 else 255
            argb.append((a, c[0], c[1], c[2]))
    bank.replace(name, w, h, argb, mips=0)
    return True

def parse_strip(ini_path):
    import re
    text = open(ini_path, errors='replace').read()
    body = re.search(r'\[strip\]((?:(?!\n\[).)*)', text, re.S)
    body = body.group(1) if body else ''
    vals = []
    for k in ('hrzPmxBottom', 'hrzPmxTop', 'hrzGouraudMiddle', 'hrzfRadius'):
        m = re.search(r'(?m)^' + k + r'=(-?[0-9.]+)', body)
        vals.append(float(m.group(1)) if m else None)
    return tuple(vals) if all(v is not None for v in vals) else None

def parse_mirror(ini_path):
    import re
    text = open(ini_path, errors='replace').read()
    body = re.search(r'\[strip\]((?:(?!\n\[).)*)', text, re.S)
    m = re.search(r'(?m)^hrzMirror=(\d)', body.group(1) if body else '')
    return bool(m and m.group(1) == '1')

def parse_fog(ini_path):
    import re
    text = open(ini_path, errors='replace').read()
    body = re.search(r'\[fog\]((?:(?!\n\[).)*)', text, re.S)
    body = body.group(1) if body else ''
    base = re.search(r'fogColor=\[(\d+),(\d+),(\d+)\]', body)
    base_col = tuple(int(x) for x in base.groups()) if base else (160, 160, 170)
    den = re.search(r'fogDensity=([0-9.]+)', body)
    base_den = float(den.group(1)) if den else 0.0
    keys = []
    for m in re.finditer(r'\[fog region \d+\](.*?)(?=\n\[|\Z)', text, re.S):
        body = m.group(1)

        def val(k):
            r = re.search(r'(?m)^' + k + r'=([^\n]*)', body)
            return r.group(1).strip() if r else None
        for pre, at in (('s', 'startSlice'), ('c', 'centerSlice'), ('e', 'endSlice')):
            sl, col, den_ = val(at), val(pre + '_color'), val(pre + '_density')
            if sl is None or col is None or den_ is None:
                continue
            rgb = [int(x) for x in re.findall(r'\d+', col)][:3]
            if len(rgb) == 3:
                keys.append((int(float(sl)), float(den_), tuple(rgb)))
    return base_col, base_den, sorted(keys)

FOG_DENSITY_SCALE = 1.6e-4

def pack_fog(bin_bytes, keys, base_col, base_den=0.0, scale=1.0, col=None, world_col=None):
    raw = bytearray(bin_bytes)
    ents = []
    keys = [(0, base_den, base_col)] + [k for k in keys if k[0] > 0]
    last = -1
    for sl, den, (r, g, b) in keys:
        if sl <= last:
            sl = last + 1
        last = sl
        if col is not None:
            r, g, b = col
        c = 0xFF000000 | (r << 16) | (g << 8) | b
        if world_col is not None:
            r, g, b = world_col
            c2 = 0xFF000000 | (r << 16) | (g << 8) | b
        else:
            c2 = c
        v = min(max(den * FOG_DENSITY_SCALE * scale, 0.0), 1.0) ** (1.0 / 3.0)
        ents.append((sl, v, c, c2))
    if ents:
        ents = ents[-49:]
        ents.append((0x7FFFFFFF, ents[-1][1], ents[-1][2], ents[-1][3]))
    blob = b''.join(struct.pack('<i', sl) + struct.pack('<3f', v, v, 0.0) + struct.pack('<2I', c1, c2)
                    + struct.pack('<6I', 0, 0, 0, 0, 0, 0) for sl, v, c1, c2 in ents).ljust(48 * 50, b'\0')
    for base in (0x77 * 4, 0x697 * 4):
        raw[base:base + 2400] = blob
    return bytes(raw)

def parse_earth(ini_path):
    import re
    text = open(ini_path, errors='replace').read()
    out = []
    for key in ('hrzEarthTopColor', 'hrzEarthBotColor'):
        m = re.search(key + r'=\[(\d+),(\d+),(\d+)', text)
        out.append(tuple(int(x) for x in m.groups()) if m else None)
    return out

def apply_earth(bin_bytes, top, bottom):
    raw = bytearray(bin_bytes)
    a = 0xFF000000 | (top[0] << 16) | (top[1] << 8) | top[2]
    b = 0xFF000000 | (bottom[0] << 16) | (bottom[1] << 8) | bottom[2]
    for base in (0x77 * 4, 0x697 * 4):
        for k in range(50):
            off = base + 48 * k
            sl = struct.unpack_from('<I', raw, off)[0]
            if sl == 0 and k > 0 and not any(raw[off:off + 48]):
                continue
            struct.pack_into('<2I', raw, off + 16, a, b)
    return bytes(raw)
