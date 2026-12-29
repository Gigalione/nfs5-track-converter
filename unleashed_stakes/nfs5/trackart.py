import math
import struct

from . import donors, fsh as fshlib

MAP_CORE, MAP_RIM, MAP_EDGE = (255, 187, 0), (170, 170, 170), (100, 64, 0)
SP_CORE, SP_RIM, SP_EDGE = (255, 200, 16), (255, 230, 120), (120, 80, 0)

class Canvas:
    def __init__(self, w, h, fill=(0, 0, 0, 0)):
        self.w, self.h = w, h
        self.px = [fill] * (w * h)

    def blend(self, x, y, c):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = y * self.w + x
            a = c[0] / 255.0
            o = self.px[i]
            self.px[i] = (max(o[0], c[0]),) + tuple(int(c[k] * a + o[k] * (1 - a)) for k in (1, 2, 3))

def fit(xz, w, h, margin):
    xs, zs = [p[0] for p in xz], [p[1] for p in xz]
    s = min((w - 2 * margin) / max(max(xs) - min(xs), 1e-6), (h - 2 * margin) / max(max(zs) - min(zs), 1e-6))
    ox = margin + ((w - 2 * margin) - (max(xs) - min(xs)) * s) / 2
    oy = margin + ((h - 2 * margin) - (max(zs) - min(zs)) * s) / 2
    return [(ox + (x - min(xs)) * s, oy + (max(zs) - z) * s) for x, z in xz]

LIGHT = (-0.7071, -0.7071)

def _distance_field(pts, w, h, closed, reach):
    dist = [1e9] * (w * h)
    vec = [(0.0, 0.0)] * (w * h)
    seq = list(pts) + ([pts[0]] if closed else [])
    for (x0, y0), (x1, y1) in zip(seq, seq[1:]):
        dx, dy = x1 - x0, y1 - y0
        ll = dx * dx + dy * dy or 1e-9
        for py in range(max(int(min(y0, y1) - reach), 0), min(int(max(y0, y1) + reach) + 1, h)):
            for px in range(max(int(min(x0, x1) - reach), 0), min(int(max(x0, x1) + reach) + 1, w)):
                cx, cy = px + 0.5, py + 0.5
                t = min(max(((cx - x0) * dx + (cy - y0) * dy) / ll, 0.0), 1.0)
                vx, vy = cx - (x0 + dx * t), cy - (y0 + dy * t)
                d = math.hypot(vx, vy)
                i = py * w + px
                if d < dist[i]:
                    dist[i] = d
                    vec[i] = (vx / d, vy / d) if d > 1e-6 else (0.0, 0.0)
    return dist, vec

def _blur(a, w, h, r, passes=3):
    for _ in range(passes):
        for horiz in (True, False):
            out = [0.0] * (w * h)
            for y in range(h):
                for x in range(w):
                    s = n = 0
                    for k in range(-r, r + 1):
                        xx, yy = (x + k, y) if horiz else (x, y + k)
                        if 0 <= xx < w and 0 <= yy < h:
                            s += a[yy * w + xx]
                            n += 1
                    out[y * w + x] = s / n
            a = out
    return a

def road_picture(xz, w, h, closed, core, rim, edge, r_core, r_out, shadow=None, margin=12, bg=None):
    pts = fit(xz, w, h, margin)
    cv = Canvas(w, h)
    if bg:
        bg(cv)
    dist, vec = _distance_field(pts, w, h, closed, r_out + 2)
    if shadow:
        off, blur, strength = shadow
        cover = [0.0] * (w * h)
        for y in range(h):
            for x in range(w):
                sx, sy = x - off, y - off
                if 0 <= sx < w and 0 <= sy < h:
                    cover[y * w + x] = min(1.0, max(0.0, r_out + 1.0 - dist[sy * w + sx]))
        cover = _blur(cover, w, h, blur)
        for i, c in enumerate(cover):
            if c > 0.06:
                a = int(255 * min(1.0, c * strength))
                o = cv.px[i]
                if o[0] == 0:
                    cv.px[i] = (a, 0, 0, 0)
                else:
                    k = 1 - a / 255
                    cv.px[i] = (o[0], int(o[1] * k), int(o[2] * k), int(o[3] * k))
    for i, d in enumerate(dist):
        if d > r_out + 0.5:
            continue
        lit = vec[i][0] * LIGHT[0] + vec[i][1] * LIGHT[1]
        if d <= r_core:
            col = core
        elif lit > 0.25:
            col = rim
        elif lit < -0.25:
            col = edge
        else:
            col = core
        cov = min(1.0, r_out + 0.5 - d)
        o = cv.px[i]
        if cov >= 1.0 or o[0] == 0:
            a = int(255 * cov) if o[0] == 0 else 255
            if o[0] == 0 and cov < 1.0:
                col = rim if d > r_core else col
            cv.px[i] = (max(a, o[0]),) + col
        else:
            cv.px[i] = (o[0],) + tuple(int(col[k] * cov + o[1 + k] * (1 - cov)) for k in range(3))
    return cv, pts

