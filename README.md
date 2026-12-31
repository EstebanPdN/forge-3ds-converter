<h1 align="center">Forge 3DS Converter</h1>

<p align="center">
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases"><img src="https://img.shields.io/github/v/release/EstebanPdN/forge-3ds-converter?include_prereleases&amp;sort=date&amp;display_name=tag&amp;label=release&amp;color=207451" alt="Newest release including prereleases" height="22"></a>
  <a href="https://estebanpdn.github.io/forge-converter.html#download"><img src="https://img.shields.io/badge/dynamic/xml?url=https%3A%2F%2Festebanpdn.github.io%2Fforge-converter.html&amp;query=%2F%2Fsection%5B%40id%3D%27download%27%5D%2F%2Fa%5Bcontains%28%40href%2C%27releases%2Flatest%2Fdownload%2F%27%29%5D%2F%2Fstrong&amp;label=platform&amp;color=466982" alt="Desktop packages" height="22"></a>
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases"><img src="https://img.shields.io/github/downloads/EstebanPdN/forge-3ds-converter/total?label=downloads&amp;color=29698A" alt="Downloads of all GitHub release assets, including checksums and QR codes" height="22"></a>
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/EstebanPdN/forge-3ds-converter/tests.yml?branch=main&amp;label=tests" alt="Status of tests" height="22"></a>
  <a href="https://github.com/EstebanPdN/forge-3ds-converter"><img src="https://img.shields.io/github/stars/EstebanPdN/forge-3ds-converter?style=flat&amp;color=a56c19&amp;label=stars" alt="GitHub stars" height="22"></a>
</p>

<p align="center">
  <img src="docs/images/converter.webp" width="530" alt="Forge 3DS Converter game picker showing Twilight Princess 3D, Worms 3D, Mario Kart 64 and Super Mario 64 DS">
</p>

<p align="center">
  <strong>Prepare your own game data for my Nintendo 3DS ports on Windows, macOS and Linux.</strong>
</p>

<p align="center">
  <a href="#using-the-converter">Download</a> ·
  <a href="https://estebanpdn.github.io/forge-converter.html#online">Convert online</a> ·
  <a href="#supported-games">Supported games</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/issues">Bug reports</a>
</p>

<p align="center">
  <a href="https://estebanpdn.github.io/"><img src="https://raw.githubusercontent.com/EstebanPdN/CitroGX/1954162cdf331aaa0b5793b4b95fcc43497b8c1d/docs/images/website.svg" alt="Website" width="142" height="46"></a>
  <a href="https://estebanpdn.github.io/discord"><img src="https://raw.githubusercontent.com/EstebanPdN/CitroGX/1954162cdf331aaa0b5793b4b95fcc43497b8c1d/docs/images/discord-official.svg" alt="Join Discord" width="166" height="46"></a>
  <a href="https://www.youtube.com/@EstebansForge"><img src="https://raw.githubusercontent.com/EstebanPdN/CitroGX/1954162cdf331aaa0b5793b4b95fcc43497b8c1d/docs/images/youtube.svg" alt="YouTube" width="142" height="46"></a>
  <a href="https://www.patreon.com/c/EstebanPdN"><img src="https://raw.githubusercontent.com/EstebanPdN/CitroGX/1954162cdf331aaa0b5793b4b95fcc43497b8c1d/docs/images/patreon.svg" alt="Support on Patreon" width="216" height="46"></a>
</p>

