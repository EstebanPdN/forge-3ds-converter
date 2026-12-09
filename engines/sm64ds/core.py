"""Bounded ROM-to-SM64DS converter, independent from GUI and game code.

GUI/automation API
------------------
convert(rom, output, progress=None, cancel=None) -> dict
    rom:      the original European SM64DS ROM (.nds, ASMP rev0).
    output:   destination ending in .sm64ds (the game reads DEFAULT_NAME,
              sdmc:/3ds/sm64ds/data.sm64ds). Written to a sibling .part file,
              verified, then atomically replaced; an existing output survives
              errors and cancellation.
    progress: callable(phase: str, done: int, total: int), called often.
              overall_percent(phase, done, total) maps it to 0..100 using PHASES.
    cancel:   threading.Event; setting it raises Cancelled before commit.
    Returns {'path', 'bytes', 'sha256', 'format', 'version', 'files',
             'native_banks', 'bank_set_sha256', 'seconds'}.
    Raises ValueError (bad ROM, cook mismatch, output problems) or Cancelled.

Package format SM64DSP2 (all integers little endian)
----------------------------------------------------
0      header, 128 bytes: HEADER = magic 'SM64DSP2', u32 version 2,
       u32 companion file count, u64 companion payload bytes, schema id[16],
       metadata sha256 hex[64], u64 native section offset, u64 native section
       bytes, u32 native bank count, u32 reserved 0.
128    companion payload: the recipe members concatenated in manifest order
       (byte-identical to the former SM64DSP1 payload; no index, the game
       compiles the manifest).
N      native section at N = align512(128 + payload bytes), zero gap before it:
       NATIVE_HEADER (128 bytes) = magic 'SM64NAT1', u32 count, u32 record
       bytes (80), u32 alignment (512), u32 reserved 0, 8 zero bytes,
       bank-set sha256[32], sha256[32] of the record table, 32 zero bytes;
       then count NATIVE_RECORD (80 bytes) = path[32] NUL padded
       ('native/00222.nmd'), u64 absolute offset, u32 size, u32 crc32,
       sha256[32]; sorted by path; then the banks, each at the next 512-byte
       aligned offset with zero padding. The file ends at the last bank.
The bank-set sha256 is sha256 over sorted (basename + NUL + sha256(bank)).
"""
from __future__ import annotations
import base64
import hashlib
import importlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import time
import zlib

CHUNK = 65536
HEADER = struct.Struct('<8sIIQ16s64sQQII')
MAGIC = b'SM64DSP2'
VERSION = 2
LEGACY_MAGIC = b'SM64DSP1'
NATIVE_HEADER = struct.Struct('<8sIIII8x32s32s32x')
NATIVE_MAGIC = b'SM64NAT1'
NATIVE_RECORD = struct.Struct('<32sQII32s')
ALIGNMENT = 512
DEFAULT_NAME = 'data.sm64ds'
SCHEMA = '1f256505ddfbac65'
METADATA = '043895196e57eb8fef46fe80487dd570761f4f58db0b118da3fa350fb4125764'
# Progress phases in order, with their share of a whole conversion (percent).
PHASES = (('Checking ROM', 3), ('Creating .sm64ds', 5), ('Cooking native banks', 80),
          ('Writing native banks', 4), ('Verifying .sm64ds', 8))
assert HEADER.size == 128 and NATIVE_HEADER.size == 128 and NATIVE_RECORD.size == 80


class Cancelled(Exception):
    """The user cancelled before the output was committed."""


