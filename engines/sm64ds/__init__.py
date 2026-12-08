"""SM64DS data.sm64ds converter backend (assembled by tools/sm64ds_packer/bundle.py).

    from sm64ds import core
    core.convert(rom, output, progress, cancel)   # see core.py

Stdlib-only Python 3.13+. The native bank cook runs as a release cook
(sm64ds/native); ROM/NARC reading is the bundled stdlib-only native/ndsrom.py.
"""
