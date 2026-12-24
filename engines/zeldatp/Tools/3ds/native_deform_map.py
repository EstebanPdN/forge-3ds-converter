"""Blend-shape faces: the array element each native vertex came from.

A .bls makes the game rewrite its model's position array, and a float normal
array too, while it runs (J3DDeformer::deform, J3DCluster.cpp). The native mesh
has vertices of its own, so the bank of such a model carries the source index of
every one of them (native/DEFORM_MAP_FORMAT.md) and the renderer reads the
arrays again in every picture.
"""
import struct
import zlib

from j3d_native_geometry import Arrays, need, sections, span, u16, u32

MAGIC = b'DUSKDM01'
POSITION, NORMAL = 9, 10


def pairs(files):
    """{model file: blend-shape file} of one archive.

    The actors pair them by resource index. On the disc their names do: a
    cutscene's *_fc_tmp.bls moves its *_fc_blend.bmd, and the one other .bls
    (Demo02_00) the model of its own name."""
    def stem(name):
        return name.lower().rsplit('.', 1)[0]
    found = {}
    for shapes in files:
        if not shapes.lower().endswith('.bls'):
            continue
        wanted = {stem(shapes), stem(shapes).removesuffix('_tmp') + '_blend'}
        models = [f for f in files if f.lower().endswith(('.bmd', '.bdl')) and stem(f) in wanted]
        if len(models) != 1 or models[0] in found:
            raise ValueError('Blend shapes without one model of their own: ' + shapes)
        found[models[0]] = shapes
    return found


def moved(shapes, model):
    """The attributes of `model` whose array elements `shapes` can rewrite.

    J3DDeformer::deform leaves integer normals alone, and a cluster without
    normals writes none (Demo18_00)."""
    need(shapes[:8] == b'J3D1bls1' and span(shapes, 32, 4) == b'CLS1', 'Blend-shape file header')
    block = shapes[32:]  # Its size word is 0xCDCDCDCD on the disc; the game does not read it.
    formats = Arrays(sections(model)['VTX1']).formats
    need(formats[POSITION][1] == 4, 'Blend shapes over integer positions')
    clusters = [u32(block, 20) + n * 36 for n in range(u16(block, 8))]
    normals = any(span(block, at + 12, 1)[0] and u16(block, at + 22) for at in clusters)
    return (POSITION, NORMAL) if normals and formats[NORMAL][1] == 4 else (POSITION,)


def compile_map(sources):
    """`sources`: vertex_sources of j3d_native_geometry.convert(model, moved(...))."""
    rows = sorted(sources.items())
    width = len(rows[0][1][0])
    needed = [1 + max(v[n] for _, vertices in rows for v in vertices) for n in range(width)] + [0] * (2 - width)
    start = 32 + 16 * len(rows)
    table, indices = bytearray(), bytearray()
    for identifier, vertices in rows:
        offsets = [0, 0]
        for n in range(width):
            offsets[n] = start + len(indices)
            indices += struct.pack('<%dH' % len(vertices), *(v[n] for v in vertices))
            indices += bytes(-len(indices) % 4)
        table += struct.pack('<4I', identifier, len(vertices), *offsets)
    head = struct.pack('<8s5I', MAGIC, 1, start + len(indices), len(rows), *needed)
    return head + struct.pack('<I', zlib.crc32(head + table + indices)) + table + indices
