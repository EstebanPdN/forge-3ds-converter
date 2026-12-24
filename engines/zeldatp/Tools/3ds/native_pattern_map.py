"""Texture patterns (BTP): the other images a material can show.

While a BTP plays, J3DTexNoAnm::calc writes another number of the model's own
texture table into GX map 0 of a material: closed eyes, mouths, the shards of
a pot. All 2,054 BTPs of the disc animate that map and no other. A bank holds
every image of the table; this map adds the native unit that stands for map 0
and the image and sampler of each number that can come
(native/PATTERN_MAP_FORMAT.md).

A model does not say which numbers its BTPs pick, but its texture names do:
the numbered siblings of the image the material shows at rest (eye.1, eye.2).
Of the disc's patterns two step outside, for an image that another material
shows at rest (a belt, an eyeball), by the number of a second copy of it. The
numbers of every copy of those images are listed too: they load nothing.
"""
from collections import namedtuple
import re
import struct
import zlib

from j3d_material_source import materials
from j3d_native_textures import tex1_names
from native_model_plan import sampler_bytes

MAGIC = b'DUSKTP01'
MAP = 0
NUMBER = re.compile(r'\.\d+$')

# binding: the native unit's entry in material (a row of j3d_native_materials);
# siblings: the texture numbers a pattern can pick besides `rest`.
Unit = namedtuple('Unit', 'program unit binding material rest siblings')


def siblings(names, rest):
    stem = NUMBER.sub('', names[rest])
    return [n for n, name in enumerate(names) if n != rest and NUMBER.search(name) and NUMBER.sub('', name) == stem]


def composed(row, source):
    """Its images are baked together or read another way than GX binds them."""
    return any(row.get(k) for k in ('motion_code', 'phase_atlas', 'depth_snapshot')) or \
        source.get('splash_window') or source.get('cursor_constant')


def units(data, fragments):
    """(units that follow map 0 of a material with siblings, [(program, why)] that cannot)."""
    names = [name for _, name, _, _ in tex1_names(data)]
    if not names:
        return [], []
    sources = {m['id']: m for m in materials(data)}
    found, refused = [], []
    for row in fragments['materials']:
        source = sources[row['id']]
        if 'bindings' not in row or source['textures'][MAP] is None:
            continue
        rest = source['textures'][MAP]
        others = siblings(names, rest)
        if not others:
            continue
        maps = {}
        for stage in source['stages']:
            if stage['texture_slot'] < 8:
                maps.setdefault((source['textures'][stage['texture_slot']], stage['coordinate']), set()).add(stage['texture_slot'])
        for program, bindings in [(row['id'], row['bindings'])] + [(p['id'], p['bindings']) for p in row.get('passes', [])]:
            following = [(unit, b, maps[b['image'], b['coordinate']]) for unit, b in enumerate(bindings)
                         if MAP in maps.get((b['image'], b['coordinate']), ())]
            if not following:
                continue
            unit, binding, owners = following[0]
            if composed(row, source):
                refused.append((program, 'composed image'))
            elif len(owners) > 1 or len(following) > 1:
                refused.append((program, 'its units and GX maps are not one to one'))
            else:
                found.append(Unit(program, unit, binding, row, rest, others))
    return found, refused


def resident_copies(headers, at_rest):
    """{image id: the id at rest with the same picture, itself for those}.
    headers: {image id: normalized BTI} (j3d_native_textures.source_images)."""
    # Format, size, palette, levels, pixels; the rest is how it is sampled.
    picture = lambda b: (b[0], b[2:6], b[8:12] if b[0] in (8, 9, 10) else b'', b[24], b[32:])
    copies = {image: image for image in sorted(at_rest) if image in headers}
    shown = {picture(headers[image]): image for image in reversed(copies)}
    return copies | {image: shown[picture(b)] for image, b in headers.items() if image not in copies and picture(b) in shown}


def equal_images(images, copies):
    """{image id: the id to load instead}: the table often holds one picture twice.
    images: receipts of j3d_native_textures.convert; copies: resident_copies(), whose
    images have the levels their own use asks for.
    An image baked from others (scene copy, atlas) stands for no texture number."""
    first, same, at_rest = {}, {}, set(copies.values())
    for row in sorted(images, key=lambda r: (r['id'] not in at_rest, r['id'])):
        if row.get('scene_copy') or row.get('phase_count'):
            continue
        same[row['id']] = first.setdefault((row['native_format'], row['width'], row['height'], row['native_mip_bytes'],
                                            row['native_sha256']), row['id'])
    return same | {image: same[rest] for image, rest in copies.items() if image in same and rest in same}


def compile_map(rows, same):
    """rows: 'patterns' of j3d_native_model.assemble's receipt; same: equal_images()."""
    if not rows:
        return b''
    table, choices, lists = bytearray(), bytearray(), {}
    for row in sorted(rows, key=lambda r: r['program']):
        wire = b''.join(struct.pack('<BBH', number, 0, same[number + 1]) + sampler_bytes(sampler)
                        for number, sampler in sorted(row['images'].items()) if number + 1 in same)
        # The two eyes of a face pick from the same images.
        if wire not in lists:
            lists[wire] = len(choices) // 16
            choices += wire
        table += struct.pack('<IBBBBHHI', row['program'], row['unit'], MAP, row['rest'], 0, lists[wire], len(wire) // 16, 0)
    head = struct.pack('<8s5I', MAGIC, 1, 32 + len(table) + len(choices), len(table) // 16, len(choices) // 16, 0)
    return head + struct.pack('<I', zlib.crc32(head + table + choices)) + table + choices
