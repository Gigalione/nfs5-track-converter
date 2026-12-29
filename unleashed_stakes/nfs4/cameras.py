import math

def _unit(v):
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return tuple(x / n for x in v)

def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])

def _f(v):
    return '%.6f' % v

def _row(*vals):
    return ' '.join(_f(v) for v in vals)

AUTO_SPACING = 200.0
AUTO_HEIGHT = 4.0
AUTO_HALF_ANGLE = 40.0
AUTO_BLOCK_CHUNKS = (7, 8, 9, 10)

def _tri(a, b, c, o, d, eps=1e-6):
    e1 = [b[k] - a[k] for k in range(3)]
    e2 = [c[k] - a[k] for k in range(3)]
    p = (d[1] * e2[2] - d[2] * e2[1], d[2] * e2[0] - d[0] * e2[2], d[0] * e2[1] - d[1] * e2[0])
    det = e1[0] * p[0] + e1[1] * p[1] + e1[2] * p[2]
    if abs(det) < 1e-9:
        return False
    inv = 1.0 / det
    tvec = [o[k] - a[k] for k in range(3)]
    u = (tvec[0] * p[0] + tvec[1] * p[1] + tvec[2] * p[2]) * inv
    if u < -eps or u > 1 + eps:
        return False
    q = (tvec[1] * e1[2] - tvec[2] * e1[1], tvec[2] * e1[0] - tvec[0] * e1[2], tvec[0] * e1[1] - tvec[1] * e1[0])
    v = (d[0] * q[0] + d[1] * q[1] + d[2] * q[2]) * inv
    if v < -eps or u + v > 1 + eps:
        return False
    return -eps <= (e2[0] * q[0] + e2[1] * q[1] + e2[2] * q[2]) * inv <= 1 + eps

def _objects(xobjs):
    for x in xobjs if xobjs is not None else ():
        if isinstance(x, list) or isinstance(x, tuple):
            if len(x) == 4 and all(isinstance(i, int) for i in x):
                continue
            for y in _objects(x):
                yield y
        elif hasattr(x, 'polygons'):
            yield x

def _blockers(F):
    tris = []

    def add(verts, objs, polys):
        for xo in objs:
            if xo.type in (1, 4, 6):
                base = len(verts)
                verts += [tuple(v[k] + xo.pt[k] for k in range(3)) for v in xo.vertices]
                polys += [type(p)(tuple(i + base for i in p.vertex), p.texture, p.texflags, p.anim) for p in xo.polygons]
        for p in polys:
            if max(p.vertex) < len(verts):
                q = [verts[i] for i in p.vertex]
                tris.append((q[0], q[1], q[2]))
                tris.append((q[0], q[2], q[3]))

    for b in F['blocks']:
        add(list(b.vertices), list(_objects(b.xobjs)), [p for c in AUTO_BLOCK_CHUNKS for p in b.chunks[c]])
    for lst in F.get('globals', []):
        add([], list(_objects(lst)), [])
    return tris

