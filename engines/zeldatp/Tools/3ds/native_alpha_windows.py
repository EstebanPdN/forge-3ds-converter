"""Alpha tests of two comparisons, and alphas that wrap, with the PICA's single comparison.

Water in Twilight Princess shows two bands of one moving product: "alpha at
most L, or at least H". Many of these materials also let the sum pass 255, and
the GameCube tests and blends its low byte: `191 + P` is a bright edge where P
is 49..64 and, right after the wrap, a soft glow where P is 65 and more. With
one comparison and a sum that stops at 255 the layer covers the whole surface
or is not there at all (the lake of the light spirits, 2026-12-21).

Two ranges become two draws of the same mesh, one per range. That is exact
where nothing is lost by drawing twice: the surface only adds light and writes
no depth, and no pixel passes both.

- `split`: the alpha stops at 0 and 255. Same stages, another comparison.
- `wrapped`: the alpha is `gain * P + offset` before the wrap and P (0..255) is
  all that varies. Every run of P that passes has a draw of its own, whose alpha
  is the wrapped one inside the run and 0 or refused outside it.
- `band`: the test keeps one range in the middle. The stages put 0 in every
  alpha above it, so one comparison and one draw are enough.
"""
ADDITIVE = (1, 4, 1)   # blend, source alpha, one: a layer whose alpha is 0 adds nothing
FILLER = dict(rgb_function='replace', rgb=['previous', 'primary', 'primary'], rgb_operand=['color']*3, rgb_scale=0, constant=0xffffffff)


def kept(compare):
    """The alphas 0..255 a source alpha test lets through."""
    f0, r0, op, f1, r1 = compare
    def one(function, reference, value):
        return bool(function & (1 if value < reference else 2 if value == reference else 4))
    pairs = [(one(f0, r0, v), one(f1, r1, v)) for v in range(256)]
    return [[a and b, a or b, a != b, a == b][op & 3] for a, b in pairs]


def ranges(passes):
    """[(first, last)] of the runs of True."""
    found = []
    for value, good in enumerate(passes):
        if good and found and found[-1][1] == value - 1:
            found[-1][1] = value
        elif good:
            found.append([value, value])
    return [tuple(r) for r in found]


def op(fn, *args, scale=0, byte=None):
    """One alpha stage; '!x' reads one minus x, byte is the stage's constant alpha."""
    inputs = [a.strip('!') for a in args]
    operands = ['oneMinusAlpha' if a.startswith('!') else 'alpha' for a in args]
    pad = 3 - len(args)
    return fn, inputs + ['primary']*pad, operands + ['alpha']*pad, scale, byte


EIGHTFOLD = op('add', 'previous', 'previous', scale=2)


def product(material, bindings):
    """(stages that leave P in `previous`, gain, offset) of an alpha that is not clamped, or None.

    The forms of the disc: a texture alpha, times the raster alpha or not, times
    a second texture alpha; then doubled, or added to or taken from a constant."""
    stages = material['stages']
    if len(stages) not in (2, 3) or len(bindings) != 2 or stages[-1]['alpha_op'][3]:
        return None
    a, b = stages[:2]
    if any(s['texture_swap'][3] != 3 or s['texture_slot'] > 7 for s in (a, b)) or tuple(a['alpha_op']) != (0, 0, 0, 0, 0):
        return None
    images = [(q['image'], q['coordinate']) for q in bindings]
    wanted = [(material['textures'][s['texture_slot']], s['coordinate']) for s in (a, b)]
    if sorted(images) != sorted(wanted):
        return None
    first, second = [f'texture{images.index(w)}' for w in wanted]
    full = a['konst_alpha_selector'] == 0 # a constant of one
    if tuple(a['alpha']) == (7, 5, 4, 7) and a['raster'] == 4 and a['raster_swap'][3] == 3:
        load = [op('modulate', 'primary', first), op('modulate', 'previous', second)]
    elif tuple(a['alpha']) == (4, 7, 7, 7) or tuple(a['alpha']) == (7, 6, 4, 7) and full:
        load = [op('modulate', first, second)]
    else:
        return None
    function, bias, scale, clamp = b['alpha_op'][:4]
    constant = lambda s: ((8 - s['konst_alpha_selector'])*255 + 4)//8 if s['konst_alpha_selector'] < 8 else None
    if clamp or function > 1:
        return None
    if len(stages) == 3:
        # P + 128, then a constant times itself: both sums keep their ninth bit.
        k = constant(stages[2])
        if tuple(b['alpha']) != (7, 0, 4, 7) or (function, bias, scale) != (0, 1, 0) or k is None or \
                tuple(stages[2]['alpha']) != (7, 6, 6, 0) or tuple(stages[2]['alpha_op'][:3]) != (0, 0, 0):
            return None
        return load, 1, 128 + ((k*(k + (k >> 7)) + 128) >> 8)
    if tuple(b['alpha']) == (7, 0, 4, 6) and (bias, scale) == (0, 0) and constant(b) is not None:
        return load, -1 if function else 1, constant(b)
    if tuple(b['alpha']) == (7, 4, 0, 7) and (function, bias) == (0, 0) and scale < 2:
        return load, 1 << scale, 0
    return None


