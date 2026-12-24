"""What a draw shows of an image's alpha, and so how its made levels must be halved.

The converter makes the smaller levels of images that have one level on the disc
(j3d_native_world_mips.py). Halving keeps the mean of a texel; it keeps what the
picture gets from it only where the draw is a straight line of that texel. Two
kinds of the disc's materials are not, and were seen wrong from afar (a
census of the whole disc, 2026-12-22):

- The alpha is cut after it was multiplied by something, or by a steep ramp
  ("alpha - 1/2, times four": the signs of the Palace of Twilight). Their mean,
  a third of the full value, lies under the threshold: lines broke into dots and
  went, a portal had half of its squares, and the bridges a portal carries were
  not there at all unless seen from near. `spread`: every level holds the base
  level's alphas in the order of its own, so any threshold lets the same share
  through, also while the game moves it.
- The same steep ramp, where nothing but the texel moves it. Up close a line of
  one texel is all there; in the order of `spread` a level holds it whole or not
  at all, and the signs broke into dots. `ramp`: a texel
  shows as much as the texels it stands for show on average.
- Nothing shows the colour through the image's own alpha. The colour was weighted
  by it all the same, as cutouts need, and the grey images whose alpha is their
  colour became lighter with every level. `plain`: each channel by itself.

A cutout that tests the texel's own alpha keeps its reference and its coverage.
"""
import functools
import hashlib

from j3d_native_geometry import sections, u16, u32, unlit

INTENSITY = 0, 1            # I4, I8: all four channels are the same value
GREY = 0, 1, 2, 3           # and IA4, IA8
SHADES = tuple(range(0, 256, 5))
# How far, of 255, the light of each of the first three levels may be from the
# base level's before halving is given up; a smaller one is seen from farther.
TOLERANCE = 5, 9, 15
FULL_ALPHA = 250            # vertices of this alpha and more leave a ramp where it is
RAMP = 24                   # the least width of a ramp, in alphas; under it a threshold
KNOWN = {}                  # sha256 of an image: (alphas of the base level, of the three under it)


def halves(rows):
    """The level under one level of numbers."""
    return [[(rows[y][x] + rows[y][x+1] + rows[y+1][x] + rows[y+1][x+1]) / 4
             for x in range(0, len(rows[0])-1, 2)] for y in range(0, len(rows)-1, 2)]


def alphas(bti):
    """How often each alpha is in the first level and in its three halvings, as
    [{alpha: share}] of four, or None for a format this file does not read."""
    if len(bti) <= 32 or bti[0] not in GREY:
        return None
    width, height = u16(bti, 2), u16(bti, 4)
    if width % 8 or height % 8 or width*height > 512*512:
        return None
    key = hashlib.sha256(bti).digest()
    if key not in KNOWN:
        from j3d_native_world_mips import first_level
        channels = first_level(bti)
        rows = channels[0] # IA images store the alpha first
        levels = []
        for _ in range(4):
            count = {}
            for row in rows:
                for value in row:
                    value = int(value + .5)
                    count[value] = count.get(value, 0) + 1
            total = sum(count.values())
            levels.append({value: n/total for value, n in count.items()})
            if min(len(rows), len(rows[0])) >= 16:
                rows = halves(rows)
        KNOWN[key] = levels
    return KNOWN[key]


def shades(bti):
    """Eight alphas that stand for all of an image: its quantiles; full ones for a format without grey alphas."""
    found = alphas(bti)
    if found is None:
        return [255]*8
    ordered, result, reached = sorted(found[0].items()), [], 0
    for value, share in ordered:
        reached += share
        while len(result) < 8 and reached >= (len(result) + .5)/8 - 1e-9:
            result.append(value)
    return result + [ordered[-1][0]]*(8 - len(result))


