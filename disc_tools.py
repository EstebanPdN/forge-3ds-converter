"""What the packers share: progress events, a bounded reader of GameCube discs and publication of the output."""
import json
import os
import stat
import struct
import sys

CHUNK = 1024 * 1024
JSON_MODE = '--progress-json' in sys.argv


def emit(event, phase, completed=0, total=0, message='', **extra):
    obj = dict(event=event, phase=phase, completed=int(completed), total=int(total),
               message=message[:512], **extra)
    print(json.dumps(obj, ensure_ascii=True) if JSON_MODE else
          f'{event}: {phase} {completed}/{total} {message}', flush=True)


def require(test, message):
    if not test:
        raise ValueError(message)


def extent(limit, offset, size):
    return 0 <= offset <= limit and 0 <= size <= limit - offset


def exact(f, offset, size):
    f.seek(offset)
    data = f.read(size)
    require(len(data) == size, 'Truncated input')
    return data


def identity(f):
    s = os.fstat(f.fileno())
    require(stat.S_ISREG(s.st_mode), 'Input must be a regular file')
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def disc_layout(read, length, disc_ids, region_error):
    """Read the bounded GameCube filesystem and the extent of its executable."""
    require(0x440 <= length <= 0x7fffffff, 'Unsupported logical disc size')
    hdr = read(0, 0x440)
    require(hdr[:8] in disc_ids and
            hdr[0x18:0x20] == b'\0\0\0\0\xc2\x33\x9f\x3d',
            region_error)
    dol, fst, fs = struct.unpack_from('>III', hdr, 0x420)
    require(dol >= 0x440 and fst >= 0x440 and 12 <= fs <= 4 * CHUNK and
            extent(length, dol, 256) and extent(length, fst, fs), 'Invalid DOL/FST bounds')
    ranges = [(0, 0x440), (dol, 256), (fst, fs)]
    exe = read(dol, 256)
    dol_size = 256
    for i in range(18):
        off = struct.unpack_from('>I', exe, i * 4)[0]
        size = struct.unpack_from('>I', exe, 0x90 + i * 4)[0]
        if size:
            require(off >= 256 and extent(length, dol + off, size), 'Invalid DOL section')
            ranges.append((dol + off, size))
            dol_size = max(dol_size, off + size)
    data = read(fst, fs)
    root, parent, count = struct.unpack_from('>III', data)
    require(root == 0x01000000 and parent == 0 and 1 <= count <= 65536 and count <= fs // 12,
            'Invalid FST root/count')
    strings = count * 12
    stack = [(0, count, b'', set())]
    files = []
    for i in range(1, count):
        while len(stack) > 1 and i == stack[-1][1]:
            stack.pop()
        typname, off, size = struct.unpack_from('>III', data, i * 12)
        typ, name = typname >> 24, typname & 0xffffff
        require(typ <= 1 and strings + name < fs, 'Invalid FST type/name')
        start = strings + name
        end = data.find(b'\0', start, min(fs, start + 256))
        require(end > start, 'Unterminated/empty FST name')
        base = data[start:end]
        require(base not in (b'.', b'..') and all(c >= 32 and c != 127 and c not in (47, 92) for c in base),
                'Unsafe FST basename')
        folded = base.lower()
        require(folded not in stack[-1][3], 'Ambiguous case-insensitive FST sibling')
        stack[-1][3].add(folded)
        path = stack[-1][2] + b'/' + base
        require(len(path) <= 1023, 'FST path exceeds native limit')
        if typ:
            require(off == stack[-1][0] and i < size <= stack[-1][1] and len(stack) < 64,
                    'Invalid FST nesting')
            stack.append((i, size, path, set()))
        else:
            require(extent(length, off, size), 'Invalid FST file extent')
            files.append((i, path, off, size))
            if size:
                ranges.append((off, size))
    merged = []
    for off, size in sorted(ranges):
        if merged and off <= merged[-1][0] + merged[-1][1]:
            lo, old = merged[-1]
            merged[-1] = (lo, max(lo + old, off + size) - lo)
        else:
            merged.append((off, size))
    require(merged, 'The disc has no files')
    return merged, files, (dol, dol_size)


def publish(staging, output):
    """Atomic no-replace publication, including Mac destinations without hard links."""
    if sys.platform == 'darwin':
        import ctypes
        libc = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
        rename = libc.renamex_np
        rename.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        rename.restype = ctypes.c_int
        # RENAME_EXCL, from the installed macOS SDK sys/stdio.h.
        if rename(os.fsencode(staging), os.fsencode(output), 0x00000004):
            code = ctypes.get_errno()
            raise OSError(code, os.strerror(code))
    elif os.name == 'nt':
        # Windows rename fails atomically if another converter won the race.
        os.rename(staging, output)
    elif sys.platform.startswith('linux'):
        # FAT/exFAT destinations do not support hard links.
        import ctypes
        rename = getattr(ctypes.CDLL(None, use_errno=True), 'renameat2', None)
        if rename:
            if rename(-100, os.fsencode(staging), -100, os.fsencode(output), 1) == 0:
                return
            import errno
            code = ctypes.get_errno()
            if code not in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
                raise OSError(code, os.strerror(code))
        os.link(staging, output)
        os.unlink(staging)
    else:
        os.link(staging, output)
        os.unlink(staging)