def overall_percent(phase, done, total):
    """Whole-conversion percent (0..100) for a progress callback triple."""
    start = 0
    for name, share in PHASES:
        if name == phase:
            return min(100, start + share * done // max(1, total))
        start += share
    return 0


def recipes():
    data = json.loads(zlib.decompress(Path(__file__).with_name('recipes.json.zlib').read_bytes()))
    if (data['schema_id'] != SCHEMA or data['metadata_sha256'] != METADATA or
            data['file_count'] != 2450 or data['total_bytes'] != 15686745):
        raise ValueError('Invalid bundled extraction recipes')
    return data


def bank_cook():
    """The native cooker: bundled beside this file in the converter backend
    (sm64ds/native, release cook; see bundle.py), else the repository tools
    (developer cook, needs the pinned checkouts)."""
    if __package__ and (Path(__file__).with_name('native') / 'bank_cook.py').is_file():
        return importlib.import_module(__package__ + '.native.bank_cook')
    root = str(Path(__file__).resolve().parents[2])
    if root not in sys.path:
        sys.path.insert(0, root)
    from tools.native_renderer import bank_cook as module
    return module


def align(value):
    return (value + ALIGNMENT - 1) // ALIGNMENT * ALIGNMENT


def native_offset(payload_bytes):
    return align(HEADER.size + payload_bytes)


def bank_set_sha256(banks):
    digest = hashlib.sha256()
    for name in sorted(banks):
        digest.update(name.encode('ascii') + b'\0' + hashlib.sha256(banks[name]).digest())
    return digest.hexdigest()


def pack_header(file_count, payload_bytes, schema, metadata, section_offset, section_bytes, bank_count):
    return HEADER.pack(MAGIC, VERSION, file_count, payload_bytes, schema.encode('ascii'),
                       metadata.encode('ascii'), section_offset, section_bytes, bank_count, 0)


def append_native(output, section_offset, banks, progress=None, check=None):
    """Write the native section of {basename: bytes} at section_offset; return its byte size."""
    progress = progress or (lambda phase, done, total: None)
    check = check or (lambda: None)
    names = sorted(banks)
    if not names or len(names) > 4096:
        raise ValueError('Invalid native bank count')
    at = align(section_offset + NATIVE_HEADER.size + len(names) * NATIVE_RECORD.size)
    records, places = [], []
    for name in names:
        path = ('native/' + name).encode('ascii')
        data = banks[name]
        if len(path) >= 32 or not data:
            raise ValueError(f'Invalid native bank {name}')
        records.append(NATIVE_RECORD.pack(path, at, len(data), zlib.crc32(data) & 0xffffffff,
                                          hashlib.sha256(data).digest()))
        places.append(at)
        at = align(at + len(data))
    end = places[-1] + len(banks[names[-1]])
    table = b''.join(records)
    output.seek(section_offset)
    output.write(NATIVE_HEADER.pack(NATIVE_MAGIC, len(names), NATIVE_RECORD.size, ALIGNMENT, 0,
                                    bytes.fromhex(bank_set_sha256(banks)), hashlib.sha256(table).digest()))
    output.write(table)
    total, done = end - section_offset, 0
    for name, place in zip(names, places):
        check()
        output.write(bytes(place - output.tell()))
        output.write(banks[name])
        done = output.tell() - section_offset
        progress('Writing native banks', done, total)
    return end - section_offset


def write_package(destination, members, banks, schema=SCHEMA, metadata=METADATA):
    """Write a package from in-memory companion members (list of bytes) and banks.

    Small/synthetic packages and tooling; convert() streams the ROM instead.
    """
    payload = sum(len(member) for member in members)
    section = native_offset(payload)
    with Path(destination).open('w+b') as output:
        output.write(bytes(HEADER.size))
        for member in members:
            output.write(member)
        output.write(bytes(section - output.tell()))
        size = append_native(output, section, banks)
        output.seek(0)
        output.write(pack_header(len(members), payload, schema, metadata, section, size, len(banks)))


def read_native_index(stream, file_size=None):
    """Parse and check header + native index. Returns (header fields dict, records list)."""
    stream.seek(0)
    raw = stream.read(HEADER.size)
    if len(raw) != HEADER.size:
        raise ValueError('Truncated .sm64ds header')
    if raw[:8] == LEGACY_MAGIC:
        raise ValueError('Old .sm64ds format (SM64DSP1); re-extract it with the current converter')
    magic, version, count, payload, schema, metadata, section, size, banks, reserved = HEADER.unpack(raw)
    if magic != MAGIC or version != VERSION or reserved or section != native_offset(payload):
        raise ValueError('Incompatible .sm64ds header')
    if file_size is not None and section + size != file_size:
        raise ValueError('Incorrect .sm64ds size')
    stream.seek(section)
    nat = stream.read(NATIVE_HEADER.size)
    if len(nat) != NATIVE_HEADER.size:
        raise ValueError('Truncated native section')
    n_magic, n_count, record_bytes, alignment, n_reserved, set_sha, table_sha = NATIVE_HEADER.unpack(nat)
    if (n_magic != NATIVE_MAGIC or n_count != banks or record_bytes != NATIVE_RECORD.size or
            alignment != ALIGNMENT or n_reserved or nat[24:32] != bytes(8) or nat[96:] != bytes(32)):
        raise ValueError('Invalid native section header')
    table = stream.read(n_count * NATIVE_RECORD.size)
    if len(table) != n_count * NATIVE_RECORD.size or hashlib.sha256(table).digest() != table_sha:
        raise ValueError('Damaged native index')
    records, at, previous = [], align(section + NATIVE_HEADER.size + len(table)), b''
    digest = hashlib.sha256()
    for i in range(n_count):
        path, offset, length, crc, sha = NATIVE_RECORD.unpack_from(table, i * NATIVE_RECORD.size)
        name = path.rstrip(b'\0')
        if (not name.startswith(b'native/') or b'\0' in name or name <= previous or
                offset != at or not length):
            raise ValueError('Invalid native index record')
        previous = name
        digest.update(name[7:] + b'\0' + sha)
        records.append(dict(path=name.decode('ascii'), offset=offset, size=length, crc32=crc, sha256=sha.hex()))
        at = align(offset + length)
    if records and records[-1]['offset'] + records[-1]['size'] != section + size:
        raise ValueError('Native section size mismatch')
    if digest.digest() != set_sha:
        raise ValueError('Native index does not match its bank-set id')
    return dict(file_count=count, payload_bytes=payload, schema_id=schema.decode('ascii'),
                metadata_sha256=metadata.decode('ascii'), native_offset=section, native_bytes=size,
                native_count=banks, bank_set_sha256=set_sha.hex()), records


def verify_package(path, members, expected_set=None, progress=None, check=None):
    """Read the whole package back: every companion member and bank, then the file sha256.

    members: manifest entries ({'size','crc32','sha256'}) in payload order.
    """
    progress = progress or (lambda phase, done, total: None)
    check = check or (lambda: None)
    path = Path(path)
    size = path.stat().st_size
    whole = hashlib.sha256()
    with path.open('rb') as stream:
        info, records = read_native_index(stream, size)
        if info['file_count'] != len(members) or info['payload_bytes'] != sum(m['size'] for m in members):
            raise ValueError('Companion layout mismatch')
        if expected_set is not None and info['bank_set_sha256'] != expected_set:
            raise ValueError('Native banks differ from the set this game build expects; re-convert with the current converter')
        stream.seek(0)
        done = 0

        def take(amount, zeros=False):
            nonlocal done
            crc, digest = 0, hashlib.sha256()
            while amount:
                check()
                block = stream.read(min(CHUNK, amount))
                if not block:
                    raise ValueError('Output verification found a truncated file')
                if zeros and block.count(0) != len(block):
                    raise ValueError('Non-zero padding in output')
                whole.update(block)
                crc = zlib.crc32(block, crc)
                digest.update(block)
                amount -= len(block)
                done += len(block)
                progress('Verifying .sm64ds', done, size)
            return crc & 0xffffffff, digest.hexdigest()

        take(HEADER.size)
        for entry in members:
            if take(entry['size']) != (entry['crc32'], entry['sha256']):
                raise ValueError('Output verification failed')
        take(info['native_offset'] - stream.tell(), zeros=True)
        take(NATIVE_HEADER.size + len(records) * NATIVE_RECORD.size)
        for record in records:
            take(record['offset'] - stream.tell(), zeros=True)
            if take(record['size']) != (record['crc32'], record['sha256']):
                raise ValueError('Native bank verification failed: ' + record['path'])
        if stream.read(1):
            raise ValueError('Unexpected bytes after output payload')
    return whole.hexdigest(), info, records


def convert(source, destination, progress=None, cancel=None, *, work=None):
    """Validate ROM, write sibling temporary, cook and verify all output, then atomic replace.

    Existing output is retained on cancellation or errors. The caller must ask
    before replacing an existing output. The input must never be the output.
    work: optional directory that keeps the cook's intermediate files (reports).
    Without it the cook uses a temporary directory, removed afterwards: next to
    the output in a release (bundled) cook, below the repository's build/ in a
    developer cook (its modules only write there).
    """
    started = time.monotonic()
    source, destination = Path(source), Path(destination)
    progress = progress or (lambda phase, done, total: None)
    cancel = cancel or threading.Event()
    def check():
        if cancel.is_set():
            raise Cancelled('Conversion cancelled')
    check()
    if source.resolve() == destination.resolve() or (destination.exists() and os.path.samefile(source, destination)):
        raise ValueError('The output must be different from the ROM')
    if source.suffix.lower() != '.nds':
        raise ValueError('Choose a Nintendo DS ROM (.nds)')
    if destination.suffix.lower() != '.sm64ds':
        raise ValueError('The output must end in .sm64ds')
    manifest = recipes()
    cooker = bank_cook()
    temporary = None
    with source.open('rb') as rom:
        size = os.fstat(rom.fileno()).st_size
        if size != manifest['rom']['bytes']:
            raise ValueError('Unsupported ROM size. Use the original European SM64DS ROM (ASMP, revision 0).')
        digest, sha256, crc = hashlib.sha1(), hashlib.sha256(), 0
        done = 0
        while True:
            check()
            block = rom.read(CHUNK)
            if not block:
                break
            digest.update(block)
            sha256.update(block)
            crc = zlib.crc32(block, crc)
            done += len(block)
            progress('Checking ROM', done, size)
        if (digest.hexdigest() != manifest['rom']['sha1'] or
                sha256.hexdigest() != manifest['rom']['sha256'] or
                f'{crc & 0xffffffff:08x}' != manifest['rom']['crc32']):
            raise ValueError('Unsupported or damaged ROM. Use the original European SM64DS ROM (ASMP, revision 0).')
        check()
        descriptor, name = tempfile.mkstemp(prefix='.' + destination.name + '.', suffix='.part', dir=destination.parent)
        temporary = Path(name)
        try:
            with os.fdopen(descriptor, 'w+b') as output:
                output.write(bytes(HEADER.size))
                done = 0
                for entry in manifest['files']:
                    check()
                    generated = base64.b64decode(entry['generated'], validate=True) if 'generated' in entry else None
                    if generated is None:
                        rom.seek(entry['offset'])
                    remaining, offset, crc = entry['size'], 0, 0
                    file_digest = hashlib.sha256()
                    while remaining:
                        check()
                        block = generated[offset:offset + min(CHUNK, remaining)] if generated is not None else rom.read(min(CHUNK, remaining))
                        if not block:
                            raise ValueError('ROM became truncated while reading')
                        output.write(block)
                        crc = zlib.crc32(block, crc)
                        file_digest.update(block)
                        remaining -= len(block)
                        offset += len(block)
                        done += len(block)
                        progress('Creating .sm64ds', done, manifest['total_bytes'])
                    if crc & 0xffffffff != entry['crc32'] or file_digest.hexdigest() != entry['sha256']:
                        raise ValueError('ROM changed or output recipe mismatch: ' + entry['path'])
                output.flush()
                if cooker.RELEASE:
                    scratch_parent = destination.parent
                else:  # developer cook tools only write below the repository's ignored build/
                    scratch_parent = cooker.ROOT / 'build'
                    scratch_parent.mkdir(exist_ok=True)
                with tempfile.TemporaryDirectory(prefix='.sm64ds-cook-', dir=scratch_parent,
                                                 ignore_cleanup_errors=True) as scratch:
                    try:
                        banks = cooker.cook(source, temporary, HEADER.size, manifest['files'],
                                            Path(work) if work is not None else Path(scratch),
                                            lambda d, t: progress('Cooking native banks', d, t), cancel)
                    except cooker.CookCancelled as error:
                        raise Cancelled(str(error)) from None
                check()
                section = native_offset(manifest['total_bytes'])
                output.seek(HEADER.size + manifest['total_bytes'])
                output.write(bytes(section - output.tell()))
                section_bytes = append_native(output, section, banks, progress, check)
                bank_count = len(banks)
                del banks
                output.seek(0)
                output.write(pack_header(manifest['file_count'], manifest['total_bytes'], SCHEMA, METADATA,
                                         section, section_bytes, bank_count))
                output.flush()
                os.fsync(output.fileno())
            file_sha, info, _ = verify_package(temporary, manifest['files'], cooker.BANK_SET_SHA256, progress, check)
            check()
            os.replace(temporary, destination)
            temporary = None
            # Directory sync is best effort on filesystems that do not support it.
            # macOS native GUI can stall opening an SD/save-picker directory after
            # commit. File fsync+atomic replacement are already complete here.
            if os.name == 'posix' and sys.platform != 'darwin':
                try:
                    directory = os.open(destination.parent, os.O_RDONLY)
                    try:
                        os.fsync(directory)
                    finally:
                        os.close(directory)
                except OSError:
                    pass
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    return {'path': str(destination), 'bytes': info['native_offset'] + info['native_bytes'], 'sha256': file_sha,
            'format': MAGIC.decode('ascii'), 'version': VERSION, 'files': manifest['file_count'],
            'native_banks': info['native_count'], 'bank_set_sha256': info['bank_set_sha256'],
            'seconds': round(time.monotonic() - started, 1)}


def main(argv=None):
    """Command line; progress on stderr, the convert() result as JSON on stdout."""
    import argparse
    parser = argparse.ArgumentParser(description='Convert the European SM64DS ROM into one ' + DEFAULT_NAME)
    parser.add_argument('--rom', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error('refusing to replace an existing output; choose a new filename')
    def report(phase, done, total, last=[None, -1]):
        percent = overall_percent(phase, done, total)
        if (phase, percent) != tuple(last):
            last[:] = [phase, percent]
            print(f'{percent:3d}% {phase}', file=sys.stderr, flush=True)
    try:
        print(json.dumps(convert(args.rom, args.output, report), indent=2))
    except (OSError, ValueError, Cancelled) as error:
        parser.exit(1, f'Conversion failed: {error}\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
