#!/usr/bin/env python3
"""Build private native PICA model banks from selected local game archives.

Run from Tools/3ds with an owner-provided GameCube ISO. Only complete banks
accepted by the native C++ reader are published. A bank is not a draw test.
"""
import argparse
from collections import Counter, OrderedDict
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import zlib
from tempfile import TemporaryDirectory

import forge_core
from forge_core import sum_of
from data_twilight_steps import shared, patient, RejectedBank
from j3d_material_source import materials as source_materials
from j3d_native_geometry import convert as mesh_bank
from j3d_native_materials import convert as material_bank
from j3d_native_model import assemble, world_mip_requests
from j3d_native_textures import build_decoder, convert as texture_bank
from list_stage_spawns import read_fst, rarc_files, yaz0
from native_asset_pack import SharedImage, compile_asset, identity, resolve_identity
from native_deform_map import compile_map, moved, pairs
import native_far_places
import native_indirect
import native_level_light
import native_pattern_map
from j3d_native_textures import BLOCKS, archive_key, source_images, tex1_names
import j3d_native_geometry
import j3d_native_materials
from j3d_native_geometry import Unsupported, sections, u16, u32
import struct
from native_texture_compression import build_encoder, compile_profile, images_from_pack, ImageIntegrityError

ROOT = Path(__file__).resolve().parents[2]
NATIVE = ROOT / 'Source/platforms/3ds/native'

# The light beams of /res/Stage/R_SP01/R04_00.arc, model2.bmd, cover three screens: their second level
# costs 0.2 to 0.5 ms a picture on the console and hardly shows (j3d_native_world_mips.drawn_sampler).
ONE_LEVEL_BEAMS = {'511e2988db87481c655561e46a84d3383fc8caf6a916f3653c865a9a3097da50'}


def tools(work):
    # Here, not above: a conversion does not depend on how its programs are built.
    from test_native_engine import compile_units
    decoder = work / 'decode'
    inspector = work / 'inspect'
    build_decoder(ROOT, decoder)
    sdk = Path(os.environ.get('DEVKITPRO', Path.home() / 'devkitpro'))
    # image_cache and source_material still lean on three runtime files, the
    # bank readers on the one of data.twilight.
    sources = sorted(NATIVE.glob('*.cpp')) + [NATIVE.parent / 'runtime' / name for name in
                                              ('texture_gx.cpp', 'gx_pica_material.cpp', 'resource_archive.cpp', 'data_file.cpp')]
    done = compile_units(['clang++', '-std=c++20', '-O1', '-Wall', '-Wextra', '-Werror',
                          '-fno-omit-frame-pointer', '-fsanitize=address,undefined',
                          '-I' + str(NATIVE.parent / 'tests/native_engine_stubs'),
                          '-I' + str(NATIVE.parent), '-I' + str(sdk / 'libctru/include'),
                          *map(str, sources), str(ROOT / 'Tools/3ds/inspect_native_asset_pack.cpp'),
                          '-o', str(inspector)], work / 'inspect-units', 4)
    if done.returncode:
        raise RuntimeError(done.stderr)
    return decoder, inspector


def stage_images(disc, files, archive):
    if not archive.startswith('/res/Stage/') or not archive.split('/')[-1].startswith('R'):
        return {}
    source=archive.rsplit('/',1)[0]+'/STG_00.arc'
    if source not in files:
        return {}
    start,length=files[source]
    disc.seek(start)
    textures={}
    for name,raw in rarc_files(yaz0(disc.read(length))):
        if not name.lower().endswith('.bti'):continue
        key=archive_key(name[:-4])
        if key in textures:raise ValueError('Ambiguous stage texture '+key)
        textures[key]=raw
    return textures


def unresolved_names(data):
    """Texture slots whose image lives outside the file (imageOffset 0)."""
    return [(slot, name) for slot, name, at, block in tex1_names(data) if u32(block, at + 28) == 0]


