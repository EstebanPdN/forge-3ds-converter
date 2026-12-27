"""Offline lowering of GX indirect-texture materials for the native PICA build.

The PICA200 has no indirect texture stage. Each indirect material falls into
one of these kinds:

  screen  the warped stage samples the frame-buffer copy (fbtex_dummy): water
          seen through its surface. PICA: the scene snapshot read projected
          (renderer motion width 32) plus a per-vertex warp track baked here
          from the indirect texture (native_water.track_for).
  shine   the shared MA09 water template: two lookups of the same water image
          through the same warp, compared into a near-binary highlight. PICA:
          the native_water combiner program and per-vertex warp tracks
          (motion widths 128/256; producer codes 1, 2 and 7).
  other   any other warp (lava, glow patterns, character effects, cutscene
          shards). The warp is dropped: every stage samples its own
          coordinate (j3d_material_source 'indirect_dropped', reported per
          model as an approximation).

native_water.ROOMS holds the four hand-verified room models. derive() finds
every other model whose material is byte-for-byte the same template as one of
them (TEV stages, orders, swaps, constant selectors, baked constant colors,
the indirect block and the texgen layout; texture images and live colors may
differ), whose warp is a square repeating I4 image on rigid geometry, and
whose texture-matrix animation the game producer accepts
(J3DModel.cpp nativeGameParameters), and returns the same recipe tuples.
"""
from functools import lru_cache
from forge_core import sum_of
from hashlib import sha256
import struct

from native_mesh_pack import MOTION_PHASES

# Template signatures of the verified materials (native_water.ROOMS):
# F_SP103/D_MN09B model1 material 0 (screen), F_SP102/D_MN09B model material
# 20 and F_SP103 model material 27 (shine).
SCREEN_TEMPLATES = frozenset({'2a47d0145e1068515c4eea56e55a97ae44823b64a2735746b40e4b68da85d16b',
    # Variants of the same one-stage scene read (native_water.stage_program
    # checks each equation): F_SP104 room 1 (the Ordon spring: color = TEXC,
    # alpha = K3A * RASA * 4, fog on, IA4 128x128 warp at scale 7) and
    # F_SP117 room 1 (all four swaps read red, back faces culled).
    'f84a8c75611882b47575b45018a0d5931520549ad9062fbcc0b5ce3c4c45e9a0',
    '96ccfdcb697ce8c03c981ad657ac91a20ce81486a5ea6f36e21970bd367f0a8b'})
SHINE_TEMPLATES = frozenset({'2b47bde8fecd2950edeefda115cde362cfaca7a0019159d20e787557847fe9a7'})
# Rotation buckets the track and the producer use: (angle & 65535) >> 3.
ROTATIONS = {32766 >> 3: 32766, (-10924 & 65535) >> 3: -10924}
# Mesh motion bytes are resident in the renderer's 6 MiB mesh budget; above
# this a model keeps the dropped warp instead. The verified F_SP103 shine
# carries 1.29 MB (314 vertices x 4 bytes x 1024 phases).
MAX_MOTION_BYTES = 3 << 19


def _u16(b, o): return struct.unpack_from('>H', b, o)[0]
def _u32(b, o): return struct.unpack_from('>I', b, o)[0]


def template_signature(block, identifier):
    """sha256 over everything that fixes the material's combiner program.

    Table indices differ between files, so every referenced entry is hashed
    by value. TEV color registers, constant colors 1 and 3 (live parameters
    of both native programs) and the texture images are left out; the indirect block keeps only its used entries (unused matrix
    slots hold stale bytes in some files)."""
    from j3d_material_source import Tables
    t = Tables(block)
    record = t.get(12, _u16(t.get(16, identifier, 2), 0), 332)

    def entry(index, field, size):
        return b'-' if index == 65535 else t.get(field, index, size)

    def small(index, field, size):
        return b'-' if index == 255 else t.get(field, index, size)

    stages = small(record[4], 88, 1)
    parts = [record[:1], small(record[1], 28, 4), small(record[2], 36, 1), stages,
             small(record[6], 116, 4)]
    for n in range(stages[0] if stages != b'-' else 0):
        for at, field, size in ((228, 92, 20), (188, 76, 4), (260, 96, 4)):
            parts.append(entry(_u16(record, at + n * 2), field, size))
        parts.append(record[156 + n:157 + n] + record[172 + n:173 + n])
    for n in range(4):
        # Constant colors 1 and 3 are live parameters of both native
        # programs (native_water.stage_program); 0 and 2 are baked in.
        if n in (0, 2):
            parts.append(entry(_u16(record, 148 + n * 2), 84, 4))
        parts.append(entry(_u16(record, 292 + n * 2), 100, 4))
        parts.append(entry(_u16(record, 12 + n * 2), 40, 8))
    ind = t.get(24, identifier, 312)
    used = min(ind[1], 4)
    parts += [ind[:2], ind[4:4 + 4 * used], ind[20:48], ind[104:104 + 4 * used],
              ind[120:120 + 12 * (stages[0] if stages != b'-' else 0)]]
    count = small(record[3], 52, 1)
    for n in range(count[0] if count != b'-' else 0):
        parts.append(entry(_u16(record, 40 + n * 2), 56, 4))
    parts.append(entry(_u16(record, 326), 108, 8))
    parts.append(entry(_u16(record, 328), 112, 4))
    return sha256(b'|'.join(parts)).hexdigest()


