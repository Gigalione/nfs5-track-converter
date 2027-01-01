#!/usr/bin/env python3
import glob
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import clone_track
from nfs4 import convert, frd, sky, source
from nfs5 import donors
from nfs5 import scn
from nfs5 import edg

def free_text_base(root):
    from nfs5 import loc
    ids, _ = loc.parse(open(os.path.join(root, 'FEData', 'Locale', 'festrings.loc'), 'rb').read())
    used = {i for i, _ in ids}
    return next(b for b in range(300, 2000) if not any(b + 20 * k in used for k in range(4)))

def write_keys(tdir, name, far=400.0):
    from nfs5 import crp as crplib, sim
    slices = sim.read_slices(crplib.load(os.path.join(tdir, name + '.crp')))
    n = len(slices)
    ids = list(range(0, n, 25))
    if ids[-1] != n - 1:
        ids.append(n - 1)
    ids = ([n - 12, n - 8, n - 4] if n > 20 else []) + ids

    def entry(gate_ids):
        out = bytearray(struct.pack('<2I', 1, len(gate_ids)))
        for i in gate_ids:
            out += struct.pack('<If', i, float(far))
        out += struct.pack('<If', 0xFFFFFFFF, 400.0) * (400 - len(gate_ids))
        return bytes(out)

    open(os.path.join(tdir, name + '_forward.key'), 'wb').write(entry(ids))
    bwd = sorted(n - 1 - i for i in ids[3:])
    open(os.path.join(tdir, name + '_backwards.key'), 'wb').write(entry(([n - 13, n - 9, n - 5] if n > 20 else []) + bwd))
    print('race keys: %d gates x (forward, backwards), draw distance %g m' % (len(ids), far))