TITLE_COLOUR = (255, 187, 0)
TITLE_TRACKING = 3
TITLE_CENTRE_X = 321

def title_picture(text, font_dir):
    from .ffn import Font
    f = Font(donors.file(font_dir, donors.stem('font')))
    text = text.upper()
    spacing = TITLE_TRACKING
    px, (w, _h) = f.render(text, spacing)
    while w > 236 and spacing > 1:
        spacing -= 1
        px, (w, _h) = f.render(text, spacing)
    if not px:
        cv = Canvas(4, 4)
        cv.gw = 2
        return cv
    px = [(x, y, a) for x, y, a in px if a >= 32]
    xs = [x for x, _y, _a in px]
    ys = [y for _x, y, _a in px]
    x0, y0 = min(xs), min(ys)
    gw, gh = max(xs) - x0 + 1, max(ys) - y0 + 1
    W, H = gw + 2 + 3, gh + 2 + 3
    cv = Canvas(W, H)
    cv.gw = gw
    mask = [0.0] * (W * H)
    for x, y, a in px:
        mask[(y - y0 + 1) * W + (x - x0 + 1)] = a / 255.0
    sh = _blur(mask, W, H, 1, passes=2)
    for i, c in enumerate(sh):
        if c > 0.04:
            y, x = divmod(i, W)
            j = (y + 2) * W + x + 2
            if j < W * H:
                cv.px[j] = (min(255, int(255 * c * 1.5)), 0, 0, 0)
    for i, c in enumerate(mask):
        if c > 0.12:
            k = 0.5 + 0.5 * min(1.0, c)
            cv.px[i] = (255,) + tuple(int(TITLE_COLOUR[j] * k) for j in range(3))
    return cv