def texture_srt(block, identifier, matrix):
    from j3d_material_source import Tables
    t = Tables(block)
    record = t.get(12, _u16(t.get(16, identifier, 2), 0), 332)
    index = _u16(record, 72 + 2 * matrix)
    if index == 65535:
        return None
    e = t.get(64, index, 100)
    return dict(center=struct.unpack_from('>3f', e, 4), scale=struct.unpack_from('>2f', e, 16),
                rotation=struct.unpack_from('>h', e, 24)[0], translation=struct.unpack_from('>2f', e, 28))


def _indirect_image(block, identifier):
    """(TEX1 index, texture-matrix index) of the material's one indirect lookup."""
    from j3d_material_source import Tables
    t = Tables(block)
    record = t.get(12, _u16(t.get(16, identifier, 2), 0), 332)
    ind = t.get(24, identifier, 312)
    if ind[1] != 1:
        return None
    coordinate, texmap = ind[4], ind[5]
    count = 0 if record[3] == 255 else t.get(52, record[3], 1)[0]
    if coordinate >= count or texmap >= 8:
        return None
    index = _u16(record, 40 + coordinate * 2)
    generator = (1, 4, 60, 0) if index == 65535 else tuple(t.get(56, index, 4))
    # The track samples the warp at the first UV set through one SRT matrix.
    if generator[:2] != (1, 4) or not 30 <= generator[2] <= 57 or generator[2] % 3:
        return None
    index = _u16(record, 132 + texmap * 2)
    if index == 65535:
        return None
    return _u16(t.get(72, index, 2), 0), (generator[2] - 30) // 3


def _screen_image(block, identifier):
    from j3d_material_source import Tables
    t = Tables(block)
    record = t.get(12, _u16(t.get(16, identifier, 2), 0), 332)
    order = _u16(record, 188)
    texmap = t.get(76, order, 4)[1]
    index = _u16(record, 132 + texmap * 2)
    return None if index == 65535 else _u16(t.get(72, index, 2), 0)


