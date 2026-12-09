<h1 align="center">Forge 3DS Converter</h1>

<p align="center">Prepare your own game data for my Nintendo 3DS ports on Windows, macOS and Linux.</p>

<p align="center">
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest">Download</a> ·
  <a href="#supported-games">Supported games</a> ·
  <a href="#using-the-converter">Installation</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/issues">Bug reports</a>
</p>

<p align="center">
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest"><img src="https://img.shields.io/github/v/release/EstebanPdN/forge-3ds-converter" alt="Latest release"></a>
</p>

<p align="center">
  <img src="docs/images/converter.webp" width="530" alt="Forge 3DS Converter game picker showing DuskLight, Worms 3D, Mario Kart 64 and Super Mario 64 DS">
</p>

Choose a game, drop in your own disc image or cartridge dump, and the app writes the converted file beside it. Conversion runs offline.

## Supported games

| Port | Accepted input | Output | SD card folder |
| --- | --- | --- | --- |
| DuskLight | Twilight Princess for GameCube, USA or PAL revision 0 (`GZ2E01` or `GZ2P01`), ISO or RVZ | `zelda.twilight` and `zelda.lod` | `/3ds/DuskLight/` |
| Worms 3D | European GameCube disc, revision 0 (`GWMP8P`), ISO or RVZ | `assets.worms` | `/3ds/worms3ds/` |
| Mario Kart 64 | Original USA ROM, Z64, N64 or V64 | `mk64.o2r` | `/3ds/MK64/`, alongside the required `mk64.z64` |
| Super Mario 64 3DS | European Super Mario 64 DS ROM, ASMP revision 0 | `data.sm64ds` | `/3ds/sm64ds/` |

Check your port's installation guide for the files its particular build needs.

For DuskLight, `zelda.lod` holds simpler versions of the game's models for when they are far away, which makes the game faster. Copy it next to `zelda.twilight`. The game still runs without it, drawing every model at full detail. If it cannot be made, the converter says so and still finishes `zelda.twilight`.

## Using the converter

1. Download and extract the whole archive for your computer. Mac builds are separate for Apple silicon and Intel. Windows and Linux builds are for x64.
2. Open Forge 3DS Converter, select your game and drop the input file onto the window. The file picker works too.
3. When you see **Game data verified**, click **Show in folder** and copy the output to your SD card. If an output with that name already exists, move it first.

For GameCube discs, the app recognizes RVZ by its contents, even when the filename ends in `.iso`. Allow about 1.4 GiB of temporary space for the expanded disc plus space for the output. The temporary ISO is removed after conversion.

## Updates

Each time it opens, the converter asks GitHub for the latest release. If there is a newer one, it shows the release notes with **Update** and **Not now**. **Update** downloads the archive for your computer, checks it against `Converter-SHA256SUMS.txt` from the same release, then closes, swaps the app for the new one and reopens it. On macOS it replaces the `.app` bundle, elsewhere the extracted folder, so the app's folder must be writable. If anything fails, the current version stays and the reason is shown. Offline, the check is skipped silently.

## Building on macOS

Install Node.js 22.12 or later, Python 3.12 or later, Xcode Command Line Tools and the WebAssembly toolchain (`brew install llvm lld wasi-libc wasi-runtimes`). From the repository root, run:

```sh
npm ci
python3 -m unittest discover
npm test
npm run build -- mac-arm64
```

Also available: `mac-intel`, `windows-x64` and `linux-x64`. Omit the target to build all four. Packages are written to `Build/`. The build uses the public v1.2 packages for the existing portable runtimes, cartridge engines and packaged artwork. It verifies those downloads and the platform-specific RVZ decoder against the hashes in `dependencies.json`.

## Model detail levels

`zelda.lod` is made by the DuskLight developer tool (`Tools/3ds/model_lod_build.cpp` and the runtime readers it uses), vendored byte-identical in `model_lod/dusklight/` with its origin in `model_lod/SOURCES.txt`. `model_lod/build_wasm.py` compiles it once to WebAssembly, and the app runs it on its own Electron binary with Node's WASI, so the same binary serves all four targets. The build reproduces the developer's Apple silicon build exactly: contracted multiply-adds are fused, and the joint angles' cosines and sines come from Apple's libm (`model_lod/apple_arm64_sincos.bin`, made by `make_apple_sincos.cpp`). After building, the runtime's store reader checks the file before it is published.

The built `.wasm` hashes are pinned in `model_lod/pins.json`. If a toolchain update changes them, build with `python3 model_lod/build_wasm.py --unpinned`, then confirm that its `zelda.lod` matches the output of `python3 -I Tools/3ds/model_lod.py --disc zelda.twilight --out <new folder>` from DuskLight byte for byte before you update the pins.

RVZ conversion uses [nodtool v1.4.4](https://github.com/encounter/nod/releases/tag/v1.4.4). Its license notices are in `third_party/nodtool/` and in each desktop package. Credits for the cartridge engines are included with the bundled backends.

## Development

This project was developed with the help of [OpenAI Codex](https://openai.com/codex/) and [Claude Code](https://claude.com/product/claude-code). Learn more about the development process [here](AI_DEVELOPMENT.md).
