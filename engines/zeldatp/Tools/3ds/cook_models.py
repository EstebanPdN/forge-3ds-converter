#!/usr/bin/env python3
"""Ready models from .dna packs (runs on the Mac, reads your own game data).

Runs the game's own loader over every pack and writes what it leaves
(Source/platforms/3ds/native/COOKED_MODEL_FORMAT.md): KEY.cpu and KEY.gpu,
KEY being the pack's name, and cooked.json last: the layout's version, by key
the original file's length and the parts' sizes, and the packs the game cannot
load. --check loads every pack again and compares it with those files adopted
as the console adopts them.

  python3 -I Tools/3ds/cook_models.py --packs native/ --iso game.iso \\
      --report report.json [report.json ...] --output cooked/ [--check]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NATIVE = ROOT / 'Source/platforms/3ds'
sys.path.insert(0, str(HERE))
from list_stage_spawns import read_fst
from test_native_engine import compile_units

# Link in /res/Object/Demo01_00.arc, a scene the game does not play (the opening
# is Demo01_01 to 05): 675 and 711 meshes, and the renderer has 511 slots. The
# console refused both packs too.
TOO_LARGE = {'8a1abe5947f531edd1e1d9c534219e8888f80c1d108be3de9cbc5da9a43a4a5e',
             '20bc3b78b79f4effb24aaa3ac76ef2acc126ef10cdb15df04aa2ae52b4af972e'}


def build(program, target, *options):
    """Builds `program` with the game's loader over the tests' stubs of Citro3D."""
    sdk = Path(os.environ.get('DEVKITPRO', Path.home() / 'devkitpro'))
    # data_file.cpp is there once the small banks come from data.twilight.
    units = [NATIVE / 'runtime' / name for name in ('texture_gx.cpp', 'gx_pica_material.cpp', 'resource_archive.cpp', 'data_file.cpp')]
    sources = [program, *sorted((NATIVE / 'native').glob('*.cpp')), *(unit for unit in units if unit.is_file())]
    # The console has no fused multiply-add: a mesh's sphere must round as there.
    done = compile_units(['clang++', '-std=c++20', '-ffp-contract=off', *options, '-Wall', '-Wextra', '-Werror',
                          '-I' + str(NATIVE / 'tests/native_engine_stubs'), '-I' + str(NATIVE), '-I' + str(sdk / 'libctru/include'),
                          *map(str, sources), '-o', str(target)], target.with_name(target.name + '-units'), 4)
    if done.returncode:
        raise SystemExit(done.stderr)


def cooker(folder):
    target = Path(folder) / 'cook_models'
    build(HERE / 'cook_models.cpp', target, '-O2')
    return target


def jobs(packs, iso, reports):
    """One line for each pack (cook_models.cpp), those of an archive together."""
    originals, variants = {}, set()
    for report in reports:
        for row in json.loads(Path(report).read_text())['models']:
            if 'bank_key' not in row:
                continue
            if row['bank_key'] == row['source_sha256']:
                originals[row['bank_key']] = row['archive'], row['model']
            else:
                variants.add(row['bank_key'])
            variants.update(v['bank_key'] for v in row.get('variants', ()))
    keys = {p.stem for p in Path(packs).glob('*.dna')}
    known = variants | originals.keys()
    if not keys or keys != known:
        raise SystemExit(f'{len(keys)} packs, {len(keys - known)} in no report, {len(known - keys)} models of the reports without a pack')
    with open(iso, 'rb') as disc:
        files = read_fst(disc)
    lines = []
    for key in keys:
        archive, name = originals.get(key, ('', ''))
        lines.append((archive, ' '.join((key, *map(str, files[archive]), name)) if archive else key))
    return [line for _, line in sorted(lines)]


def run(mode, packs, iso, reports, output, workers=4, binary=None):
    """Cooks or checks every pack: a row for each model, and the refused ones."""
    lines = jobs(packs, iso, reports)
    size = max(1, len(lines) // (workers * 8))
    with tempfile.TemporaryDirectory() as tools:
        binary = binary or cooker(tools)

        def work(chunk):
            # Files for the jobs and the rows: when the Mac is short of pipe memory a pipe holds
            # 512 bytes, and with one in each direction both sides wait for ever (2026-12-21).
            with tempfile.TemporaryFile('w+') as given, tempfile.TemporaryFile('w+') as made:
                given.write('\n'.join(chunk) + '\n')
                given.seek(0)
                done = subprocess.run([str(binary), mode, str(packs), str(output), str(iso)], stdin=given, stdout=made,
                                      stderr=subprocess.PIPE, text=True)
                made.seek(0)
                return [json.loads(line) for line in made], done.returncode, done.stderr
        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(work, (lines[at:at + size] for at in range(0, len(lines), size))))
    rows = dict(sorted((row.pop('key'), row) for some, _, _ in results for row in some))
    refused = {key: rows.pop(key)['refused'] for key in list(rows) if 'refused' in rows[key]}
    errors = ''.join(error for _, _, error in results)
    wrong = {key: why for key, why in refused.items() if key not in TOO_LARGE or why != 'Mesh handles'}
    for why in sorted(set(wrong.values())):
        keys = [key for key in wrong if wrong[key] == why]
        errors += (f'{len(keys)} of {len(lines)} banks are not for the game of this tree ({why}): '
                   f'too large, damaged, or of another version of the converter: {" ".join(keys[:4])}\n')
    missing = len(lines) - len(rows) - len(refused)
    if errors or missing or any(code for _, code, _ in results):
        raise SystemExit(errors.strip() or f'{missing} of {len(lines)} models have no result')
    return rows, refused


def version():
    """That of the layout of the ready models."""
    header = (NATIVE / 'native/cooked_model.hpp').read_text()
    return int(re.search(r'inline constexpr std::uint32_t version=(\d+);', header)[1])


def cook(packs, iso, reports, output, workers=4, binary=None):
    """Writes both parts of every pack and cooked.json; returns the latter.
    binary: the program cooker() makes, if it is there already."""
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    index = output / 'cooked.json'
    index.unlink(missing_ok=True)  # only a whole set has one
    models, refused = run('cook', packs, iso, reports, output, workers, binary)
    result = {'version': version(),
              'totals': {k: sum(m[k] for m in models.values()) for k in next(iter(models.values()))},
              'refused': refused, 'models': models}
    index.write_text(json.dumps(result, indent=1) + '\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--packs', type=Path, required=True, help='folder of the .dna packs')
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--report', type=Path, nargs='+', required=True, help='the reports of compile_native_assets.py that name every pack')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--check', action='store_true', help='compare the ready models in --output with their packs')
    args = parser.parse_args()
    start = time.time()
    if args.check:
        rows, refused = run('check', args.packs, args.iso, args.report, args.output, args.jobs)
        print(f'{len(rows)} models: no difference between the pack loaded and the ready model adopted; '
              f'{len(refused)} the game cannot load; {time.time() - start:.0f} s')
    else:
        result = cook(args.packs, args.iso, args.report, args.output, args.jobs)
        totals = result['totals']
        print(f"{len(result['models'])} models, version {result['version']}: {totals['cpu']} CPU bytes, {totals['gpu']} GPU bytes; "
              f"{len(result['refused'])} the game cannot load; {time.time() - start:.0f} s")
    return 0


if __name__ == '__main__':
    sys.exit(main())
