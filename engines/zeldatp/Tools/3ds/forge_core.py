"""The loops of the converter that go over every byte, vertex and texel, in one library
(native/core.cpp of forge.converter): on a computer through ctypes, in a browser as
WebAssembly, by the function that the page gives.

Each of these answers None where there is no library, or where it leaves the case to the
Python it takes the place of; that one then does it, or says why it cannot be done."""
from array import array
from collections import OrderedDict
from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path
import struct
import sys

VERSION = 1
RECORD = struct.Struct('<12f12B')  # native_mesh_pack.VERTEX
FIELDS = {'position', 'normal', 'uv', 'color', 'bones', 'weights'}
_call = None      # (what, bytes) -> bytes or None
_arrays = None    # the block of vertices that the library holds


def use(call):
    """call: what answers here, a function (what, bytes) -> bytes or None."""
    global _call, _arrays
    _call = _arrays = None
    if call and call(0, b'') != struct.pack('<I', VERSION):
        raise RuntimeError('The conversion library is of another version. Install the converter again.')
    _call = call


def name():
    return 'forge_core.dll' if os.name == 'nt' else 'forge_core.dylib' if sys.platform == 'darwin' else 'forge_core.so'


def load(folder):
    """The library in the folder of the converter's programs."""
    import ctypes
    path = Path(folder).resolve() / name()
    if not path.is_file():
        return use(None)
    entry = ctypes.CDLL(str(path)).forge_call
    entry.argtypes = ctypes.c_int32, ctypes.c_char_p, ctypes.c_uint64, ctypes.POINTER(ctypes.c_void_p)
    entry.restype = ctypes.c_int64
    out, there = ctypes.c_void_p(), ctypes.string_at

    def call(what, data):
        size = entry(what, data, len(data), ctypes.byref(out))
        return None if size < 0 else there(out, size)
    use(call)


def ready():
    return _call is not None


@lru_cache(maxsize=8)
def sum_of(data):
    """SHA-256 of a model's file, by which a dozen rules know it: once for all of them."""
    return sha256(data).hexdigest()