@lru_cache(maxsize=64)
def _derive(key, data):
    from j3d_native_geometry import sections
    blocks = sections(data)
    block, tex = blocks.get('MAT3'), blocks.get('TEX1')
    if block is None or tex is None or not _u32(block, 24):
        return ()
    from j3d_native_model import hierarchy
    try:
        shapes = {m: s for s, m in hierarchy(blocks)['shape_owners'].items()}
    except (ValueError, struct.error):
        return ()
    specs = []
    for identifier in range(_u16(block, 8)):
        try:
            signature = template_signature(block, identifier)
        except (ValueError, struct.error):
            continue
        kind = 'screen' if signature in SCREEN_TEMPLATES else 'shine' if signature in SHINE_TEMPLATES else None
        if kind is None or identifier not in shapes:
            continue
        found = _indirect_image(block, identifier)
        if not found:
            continue
        image, matrix = found
        header = _u32(tex, 12) + 32 * image
        if image >= _u16(tex, 8):
            continue
        width = _u16(tex, header + 2)
        # native_water.track_for reads a square repeating I4 field (I4 or
        # IA4 for a scene read).
        if (tex[header] not in ((0, 2) if kind == 'screen' else (0,)) or _u16(tex, header + 4) != width or
                tex[header + 6:header + 8] != b'\x01\x01' or width < 8 or width & (width - 1)):
            continue
        srt = texture_srt(block, identifier, matrix)
        if not srt or srt['center'][:2] != (.5, .5):
            continue
        rotation = ROTATIONS.get((srt['rotation'] & 65535) >> 3)
        if rotation is None:
            continue
        # The producer reads the motion from texture matrix 1 (screen) or 2
        # (shine, whose base matrix 0 must move with it).
        if matrix != (1 if kind == 'screen' else 2):
            continue
        if kind == 'screen':
            # Producer: scale 8 (or 7 with the bank's warpScale7 flag),
            # translation phase in [0,8] (motion codes 4/5). Width 32 in the
            # recipe names the scene read; track_for reads the field's size.
            if width not in (32, 128) or srt['scale'] not in ((8., 8.), (7., 7.)):
                continue
            screen = _screen_image(block, identifier)
            if screen is None:
                continue
            width = 32
        else:
            # Producer: scale 1; codes 1 (128, 32766), 2 (256, -10924), 7 (256, 32766).
            if (width, rotation) not in ((128, 32766), (256, -10924), (256, 32766)) or srt['scale'] != (1., 1.):
                continue
            base = texture_srt(block, identifier, 0)
            if not base or base['scale'] != (1., 1.) or (base['rotation'] & 65535) >> 3 != (rotation & 65535) >> 3:
                continue
        specs.append((identifier, shapes[identifier], image, width, rotation, matrix))
    if not specs:
        return ()
    # The tracks need rigid geometry, one mesh per shape, and fit a
    # bounded share of the mesh budget: checked here, before any module
    # commits to the recipe, on the geometry without tracks.
    from j3d_native_geometry import convert
    try:
        with _plain_geometry():
            document, _, manifest = convert(data)
    except (ValueError, struct.error):
        return ()
    meshes = {m['id']: m for m in document['meshes']}
    kept, motion = [], 0
    for spec in specs:
        entries = [b for b in manifest['meshes'] if b['source_shape'] == spec[1]]
        if len(entries) != 1:
            continue  # native_water.track_for keeps one track per shape
        vertices = meshes[entries[0]['mesh']]['vertices']
        if any(v['weights'] != [255, 0, 0, 0] for v in vertices):
            continue
        size = ((len(vertices) * 4 + 15) & ~15) * (128 if spec[3] == 32 else MOTION_PHASES)
        if motion + size <= MAX_MOTION_BYTES:
            kept.append(spec)
            motion += size
    return tuple(kept)


class _plain_geometry:
    depth = 0
    def __enter__(self): _plain_geometry.depth += 1
    def __exit__(self, *_): _plain_geometry.depth -= 1


def deriving():
    """True while derive() converts geometry without tracks (native_water.samples)."""
    return _plain_geometry.depth > 0


def derive(data):
    return _derive(sum_of(data), data)


# TEX1 names whose image the game replaces with its frame copy when the model
# loads (d_resorce.cpp setIndirectTex: "fbtex_dummy" and "dummy" take
# mDoGph_gInf_c::getFrameBufferTimg(); "Zbuffer" takes the depth copy, sampled by the desert filter).
FRAME_COPY_NAMES = frozenset({b'fbtex_dummy', b'dummy'})


def frame_copy_images(data, names_to_find=FRAME_COPY_NAMES):
    """TEX1 indices the game points at its frame copy (never their own pixels).

    A material that reads one on unit 0 (projected, or from a UV channel)
    outside the screen and shine templates samples the native frame snapshot
    instead (model plan uniform bit 31, game_draw.cpp sceneSnapshotScale)."""
    from j3d_native_geometry import sections
    tex = sections(data).get('TEX1')
    if tex is None:
        return frozenset()
    count, names = _u16(tex, 8), _u32(tex, 16)
    if not count or not names:
        return frozenset()
    found = set()
    for index in range(count):
        at = names + _u16(tex, names + 4 + index * 4 + 2)
        end = tex.find(b'\0', at, at + 64)
        if end >= 0 and bytes(tex[at:end]) in names_to_find:
            found.add(index)
    return frozenset(found)


def scene_copy_image(data, specs):
    """TEX1 index that the native scene snapshot replaces, or None."""
    from j3d_native_geometry import sections
    for spec in specs:
        if spec[3] == 32:
            return _screen_image(sections(data)['MAT3'], spec[0])
    return None
