"""What the conversion takes of this computer: how many processes at a time, by its
processors and by the memory that is free, and what the person reads about it. All
memory figures are MiB, excluding swap."""
import os
from pathlib import Path
import sys

MIB = 1 << 20
WORKER = 256   # what a process that converts models takes at the most, with some to spare
RESERVE = 512  # stays free for the rest of the computer
MODES = 'automatic', 'low', 'balanced', 'fast'
LOW = ('This computer ran out of memory. Close other applications and start the conversion again with the same disc: '
       'it goes on from where it was.')


def lean():
    """The processes that begin after this give back what they no longer use. A system keeps the
    large blocks that a program frees, in case it asks again: 130 MiB of each one for nothing.
    Windows gives them back by itself."""
    keep_little = {'darwin': dict(MallocSpaceEfficient='1', MallocLargeCache='0'),
                   'linux': dict(MALLOC_ARENA_MAX='1', MALLOC_MMAP_THRESHOLD_='131072', MALLOC_TRIM_THRESHOLD_='131072')}
    for name, value in keep_little.get(sys.platform, {}).items():
        os.environ.setdefault(name, value)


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


class Budget:
    """How many processes may be at work, now. mode: 'low', one at a time; 'balanced', half of
    the processors; 'fast', all of them but one; 'automatic', two thirds, so that the computer
    can be used meanwhile. In every one of them as many as the free memory has room for, and
    always one: with little memory the conversion is slower, it does not stop."""

    def __init__(self, mode, cpus, most=None):
        if mode not in MODES:
            raise ValueError(f'unknown memory mode {mode}')
        self.mode = mode
        self.most = 1 if mode == 'low' else max(1, {'balanced': cpus // 2, 'fast': cpus - 1, 'automatic': cpus * 2 // 3}[mode])
        self.most = min(self.most, {'balanced': 4, 'fast': 16, 'automatic': 8}.get(mode, 1), most or 16)

        self.now, self.free = 1, None

    @property
    def threads(self):
        return max(1, min(self.now, self.most))

    def room(self):
        """MiB that the writer may hold of the file."""
        return {'low': 32, 'fast': 192}.get(self.mode, 96) if self.free is None or self.free > 1024 else 32

    def look(self, busy=0, free=None):
        """How many there may be with `busy` of them at work, whose memory is no longer free."""
        self.free = available_memory() if free is None else free
        # Where it cannot be known, one more than the least.
        self.now = min(self.most, 2) if self.free is None else max(1, min(self.most, max(0, self.free - RESERVE) // WORKER + (busy if self.free >= RESERVE else 0)))
        return self.now

    def fewer(self):
        """A process ended because there was no memory for it: one less from here on. False: there was only one."""
        if self.most == 1:
            return False
        self.most = max(1, min(self.most, self.now) - 1)
        self.now = min(self.now, self.most)
        return True

    @property
    def short(self):
        """Whether it is the memory that holds the conversion back."""
        return self.mode != 'low' and self.now < self.most

    def notice(self):
        """What the person reads while that is so, or None."""
        if self.mode == 'low':
            return 'Low memory mode: one part at a time. Conversion may take longer.'
        if not self.short:
            return None
        if self.free is None:
            return 'Free RAM is unknown. Using fewer workers may take longer.'
        free = f'{self.free / 1024:.1f} GB' if self.free >= 1024 else f'{self.free} MB'
        if self.now == 1:
            return f'Low memory ({free} free): converting one part at a time. This may take longer. Close other apps to free RAM.'
        return f'Not much free memory ({free}): converting {self.now} parts at a time instead of {self.most}. Closing other apps makes it faster.'