Choose a game, drop in your own disc image or cartridge dump, and the app writes the converted file beside it. The app works offline. You can also [convert in your browser](https://estebanpdn.github.io/forge-converter.html#online). Your game stays on your device.

## Supported games

| Port | Accepted input | Output | SD card folder |
| --- | --- | --- | --- |
| Twilight Princess 3D | Twilight Princess for GameCube, revision 0: USA (`GZ2E01`) or Europe (`GZ2P01`), ISO or RVZ | `data.twilight` | `/3ds/zeldatp/` |
| Worms 3D | European GameCube disc, revision 0 (`GWMP8P`), ISO or RVZ | `assets.worms` | `/3ds/worms3ds/` |
| Mario Kart 64 | Original USA ROM, Z64, N64 or V64 | `mk64.o2r` | `/3ds/MK64/`, alongside the required `mk64.z64` |
| Super Mario 64 3DS | European Super Mario 64 DS ROM, ASMP revision 0 | `data.sm64ds` | `/3ds/sm64ds/` |
| The Wind Waker | GameCube revision 0, USA (`GZLE01`) or Europe (`GZLP01`), ISO or RVZ | `data.waker` | `/3ds/WindWaker/` |

Check your port's installation guide for the files its particular build needs.

**The Minish Cap needs no conversion.** Copy your original USA or European `.gba` ROM to `/3ds/The Minish Cap 3DS/`. Any filename works.

**Twilight Princess and The Wind Waker support GameCube discs only.** Use revision 0 from the USA or Europe.

For The Wind Waker, use a build that supports your disc region. [Beta-02](https://github.com/EstebanPdN/wind-waker-3d/releases/tag/beta-02) supports both regions in one CIA. Allow 1.6 GB of free space for the output, plus 1.4 GiB for an RVZ. The converter does not include the port or the game.

### Memory and phones

The app checks available RAM automatically. When memory is tight it processes fewer files in parallel and tells you why conversion may take longer.

Browsers can report a rough memory estimate or none at all. The page starts with one worker on phones and tablets. Use a regular window, keep the tab in front, and save the result before leaving. Closing the tab stops the conversion. For large discs or a device that keeps closing the tab, use the desktop app.

### Twilight Princess 3D

`data.twilight` is the one data file of Twilight Princess 3D v1.0, the new name of DuskLight. It holds the game with its models, pictures and materials already prepared for the 3DS. The files of the betas do not work with v1.0, and `data.twilight` does not work with the betas.

**Still on a DuskLight beta (01 to 03)?** Make `zelda.twilight` and `zelda.lod` with [converter v1.6](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.6), the last version with that port, and choose **Not now** when it offers this one.

**Save data.** The button **Convert your save data** makes a save of a DuskLight beta, or a GCI file, work with v1.0 and either disc. Put your SD card in the computer and choose `3ds/DuskLight/saves/native-card0.bin`: the new save goes straight to `/3ds/zeldatp/`. With a file from anywhere else you get a folder to copy there. Damaged quest logs are repaired when possible. The file you choose is never changed, and a save that is already there is kept with `old_` before its name.

**Your disc decides the languages.** The European disc (`GZ2P01`) has five, English, German, French, Spanish and Italian, and the game follows the language of your console. The USA disc (`GZ2E01`) is in English only.

Allow 5 GB of free space, plus 1.4 GiB for an RVZ. Version 2.4 adjusts the work to the memory available. Conversion can take longer on a busy computer. If memory runs low, close other applications before resuming. During model conversion, choose **Stop and resume later** to pause. Choose the same disc image to continue from the last verified steps. It works on Windows 10 (1903) or later, macOS 14 or later, on Apple silicon and Intel, and Linux with glibc 2.28 or later.

## Using the converter

<p align="center">
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest/download/Forge-3DS-Converter-windows-x64.zip">Windows x64</a> ·
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest/download/Forge-3DS-Converter-mac-arm64.zip">Mac · Apple silicon</a> ·
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest/download/Forge-3DS-Converter-mac-intel.zip">Mac · Intel</a> ·
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest/download/Forge-3DS-Converter-linux-x64.tar.gz">Linux x64</a>
</p>

<p align="center">
  <a href="https://github.com/EstebanPdN/forge-3ds-converter/releases/latest">Release notes and checksums</a>
</p>

1. Download and extract the whole archive for your computer. Mac builds are separate for Apple silicon and Intel. Windows and Linux builds are for x64.
2. Open Forge 3DS Converter, select your game and drop the input file onto the window. The file picker works too.
3. When you see **Game data verified**, click **Show in folder** and copy the output to your SD card. If an output with that name already exists, move it first.

For GameCube discs, the app recognizes RVZ by its contents, even when the filename ends in `.iso`. Allow about 1.4 GiB of temporary space for the expanded disc plus space for the output. The temporary ISO is removed after conversion.

## Troubleshooting Twilight Princess 3D

If conversion stops, click **Show conversion.log** when available. After a restart you can also look here.

- Linux — `~/.config/Forge 3DS Converter/zeldatp/conversion.log` (or under `$XDG_CONFIG_HOME`)
- Windows — `%APPDATA%\Forge 3DS Converter\zeldatp\conversion.log`
- macOS — `~/Library/Application Support/Forge 3DS Converter/zeldatp/conversion.log`

Save a copy before trying again. The next attempt keeps one previous log in `conversion.previous.log`. Successful conversion clears the work folder. Review the log for personal paths before attaching it to a [bug report](https://github.com/EstebanPdN/forge-3ds-converter/issues). Include your operating system, converter version, RAM, disc region, image format and the last percentage you saw. Please keep game files private.

## Updates

Each time it opens, the converter asks GitHub for the latest release. If there is a newer one, it shows the release notes with **Update** and **Not now**. **Update** downloads the archive for your computer, checks it against `Converter-SHA256SUMS.txt` from the same release, then closes, swaps the app for the new one and reopens it. On macOS it replaces the `.app` bundle, elsewhere the extracted folder, so the app's folder must be writable. If anything fails, the current version stays and the reason is shown. Offline, the check is skipped silently.

## Building on macOS

Install Node.js 22.12 or later, Python 3.12 or later and Xcode Command Line Tools. From the repository root, run:

```sh
npm ci
python3 -m unittest discover
npm test
npm run build -- mac-arm64
```

Also available: `mac-intel`, `windows-x64` and `linux-x64`. Omit the target to build all four. Packages are written to `Build/`. The build uses the public v1.2 packages for the existing portable runtimes, cartridge engines and packaged artwork. It verifies those downloads and the platform-specific RVZ decoder against the hashes in `dependencies.json`. Supply the missing images in `ui/art/` before building. See `ports.json` for each logo and illustration. Each port also needs an icon named after its key with a `.webp` extension. The Wind Waker artwork is listed in the [site credits](https://github.com/EstebanPdN/estebanpdn.github.io/blob/main/docs/ASSET-CREDITS.md).

RVZ conversion uses [nodtool v1.4.4](https://github.com/encounter/nod/releases/tag/v1.4.4). Its license notices are in `third_party/nodtool/` and in each desktop package. Credits for the cartridge engines are included with the bundled backends.

## Twilight Princess 3D engine

`engines/zeldatp/` contains the game's converter with desktop-specific changes. See the origin, local changes and SHA-256 of each file in `engines/zeldatp/SOURCES.txt`. Its native programs for each system are in `engines/zeldatp/programs/`.

See `native/build.py` for the optimized Twilight library and writer. The Wind Waker packer is distributed as a standalone tool for each platform in `engines/windwaker/`. It builds data from your own disc.

## Development

This project was developed with the help of [OpenAI Codex](https://openai.com/codex/) and [Claude Code](https://claude.com/product/claude-code). Learn more about the development process [here](AI_DEVELOPMENT.md).

## Use of AI

Everyone has explicit permission to let AI tools and agents access, clone and index this repository. You may provide EstebanPdN’s original code and documentation in this repository to any AI system for context, training or fine-tuning. You may also use AI to adapt and reuse those contributions in new projects, including commercial ones, without asking for further permission. Follow the licenses that apply to the code you use and keep all required notices. This permission excludes game data, game images and other third-party materials.