def stock_background(template_dir, name=None):
    name = name or donors.stem('art') + 'Sp'
    b = fshlib.Fsh.load('%s/%s.fsh' % (template_dir, name))
    e = b.entries[0][1]
    w, h = struct.unpack_from('<HH', e, 4)
    pal = struct.unpack_from('<256H', e, 16 + w * h + 16)
    rgb = [((v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31) for v in pal]
    px = [rgb[e[16 + i]] for i in range(w * h)]

    def route(c):
        r, g, b_ = c
        return r > 110 and g > 70 and r > b_ + 60 and g > b_ + 30
    hole = [route(c) for c in px]
    grow = list(hole)
    for y in range(h):
        for x in range(w):
            if hole[y * w + x]:
                for dy in range(-2, 9):
                    for dx in range(-2, 9):
                        if 0 <= x + dx < w and 0 <= y + dy < h:
                            grow[(y + dy) * w + x + dx] = True
    hole = grow
    while any(hole):
        nxt = list(hole)
        filled = list(px)
        for y in range(h):
            for x in range(w):
                i = y * w + x
                if not hole[i]:
                    continue
                acc, n = [0, 0, 0], 0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if 0 <= x + dx < w and 0 <= y + dy < h and not hole[(y + dy) * w + x + dx]:
                            c = px[(y + dy) * w + x + dx]
                            acc = [acc[k] + c[k] for k in range(3)]
                            n += 1
                if n >= 2:
                    filled[i] = tuple(v // n for v in acc)
                    nxt[i] = False
        px, hole = filled, nxt
    return w, h, px

def enc_4444(cv):
    return b''.join(struct.pack('<H', (a >> 4) << 12 | (r >> 4) << 8 | (g >> 4) << 4 | b >> 4) for a, r, g, b in cv.px)

def entry_4444(cv, words):
    blob = struct.pack('<B3xHH4H', 0x6D, cv.w, cv.h, *words) + enc_4444(cv)
    return blob + b'\0' * (-len(blob) % 16)

def entry_8bit(cv, words):
    q = [((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3) for _a, r, g, b in cv.px]
    counts = {}
    for v in q:
        counts[v] = counts.get(v, 0) + 1
    pal = sorted(counts, key=lambda v: -counts[v])[:256]
    idx = {v: i for i, v in enumerate(pal)}

    def nearest(v):
        r, g, b = v >> 11, (v >> 5) & 63, v & 31
        return min(range(len(pal)), key=lambda i: ((pal[i] >> 11) - r) ** 2 * 4 + (((pal[i] >> 5) & 63) - g) ** 2
                   + ((pal[i] & 31) - b) ** 2 * 4)
    cache = {}
    data = bytearray()
    for v in q:
        if v not in idx and v not in cache:
            cache[v] = nearest(v)
        data.append(idx[v] if v in idx else cache[v])
    pal += [0] * (256 - len(pal))
    head = struct.pack('<I', 0x7B | (16 + len(data)) << 8) + struct.pack('<HH4H', cv.w, cv.h, *words)
    att = struct.pack('<BxxxHH4H', 0x29, 256, 1, 256, 0, 0, 0) + struct.pack('<256H', *pal)
    return head + bytes(data) + att

def _words(blob):
    return list(struct.unpack_from('<4H', blob, 8))

def _with_words(blob, words):
    return blob[:8] + struct.pack('<4H', *words) + blob[16:]

def build(xz, title, template_dir, closed=True, font_dir=None):
    if font_dir is None:
        raise ValueError('the title needs font_dir (FEData/Art): the game ships no other source for its face')
    art = donors.stem('art')
    tpl = {s: fshlib.Fsh.load(donors.file(template_dir, '%s%s.fsh' % (art, s))) for s in ('', 'Sp')}
    tpl['SpSm'] = fshlib.Fsh.load(donors.file(template_dir, '%sSpSm.FSH' % art))
    out = {}
    xs, zs = [p[0] for p in xz], [p[1] for p in xz]
    if (max(zs) - min(zs)) > (max(xs) - min(xs)) * 288 / 218:
        xz = [(z, -x) for x, z in xz]
    t = tpl[''].entries
    mw = _words(t[0][1])
    cv, pts = road_picture(xz, 288, 218, closed, MAP_CORE, MAP_RIM, MAP_EDGE, 1.4, 2.6, shadow=(5, 2, 0.85), margin=16)
    sx, sy = pts[0]
    ex, ey = (sx, sy + 12) if closed else pts[-1]
    flag, flag2 = _words(t[2][1]), _words(t[3][1])
    flag[0], flag[1] = int(mw[0] + sx), int(mw[1] + sy)
    flag2[0], flag2[1] = int(mw[0] + ex), int(mw[1] + ey)
    tcv = title_picture(title, font_dir)
    tw = _words(t[1][1])
    tw[0] = int(round(TITLE_CENTRE_X - tcv.gw / 2.0)) - 1
    out[''] = fshlib.Fsh([(t[0][0], entry_4444(cv, mw)),
                          (t[1][0], entry_4444(tcv, tw)),
                          (t[2][0], _with_words(t[2][1], flag)),
                          (t[3][0], _with_words(t[3][1], flag2))])
    t = tpl['Sp'].entries
    bw, bh, bpx = stock_background(template_dir)

    def bg(c):
        c.px = [(255,) + p for p in bpx]
    cv, pts = road_picture(xz, bw, bh, closed, SP_CORE, SP_RIM, SP_EDGE, 1.0, 2.0, shadow=(2, 1, 0.8), margin=18, bg=bg)
    sx, sy = pts[0]
    ex, ey = (sx + 6, sy + 6) if closed else pts[-1]
    frames = [(t[k][0], entry_8bit(cv, _words(t[k][1]))) for k in range(5)]
    icons = []
    for k, (px, py) in zip((5, 6), ((sx, sy), (ex, ey))):
        w = _words(t[k][1])
        w[0], w[1] = int(px), int(py)
        icons.append((t[k][0], _with_words(t[k][1], w)))
    out['Sp'] = fshlib.Fsh(frames + icons, tpl['Sp'].pad)
    t = tpl['SpSm'].entries
    mw = _words(t[0][1])
    cv, pts = road_picture(xz, 126, 114, closed, (255, 255, 255), (255, 255, 255), (150, 150, 150), 0.9, 1.8,
                           shadow=(3, 2, 0.9), margin=8)
    sx, sy = pts[0]
    ex, ey = (sx + 6, sy + 6) if closed else pts[-1]
    icons = []
    for k, (px, py) in zip((1, 2), ((sx, sy), (ex, ey))):
        w = _words(t[k][1])
        w[0], w[1] = int(mw[0] + px), int(mw[1] + py)
        icons.append((t[k][0], _with_words(t[k][1], w)))
    out['SpSm'] = fshlib.Fsh([(t[0][0], entry_4444(cv, mw))] + icons, tpl['SpSm'].pad)
    return out