def runs(gain, offset, passes):
    """[(first P, last P, multiple of 256 the wrap takes off)] of the ranges that show."""
    found = []
    for p in range(256):
        value = gain*p + offset
        wrap = value >> 8
        if not passes[value & 255]:
            continue
        if found and found[-1][1] == p - 1 and found[-1][2] == wrap:
            found[-1][1] = p
        else:
            found.append([p, p, wrap])
    return [tuple(r) for r in found]


def run_program(load, gain, offset, run):
    """(alpha stages, comparison, reference, stage the buffer keeps or None) of one run, or None."""
    first, last, wrap = run
    offset -= 256*wrap
    low, high = sorted((gain*first + offset, gain*last + offset))
    step = abs(gain)
    scale = {1: 0, 2: 1}[step]
    # The alpha itself, 0 below 0 and 255 above.
    shown = None
    if gain > 0 and offset <= 0 and offset % step == 0:
        shown = op('subtract', 'previous', 'constant', scale=scale, byte=-offset//step) if offset else op('replace', 'previous', scale=scale)
    elif gain == 1 and offset < 256:
        shown = op('add', 'previous', 'constant', byte=offset)
    elif gain < 0 and offset < 256:
        shown = op('subtract', 'constant', 'previous', byte=offset)
    outside = [gain*p + offset for p in range(256) if not first <= p <= last]
    if shown and all(v <= 0 or v > high for v in outside):
        return [*load, shown], 'lessEqual', high, None
    if shown and all(v < low for v in outside):
        return [*load, shown], 'greaterEqual', low, None
    if high < 256 - step:
        return None
    # Next to the wrap the alpha would stop at 255 and pass. d counts from the
    # other side: 0 beyond the wrap and 256 minus the alpha here. 128 d opens
    # the gate from d = 2, so in steps of one everything moves by one more.
    # One minus d is the alpha, one or two levels low.
    late = 1 if step == 1 else 0
    if gain > 0:
        if (256 - offset) % step or (256 - offset)//step + late > 255:
            return None
        count = op('subtract', 'constant', 'previous', scale=scale, byte=(256 - offset)//step + late)
    else:
        count = op('subtract', 'previous', 'constant', scale=scale, byte=offset - 256 - late)
    return ([*load, count, EIGHTFOLD, EIGHTFOLD, op('addMultiply', 'previous', 'previous', '!buffer')],
            'greaterEqual', low - 1 - late, len(load))


def with_alpha(record, program, compare, reference, keep):
    """The record with these alpha stages and its colour as it was, or None where they do not fit."""
    colour, program, index = record['stages'], list(program), 0
    while index < min(len(program), len(colour)):
        stage = colour[index]
        taken = stage.get('constant_bindings', [0]*4)[3] or any(
            s == 'constant' and o.lower().endswith('alpha') for s, o in zip(stage['rgb'], stage['rgb_operand']))
        if taken and program[index][4] is not None:
            # The colour reads this stage's constant alpha: ours is one stage later.
            if not index:
                return None
            program.insert(index, op('replace', 'previous'))
            keep = keep + 1 if keep is not None and keep >= index else keep
        index += 1
    if len(program) > 6 or keep is not None and keep > min(3, len(program) - 3):
        return None
    stages = []
    for index, (fn, inputs, operands, scale, byte) in enumerate(program):
        stage = dict(colour[index]) if index < len(colour) else dict(FILLER)
        if byte is not None:
            stage['constant'] = (stage['constant'] & 0xffffff) | byte << 24
        stage.update(alpha_function=fn, alpha=inputs, alpha_operand=operands, alpha_scale=scale)
        stages.append(stage)
    # Where the colour goes on for longer the alpha waits.
    stages += [dict(stage, alpha_function='replace', alpha=['previous', 'primary', 'primary'], alpha_operand=['alpha']*3, alpha_scale=0)
               for stage in colour[len(program):]]
    result = dict(record, stages=stages, alpha=compare, alpha_reference=reference)
    result.pop('buffer_alpha_mask', None)
    if keep is not None:
        result['buffer_alpha_mask'] = 1 << keep
    return result


def wrapped(material, record, bindings):
    """One record per run of P, or [] where the material has another form."""
    form = product(material, bindings)
    if form is None:
        return []
    load, gain, offset = form
    result = []
    for run in runs(gain, offset, kept(material['states']['alpha'][:5])):
        program = run_program(load, gain, offset, run)
        made = program and with_alpha(record, *program)
        if not made:
            return []
        result.append(made)
    # The glow after the wrap covers more than the bright edge: first, as before.
    return sorted(result, key=lambda r: (r['alpha'] != 'lessEqual', r['alpha_reference']))


def split(record, passes, bounds):
    """The record once for each range an alpha within `bounds` (bytes) can reach."""
    low, high = bounds
    result = []
    for first, last in ranges(passes):
        if last < low or first > high:
            continue
        if first <= low:
            result.append(dict(record, alpha='lessEqual', alpha_reference=last) if last < high else dict(record, alpha='always', alpha_reference=0))
        elif last >= high:
            result.append(dict(record, alpha='greaterEqual', alpha_reference=first))
        else:
            return []
    return result


def band(record, passes):
    """One draw for a test that keeps one range in the middle: 0 above it."""
    (first, last), = ranges(passes)
    sequence = [(s['alpha_function'], list(s['alpha']), list(s['alpha_operand']), s['alpha_scale'], None) for s in record['stages']]
    while len(sequence) > 1 and sequence[-1][0] == 'replace' and sequence[-1][1][0] == 'previous' and sequence[-1][2][0] == 'alpha' and not sequence[-1][3]:
        sequence.pop()
    size = len(sequence)
    if record.get('buffer_alpha_mask') or first == 0 or last == 255 or size > 3:
        return None
    count = op('subtract', 'constant', 'previous', scale=2, byte=last + 1)
    # With room, 256 d: exact. Without, 64 d: the three alphas under the end are dimmer.
    tail = [count, EIGHTFOLD, EIGHTFOLD, op('modulate', 'previous', 'buffer')] if size < 3 else \
           [count, EIGHTFOLD, op('addMultiply', 'previous', 'previous', 'buffer')]
    return with_alpha(record, sequence + tail, 'greaterEqual', first, size - 1)


def draws(material, record, bindings, bounds, depth_write):
    """([records], what is approximate or None): a draw for each range of the source alpha test, or ([], None)."""
    compare = tuple(material['states']['alpha'][:5])
    passes = kept(compare)
    found = ranges(passes)
    if len(found) == 1 and found[0][0] > 0 and found[0][1] < 255:
        made = band(record, passes)
        return ([made], None) if made else ([], None)
    if len(found) < 2 or depth_write or tuple(material['states']['blend'][:3]) != ADDITIVE:
        return [], None
    open_end = not material['stages'][-1]['alpha_op'][3]
    if open_end and (bounds[1] >= 255 or any(s['alpha_op'][0] and not s['alpha_op'][3] for s in material['stages'])):
        made = wrapped(material, record, bindings)
        if made:
            return made, 'Wrapped alpha one or two levels low next to the wrap'
        return [], None
    return split(record, passes, bounds), None