THIRDS = bytes(n // 3 for n in range(256))


class Points:
    """The vertices of a mesh, sixty bytes each: a hundred thousand take six megabytes and not
    the hundred of a list of dicts. To read it is that list, with each dict made when it is
    looked at. To change a vertex, first take list() of all."""
    __slots__ = 'raw', 'has'

    def __init__(self, raw, has=(True, True, True, True)):
        self.raw, self.has = raw, has  # RECORD, the matrix as its place in the palette; whether it has a normal and each texture place

    @classmethod
    def of(cls, vertices):
        """Those of a list, or the list where they have more than a record."""
        if type(vertices) is cls or not _call:
            return vertices
        try:
            return cls(b''.join([record(v) for v in vertices]))
        except (KeyError, TypeError, ValueError, struct.error):
            return vertices

    def point(self, row):
        x, y, z, i, j, k, s0, t0, s1, t1, s2, t2, red, green, blue, alpha, *bones = row
        normal, a, b, c = self.has
        # What a shape does not have stays as the Python leaves it, whole numbers.
        return {'position': [x, y, z], 'normal': [i, j, k] if normal else [0, 0, 1],
                'uv': [[s0, t0] if a else [0, 0], [s1, t1] if b else [0, 0], [s2, t2] if c else [0, 0]],
                'color': [red, green, blue, alpha], 'bones': bones[:4], 'weights': bones[4:]}

    def __len__(self):
        return len(self.raw) // RECORD.size

    def __iter__(self):
        return map(self.point, RECORD.iter_unpack(self.raw))

    def __getitem__(self, index):
        return self.point(RECORD.unpack_from(self.raw, RECORD.size * range(len(self))[index]))

    def pick(self, places):
        """Some of them, in this order."""
        raw, size = self.raw, RECORD.size
        return Points(b''.join([raw[size * n:size * n + size] for n in places]), self.has)

    def channel(self, n):
        """Red, green, blue or alpha of all, as bytes."""
        return self.raw[48 + n::RECORD.size]

    def grey(self):
        """The same, each colour and alpha as its alpha."""
        raw, alpha = bytearray(self.raw), self.channel(3)
        for n in range(3):
            raw[48 + n::RECORD.size] = alpha
        return Points(bytes(raw), self.has)

    def span(self, place):
        """[least s, greatest s, least t, greatest t] of a texture place."""
        numbers = memoryview(self.raw).cast('f')
        across, down = numbers[6 + 2 * place::15].tolist(), numbers[7 + 2 * place::15].tolist()
        return [min(across), max(across), min(down), max(down)]


def record(v):
    if len(v) != 6 or v.keys() != FIELDS:
        raise ValueError('no plain vertex')
    (a, b), (c, d), (e, f) = v['uv']
    return RECORD.pack(*v['position'], *v['normal'], a, b, c, d, e, f, *v['color'], *v['bones'], *v['weights'])


def alphas(vertices):
    """That of each vertex."""
    return vertices.channel(3) if type(vertices) is Points else [v['color'][3] for v in vertices]


def span(vertices, place):
    """How far they reach, [least s, greatest s, least t, greatest t] of a texture place."""
    if type(vertices) is Points:
        return vertices.span(place)
    across, down = zip(*(v['uv'][place] for v in vertices))
    return [min(across), max(across), min(down), max(down)]


def known(data):
    """The file of the lists that are known already (native/known_levels.hpp)."""
    return _call is not None and _call(6, data) is not None


def yaz0(data):
    return _call(1, data) if _call else None


def packets(data, desc, arrays, slots, keep):
    """j3d_native_geometry.packets"""
    global _arrays
    if not _call or len(slots) != 10:
        return None
    if _arrays is not arrays.data:
        if _call(2, arrays.data) is None:
            return None
        _arrays = arrays.data
    rows = []
    for attr, kind in desc:
        offset = arrays.offsets.get(attr, 0)
        rows += attr, kind, *arrays.formats.get(attr, (0, 0, 0)), offset, arrays.ends.get(offset, 0)
    try:
        asked = struct.pack(f'<2I10i{len(rows)}i{len(keep)}i', len(desc), len(keep), *(-1 if s is None else s for s in slots), *rows, *keep)
    except struct.error:
        return None
    made = _call(3, asked + data)
    if made is None:
        return None
    vertices, indices, matrices, count = struct.unpack_from('<4I', made)
    at = 16 + 4 * matrices
    palette = list(struct.unpack_from(f'<{matrices}i', made, 16))
    there = {attr for attr, _ in desc}
    raw = bytearray(memoryview(made)[at:at + 60 * vertices])
    raw[52::60] = raw[52::60].translate(THIRDS)
    points = Points(bytes(raw), (10 in there, 13 in there, 14 in there, 15 in there))
    at += 60 * vertices
    corners = array('I', made[at:at + 4 * indices])
    if keep:
        points = list(points)
        at += 4 * indices
        for point, source in zip(points, struct.iter_unpack(f'<{len(keep)}H', memoryview(made)[at:at + 2 * len(keep) * vertices])):
            point['source'] = source
    return points, corners, palette, count


def mesh(vertices, indices):
    """The two runs of native_mesh_pack.mesh_bytes: records and indices."""
    points = Points.of(vertices)
    if type(points) is not Points:
        return None
    try:
        if min(indices) < 0 or max(indices) >= len(vertices):
            return None
        corners = array('H', indices)
    except (TypeError, ValueError, OverflowError):
        return None
    made = _call(4, points.raw)
    return None if made is None else (made, corners.tobytes())


FORMATS = 'rgba8', 'rgb565', 'etc1', 'etc1a4', 'la8', 'l8'  # native_texture_pack.FORMATS
STATUS = 'not_admitted', 'admitted_experiment', 'retained_alpha_precision', 'retained_rgb_quality'


# Of the images of the disc four in ten are another's again, most of them in the same stage: the last
# ones stay, that many bytes of them.
IMAGES = 16 << 20
_images, _held = OrderedDict(), 0


def last_images(key, make):
    global _held
    if key in _images:
        _images.move_to_end(key)
        return _images[key]
    made = make()
    if made is not None and len(made) <= IMAGES // 4:
        _images[key] = made
        _held += len(made)
        while _held > IMAGES:
            _held -= len(_images.popitem(last=False)[1])
    return made


def image(bti, request, *, compact, etc, worst, squares):
    """An image of the disc as a bank has it, or None. request: (alpha reference or None,
    levels read, way) or None. {'refused': n}: the decoder does not take it."""
    if not _call:
        return None
    reference, keep, way = request or (None, 1, None)
    way = (way or '').encode()
    asked = struct.pack('<3I2i2I', compact | etc << 1, worst, squares, request is not None, -1 if reference is None else reference, keep, len(way)) + way + bti
    made = last_images(sha256(asked).digest(), lambda: _call(5, asked))
    if made is None:
        return None
    refused, = struct.unpack_from('<I', made)
    if refused:
        return {'refused': refused}
    width, height, levels, kind, empty, before, size = struct.unpack_from('<7I', made, 4)
    status, after, count = struct.unpack_from('<3I', made, 64)
    metrics = list(struct.iter_unpack('<IQ', memoryview(made)[76:76 + 12 * count]))
    return dict(width=width, height=height, levels=levels, packed=bool(kind & 1), drawn=bool(kind & 2), empty=bool(empty),
                before=FORMATS[before], before_bytes=size, before_sha256=made[32:64].hex(), status=STATUS[status], format=FORMATS[after],
                metrics=metrics, payload=made[76 + 12 * count:])


def decoded(bti):
    """An image as the decoder leaves it, (refused, width, height, levels, kind, bytes), or None."""
    made = _call(5, struct.pack('<3I2i2I', 4, 0, 0, 0, -1, 1, 0) + bti) if _call else None
    if made is None:
        return None
    refused, = struct.unpack_from('<I', made)
    return (refused, 0, 0, 0, 0, b'') if refused else (0, *struct.unpack_from('<4I', made, 4), made[20:])


UNKNOWN, WHOLE, MADE = range(3)


def ready_model(key, original, bank, *, sure=False):
    """A bank of the converter's as data.twilight has it: (answer, why not or None, the packed
    model or None). original: the model's file of the disc, or b'' where its images are of
    another. sure: the bank has its lists of fewer triangles, or needs none. UNKNOWN: they
    have to be looked for."""
    if not _call:
        return None
    made = _call(8 if sure else 7, b''.join((bytes.fromhex(key), struct.pack('<I', len(original)), original, bank)))
    if made is None:
        return None
    answer, = struct.unpack_from('<I', made)
    if answer == UNKNOWN:
        return answer, None, None
    good, = struct.unpack_from('<I', made, 4)
    return (answer, None, made[8:]) if good else (answer, made[8:].decode(), None)