def konst(material, selector):
    if selector < 8:
        return ((8 - selector)*255 + 4)//8
    if selector < 16:
        return 0
    return material['konst'][(selector-16) % 4][(selector-16)//4]


def final_alpha(material, texels, lift=False):
    """The alpha the last stage leaves (GX whole numbers), white vertices and the
    file's own constants; None when a stage compares colours for it (none on the
    disc does). texels: {(image, coordinate): (colour, alpha)}.
    lift: constants of nothing, which the game brings in later, count as full."""
    full = lambda v: 255 if lift and v == 0 else v
    registers = [0] + [full(r[3]) for r in material['registers'][:3]]
    for stage in material['stages']:
        slot = stage['texture_slot']
        image = material['textures'][slot] if slot < 8 else None
        colour, alpha = texels.get((image, stage['coordinate']), (0, 0)) if image is not None else (0, 0)
        texel = alpha if stage['texture_swap'][3] == 3 else colour
        raster = 255 if stage['raster'] < 6 else 0
        a, b, c, d = [registers[code] if code < 4 else
                      {4: texel, 5: raster, 6: full(konst(material, stage['konst_alpha_selector'])), 7: 0}[code]
                      for code in stage['alpha']]
        operation, bias, scale, clamp, out = stage['alpha_op']
        a, b, c = a & 255, b & 255, c & 255
        if 8 <= operation < 14:
            return None
        if operation >= 14:
            value = d + (c if (a == b if operation & 1 else a > b) else 0)
        else:
            weight = c + (c >> 7)
            shift = (0, 1, 2, 0)[scale]
            mixed = ((a*(256-weight) + b*weight << shift) + (128 if scale != 3 else 0)) >> 8
            value = (d + (0, 128, -128)[bias] << shift) + (-mixed if operation else mixed)
            if scale == 3:
                value >>= 1
        registers[out] = min(255, max(0, value)) if clamp else min(1023, max(-1024, value))
    return registers[0] & 255


def shown(states, alpha):
    """The share of its colour a fragment of this alpha gives the picture, 0..1."""
    f0, r0, operation, f1, r1 = states['alpha'][:5]
    first, second = [bool(f & (1 if alpha < r else 2 if alpha == r else 4)) for f, r in ((f0, r0), (f1, r1))]
    if not (first and second, first or second, first != second, first == second)[operation & 3]:
        return 0
    kind, source, destination = states['blend'][:3]
    return alpha/255 if kind == 1 and (source in (4, 5) or destination in (4, 5)) else 1


@functools.lru_cache(maxsize=256)
def raster_alpha(data, material):
    """The least alpha the vertices give a material, 0 where that is not known."""
    from j3d_material_source import Tables
    block = sections(data)['MAT3']
    tables = Tables(block)
    record = tables.get(12, u16(tables.get(16, material, 2), 0), 332)
    channel = u16(record, 14)
    if record[2] == 255 or not tables.get(36, record[2], 1)[0] or channel == 65535:
        return 0
    lit, source = tables.get(40, channel, 8)[:2]
    if lit:
        return 0
    if source:
        return min((vertex['color'][3] for vertices, _ in unlit(data, material, 14) for vertex in vertices), default=0)
    colour = u16(record, 8)
    return 0 if colour == 65535 else tables.get(32, colour, 4)[3]


def ramp(curves):
    """(from, to): the alphas between which every curve of 256 shares rises as
    one straight line, from nothing shown to all; None for any other form."""
    first = curves[0]
    if any(abs(a - b) > .01 for other in curves[1:] for a, b in zip(first, other)) or first[0] > .01 or first[-1] < .5:
        return None
    top = first[-1]
    inner = [(a, s) for a, s in enumerate(first) if .1*top < s < .9*top]
    if len(inner) < 2:
        return None
    (a, low), (b, high) = inner[0], inner[-1]
    if high <= low:
        return None
    slope = (high - low)/(b - a)
    start, end = a - low/slope, a + (top - low)/slope
    if end - start < RAMP or start < -1 or end > 256 or \
            any(abs(s - min(top, max(0, (v - start)*slope))) > .04 for v, s in enumerate(first)):
        return None
    return max(start, 0), min(end, 255)


def role(material, image, coordinate, images, full=False):
    """How this draw shows the alpha of this image.

    'none': not at all.  'texel': cut or blended as it is stored.  'line': a
    straight line of it, or near enough.  'cut': by a threshold on something
    made of it.  ('ramp', from, to): in full between two alphas, and nothing
    but the texel moves it. images: {number: BTI bytes} of the model's own
    images; full: the vertices leave the alpha as it is."""
    states, uses = material['states'], []
    if len({shown(states, a) for a in range(256)}) == 1:
        return 'none'
    for stage in material['stages']:
        slot = stage['texture_slot']
        use = (material['textures'][slot] if slot < 8 else None), stage['coordinate']
        if use[0] is not None and use not in uses:
            uses.append(use)
    if (image, coordinate) not in uses:
        return 'none'
    grey = images.get(image, b'\xff')[0] in INTENSITY
    # Other images move over this one: eight of their alphas, each in an order of its own.
    others = [(use, [row[(n*(3 + 2*k)) % 8] for n in range(8)]) for k, (use, row) in
              enumerate((use, shades(images.get(use[0], b''))) for use in uses if use[0] != image)]
    own = [use for use in uses if use[0] == image]

    def left(value, lift):
        """The alphas this one becomes, one for each of the others'."""
        seen = []
        for n in range(8 if others else 1):
            texels = {use: (row[n], row[n]) for use, row in others}
            texels.update((use, (value if grey else 128, value)) for use in own)
            seen.append(final_alpha(material, texels, lift))
        return seen
    for lift in (False, True):
        shares, final = [], []
        for value in SHADES:
            seen = left(value, lift)
            if None in seen:
                return 'cut'
            final.append(seen)
            shares.append(sum(shown(states, a) for a in seen)/len(seen))
        if any(shares):
            break
    if max(shares) - min(shares) < .02:
        return 'none'
    if all(abs(a - value) <= 3 for value, seen in zip(SHADES, final) for a in seen):
        return 'texel'
    found = alphas(images[image]) if image in images else None
    if found is None:
        # A stored alpha this file does not read: by the form of the curve.
        low, high = shares[0], shares[-1]
        return 'line' if all(abs(s - low - (high-low)*v/255) < .1 for v, s in zip(SHADES, shares)) else 'cut'
    def light(level):
        total = 0
        for value, share in level.items():
            at = value//5
            low, high = shares[at], shares[min(at+1, len(shares)-1)]
            total += share*(low + (high-low)*(value - 5*at)/5)
        return 255*total
    base = light(found[0])
    if all(abs(light(level) - base) <= limit for level, limit in zip(found[1:], TOLERANCE)):
        return 'line'
    # Constants the game brings in later move a ramp as vertices do: not lifted here, so none is found.
    between = ramp(list(zip(*([shown(states, a) for a in left(value, False)] for value in range(256))))) if full else None
    return ('ramp', *between) if between else 'cut'


class Roles:
    """The roles of a model's images, asked for one at a time."""

    def __init__(self, data, headers):
        """headers: {image number: BTI bytes}, 0-based, of the model's own images."""
        from j3d_material_source import materials
        self.data, self.images, self.rows, self.known = data, headers, None, {}
        self.read = materials

    def __call__(self, material, image, coordinate):
        if self.rows is None:
            self.rows = {row['id']: row for row in self.read(self.data) if 'error' not in row}
        key = material & 0xffff, image, coordinate
        if key not in self.known:
            row = self.rows.get(key[0])
            full = bool(row) and (all(stage['raster'] > 5 or 5 not in stage['alpha'] for stage in row['stages'])
                                  or raster_alpha(self.data, key[0]-1) >= FULL_ALPHA)
            self.known[key] = role(row, image, coordinate, self.images, full) if row else 'texel'
        return self.known[key]
