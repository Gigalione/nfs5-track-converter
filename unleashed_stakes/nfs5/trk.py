import struct

ENTRY = 0x4A8

def split(data):
    assert len(data) % ENTRY == 0
    return [bytearray(data[i:i + ENTRY]) for i in range(0, len(data), ENTRY)]

def cstr(b):
    return bytes(b).split(b'\0')[0].decode('latin1')

def put_str(e, off, s, size=20):
    b = s.encode('latin1')
    assert len(b) < size
    e[off:off + size] = b + b'\0' * (size - len(b))

def info(e):
    return dict(id=struct.unpack_from('<h', e, 0)[0], text=struct.unpack_from('<i', e, 4)[0],
                name=cstr(e[8:28]), art=cstr(e[0x30:0x44]), sp=cstr(e[0x44:0x58]),
                spsm=cstr(e[0x58:0x6C]))

def clone(entries, src_name, new_name, new_id, new_text, art=None):
    src = next(e for e in entries if cstr(e[8:28]).lower() == src_name.lower())
    e = bytearray(src)
    struct.pack_into('<h', e, 0, new_id)
    struct.pack_into('<i', e, 4, new_text)
    put_str(e, 8, new_name)
    if art:
        put_str(e, 0x30, art[0])
        put_str(e, 0x44, art[1])
        put_str(e, 0x58, art[2])
    return e
