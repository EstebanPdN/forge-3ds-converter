"""Texture places too far from zero for the PICA, brought back by whole repeats.

The PICA counts the texels of an image with 16 bits: past the 32,768th the
place stands still, and an image that repeats becomes streaks. The floor of the
bridge in Hyrule Field (F_SP121 R13) repeats an image of 128 texels up to 298
times, and close to the camera, where its first level is read, the 37,400th
texel had lost its tiles; along the bridge, up to the 18,600th, they were
right, and so was the next level, half as large (story-083 against the Mac).
The GameCube counts further.

An image that repeats is the same a whole repeat away (two for one that
mirrors). So the triangles far from zero come back by a multiple of CELL
repeats, all of a cell together: the vertices between two cells are the only
ones there are twice. Only places that every program of the draw reads as they
are stored, with images that repeat on that axis, are moved; a draw that stays
under FAR keeps its bytes.
"""
from forge_core import Points, span

COUNTED = 32768 # texels: a place further from zero stands still
FAR = 16384  # texels of the first level: half of what the PICA counts
CELL = 32    # repeats; even, for the images that mirror
IDENTITY = 60
AXES = ('wrap_s', 'wrap_t')


def base(generators, number):
    """The vertex's own texture place a generator reads (0 to 2), or None."""
    for _ in generators:
        source = generators[number][1]
        if source < 12:
            return source-4 if 4 <= source <= 6 else None
        number = source-12  # made from the place another generator made
        if number >= len(generators):
            return None
    return None


def movable(sources, plan, records, sizes, patterns=()):
    """{mesh: {(place, axis): the texels of its largest image}}, where a whole repeat more or less shows the same."""
    brought = {}
    for row in patterns:
        brought.setdefault((row['program'], row['unit']), []).extend(row['images'].values())
    found, fixed = {}, {}
    for part in plan['parts']:
        program, slot = part['material'], plan['uniforms'][part['uniform_slot']]
        source = sources[program & 0xffff]
        moved = source['source_indirect'] or any(slot.get(k) for k in ('motion_code', 'phase_atlas', 'indirect_baked', 'warp_scale7', 'depth_snapshot'))
        own, still = found.setdefault(part['mesh'], {}), fixed.setdefault(part['mesh'], set())
        for unit, coordinate in enumerate(slot.get('coordinates', ())):
            if not coordinate:
                continue
            generator = source['generators'][coordinate-1]
            place = base(source['generators'], coordinate-1)
            if place is None:
                continue
            plain = not moved and generator[0] == 1 and generator[1] == 4+place and generator[2] == IDENTITY
            image = records[program]['images'][unit]
            for axis, wrap in enumerate(AXES):
                samplers = [part['samplers'][unit], *brought.get((program, unit), ())]
                if plain and image in sizes and all(s.get(wrap, 'clamp') != 'clamp' for s in samplers):
                    own[place, axis] = max(own.get((place, axis), 0), sizes[image][axis])
                else:
                    still.add((place, axis))
    return {mesh: {k: v for k, v in own.items() if k not in fixed[mesh]} for mesh, own in found.items()}


def bring_back(mesh, axes):
    """Moves the far triangles of a mesh; how many. axes: as movable gives them."""
    vertices, indices = mesh['vertices'], mesh['indices']
    reach = {place: span(vertices, place) for place in {place for place, _ in axes}}
    far = [(place, axis) for (place, axis), texels in axes.items() if max(-reach[place][2*axis], reach[place][2*axis+1])*texels > FAR]
    if not far:
        return 0
    vertices = list(vertices)
    moved, lookup, points, triangles = 0, {}, [], []
    for start in range(0, len(indices), 3):
        corners = indices[start:start+3]
        steps = []
        for place, axis in far:
            values = [vertices[i]['uv'][place][axis] for i in corners]
            steps.append(CELL*round((min(values)+max(values))/2/CELL))
        moved += any(steps)
        for i in corners:
            key = (i, *steps)
            if key not in lookup:
                lookup[key] = len(points)
                vertex = vertices[i]
                if any(steps):
                    uv = [list(pair) for pair in vertex['uv']]
                    for (place, axis), step in zip(far, steps):
                        uv[place][axis] -= step
                    vertex = dict(vertex, uv=uv)
                points.append(vertex)
            triangles.append(lookup[key])
    mesh['vertices'], mesh['indices'] = Points.of(points), triangles
    return moved


def farthest(meshes, sources, plan, records, sizes):
    """The farthest texel a program reads at a place as it is stored: more than COUNTED would be streaks."""
    reach, most = {}, 0
    for mesh in meshes:
        for place in range(3):
            left, right, top, bottom = span(mesh['vertices'], place)
            reach[mesh['id'], place, 0], reach[mesh['id'], place, 1] = max(-left, right), max(-top, bottom)
    for part in plan['parts']:
        generators = sources[part['material'] & 0xffff]['generators']
        for unit, coordinate in enumerate(plan['uniforms'][part['uniform_slot']].get('coordinates', ())):
            image = records[part['material']]['images'][unit]
            if coordinate and image in sizes and generators[coordinate-1][0] == 1 and generators[coordinate-1][2] == IDENTITY:
                place = base(generators, coordinate-1)
                if place is not None:
                    most = max([most]+[reach[part['mesh'], place, axis]*sizes[image][axis] for axis in (0, 1)])
    return most


def near(meshes, sources, plan, records, sizes, patterns=()):
    """Moves the far triangles of a model's meshes: {mesh: triangles moved}."""
    axes = movable(sources, plan, records, sizes, patterns)
    found = {mesh['id']: bring_back(mesh, axes.get(mesh['id'], {})) for mesh in meshes}
    return {mesh: count for mesh, count in found.items() if count}
