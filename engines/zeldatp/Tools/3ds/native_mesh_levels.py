#!/usr/bin/env python3
"""Adds the level map to .dna packs (runs on the Mac, reads your own game data): lists of fewer
triangles over the vertices a model has, for when it is small
(Source/platforms/3ds/native/LEVEL_MAP_FORMAT.md).

data_twilight.py does this between the packs of compile_native_assets.py and
cook_models.py. This command does it for a folder of packs: it writes every one
into --output, with a map where one pays for its memory, and otherwise as it was
(a hard link). levels.json last: by key the model, its triangles, those left at
each error for a shadow caster, the levels of the picture as [units a pixel,
triangles], and the bytes of the map.

  python3 -I Tools/3ds/native_mesh_levels.py --packs native/ --iso game.iso \\
      --report report.json [report.json ...] --output levels/ [--only KEY ...]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

HERE = Path(__file__).resolve().parent
NATIVE = HERE.parents[1] / 'Source/platforms/3ds'
sys.path.insert(0, str(HERE))
from j3d_material_source import materials
import j3d_native_pose
from list_stage_spawns import rarc_files, read_fst, yaz0
from native_asset_pack import with_levels

POSES = 8
# Link's models take their animations from an archive of their own.
LINK = tuple(f'/res/Object/{name}.arc' for name in ('Kmdl', 'Bmdl', 'Wmdl', 'Zmdl', 'Mmdl', 'Alink'))
LINK_ANIMATIONS = '/res/Object/AlAnm.arc'
# Link stays whole in the picture, and so does what he wears and holds. In the
# archives of the scenes the names tell.
GEAR = tuple(f'/res/Object/{name}.arc' for name in ('AlAnm', 'CWShd', 'HyShd', 'SWShd', 'alSumou'))
WHOLE = re.compile(r'_[bd]?link_|_wl_|_als(hb|wa|wm)_|_bl(face|head)_')


def uses(places, solid):
    """What the lists of a model are for (mesh_levels.cpp), by the archives it is in
    and its names there. solid: the first has a collision mesh, so the model may
    be a part of a bridge or a gate."""
    rooms = [archive.startswith(('/res/Stage/', '/res/Object/@bg')) for archive, _ in places]
    caster = 'c' * (not all(rooms))  # the scenery casts no shadow of its own
    if any(archive in LINK + GEAR or WHOLE.search(model) for archive, model in places):
        return caster
    return caster + ('s' if any(rooms) else 'p' + 'o' * solid)


def compile_map(meshes):
    """The section: a row of mesh_levels.cpp's JSON for each mesh with a level that differs."""
    if not meshes:
        return b''
    meshes = sorted(meshes, key=lambda m: m['id'])
    table, runs = bytearray(), bytearray()
    start = 32 + 20 * len(meshes) + 15 & ~15
    for mesh in meshes:
        picture, caster, bones, lists = mesh['picture'], mesh['caster'], mesh['bones'], [bytes.fromhex(x) for x in mesh['lists']]
        run = struct.pack('<4Bf', len(picture), len(caster), len(bones), mesh['together'], mesh['reach'])
        first, places = 8 + 12 * len(picture + caster) + 24 * len(bones) + 15 & ~15, []
        for x in lists:
            places.append(first)
            first += len(x) + 15 & ~15
        for error, number in picture + caster:
            run += struct.pack('<f2I', error, *((0, mesh['indices']) if number < 0 else (places[number], len(lists[number]) // 2)))
        run += b''.join(struct.pack('<6f', *box) for box in bones)
        for x in (b'', *lists):
            run += x + bytes(-len(run + x) % 16)
        table += struct.pack('<5I', mesh['id'], mesh['vertices'], mesh['indices'], start + len(runs), len(run))
        runs += run
    body = table.ljust(start - 32, b'\0') + runs
    header = struct.pack('<8s5I', b'DUSKLV01', 1, 32 + len(body), len(meshes), 0, 0)
    return header + struct.pack('<I', zlib.crc32(header + body)) + body


def animation(data):
    """A .bck: its joints, its last frame, and a function from a frame to every
    joint's (scale, short angles, translation) (J3DAnmTransformKey::calcTransform)."""
    block = data[32:]
    if data[:8] != b'J3D1bck1' or block[:4] != b'ANK1':
        raise ValueError('Animation header')
    shift, last, joints = struct.unpack_from('>B2H', block, 9)
    table, *starts = struct.unpack_from('>4I', block, 20)

    def value(joint, axis, kind, frame):
        count, at, split = struct.unpack_from('>3H', block, table + 54 * joint + 18 * axis + 6 * kind)
        form, size = ('>h', 2) if kind == 1 else ('>f', 4)
        key = lambda n: struct.unpack_from(form, block, starts[kind] + size * (at + n))[0]
        if count < 2:
            return key(0) if count else float(kind == 0)
        step = 4 if split else 3
        n = 0
        while n + 1 < count and key(step * (n + 1)) <= frame:
            n += 1
        if frame < key(0) or n + 1 == count:
            return key(step * n + 1)
        (t0, v0, *_), (t1, v1) = [key(step * n + k) for k in range(step)], [key(step * (n + 1) + k) for k in range(2)]
        out, into = key(step * n + step - 1), key(step * (n + 1) + 2)
        d = t1 - t0
        x = (frame - t0) / d
        return (2 * x ** 3 - 3 * x * x + 1) * v0 + (x ** 3 - 2 * x * x + x) * d * out + (3 * x * x - 2 * x ** 3) * v1 + (x ** 3 - x * x) * d * into

    def pose(frame):
        out = []
        for j in range(joints):
            scale, turn, move = ([value(j, axis, kind, frame) for axis in range(3)] for kind in range(3))
            out.append((scale, [((int(a) << shift) + 32768 & 65535) - 32768 for a in turn], move))
        return out
    return joints, last, pose


def matrices(model, pose=None):
    """The draw matrices of a model in a pose, as 3x4 rows."""
    graph = j3d_native_pose.graph(model, pose)[0]

    def product(a, b):
        return [[sum(a[r][k] * b[k][c] for k in range(3)) + (a[r][3] if c == 3 else 0) for c in range(4)] for r in range(3)]
    world = [j3d_native_pose.identity()]
    for node in graph['nodes']:
        world.append(product(world[node['parent']], node['local']))
    out = []
    for m in graph['matrices']:
        if 'node' in m:
            out.append(world[m['node']])
            continue
        terms = [(t['weight'], product(world[t['node']], t['inverse_bind'])) for t in m['terms']]
        out.append([[sum(w * x[r][c] for w, x in terms) for c in range(4)] for r in range(3)])
    return out


def colours(model):
    """Of every material the registers 0 to 2 and the constants its stages may read."""
    out = b''
    for m in materials(model):
        # White where the reader has none.
        registers, constants = m.get('registers', [(255,) * 4] * 4), m.get('konst', [(255,) * 4] * 4)
        out += struct.pack('<12h', *(x for r in registers[:3] for x in r)) + bytes(x for c in constants[:4] for x in c)
    return struct.pack('<I', len(out) // 40) + out


def pose_file(model, animations, seed, turned=True):
    """What mesh_levels.cpp reads: the draw matrices at rest and in POSES frames of
    the animations that fit the skeleton. turned: where too few do, joints turned
    at random."""
    sets = [matrices(model)]  # says so if the skeleton is not one it can read
    blocks = j3d_native_pose.sections(model)
    joints = len(j3d_native_pose.parents(blocks))
    poses = []
    pick = random.Random(seed)
    if joints > 1:
        for data in pick.sample(animations, len(animations)):
            if len(poses) == POSES:
                break
            try:
                count, last, frame = animation(plain(data))
                if count == joints:
                    poses.append(frame(pick.uniform(0, max(last - 1, 0))))
            except (ValueError, struct.error):
                continue  # not a key animation
        table = blocks['JNT1']
        base, remap = struct.unpack_from('>2I', table, 12)
        rest = []
        for j in range(joints):
            at = base + 64 * struct.unpack_from('>H', table, remap + 2 * j)[0]
            rest.append((struct.unpack_from('>3f', table, at + 4), struct.unpack_from('>3h', table, at + 16), struct.unpack_from('>3f', table, at + 24)))
        while turned and len(poses) < POSES:
            poses.append([(s, [a + pick.randint(-5461, 5461) * (j > 0) for a in r], t) for j, (s, r, t) in enumerate(rest)])
    sets += [matrices(model, p) for p in poses]
    flat = [x for one in sets for m in one for row in m for x in row]
    return struct.pack('<2I', len(sets[0]), len(poses)) + struct.pack(f'<{len(flat)}f', *flat)


def build(target):
    from test_native_engine import compile_units  # here, not above: the lists do not depend on how the program is built
    sdk = Path(os.environ.get('DEVKITPRO', Path.home() / 'devkitpro'))
    units = [NATIVE / 'native' / f'{name}.cpp' for name in ('asset_pack', 'pack', 'material_pack', 'texture_pack', 'model_plan', 'contracts')]
    done = compile_units(['clang++', '-std=c++20', '-O2', '-ffp-contract=off', '-Wall', '-Wextra', '-Werror', '-I' + str(NATIVE),
                          '-I' + str(NATIVE / 'tests/native_engine_stubs'), '-I' + str(sdk / 'libctru/include'),
                          str(HERE / 'mesh_levels.cpp'), *map(str, units), '-o', str(target)], target.with_name(target.name + '-units'), 4)
    if done.returncode:
        raise SystemExit(done.stderr)


def plain(data):
    return yaz0(data) if data[:4] == b'Yaz0' else data


def owners(rows):
    """By the archive that a pack's lists are made from, by key: the model, the sum
    of its file, and every (archive, model) with this pack. rows: of the reports."""
    places, sources = {}, {}
    for row in rows:
        for one in (row, *row.get('variants', ())):
            if one.get('bank_key'):
                places.setdefault(one['bank_key'], set()).add((row['archive'], row['model']))
                sources[one['bank_key']] = row['source_sha256']
    out = {}
    for key, found in places.items():
        # First the one the game plays with, not a scene's: its animations bend it more.
        found = sorted(found, key=lambda m: ('/Demo' in m[0], m))
        archive, model = found[0]
        out.setdefault(archive, {})[key] = model, sources[key], found
    return out


def ask(disc, files, name, packs, folder):
    """What mesh_levels.cpp is asked for the packs of an archive (owners()), a line
    for each, with the files it needs in `folder`; and a row for those that stay whole."""
    def inside(archive):
        disc.seek(files[archive][0])
        return list(rarc_files(yaz0(disc.read(files[archive][1]))))
    contents = inside(name)
    solid = any(n.lower().endswith(('.dzb', '.kcl')) for n, _ in contents)
    animations = [data for n, data in (inside(LINK_ANIMATIONS) if name in LINK else contents) if n.lower().endswith('.bck')]
    lines, whole = [], {}
    for key, (model, source, places) in packs.items():
        # An archive may hold two models of one name.
        data = next(d for d in (plain(d) for n, d in contents if n == model) if hashlib.sha256(d).hexdigest() == source)
        try:
            # Nothing turns the parts of a room but its animations.
            poses = pose_file(data, animations, key, not name.startswith('/res/Stage/')) + colours(data)
        except ValueError as error:
            whole[key] = dict(skipped=str(error))
            continue
        (Path(folder) / key).write_bytes(poses)
        lines.append(f'{key}\t{Path(folder) / key}\t{uses(places, solid)}\n')
    return lines, whole


def run(program, packs, lines):
    """The rows of mesh_levels.cpp for these lines, by key."""
    # The lines from a file: through a pipe both ends could wait for each other for
    # good, when macOS has little memory left for pipes.
    with tempfile.TemporaryFile('w+') as asked:
        asked.write(''.join(lines))
        asked.seek(0)
        done = subprocess.run([str(program), str(packs)], stdin=asked, capture_output=True, text=True)
    rows = {row.pop('key'): row for row in map(json.loads, done.stdout.splitlines())}
    wrong = [f"{key}: {row['error']}" for key, row in rows.items() if 'error' in row]
    if wrong or done.returncode or len(rows) != len(lines):
        raise SystemExit('\n'.join(wrong) or done.stderr or f'mesh_levels ended with {done.returncode}, {len(rows)} of {len(lines)} models')
    return rows


def levels(packs, iso, reports, only=(), workers=4):
    """By key the row of mesh_levels.cpp, with the model it belongs to."""
    owned = owners(row for report in reports for row in json.loads(Path(report).read_text())['models'])
    keys = {p.stem for p in Path(packs).glob('*.dna')}
    if only:
        keys &= {k for k in keys for o in only if k.startswith(o)}
    unknown = keys.difference(*owned.values())
    if not keys or unknown:
        raise SystemExit(f'{len(keys)} packs, {len(unknown)} in no report')
    rows, lines = {}, []
    with tempfile.TemporaryDirectory() as folder, open(iso, 'rb') as disc:
        program = Path(folder) / 'mesh_levels'
        build(program)
        files = read_fst(disc)
        for name, its in sorted(owned.items()):
            its = {key: one for key, one in its.items() if key in keys}
            if its:
                asked, whole = ask(disc, files, name, its, folder)
                lines += asked
                rows |= whole
        size = max(1, len(lines) // (workers * 8))
        with ThreadPoolExecutor(workers) as pool:
            for some in pool.map(lambda at: run(program, packs, lines[at:at + size]), range(0, len(lines), size)):
                rows |= some
    for name, its in owned.items():
        for key in rows.keys() & its.keys():
            rows[key].update(archive=name, model=its[key][0])
    return keys, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--packs', type=Path, required=True, help='folder of the .dna packs')
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--report', type=Path, nargs='+', required=True, help='the reports of compile_native_assets.py that name every pack')
    parser.add_argument('--output', type=Path, required=True, help='another folder on the same disk')
    parser.add_argument('--only', nargs='+', default=(), help='these packs alone, by the start of their keys')
    parser.add_argument('--jobs', type=int, default=4)
    args = parser.parse_args()
    if args.output.resolve() == args.packs.resolve():
        parser.error('--output must be another folder')
    start = time.time()
    keys, rows = levels(args.packs, args.iso, args.report, args.only, args.jobs)
    args.output.mkdir(parents=True, exist_ok=True)
    index = args.output / 'levels.json'
    index.unlink(missing_ok=True)  # only a whole set has one
    for key in sorted(keys):
        source, target = args.packs / f'{key}.dna', args.output / f'{key}.dna'
        section = compile_map(rows.get(key, {}).pop('meshes', ()))
        target.unlink(missing_ok=True)
        if section:
            rows[key]['bytes'] = len(section)
            target.write_bytes(with_levels(source.read_bytes(), section))
        else:
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
    index.write_text(json.dumps(dict(version=1, models=dict(sorted(rows.items()))), indent=1) + '\n')
    kept = [r for r in rows.values() if 'bytes' in r]
    print(f"{len(keys)} packs, {len(rows)} models looked at, {len(kept)} with levels ({sum(r['bytes'] for r in kept)} bytes), "
          f"{sum('skipped' in r for r in rows.values())} left whole (levels.json has the reason); {time.time() - start:.0f} s")


if __name__ == '__main__':
    main()
