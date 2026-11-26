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
| DuskLight | Twilight Princess for GameCube, USA or PAL revision 0 (`GZ2E01` or `GZ2P01`), ISO or RVZ | `zelda.twilight` | `/3ds/DuskLight/` |
| Worms 3D | European GameCube disc, revision 0 (`GWMP8P`), ISO or RVZ | `assets.worms` | `/3ds/worms3ds/` |
| Mario Kart 64 | Original USA ROM, Z64, N64 or V64 | `mk64.o2r` | `/3ds/MK64/`, alongside the required `mk64.z64` |
| Super Mario 64 DS | European NDS ROM, ASMP revision 0 | `mario.sm64ds` | `/3ds/sm64ds/` for builds that use this file |

Check your port's installation guide for the files its particular build needs.

## Using the converter

1. Download and extract the whole archive for your computer. Mac builds are separate for Apple silicon and Intel. Windows and Linux builds are for x64.
2. Open Forge 3DS Converter, select your game and drop the input file onto the window. The file picker works too.
3. When you see **Game data verified**, click **Show in folder** and copy the output to your SD card. If an output with that name already exists, move it first.

For GameCube discs, the app recognizes RVZ by its contents, even when the filename ends in `.iso`. Allow about 1.4 GiB of temporary space for the expanded disc plus space for the output. The temporary ISO is removed after conversion.

## Building on macOS

Install Node.js 22.12 or later, Python 3.12 or later and Xcode Command Line Tools. From the repository root, run:

```sh
npm ci
python3 -m unittest discover
npm run build -- mac-arm64
```

Also available: `mac-intel`, `windows-x64` and `linux-x64`. Omit the target to build all four. Packages are written to `Build/`. The build uses the public v1.2 packages for the existing portable runtimes, cartridge engines and packaged artwork. It verifies those downloads and the platform-specific RVZ decoder against the hashes in `dependencies.json`.

RVZ conversion uses [nodtool v1.4.4](https://github.com/encounter/nod/releases/tag/v1.4.4). Its license notices are in `third_party/nodtool/` and in each desktop package. Credits for the cartridge engines are included with the bundled backends.

## Development

This project was developed with the help of [OpenAI Codex](https://openai.com/codex/). Learn more about the development process [here](AI_DEVELOPMENT.md).
