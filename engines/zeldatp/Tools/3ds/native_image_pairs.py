"""Images stored in pairs, so that a material of many textures fits one pass.

A GX pixel samples up to eight textures, a PICA pixel three. Where a material
reads a single number of an image (a mask, the side of a threshold), that
number fits in the alpha of another image read at the same coordinates: two
images become one, and one texture unit. The bodies of the light spirits read
five images; stored as three, with their two compare steps in the alpha lane
(j3d_native_materials.crossed_pass), they are drawn once instead of three
times (two passes and the fog).

Only a material that needs several passes is tried, or one whose fog finds no
unit or stage free (j3d_native_materials.fog_in_a_pair), and only a whole
program of one pass replaces it: every other model converts to the same bytes.

A pair is an image of its own after the model's (TEX1 count, count + 1...):
the colour of the first and, in the alpha, one channel of the second, with
the sampler of the first. j3d_native_materials.convert decides the pairs and
lists them in its receipt ('image_pairs'); j3d_native_textures.convert builds
their texels and leaves out the images nobody reads any more.
"""
from hashlib import sha256
from itertools import combinations, permutations
import struct

from forge_core import span as span_of
from j3d_native_geometry import Unsupported, need, sections, u16, u32

GREY = (0, 1)            # I4, I8: one stored value answers for every channel
INTENSITY = (0, 1, 2, 3) # and IA4, IA8: red, green and blue are one value
OPAQUE = (0, 1, 4, 14)   # no alpha of their own, or the same value again
IDENTITY = 60            # GX_IDENTITY: the vertex coordinates as they are
CHANNEL = {'red': 0, 'green': 1, 'blue': 2, 'alpha': 3}
MAX_IMAGES = 64
# Passes made on purpose, one for each range an alpha test keeps (native_water.py, native_alpha_windows.py).
WINDOWS = ('wrapped alpha interval', 'upper alpha interval', 'alpha range')
# (source sha256, material id): the pairs that gave one pass, or None. A model is
# converted three times over (levels, plan, materials) and the search is slow.
CHOSEN = {}


def headers(data):
    """The 32-byte texture headers of the model, None for an image kept in another file."""
    block = sections(data).get('TEX1')
    if block is None:
        return []
    count, base = u16(block, 8), u32(block, 12)
    rows = [bytes(block[base + 32*n:base + 32*n + 32]) for n in range(count)]
    return [None if u32(row, 28) == 0 else row for row in rows]


def side(header):
    return u16(header, 2), u16(header, 4)


def header_of(pair, rows):
    """BTI header of a pair: RGBA8 texels right after it, the sampler of the colour image."""
    header = bytearray(rows[pair['colour']])
    header[0] = 6
    header[8:12] = bytes(4)
    struct.pack_into('>I', header, 12, 0)
    struct.pack_into('>I', header, 28, 32)
    return bytes(header)


def channel_read(kind, channels):
    """The one channel that answers every read of an image, or None."""
    if kind in GREY or kind in INTENSITY and channels <= {'color', 'red', 'green', 'blue'}:
        return 0
    if len(channels) == 1 and channels != {'color'}:
        return CHANNEL[next(iter(channels))]
    return None


def reads(material):
    """{(image, coordinate): channels} of the material's two expressions."""
    from j3d_native_materials import expressions
    found, seen = {}, set()

    def walk(e):
        if id(e) in seen:
            return
        seen.add(id(e))
        if e[0] == 'leaf' and e[1][0] == 'texture':
            found.setdefault(e[1][1:], set()).add(e[2])
        elif e[0] == 'calc':
            for child in e[2]:
                walk(child)
    lanes = expressions(material, True) # kept while their ids are in seen
    for lane in lanes:
        walk(lane)
    return found


