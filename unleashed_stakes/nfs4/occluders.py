import math

def _area(pts):
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(pts, pts[1:] + pts[:1])) / 2

def _inside(pt, poly):
    x, z = pt
    c = False
    for (x1, z1), (x2, z2) in zip(poly, poly[1:] + poly[:1]):
        if (z1 > z) != (z2 > z) and x < (x2 - x1) * (z - z1) / (z2 - z1) + x1:
            c = not c
    return c

def is_closed(centre, limit=60.0):
    return math.dist(centre[0], centre[-1]) < limit

def inner_walls(centre, geometry, step=3, clearance=6.0, max_depth=90.0, min_width=110.0, middle=0.5):
    n = len(centre)
    sign = 1.0 if _area(centre) > 0 else -1.0
    cell = 8.0
    grid = {}
    for x, _y, z in geometry:
        grid.setdefault((int(x // cell), int(z // cell)), []).append((x, z))

    def blocked(x, z, r):
        cx, cz = int(x // cell), int(z // cell)
        k = int(r // cell) + 1
        for i in range(cx - k, cx + k + 1):
            for j in range(cz - k, cz + k + 1):
                for gx, gz in grid.get((i, j), ()):
                    if (gx - x) ** 2 + (gz - z) ** 2 < r * r:
                        return True
        return False

    samples = []
    for i in range(0, n, step):
        a, b = centre[(i - step) % n], centre[(i + step) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(tx, tz) or 1.0
        nx, nz = -tz / ln * sign, tx / ln * sign
        p = centre[i]
        if not _inside((p[0] + nx * 6, p[1] + nz * 6), centre):
            nx, nz = -nx, -nz
        width = 1e9
        for j in range(0, n, 2):
            k = min(abs(j - i), n - abs(j - i))
            if k < 40:
                continue
            dx, dz = centre[j][0] - p[0], centre[j][1] - p[1]
            if dx * nx + dz * nz > 0:
                width = min(width, math.hypot(dx, dz))
        far = 0.0
        d = 6.0
        while d <= max_depth:
            if blocked(p[0] + nx * d, p[1] + nz * d, 4.0):
                far = d
            d += 3.0
        samples.append([p, nx, nz, width, far, i])
    fars = [q[4] for q in samples]
    m = len(samples)
    for k, q in enumerate(samples):
        w = sorted(fars[(k + o) % m] for o in range(-3, 4))
        q[4] = w[len(w) // 2]
    want = [middle * q[3] if q[3] >= min_width else None for q in samples]
    smooth = []
    for k in range(m):
        win = [want[(k + o) % m] for o in range(-5, 6)]
        if want[k] is None or any(w is None for w in win):
            smooth.append(None)
        else:
            smooth.append(sum(win) / len(win))
    pts = []
    for q, d in zip(samples, smooth):
        p, nx, nz, width, far, i = q
        if d is None or d < far + clearance or d > 0.6 * width:
            pts.append(None)
        else:
            pts.append((p[0] + nx * d, p[1] + nz * d, i))
    out = []
    for a, b in zip(pts, pts[1:] + pts[:1]):
        if a is None or b is None or math.hypot(b[0] - a[0], b[1] - a[1]) > 70.0:
            continue
        if _inside((a[0], a[1]), centre) and _inside((b[0], b[1]), centre):
            out.append(((a[0], a[1]), (b[0], b[1])))
    return out