def write_fstart(tdir, name, grid_back=12, slices=None):
    from nfs5 import crp as crplib, sim
    if slices is None:
        slices = sim.read_slices(crplib.load(os.path.join(tdir, name + '.crp')))
    n = len(slices)

    def trig(i, kind, width_scale=2.0):
        s = slices[i % n]
        centre, right = s[1:4], s[10:13]
        span = 2.0 * s[16] * width_scale
        pos = '%.6f %.6f %.6f' % tuple(centre)
        rot = '%.6f %.6f %.6f\t%.6f %.6f %.6f\t%.6f %.6f %.6f' % (
            right[0], right[1], right[2], 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
        params = '%d 1 1.000000 %.6f 0.250000 0.000000 200.000000 -1 -1 -1 -1 -1 -1 0 65535 0 0' % (
            kind, span)
        c1 = [centre[k] + right[k] * span / 2 for k in range(3)]
        c2 = [centre[k] - right[k] * span / 2 for k in range(3)]
        corners = '%.6f %.6f %.6f\t%.6f %.6f %.6f' % (c1[0], c1[1], c1[2], c2[0], c2[1], c2[2])
        zeros = '0 0.000000 0.000000 0.000000\t0 0.000000 0.000000 0.000000'
        return 'TRIGGER_ELEMENT 5\n%s\n%s\n%s\n%s\n%s\n' % (pos, rot, params, corners, zeros)

    gi = max(n - grid_back, 0)
    for suffix, grid_i, line_i in (('_fstart', gi, 0), ('_bstart', 12, 0)):
        text = trig(grid_i, 2) + '\n' + trig(line_i, 1) + '\n'
        open(os.path.join(tdir, name + suffix + '.scn'), 'w', newline='').write(text)

def snow_template(stock):
    from nfs5 import crp
    c = crp.load(donors.file(os.path.join(stock, 'GameData', 'Track'), donors.stem('snow') + '.crp'))
    e = crp.misc_entries(c)[bytes([130]) + b'\x00tm'][0]
    return bytes(c.raw[e['data']:e['data'] + e['length']])

def fence_template(stock):
    from nfs5 import crp
    import struct as _s
    c = crp.load(donors.file(os.path.join(stock, 'GameData', 'Track'), donors.stem('fence') + '.crp'))
    for key, ents in crp.misc_entries(c).items():
        if key[1:] == b'\x00tm':
            for e in ents:
                r = c.raw[e['data']:e['data'] + e['length']]
                if len(r) == 76 and r[0x28:0x2c] == b'fen4':
                    return bytes(r)
    return None

NIGHT_WORD = 0x78

def set_night(root, name, night):
    from nfs5 import trk as trklib
    for p in (os.path.join(root, 'FEData', 'Data', 'nfs5.trk'), os.path.join(root, 'SaveData', 'nfs5.trk')):
        if not os.path.exists(p):
            continue
        ents = trklib.split(open(p, 'rb').read())
        for e in ents:
            if trklib.cstr(e[8:28]).lower() == name:
                struct.pack_into('<I', e, NIGHT_WORD, 2 if night else 0)
        open(p, 'wb').write(b''.join(bytes(e) for e in ents))

NIGHT_MAP_HEADER = {
    'tint': 1.801324,
    'ambient': 0.304636,
    'interior': 1.000000,
    'lightdecal': 1.112583,
}
_NIGHT_ID_OP = 0x49640001
_NIGHT_NV_OP = 0x4E560001
_NIGHT_AM_KEY = 0x416D0001
_NIGHT_DF_KEY = 0x64660001
_NIGHT_METHODS = {'FakeSort', 'Normal', 'Opaque', 'NormMatState'}

def set_night_render_methods(crp_path):
    import re
    raw = bytearray(open(crp_path, 'rb').read())
    i, idx, patched = 16, 0, []
    while all(0x20 <= c < 0x7F for c in raw[i:i + 4]):
        tag = raw[i:i + 4][::-1]
        a, _b, c3 = struct.unpack_from('<3I', raw, i + 4)
        if tag == b'RMth':
            off = 16 + 16 * idx + c3
            ln = a >> 8
            rec = bytearray(raw[off:off + ln])
            rname = rec[:16].split(b'\x00')[0].decode('latin1', 'replace')
            if rname in _NIGHT_METHODS and len(rec) >= 0x1C:
                n_passes, n_ops, _nb = struct.unpack_from('<3I', rec, 0x10)
                ops0 = 0x1C + 16 * n_passes
                changed = False
                for k in range(n_ops):
                    o = ops0 + 16 * k
                    key, cls, param, mask = struct.unpack_from('<4I', rec, o)
                    if key == _NIGHT_ID_OP and cls == 0x800C and mask == 0x40000:
                        nv_cls = 0x8003 if rname == 'Opaque' else 0x8002
                        struct.pack_into('<4I', rec, o, _NIGHT_NV_OP, nv_cls, 0, 8)
                        changed = True
                    elif key == _NIGHT_AM_KEY and cls == 0x8007:
                        struct.pack_into('<I', rec, o + 4, 0x8011)
                        changed = True
                    elif key == _NIGHT_DF_KEY and mask == 0x40008:
                        struct.pack_into('<I', rec, o + 12, 8)
                        changed = True
                if changed:
                    raw[off:off + ln] = rec
                    patched.append(rname)
        i += 16
        idx += 1
    open(crp_path, 'wb').write(bytes(raw))
    return patched

def set_night_light(root, stock, name, night):
    import re
    tdir = os.path.join(root, 'GameData', 'Track')
    map_path = os.path.join(tdir, name + '.map')
    shutil.copy(donors.file(os.path.join(stock, 'GameData', 'Track'), donors.stem('geo') + '.map'), map_path)
    if not night:
        print('night: off - the day light header')
        return
    text = open(map_path, 'r', newline='').read()
    for key, val in NIGHT_MAP_HEADER.items():
        text = re.sub(rf'^{key}=[^\n]*', f'{key}=1.000000,{val:.6f},{val:.6f},{val:.6f}', text, count=1, flags=re.M)
    text = re.sub(r'^interiordiffuse=[^\n]*\n', '', text, count=1, flags=re.M)
    open(map_path, 'w', newline='').write(text)
    patched = set_night_render_methods(os.path.join(tdir, name + '.crp'))
    print('night: dark light header + night render methods (%s)' % ', '.join(patched or ['none found']))

def install(root, stock, nfs4, name, tid, tbase, display, sky_base=None, snow=False, band=None, dome=None, fit=(6, 45, 28), fog_scale=1.0, fog_floor=0.0, earth=False, designed=False, water=None, world_col=False, dome_flat=False, band_top=None, band_art_shift=0.0, band_wrap=None, grid_back=12,
            edg_on=False, **opts):
    from nfs5 import trk
    opts.setdefault('occlude', False)
    from nfs4 import sky as skylib
    opts.setdefault('occluder_color', skylib.parse_fog(source.path(nfs4, 'TR.INI'))[0])
    present = any(trk.cstr(e[8:28]).lower() == name for e in trk.split(open(os.path.join(root, 'FEData', 'Data', 'nfs5.trk'), 'rb').read()))
    if not present:
        clone_track.clone(root, donors.stem('geo'), name, tid, tbase or free_text_base(root), display)
    night = opts.pop('night', None)
    if night is not None:
        set_night(root, name, night)
    tdir = os.path.join(root, 'GameData', 'Track')
    donor = os.path.join(stock, 'GameData', 'Track')
    for ext in ('.edg', '.jnc'):
        stale = os.path.join(tdir, name + ext)
        if os.path.exists(stale):
            os.remove(stale)
    F = frd.parse(open(source.path(nfs4, 'TR.FRD'), 'rb').read())
    polys = []
    echo = opts.pop('tunnel_echo', False)
    sound = opts.pop('sound', None)
    geo = donors.stem('geo')
    sky_base = donors.sky(sky_base)
    sound_lines = opts.pop('sound_lines', ())
    r = convert.convert(nfs4, donors.file(donor, geo + '.crp'), donors.file(donor, geo + '.fsh'), name, nblocks=len(F['blocks']),
                        strip_donor=True, rays='skip', floors='sink', fence_flags=0x20,
                        snow_template=snow_template(stock) if snow else None,
                        fence_template=fence_template(stock),
                        sea_art=donors.file(donor, (sky_base or donors.stem('fence')).lower() + '.fsh'), trace=polys, **opts)
    open('%s/%s.crp' % (tdir, name), 'wb').write(r.crp.tobytes())
    if edg_on:
        open('%s/%s.edg' % (tdir, name), 'wb').write(edg.from_track(r.crp).tobytes())
    r.bank.save('%s/%s.fsh' % (tdir, name))
    write_keys(tdir, name)
    write_fstart(tdir, name, grid_back=grid_back)
    os.makedirs(tdir + '/racer/work', exist_ok=True)
    for n in (0, 1):
        open('%s/racer/work/%s%d.lsp' % (tdir, name, n), 'wb').write(r.lsp)
    for f in glob.glob(os.path.join(donor, geo + '_*.scn')):
        text = scn.drop_kinds(open(f, newline='').read(), {'GEOM'})
        open(os.path.join(tdir, os.path.basename(f).replace(geo, name, 1)), 'w', newline='').write(text)
    vr = F['vroad'][:len(F['blocks']) * 8]
    marks = [q for q in polys if getattr(q[0], '_tunnel', None) is not None]
    if echo or marks:
        zones = convert.tunnel_marks(polys, vr) if marks else []
        if echo and not zones:
            zones = convert.tunnel_zones(polys, vr)
        path = os.path.join(tdir, name + '_audio.scn')
        open(path, 'a', newline='').write(convert.tunnel_sound(
            zones, vr, convert.Frame(F['vroad'][0], 1.0, convert.START, opts.get('mirror', False))))
        print('tunnel echo: %d tunnel(s): %s%s' % (len(zones), ', '.join(
            'slices %d-%d%s' % (z[0], z[1], ' (%.0f m wide)' % (2 * z[2]) if len(z) > 2 else '') for z in zones),
            '' if zones or not marks else ' - the tunnel marks matched no roof over the road'))
    from nfs4 import ambient
    ambient.install_ambience(nfs4, stock, root, convert.Frame(F['vroad'][0], 1.0, convert.START, opts.get('mirror', False)),
                             vr, os.path.join(tdir, name + '_audio.scn'), sound=sound if sound is not None else -1,
                             loops=sound_lines)
    from nfs4 import cameras
    with open(os.path.join(tdir, name + '_cameras.scn'), 'w', newline='') as f:
        f.write(cameras.auto_scene(F, convert.Frame(F['vroad'][0], 1.0, convert.START, opts.get('mirror', False)), vr, log=print))
    sky.write_sky(nfs4, donor + '/Sky', tdir + '/Sky', sky_base, name, 'ring', fit=fit, band=band, dome=dome, fog_scale=fog_scale, fog_floor=fog_floor, earth=earth,
                  art_shift=band_art_shift,
            max_y=max(v.ref[1] for v in F['vroad']), designed=designed, water=water, world_col=world_col, dome_flat=dome_flat,
            band_top=band_top, band_wrap=band_wrap)
    if night is not None:
        set_night_light(root, stock, name, night)

if __name__ == '__main__':
    a = sys.argv[1:]
    install(a[0], a[1], a[2], a[3], int(a[4]), int(a[5]), a[6], a[7] if len(a) > 7 else None,
            len(a) > 8 and a[8] == 'snow')