def standalone_bti(block, at):
    """One TEX1 entry as a BTI resource: header, palette, every mip level."""
    header = bytearray(block[at:at + 32])
    kind, width, height, levels = header[0], u16(header, 2), u16(header, 4), header[24]
    if kind not in BLOCKS or not levels:
        raise Unsupported('Shared texture encoding ' + str(kind))
    bw, bh, bs = BLOCKS[kind]
    size = sum(((max(1, width >> n) + bw - 1) // bw) * ((max(1, height >> n) + bh - 1) // bh) * bs for n in range(levels))
    image = at + struct.unpack_from('>i', header, 28)[0]
    palette = b''
    if kind in (8, 9, 10):
        start = at + struct.unpack_from('>i', header, 12)[0]
        palette = bytes(block[start:start + 2 * u16(header, 10)])
    payload = bytes(block[image:image + size])
    if len(payload) != size:
        raise Unsupported('Shared texture extent')
    struct.pack_into('>I', header, 12, 32 if palette else 0)
    struct.pack_into('>I', header, 28, 32 + len(palette))
    return bytes(header) + palette + payload


def share_images(data, share):
    """mDoExt_setupShareTexture(data, share): each unresolved slot takes every
    texture of `share` with exactly the same name (strcmp), the last one kept.
    None when a slot finds no match (the game would leave it unresolved)."""
    wanted = unresolved_names(data)
    entries = tex1_names(share)
    if not wanted or not entries:
        return None
    key = identity(share)
    images = {}
    for slot, name in wanted:
        matches = [(j, at, block) for j, other, at, block in entries if other == name and u32(block, at + 28) != 0]
        if not matches:
            return None
        image = SharedImage(standalone_bti(matches[-1][2], matches[-1][1]), [j for j, _, _ in matches], key, len(share))
        image.share_source = share
        # Looked up like stage images (archive_key); matching itself stays exact.
        lookup = archive_key(name)
        if lookup in images:
            if images[lookup].share_slots != image.share_slots:
                raise Unsupported('Shared names differ only in case: ' + name)
            continue
        images[lookup] = image
    return images


def images_key(images):
    """What a set of external images is to a conversion: their bytes and, for
    those of another model, that model."""
    text = [(name, sha256(image).hexdigest(), *((image.share_slots, image.share_sha256.hex()) if isinstance(image, SharedImage) else ()))
            for name, image in sorted(images.items())]
    return sha256(repr(text).encode()).hexdigest()


def dependencies_for(data, external):
    return [(idx,external[archive_key(meta['external_name'])])
            for idx,_,meta in source_images(data,external) if 'external_name' in meta]


def inspect(inspector, data, bank, dependencies, expected, digest=None):
    """Read back the original bank. A temporary read failure must never bypass validation."""
    payload = patient(bank.read_bytes)
    if digest and sha256(payload).hexdigest() != digest:
        raise ValueError('Cached model differs from its conversion report')
    if len(payload) < 128 or payload[:8] != b'DUSKNA01' or struct.unpack_from('<I', payload, 12)[0] != len(payload):
        raise ValueError('Invalid model header or length')
    if payload[24:56] != resolve_identity(data, dependencies):
        raise ValueError('Model source or texture dependencies changed')
    for delay in (0, .2, 1):
        if delay:
            print(f'Retrying native read of {bank.name} after {delay}s', file=sys.stderr, flush=True)
            time.sleep(delay)
        # Keep all input names short and relative, including shared images.
        # A long profile path used to appear once per texture on the command line.
        with TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / 'source').write_bytes(data)
            extra = []
            for slot, resource in dependencies:
                temp = work / f'dep-{slot}.bti'
                if isinstance(resource, SharedImage):
                    temp.write_bytes(resource.share_source)
                    extra.extend([f'share:{slot}:' + ','.join(map(str, resource.share_slots)), temp.name])
                else:
                    temp.write_bytes(resource)
                    extra.extend([str(slot), temp.name])
            if delay or bank.drive != work.drive:
                # Retry in a fresh directory with the same verified bytes.
                (work / bank.name).write_bytes(payload)
                folder = Path('.')
            else:
                folder = Path(os.path.relpath(bank.parent, work))
            result = subprocess.run([str(inspector.resolve()), 'source', str(folder / bank.name), str(folder), *extra],
                                    cwd=work, capture_output=True, text=True, timeout=30)
            if result.returncode != 3:
                break
            # Distinguish a damaged bank from a transient failure opening
            # the temporary source, model or external images.
            if zlib.crc32(payload[:124] + payload[128:]) != struct.unpack_from('<I', payload, 124)[0]:
                raise ValueError('Native model CRC mismatch')
            offset, length = struct.unpack_from('<II', payload, 64)
            if length:
                images_from_pack(payload[offset:offset + length])
            if result.stderr:
                print(result.stderr[:500], file=sys.stderr, flush=True)
    if result.returncode in (3, 4, 5, 6, 7, 12, 13):
        raise ValueError('Native bank rejected: ' + {3:'native reader rejected the model or its textures after 3 attempts', 4:'geometry', 5:'palette',
                         6:'material', 7:'sampler', 12:'deformation map', 13:'pattern map'}[result.returncode])
    result.check_returncode()
    proof = json.loads(result.stdout)
    if {name: proof[name] for name in expected} != expected:
        raise ValueError('Native reader disagrees with source ownership')


class Scratch:
    """A temporary folder, there from the first file of it that is asked for: with the
    library a model needs none, and to make one takes long where something watches the files."""

    def __enter__(self):
        self.folder = None
        return self

    def __truediv__(self, name):
        self.folder = self.folder or TemporaryDirectory()
        return Path(self.folder.name) / name

    def __exit__(self, *_):
        if self.folder:
            self.folder.cleanup()


def build_model(data, decoder, inspector, output, *, compact=False, external=None, etc=None, room=False, stage=None, world_mips=True, deformed=()):
    """deformed: the attributes a .bls of the model's archive rewrites (native_deform_map.moved).
    output: a folder, or what takes the bank (its key, the model's file or b'' where the images
    are of another, the bank) and answers with what to add to the row. Without an inspector the
    bank is for the caller to inspect."""
    key = identity(data).hex()
    # The GX build's generated world mip levels (j3d_native_world_mips.py):
    # the images first, then the samplers that read them.
    requests = world_mip_requests(data, external, room=room) if world_mips else {}
    materials, fragments = material_bank(data, allow_normalized_arithmetic=True,
                                        preserve_color_parameters=True, allow_native_temporaries=True,
                                        allow_multipass=True)
    with Scratch() as scratch:
        # Measured on F_SP108 room 0 (2026-12-15): ETC1 of the decoded
        # source gives RGB mean square error 9-23 and worst texel 19-47 of
        # 255; the gate admits up to 32 and 64 (about 33 dB or better).
        images, textures = texture_bank(data, decoder, scratch, external, compact=compact, world_levels=requests,
                                        pairs=fragments['image_pairs'], unread=fragments['unread_images'], gate=(64, 32) if etc else None)
    world = None
    if requests:
        world = dict(levels={r['id']: r.get('native_levels', r['mip_levels']) for r in textures['images']},
                     references={r['id']: r.get('generated_alpha_reference') for r in textures['images']},
                     room=room, stage=stage)
    plan, wire, info = assemble(data, external, allow_normalized_arithmetic=True, allow_sdk_sampler_model=True, world=world,
                                drawn={r['id']: 'empty_first_level' in r and key not in ONE_LEVEL_BEAMS for r in textures['images'] if r.get('drawn_levels')})
    dependencies=dependencies_for(data,external or {})
    bank_key=resolve_identity(data,dependencies).hex()
    # Places the PICA cannot count to, a whole number of repeats nearer.
    read = ({m['id']: m for m in source_materials(data)}, plan, {r['id']: r for r in fragments['records']},
            {r['id']: (r['width'], r['height']) for r in textures['images']})
    brought = {}
    document, meshes, geometry = mesh_bank(data, deformed, near=lambda drawn: brought.update(native_far_places.near(drawn, *read, info['patterns'])))
    deform = compile_map(geometry['vertex_sources']) if deformed else b''
    patterns = native_pattern_map.compile_map(info['patterns'], native_pattern_map.equal_images(textures['images'], info['resident_copies']))
    more = {}
    with Scratch() as work:
        texture_bytes = sum(r['native_mip_bytes'] for r in textures['images'])
        etc_rows = textures.get('etc_images')
        if etc_rows:  # made by the library already
            texture_bytes = sum(r['native_bytes'] for r in etc_rows)
        elif etc and images:
            # ETC1/ETC1A4 (4 and 8 bits a texel, like the source CMPR) where the
            # stored alpha stays exact and the RGB error stays within the gate;
            # every other image keeps its uncompressed native format.
            scratch = work / 'etc'
            scratch.mkdir()
            # The scene-copy target is filled from the frame at run time and must
            # stay RGBA8 256x512 (game_assets.cpp); its zero payload would pass
            # any quality gate. The colours of the castle's barrier are factors,
            # not a picture (native_barrier.castle).
            kept = {r['id'] for r in textures['images'] if r.get('scene_copy') or r.get('barrier')}
            ids = {image['id'] for image in images_from_pack(images)} - kept
            images, receipt = compile_profile(images, etc, scratch, ids, sha256(images).hexdigest(),
                                              max_rgb_error=64, max_rgb_mse=32)
            etc_rows = [dict(id=r['id'], status=r['status'], native_format=r['native_format'], metrics=r.get('metrics')) for r in receipt['images']]
            texture_bytes = sum(r['native_bytes'] for r in receipt['images'])
        if any(r['source_sha256'] != key for r in (info, geometry, fragments, textures)):
            raise ValueError('Conversion identity mismatch')
        shapes = [r['source_shape'] for r in info['source_correspondence']]
        payload = compile_asset(data, meshes, images or b'', materials, wire, shapes, dependencies=dependencies, deform=deform, patterns=patterns)
        expected = dict(source_shapes=shapes, parts=len(plan['parts']), deformed_meshes=len(geometry.get('vertex_sources', ())), pattern_units=len(info['patterns']))
        if inspector:
            bank = work / (bank_key + '.dna')
            bank.write_bytes(payload)
            inspect(inspector, data, bank, dependencies, expected)
        if callable(output):
            more = output(bank_key, b'' if dependencies else data, payload)
        elif output:
            shared(output / (bank_key + '.dna'), payload)  # another process may convert the same model
    return dict(status='validated', source_sha256=key, bank_key=bank_key,
                stage_dependencies=[{'slot':i,'sha256':sha256(b).hexdigest()} for i,b in dependencies if not isinstance(b,SharedImage)],
                share_dependencies=[{'slot':i,'share_slots':list(b.share_slots),'share_sha256':b.share_sha256.hex()} for i,b in dependencies if isinstance(b,SharedImage)],
                native_sha256=None if more.get('finished') else sha256(payload).hexdigest(),
                bytes=len(data), size=len(payload), parts=len(shapes), expected=expected, compact=compact, deform_bytes=len(deform),
                pattern_units=len(info['patterns']), pattern_refused=info['patterns_refused'],
                texture_bytes=texture_bytes, etc_images=etc_rows,
                world_mip_images=sum(1 for r in textures['images'] if r.get('generated_levels')), requirements=plan['requirements'],
                approximations=sorted({a for row in fragments['materials'] for a in row.get('approximations', [])}),
                resampled_images=sum(1 for r in textures['images'] if r.get('resampled')),
                paired_images=len(fragments['image_pairs']), near_triangles=sum(brought.values()),
                farthest_texel=None if callable(output) else round(native_far_places.farthest(document['meshes'], *read)),
                scene_inputs_to_check_at_draw=sorted(set(plan['requirements']) & {'lighting', 'fog'}),
                rendered=False, **more)


def forget_models():
    """What the converter remembers of the last models holds all of them: not from one archive to the next."""
    for remembered in (j3d_native_geometry.vertex_alphas, j3d_native_geometry.vertex_colours, j3d_native_geometry.programs, j3d_native_geometry.finished,
                       j3d_native_geometry.shaped, j3d_native_materials.converted, native_indirect._derive, native_level_light.raster_alpha, sum_of):
        remembered.cache_clear()


class Archives:
    """Converts the models of a disc's archives, one archive at a time.

    A conversion is remembered under everything that goes into it, so neither
    the order of the archives nor the process that takes one changes a byte."""

    def __init__(self, disc, decoder=None, inspector=None, output=None, *, etc=None, compact=False, world_mips=True, stage=None, inventory=False, there=lambda key: False):
        """stage: the named stage objects take their images from; inventory: plans only.
        there: whether a bank of this key is made already, by anyone."""
        self.disc, self.files = disc, read_fst(disc)
        self.stage, self.inventory, self.there = stage, inventory, there
        self.options = dict(decoder=decoder, inspector=inspector, output=output, etc=etc, compact=compact, world_mips=world_mips)
        self.stages = sorted(k.split('/')[3] for k in self.files if k.startswith('/res/Stage/') and k.endswith('/STG_00.arc'))
        self.stage_cache, self.stage_names, self.done, self.inspected = OrderedDict(), {}, {}, set()

    def names(self):
        """Every archive: the collection and file select screens draw two models
        of /res/Layout/clctres.arc (the Fused Shadow and the Mirror)."""
        return sorted(k for k in self.files if k.lower().endswith('.arc'))

    def images(self, stage):
        """The images a stage's archive offers, and their identity."""
        if stage not in self.stage_cache:
            images = stage_images(self.disc, self.files, '/res/Stage/' + stage + '/R00_00.arc')
            self.stage_cache[stage] = images, images_key(images)
            # The archives of a stage come together. Those of all of them take 200 MB.
            while len(self.stage_cache) > 2:
                self.stage_cache.popitem(last=False)
        self.stage_cache.move_to_end(stage)
        return self.stage_cache[stage]

    def lent(self, stage):
        """The names of those images, None where two are the same: no object resolves against such a stage."""
        if stage not in self.stage_names:
            try:
                self.stage_names[stage] = frozenset(self.images(stage)[0])
            except ValueError:
                self.stage_names[stage] = None
        return self.stage_names[stage]

    def convert(self, data, images, images_id, room_stage, deformed):
        variant = (sum_of(data), images_id, room_stage, deformed)
        if variant not in self.done:
            try:
                if self.inventory:
                    plan, _, detail = assemble(data, images, allow_normalized_arithmetic=True, allow_sdk_sampler_model=True)
                    row = dict(status='plan_only', source_sha256=variant[0], parts=len(plan['parts']),
                               requirements=plan['requirements'], rendered=False)
                else:
                    dependencies = dependencies_for(data, images)
                    key = resolve_identity(data, dependencies).hex()
                    if self.there(key):
                        # The same model with the same images is in another archive, or another process has it.
                        self.done[variant] = dict(status='validated', source_sha256=variant[0], bank_key=key, bytes=len(data), finished=True,
                                                  stage_dependencies=[{'slot': i} for i, b in dependencies if not isinstance(b, SharedImage)])
                        return self.done[variant]
                    for attempt in range(2):
                        try:
                            row = build_model(data, external=images, room=room_stage is not None,
                                              stage=room_stage, deformed=deformed, **self.options)
                            break
                        except ImageIntegrityError as error:
                            # Unlike an unsupported source feature, a failed
                            # read-back must never become a cached omission.
                            if attempt:
                                raise RuntimeError(f'Texture verification failed twice for {variant[0]}: {error}') from error
                            print(f'{variant[0]}: {error}. Rebuilding textures.', file=sys.stderr, flush=True)
            except ValueError as error:
                row = dict(status='unsupported', reason=str(error), source_sha256=variant[0])
            self.done[variant] = row
        return self.done[variant]

    def models(self, name):
        """The models of archive `name`, [(file, data)], what its .bls files
        rewrite, the images its stage lends them with their identity, and its
        stage if it is a room."""
        pos, size = self.files[name]
        self.disc.seek(pos)
        raw = self.disc.read(size)
        if len(raw) != size:
            raise ValueError('Short archive read: ' + name)
        room_stage = name.split('/')[3] if name.startswith('/res/Stage/') and name.split('/')[-1].startswith('R') else None
        stage = room_stage or (self.stage if name.startswith('/res/Object/') else None)
        external, external_id = self.images(stage) if stage else ({}, None)
        # Files may be compressed one by one inside the archive (AlAnm.arc):
        # the game reads them expanded (JKRReadIdxResource), so do we. It knows
        # a model by its folder in the archive: two of CrvFence.arc have no
        # extension.
        models, blends = [], {}
        for file, data in rarc_files(yaz0(raw)):
            data = yaz0(data)
            if file.lower().endswith('.bls'):
                blends[file] = data
            elif data[:7] in (b'J3D2bmd', b'J3D2bdl'):
                models.append((file, data))
        partners = pairs([*blends, *(file for file, _ in models)]) if blends else {}
        return models, {file: blends[blend] for file, blend in partners.items()}, external, external_id, room_stage

    def lenders(self, data, models):
        """Every set of images the game can give an object model that has names
        without images: (label, images, their identity). They come from another
        model of its archive (mDoExt_setupShareTexture) or from the current
        stage's Stg_00 archive (mDoExt_setupStageTexture)."""
        for other, share in models:
            if share is data:
                continue
            try:
                images = share_images(data, share)
            except ValueError:
                images = None # This provider cannot be described; others may.
            if images is not None:
                yield 'share:' + other, images, images_key(images)
        wanted = {archive_key(n) for _, n in unresolved_names(data)}
        for stage_name in self.stages:
            names = wanted and self.lent(stage_name)
            if names and wanted <= names:
                yield 'stage:' + stage_name, *self.images(stage_name)

    def rows(self, name):
        """Converts archive `name`; one report row for each of its models."""
        models, blends, external, external_id, room_stage = self.models(name)
        rows = []
        for file, data in models:
            deformed = moved(blends[file], data) if file in blends else ()
            try:
                row = self.convert(data, external, external_id, room_stage, deformed)
            except RuntimeError as error:
                raise RuntimeError(f'{name}/{file}: {error}') from error
            if row['status'] == 'unsupported' and row['reason'].startswith('Named external texture') and name.startswith('/res/Object/'):
                # The game resolves the images when an actor creates the
                # model. Every possible provider gets its own bank; the
                # console's identity names the one the game really chose
                # (native/game_source.cpp).
                results = [(label, self.convert(data, images, images_id, room_stage, deformed)) for label, images, images_id in self.lenders(data, models)]
                done = [r for _, r in results if r['status'] != 'unsupported']
                if done:
                    row = dict(done[0], variants=[dict(provider=label, status=r['status'], reason=r.get('reason'), bank_key=r.get('bank_key'),
                                                       native_sha256=r.get('native_sha256'), expected=r.get('expected'),
                                                       **{name: r[name] for name in ('bytes', 'finished', 'refused') if name in r}) for label, r in results])
                elif results:
                    row = dict(row, variants=[dict(provider=label, status=r['status'], reason=r.get('reason')) for label, r in results])
            rows.append(dict(archive=name, model=file, **row))
        forget_models()
        return rows

    def inspect(self, inspector, banks, name, rows):
        """The banks that rows(name) made without an inspector, through inspect()."""
        models, _, external, _, _ = self.models(name)
        for (file, data), row in zip(models, rows, strict=True):
            forms = [(external, row)] if 'variants' not in row else \
                    [(images, form) for (_, images, _), form in zip(self.lenders(data, models), row['variants'], strict=True)]
            for images, form in forms:
                key = form.get('bank_key')
                if key and not form.get('finished') and key not in self.inspected:
                    try:
                        inspect(inspector, data, banks / (key + '.dna'), dependencies_for(data, images),
                                form['expected'], form['native_sha256'])
                    except (ValueError, OSError, subprocess.SubprocessError) as error:
                        print(f'Archive {name}, model {file}, bank {key}, provider {form.get("provider")}', file=sys.stderr, flush=True)
                        raise RejectedBank(key, f'{name}/{file}: {error}') from error
                    self.inspected.add(key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--archive', action='append', required=True, help='Exact disc path or all')
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--inventory', action='store_true', help='Inspect plans only, without compiling or publishing banks')
    parser.add_argument('--output', type=Path, help='Optional private .dna directory')
    parser.add_argument('--compact', action='store_true', help='Use LA8 for gray images and RGB565 for opaque images, including every mip')
    parser.add_argument('--etc-codec', type=Path, help='tex3ds source tree with rg_etc1 (zlib): store images as ETC1/ETC1A4 where the quality gate passes')
    parser.add_argument('--stage', help='Resolve object BTI resources against a named stage, e.g. F_SP103')
    parser.add_argument('--no-world-mips', action='store_true', help='Keep authored levels only (no GX-build generated world levels)')
    args = parser.parse_args()
    if args.report.resolve() == args.iso.resolve() or args.report.exists():
        parser.error('Use an unused report path')
    if args.inventory and args.output:
        parser.error('--inventory cannot publish output')
    if args.output:
        args.output.mkdir(parents=True, exist_ok=True)
    with args.iso.open('rb') as disc, TemporaryDirectory() as tmp:
        files = read_fst(disc)
        if args.stage and ('/' in args.stage or '/res/Stage/' + args.stage + '/STG_00.arc' not in files):
            parser.error('Unknown stage archive')
        decoder = inspector = etc = None
        if not args.inventory:
            decoder, inspector = tools(Path(tmp))
            if args.etc_codec:
                etc = Path(tmp) / 'etc-encoder'
                build_encoder(ROOT, args.etc_codec.resolve(), etc)
        archives = Archives(disc, decoder, inspector, args.output, etc=etc, compact=args.compact,
                            world_mips=not args.no_world_mips, stage=args.stage, inventory=args.inventory)
        names = archives.names() if args.archive == ['all'] else list(dict.fromkeys(args.archive))
        if not names or any(n not in files for n in names):
            parser.error('Archive not found on disc')
        rows = [row for name in names for row in archives.rows(name)]
    counts = dict(Counter(row['status'] for row in rows))
    extra = {}
    if args.output:
        # The 2D and effect side of the native folder: the screens' combiner
        # looks (looks.dnl, native/LOOK_BANK_FORMAT.md) and the disc images
        # the console does not pack (images.dni, native/IMAGE_BANK_FORMAT.md).
        import native_blo_looks
        import native_image_bank
        data, looks = native_blo_looks.build(args.iso)
        looks_path = args.output / native_blo_looks.OUTPUT_NAME
        if data:
            looks_path.write_bytes(data)
        elif looks_path.exists():
            looks_path.unlink()
        print('looks:', {k: looks[k] for k in ('materials', 'programs', 'builtin', 'converted', 'bytes')},
              'refused', len(looks['refused']))
        images = native_image_bank.build(args.iso, args.output)
        print('images:', {k: images[k] for k in ('keys', 'chunks', 'bytes')})
        extra = dict(looks=looks, images=images)
    with args.report.open('x') as stream:
        json.dump(dict(counts=counts, unique_sources=len({row['source_sha256'] for row in rows}), models=rows,
                       precision='normalized arithmetic and SDK sampler model',
                       gpu_executed=False, **extra), stream, indent=2)
    print(counts, 'unique sources', len({row['source_sha256'] for row in rows}))


if __name__ == '__main__':
    main()