class Pairs:
    """The pairs of one model, shared by its materials."""

    def __init__(self, data):
        self.data, self.headers, self.extents, self.fixed, self.numbers = data, None, None, None, {}

    def allowed(self, material):
        """Whether its images are read as they are stored."""
        return not any(material.get(k) for k in ('motion_code', 'phase_atlas', 'splash_window', 'cursor_constant'))

    def wanted(self, material, row):
        """Whether the material has passes a pair could spare."""
        return any(p['operation'] not in WINDOWS for p in row['passes']) and self.allowed(material)

    def load(self):
        if self.headers is not None:
            return
        from j3d_native_textures import tex1_names
        from native_indirect import frame_copy_images
        from native_pattern_map import siblings
        self.headers = headers(self.data)
        names = [name for _, name, _, _ in tex1_names(self.data)]
        # Images another one can take the place of while the game runs: what
        # they show at rest cannot be stored with anything else.
        self.fixed = set(frame_copy_images(self.data)) | {n for n in range(len(names)) if siblings(names, n)}

    def inside(self, material, colour, grey):
        """Whether both wrap modes give the same sample at every vertex of the material:
        its coordinates stay half a texel inside the image."""
        if self.extents is None:
            from j3d_native_geometry import convert as geometry
            from j3d_native_model import hierarchy
            document, _, manifest = geometry(self.data, layered=()) # any cut has the same vertices
            meshes = {m['id']: m['vertices'] for m in document['meshes']}
            owner = hierarchy(sections(self.data))['shape_owners']
            self.extents = {}
            for group in manifest['meshes']:
                box = self.extents.setdefault(owner.get(group['source_shape']), [[1e9, -1e9, 1e9, -1e9] for _ in range(3)])
                for place, b in enumerate(box):
                    left, right, top, bottom = span_of(meshes[group['mesh']], place)
                    b[:] = min(b[0], left), max(b[1], right), min(b[2], top), max(b[3], bottom)
        kind, source, matrix = material['generators'][colour[1]][:3]
        if kind != 1 or not 4 <= source <= 6 or matrix != IDENTITY:
            return False
        box = self.extents.get(material['source_material'])
        if box is None:
            return True # no shape: never drawn
        box, (width, height) = box[source-4], side(self.headers[colour[0]])
        return 0.5/width <= box[0] and box[1] <= 1-0.5/width and 0.5/height <= box[2] and box[3] <= 1-0.5/height

    def candidates(self, material):
        """[(colour binding, grey binding, channel of the grey image)]"""
        self.load()
        found, uses = [], reads(material)
        if any(image is None or image >= len(self.headers) or coordinate >= len(material['generators'])
               for image, coordinate in uses):
            return found, uses
        for colour, grey in permutations(uses, 2):
            a, b = self.headers[colour[0]], self.headers[grey[0]]
            if colour[0] == grey[0] or a is None or b is None or {colour[0], grey[0]} & self.fixed:
                continue
            if tuple(material['generators'][colour[1]]) != tuple(material['generators'][grey[1]]):
                continue
            # One level, one size, one filter. More levels would need one choice for both.
            if side(a) != side(b) or a[24] != 1 or b[24] != 1 or a[16:24] != b[16:24] or a[26:28] != b[26:28]:
                continue
            channel = channel_read(b[0], uses[grey])
            if channel is None or 'alpha' in uses[colour] and a[0] not in GREY:
                continue
            if a[6:8] != b[6:8] and not self.inside(material, colour, grey):
                continue
            found.append((colour, grey, channel))
        return found, uses

    def one_pass(self, material, compile_one):
        """compile_one(material) for a form of the material that fits one pass, or None."""
        known = sha256(self.data).digest(), material['id']
        if known in CHOSEN:
            self.load()
            return self.attempt(material, CHOSEN[known], compile_one) if CHOSEN[known] is not None else None
        options, uses = self.candidates(material)
        CHOSEN[known] = None
        for count in range(3):
            if len(uses)-count > 3:
                continue
            sets = [chosen for chosen in combinations(options, count)
                    if len({image for colour, grey, _ in chosen for image in (colour[0], grey[0])}) == 2*count]
            # A pair another material of the model already has costs no memory.
            sets.sort(key=lambda chosen: sum((colour[0], grey[0], channel) not in self.numbers for colour, grey, channel in chosen))
            best = None
            for chosen in sets:
                got = self.attempt(material, chosen, compile_one, keep=False)
                if got is None:
                    continue
                rank = any('ramp' in a for a in got[1]['approximations']), got[1]['native_stage_count']
                if best is None or rank < best[0]:
                    best = rank, chosen
                if not rank[0] or all((colour[0], grey[0], channel) in self.numbers for colour, grey, channel in chosen):
                    break # exact, or as good as the material that has these pairs already
            if best:
                CHOSEN[known] = best[1]
                return self.attempt(material, best[1], compile_one)
        return None

    def attempt(self, material, chosen, compile_one, keep=True):
        rewritten = self.rewritten(material, chosen)
        if rewritten is None:
            return None
        try:
            result = compile_one(rewritten[0])
        except Unsupported:
            return None
        if keep:
            self.numbers.update(rewritten[1])
            need(len(self.headers) + len(self.numbers) <= MAX_IMAGES, 'Image table is full')
        return result

    def rewritten(self, material, chosen):
        """(the material reading the pairs, their numbers), or None without a free texture slot."""
        textures, stages, numbers = list(material['textures']), list(material['stages']), {}
        for colour, grey, channel in chosen:
            if None not in textures:
                return None
            slot = textures.index(None)
            key = colour[0], grey[0], channel
            index = self.numbers.get(key, len(self.headers) + len(self.numbers) + sum(k not in self.numbers for k in numbers))
            numbers[key] = textures[slot] = index
            for n, stage in enumerate(stages):
                if stage['texture_slot'] >= 8:
                    continue
                read = material['textures'][stage['texture_slot']], stage['coordinate']
                if read == colour:
                    stages[n] = dict(stage, texture_slot=slot, texture_swap=tuple(0 if c == 3 else c for c in stage['texture_swap']))
                elif read == grey:
                    stages[n] = dict(stage, texture_slot=slot, coordinate=colour[1], texture_swap=(3, 3, 3, 3))
        return dict(material, textures=textures, stages=stages), numbers

    def receipt(self, rows):
        """The pairs as j3d_native_textures.convert takes them, and the images no material reads any more."""
        if not self.numbers:
            return [], []
        listed = [{'image': index, 'colour': colour, 'alpha': grey, 'channel': channel}
                  for (colour, grey, channel), index in sorted(self.numbers.items(), key=lambda x: x[1])]
        read = {b['image'] for row in rows for bindings in [row.get('bindings', [])] + [p['bindings'] for p in row.get('passes', [])] for b in bindings}
        return listed, sorted({n for pair in listed for n in (pair['colour'], pair['alpha'])} - read)
