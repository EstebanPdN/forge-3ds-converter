"""Desktop conversion budget. All memory figures are MiB, excluding swap."""
import os
from pathlib import Path
import sys

MIB = 1 << 20
LOW = 'Low available memory. Close other applications and restart the conversion to resume.'


def linux_available(proc=Path('/proc'), root=Path('/sys/fs/cgroup')):
    available = None
    try:
        for line in (proc / 'meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                available = int(line.split()[1]) // 1024
                break
    except (OSError, ValueError, IndexError):
        pass
    # A cgroup can be much smaller than the host. Include limits on parent slices.
    try:
        group = next(line[3:] for line in (proc / 'self/cgroup').read_text().splitlines() if line.startswith('0::'))
        directory = root / group.lstrip('/') if '..' not in Path(group).parts else root
    except (OSError, StopIteration):
        directory = root
    while True:
        try:
            limits = [(directory / name).read_text().strip() for name in ('memory.high', 'memory.max')
                      if (directory / name).is_file()]
            if finite := [int(n) for n in limits if n != 'max']:
                current = int((directory / 'memory.current').read_text())
                # Disk cache counts toward memory.current, but cold file pages can be reclaimed.
                cold = 0
                if (directory / 'memory.stat').is_file():
                    stats = dict(line.split() for line in (directory / 'memory.stat').read_text().splitlines())
                    cold = max(0, int(stats.get('inactive_file', 0)) - int(stats.get('shmem', 0)))
                free = max(0, min(finite) - current + min(current, cold)) // MIB
                available = free if available is None else min(free, available)
        except (OSError, ValueError):
            pass
        if directory == root:
            return available
        directory = directory.parent


def available_memory():
    if sys.platform.startswith('linux'):
        return linux_available()
    if sys.platform == 'win32':
        import ctypes
        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(status):
            return status[2] // MIB  # ullAvailPhys
    if sys.platform == 'darwin':
        # os_proc_available_memory can return zero on desktops. Use free
        # pages and reclaimable file cache as an estimate on macOS.
        import re
        import subprocess
        try:
            stats = subprocess.check_output(['/usr/bin/vm_stat'], text=True, timeout=2)
            # Under Rosetta the interpreter can see 4 KiB pages while
            # vm_stat reports the host's counters in 16 KiB pages.
            match = re.search(r'page size of (\d+) bytes', stats)
            if not match:
                return None
            pages = {line.split(':')[0]: int(line.split(':')[1].strip(' .'))
                     for line in stats.splitlines()[1:] if ':' in line and line.split(':')[0] in ('Pages free', 'File-backed pages')}
            return (pages['Pages free'] + pages['File-backed pages']) * int(match[1]) // MIB
        except (OSError, subprocess.SubprocessError, KeyError, ValueError):
            return None
    return None


def workers(requested, cpus, available, linux):
    # Reserve a core on small machines, and more on larger ones. Allow for
    # the desktop, Python parent and sudden peaks in native child processes.
    ceiling = min(requested, max(1, cpus * 2 // 3), 4 if linux else 6)
    if available is None:
        return 1
    if available < 1536:
        raise RuntimeError(LOW)
    return max(1, min(ceiling, (available - 1024) // 768))
