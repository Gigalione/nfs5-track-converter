#!/usr/bin/env python3
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import install_track
import make_trackart
from nfs4 import convert

AI_WIDTH_DEFAULT = 0.8

def with_cfg(opts, cfg):
    opts = dict(opts)
    if cfg:
        preset_surf = opts.get('surfaces') or {}
        opts = dict(cfg, **opts)
        opts['drop_ids'] = tuple(sorted(set(cfg.get('drop_ids', ())) | set(opts.get('drop_ids', ()))))
        for k in ('dist_scale', 'dist_far', 'night'):
            if k in cfg:
                opts[k] = cfg[k]
        if 'surfaces' in cfg or 'surface_off' in cfg:
            surf = merged_surfaces(preset_surf, cfg)
            if surf:
                opts['surfaces'] = surf
            else:
                opts.pop('surfaces', None)
        opts.pop('surface_off', None)
    if 'sim_width' not in opts and 'sim_width_scale' not in opts and not opts.get('sim_width_zones'):
        opts['sim_width_scale'] = AI_WIDTH_DEFAULT
    return opts

CFG_DIR = os.environ.get('US_CFG_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cfg')
KEY_LEN = 16

def load_cfg(name):
    path = os.path.join(CFG_DIR, name + '.cfg')
    if not os.path.exists(path):
        return {}
    drop, refl, solid, tunnel, vis = set(), [], [], [], []
    loops = []
    speed = {}
    scroll = set()
    flowkeep = set()
    surf, plain, asph = {}, set(), set()

    def texid(w):
        if len(w) == KEY_LEN and all(c in '0123456789abcdef' for c in w.lower()):
            return w.lower()
        try:
            return int(w.lower().lstrip('q'), 16)
        except ValueError:
            return None

    def piece(words, out):
        tid = texid(words[1])
        if tid is None:
            return
        rest = words[2:]
        grp = 'line%d' % len(out)
        if not re.fullmatch(r'[-\d.]+', rest[0]):
            grp = rest[0]
            rest = rest[1:]
        vals = [float(w) for w in rest[:5]]
        hashes = ()
        if len(rest) > 5 and re.fullmatch(r'\d+', rest[5]):
            hashes = tuple(rest[6:6 + int(rest[5])])
        out.append((tid, vals[0], vals[1], vals[2], grp) + tuple(vals[3:5]) + (hashes,))

    opts = {}
    for line in open(path):
        words = line.split('#', 1)[0].split()
        if not words:
            continue
        if words[0].lower() == 'loop' and len(words) >= 6:
            loops.append(line)
        elif words[0].lower() == 'scrollspeed' and len(words) >= 3:
            try:
                sp = float(words[1])
            except ValueError:
                sp = 0.0
            if sp > 0:
                speed.update({t: int(round(sp)) for t in (texid(w) for w in words[2:]) if t is not None})
        elif words[0].lower() == 'flowkeep':
            flowkeep.update(t for t in (texid(w) for w in words[1:]) if t is not None)
        elif words[0].lower() == 'scroll':
            scroll.update(t for t in (texid(w) for w in words[1:]) if t is not None)
        elif words[0].lower() == 'drop':
            drop.update(t for t in (texid(w) for w in words[1:]) if t is not None)
        elif words[0].lower() == 'reflect' and len(words) >= 5:
            piece(words, refl)
        elif words[0].lower() == 'solid' and len(words) >= 5:
            piece(words, solid)
        elif words[0].lower() == 'tunnel' and len(words) >= 5:
            piece(words, tunnel)
        elif words[0].lower() == 'visline' and len(words) >= 5:
            vals = [float(w) for w in words[1:5]]
            hts = [float(w) for w in words[5:7]]
            vis.append(tuple(vals + hts))
        elif words[0].lower() == 'dist' and len(words) >= 2 and re.fullmatch(r'[\d.]+', words[1]):
            opts['dist_scale'] = float(words[1])
            opts['dist_far'] = tuple(words[2:])
        elif words[0].lower() == 'night' and len(words) >= 2:
            opts['night'] = words[1].lower() in ('1', 'on', 'true', 'yes')
        elif words[0].lower() == 'surface' and len(words) >= 3:
            kind = words[1].lower()
            for t in (texid(w) for w in words[2:]):
                if t is None:
                    continue
                if kind in convert.SURFACES:
                    surf[t] = kind
                elif kind == 'asphalt':
                    surf.pop(t, None)
                    plain.add(t)
                    asph.add(t)
    if drop:
        opts['drop_ids'] = tuple(sorted(drop))
    if scroll:
        opts['anim_scroll'] = tuple(sorted(scroll))
    if flowkeep:
        opts['anim_flowkeep'] = tuple(sorted(flowkeep))
    if speed:
        opts['anim_speed'] = dict(speed)
    if surf:
        opts['surfaces'] = dict(surf)
    if plain:
        opts['surface_off'] = tuple(sorted(plain - set(surf)))
    if asph - set(surf):
        opts['surface_asphalt'] = tuple(sorted(asph - set(surf)))
    if drop:
        opts['drop_ids'] = tuple(sorted(drop))
    if scroll:
        opts['anim_scroll'] = tuple(sorted(scroll))
    if flowkeep:
        opts['anim_flowkeep'] = tuple(sorted(flowkeep))
    if speed:
        opts['anim_speed'] = dict(speed)
    if surf:
        opts['surfaces'] = dict(surf)
    if plain:
        opts['surface_off'] = tuple(sorted(plain - set(surf)))
    if asph - set(surf):
        opts['surface_asphalt'] = tuple(sorted(asph - set(surf)))
    if refl:
        opts['reflections'] = tuple(refl)
    if solid:
        opts['solids'] = tuple(solid)
    if tunnel:
        opts['tunnels'] = tuple(tunnel)
    if vis:
        opts['vis_segments'] = tuple(vis)
    if loops:
        opts['sound_lines'] = tuple(loops)
    return opts

