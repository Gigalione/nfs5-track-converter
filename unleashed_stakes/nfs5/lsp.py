import struct

def pack(points_xz):
    return struct.pack('<I', 1) + b''.join(struct.pack('<2f', x, z) for x, z in points_xz)