def auto_scene(F, frame, vroad, spacing=AUTO_SPACING, height=AUTO_HEIGHT, half_angle=AUTO_HALF_ANGLE, log=None):
    n = len(vroad)
    ref = [v.ref for v in vroad]
    arc = [0.0]
    for i in range(n):
        arc.append(arc[-1] + math.dist(ref[i], ref[(i + 1) % n]))
    total = arc[n]
    count = max(4, int(round(total / spacing)))
    step = total / count
    blockers = _blockers(F)

    def at(s):
        s %= total
        i = max(0, min(n - 1, next(j for j in range(n + 1) if arc[j] >= s) - 1))
        t = (s - arc[i]) / max(1e-6, arc[i + 1] - arc[i])
        a, b = ref[i], ref[(i + 1) % n]
        pos = tuple(a[k] + (b[k] - a[k]) * t for k in range(3))
        fwd = _unit((b[0] - a[0], 0.0, b[2] - a[2]))
        return pos, fwd, (-fwd[2], 0.0, fwd[0]), min(vroad[i].left_wall, vroad[i].right_wall)

    def clear(near, eye, targets):
        for tp in targets:
            d = tuple(tp[k] - eye[k] for k in range(3))
            for tr in near:
                if _tri(tr[0], tr[1], tr[2], eye, d):
                    return False
        return True

    out = []
    placed = []
    for g in range(count):
        s0 = g * step
        gate_a, fwd_a, right_a, wa = at(s0)
        gate_b, fwd_b, right_b, wb = at(s0 + step)
        mid, fwd, right, wm = at(s0 + step * 0.5)
        eye = None
        near = [tr for tr in blockers if min(math.dist(c, mid) for c in tr) < 200.0]
        for h in (height, height + 2.5, height + 6.0):
            for lat in (2.0, 4.0, 7.0, 11.0, 16.0):
                for side in ((1, -1) if g % 2 == 0 else (-1, 1)):
                    cand = tuple(mid[k] + right[k] * side * (min(wm, 10.0) + lat) + (h if k == 1 else 0.0) for k in range(3))
                    if clear(near, cand, (gate_a, gate_b)):
                        eye = cand
                        break
                if eye:
                    break
            if eye:
                break
        if eye is None:
            eye = tuple(mid[k] + right[k] * (1 if g % 2 == 0 else -1) * (min(wm, 10.0) + 2.0) + (height + 6.0 if k == 1 else 0.0) for k in range(3))
        placed.append(eye)
        look = _unit((mid[0] - eye[0], mid[1] - eye[1], mid[2] - eye[2]))
        cam_up = _unit(_cross(_cross(look, (0.0, 1.0, 0.0)), look))
        pos = frame.point(eye)
        opens = 1 if g == 0 else (2 if g == count - 1 else 0)
        out += ['CAMERA_ELEMENT 4\r\n',
                ' '.join(_f(x) for x in pos) + '\r\n',
                '\t'.join((_row(*frame.vec(look)), _row(*frame.vec(cam_up)), _row(*frame.vec(_cross(look, cam_up))))) + '\r\n',
                '0 0.000000 1\r\n',
                '1 1 12 1 %d 3.000000 1 %s 0.600000\r\n' % (opens, _f(half_angle)),
                '0.000000 0.000000 0.000000\r\n',
                'c%d\r\n' % (g + 1)]
        for gate, f, width in ((gate_a, fwd_a, wa), (gate_b, fwd_b, wb)):
            half = min(width, 14.0) + 4.0
            centre = frame.point(gate)
            fv = frame.vec(f)
            rv = frame.vec((-f[2], 0.0, f[0]))
            p1 = tuple(centre[k] - rv[k] * half for k in range(3))
            p2 = tuple(centre[k] + rv[k] * half for k in range(3))
            dv = fv if gate is gate_a else tuple(-x for x in fv)
            out += ['TRIGGER_ELEMENT 5\r\n',
                    ' '.join(_f(x) for x in centre) + '\r\n',
                    '\t'.join((_row(*fv), _row(0.0, 1.0, 0.0), _row(*rv))) + '\r\n',
                    '6 1 %s 25.000000 0.250000 0.000000 200.000000 -1 -1 -1 -1 %d -1 0 65535 0 0\r\n' % (_f(2 * half), 3 * g),
                    ' '.join(_f(x) for x in p1) + '\t' + ' '.join(_f(x) for x in p2) + '\r\n',
                    '1 %s %s %s 0 0 0 0\r\n' % (_f(dv[0]), _f(dv[1]), _f(dv[2])),
                    'Replay Camera Trigger\r\n']
    if log:
        raised = sum(1 for g, e in enumerate(placed) if e[1] > at(g * step + step * 0.5)[0][1] + height + 1.0)
        log('replay cameras: %d generated, one every %.0f m, the first %.0f m from the road centre; %d raised above %.0f m'
            % (count, step, math.dist(placed[0], at(step * 0.5)[0]), raised, height))
    return ''.join(out)