def installed(slug):
    row = next(t for t in TRACKS if t[0] == slug)
    return re.sub('[^a-z0-9]', '', row[3].lower())

def merged_surfaces(preset, cfg):
    s = dict(preset or {})
    for t in cfg.get('surface_off', ()):
        s.pop(t, None)
    s.update(cfg.get('surfaces') or {})
    return s

DESIGNED = {'designed': True, 'dist_scale': 2.0,
            'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
            'lanes': True,
            'band_top': 320}

TRACKS = (
    ('t01', '', 57, '', 'sky1', False, None, {'sound': 10,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'wall_textures': (35, 137, 138, 143, 144, 149),
        'sim_avoid': ((503, 522),),
        'sim_boxes': ((1146.3, -10.0, -761.8, 1157.6, -4.0, -714.5),),
    }),
    ('t02', '', 59, '', 'sky2', False, None, {'sound': 1,
        'designed': True,
        'dist_scale': 1.4,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'fog_floor': 12.0,
        'special_objects': True,
        'sim_width_scale': 0.6,
    }),
    ('t03', '', 58, '', 'sky1', False, None, {'sound': 3,
        'designed': True,
        'dist_scale': 1.5,
        'dist_far': ('road',),
        'lanes': True,
        'band_top': 320,
        'sim_width': 4.8,
        'ground_flags': 80,
        'special_objects': True,
        'wall_textures': (55, 56, 97, 136, 137, 138, 139, 155, 158, 163),
    }),
    ('t04', '', 56, '', 'sky3', False, None, {'sound': 18,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'special_objects': True,
        'anim_drop': (224,),
        'sim_avoid': ((200, 214), (500, 612), (978, 1120)),
        'sim_boxes': ((-280.8, 37.7, 293.1, -277.8, 43.8, 293.9), (-289.9, 37.7, 262, -286.9, 43.8, 262.9), (-299.1, 37.7, 226.4, -296, 43.8, 226.8), (-293.9, 36.7, 189.8, -290.9, 42.8, 190.5), (-285.7, 35.1, 158.5, -282.8, 41.2, 159.4), (-274.9, 32.8, 118.6, -270.5, 39.2, 124), (-257.5, 31.2, 89.6, -255.3, 37.3, 91.8), (-219.4, 30.3, 55.6, -217.4, 36.5, 58), (-193.3, 29.5, 30.7, -190.8, 35.6, 32.5), (-177.8, 27.1, -6.3, -174.9, 33.2, -5.3), (-167.1, 23.9, -45.9, -164.1, 30, -45.1), (-153.5, 19, -95, -150.6, 25.1, -93.9), (-139.8, 15.3, -129.6, -134.4, 21.9, -123.8), (-118.1, 12.6, -150.8, -115.9, 18.7, -148.6), (-96.6, 10.1, -169.8, -94.9, 16.2, -167.3), (-57.7, 9.2, -176.8, -57.6, 15.3, -173.7), (-25.4, 9.2, -175.8, -25.3, 15.3, -172.7), (65.9, 1.2, 481.5, 66.1, 5, 485.7), (304.7, 68.7, 1189.1, 307.5, 74.9, 1190.4), (310.9, 68.7, 1220.9, 314, 74.9, 1220.9), (309.4, 68.7, 1252.9, 312.5, 74.9, 1253.3), (300.1, 68.7, 1277.6, 302.7, 74.9, 1279.3), (278.4, 68.7, 1300.3, 280.3, 74.9, 1302.7), (245.8, 68.7, 1314.9, 246.4, 74.9, 1317.9), (214.1, 68.7, 1315.8, 214.2, 74.9, 1318.9), (186.4, 68.7, 1314, 186.8, 74.9, 1317), (148.5, 68.8, 1297.3, 149.7, 75, 1300.2), (121.8, 68.8, 1291.4, 122.1, 75, 1294.4), (89.5, 68.8, 1289.2, 90.2, 75, 1292.2), (64.1, 68.8, 1269.8, 66.5, 75, 1271.8), (44.8, 68.8, 1244, 47.4, 75, 1245.8), (29.9, 70.8, 1220.8, 32.6, 77.2, 1222.5), (15.3, 75.4, 1197.6, 18, 81.9, 1199.2), (-299.5, 36.7, 189.8, -290.9, 37.7, 217.5)),
        'band_art_shift': 60.0,
    }),
    ('t05', '', 66, '', 'sky1', False, None, {'sound': 4,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'ground_flags': 96,
        'drop_ids': (40,),
        'drive': True,
        'grid_width': 5.0,
        'wall_textures': (135, 145, 164),
        'special_objects': True,
    }),
    ('t06', '', 61, '', 'sky2', False, None, {'sound': 7,
        'band_top': 320,
        'special_objects': True,
        'sim_width_scale': 0.6,
        'grid_back': 26,
    }),
    ('t07', '', 67, '', 'sky4', True, None, {'sound': 6,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'special_objects': True,
    }),
    ('t08', '', 55, '', 'sky1', False, None, {'sound': 5,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'fog_scale': 0.2,
        'world_col': True,
        'dome_flat': True,
        'sim_width': 6.0,
        'sim_width_zones': ((575, 620, 3.0), (14, 30, 2.2)),
        'barriers': False,
        'sim_avoid': True,
        'prop_lift': False,
        'tunnel_echo': True,
        'special_objects': True,
        'sprite_cross': True,
        'alpha_upsample': 4,
        'sprite_textures': (136, 137, 138, 139, 71, 70, 61, 62, 64, 65, 67, 68, 85, 63, 66, 69, 72),
        'alpha_cutout': False,
        'filter_templates': False,
    }),
    ('t09', '', 50, '', 'sky5', False, None, {'sound': 16,
        'barriers': False,
        'band_top': 320,
        'sim_width_scale': 0.7,
    }),
    ('t10', '', 51, '', 'sky5', False, None, {'sound': 12,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'composite_additive': True,
        'water': 90,
        'sea': 90,
        'overhead_static': True,
        'barriers': False,
        'sim_width': 6.5,
        'sea_raise': ((-2, -4, 6.11), (-2, -3, 6.11), (-2, -2, 6.11), (-1, -4, 6.11), (-1, -3, 6.11), (-2, 1, 0.1), (-1, 1, 0.1), (-1, 2, 3.65), (2, -4, -0.77), (3, -4, -0.77), (3, -3, -0.77), (4, -4, -0.77), (4, -3, -0.77)),
    }),
    ('t11', '', 54, '', 'sky5', False, None, {'sound': 2,
        'sim_width': 7.5,
        'designed': True,
        'dist_scale': 2.0,
        'band_top': 320,
        'special_objects': True,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'lane', 'uvflow'),
        'wall_textures': (26, 43, 45, 46, 51, 52, 53, 58, 59, 93, 94, 95, 96, 102, 103, 127, 143, 144, 163, 185, 192, 194),
        'billboard_textures': (127, 158, 159, 166),
    }),
    ('t12', '', 53, '', 'sky2', False, None, {'sound': 14,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
    }),
    ('t13', '', 62, '', 'sky1', False, None, {'sound': 8,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'special_objects': True,
        'sim_avoid': True,
        'sim_asphalt': True,
        'sim_asphalt_slices': 15,
    }),
    ('t14', '', 63, '', 'sky1', False, None, {'sound': 9,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'special_objects': True,
        'sim_width_scale': 0.8,
        'sim_avoid': True,
        'sim_width_zones': ((12, 30, 2.0), (460, 480, 2.0)),
        'ground_lift': ((236.0, -96.0, 28.0, 6.5, 1.1),),
    }),
    ('t15', '', 52, '', 'sky1', False, None, {'sound': 0,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'wall_textures': (45, 62, 68, 69, 77, 80, 122),
        'sim_width': 7.0,
        'grid_width': 3.5,
        'special_objects': True,
    }),
    ('t16', '', 60, '', 'sky6', False, None, {'sound': 15,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'grid_width': 4.5,
        'sim_avoid': ((195, 232),),
        'sim_width_zones': ((394, 432, 3.0), (778, 802, 3.5), (846, 906, 3.0), (1274, 1306, 3.0)),
    }),
    ('t17', '', 64, '', 'sky6', False, None, {'sound': 11,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'sim_width_scale': 0.6,
        'sim_avoid': ((195, 232),),
        'sim_width_zones': ((380, 460, 3.0), (502, 528, 3.5), (596, 644, 2.2), (766, 804, 3.0), (850, 878, 3.0), (1158, 1194, 3.5)),
    }),
    ('t18', '', 65, '', 'sky7', False, None, {'sound': 13,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'sim_width_scale': 0.7,
        'grid_width': 6.5,
    }),
    ('t19', '', 68, '', 'sky4', True, None, {'sound': 17,
        'designed': True,
        'dist_scale': 2.0,
        'dist_far': ('road', 'ground', 'wall', 'overhead', 'uvflow'),
        'lanes': True,
        'band_top': 320,
        'sim_width_scale': 0.8,
        'grid_width': 6.5,
    }),
)
