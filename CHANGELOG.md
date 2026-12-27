# Version history

## [v2.4](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v2.4)

- Twilight Princess 3D prepares models and textures with less RAM. On my Mac, converting the European ISO took 50 seconds with automatic memory management, down from 5 minutes and 10 seconds in v2.3. Peak memory for the conversion went from 1,653 MiB to 443 MiB. Times vary by computer.
- The converter adjusts to available memory automatically and lets you know when processing may take longer.
- The Wind Waker now makes `data.waker`. Like Twilight Princess, it requires the GameCube edition from the USA or Europe, revision 0.
- The Minish Cap reads the original .gba file directly from your SD card. No conversion is needed.
- The converter version stays visible during conversion. I also fixed a crash when cancelling an update.

## [v2.3](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v2.3)

- Twilight Princess 3D adjusts parallel work to available memory. On Linux it gives priority to other apps, limits distant models to two workers and expands RVZ files outside the system temporary folder.
- **Stop and resume later** lets you pause while preparing game data. Choose the same image to continue.
- A failed texture checksum used to leave a model out on the next attempt. The converter now rebuilds affected data from your disc and verifies it again.
- Model verification uses shorter paths and retries failed native reads with a fresh copy. If verification still fails, **Show conversion.log** locates the report with the affected model and stage.
- If another file named `data.twilight` appears during conversion, the converter leaves it untouched.

## [v2.2](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v2.2)

- Twilight Princess 3D converts about six times faster. On an Apple M5 Pro, the European disc takes 2 and a half minutes instead of 15.
- New button: **Convert your save data**. It takes the save of a DuskLight beta, or a GCI file, and makes one that v1.0 reads with either disc, USA or European. v1.0 did not find a beta save made with the USA disc when it was played with the European one.
- Fixed on Windows: a Twilight Princess 3D conversion could stop with "Permission denied". If it happened to you, start it again with this version.

## [v2.1](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v2.1)

- Twilight Princess 3D can now be converted on Windows, Linux and Intel Macs too. In 2.0 only the package for Apple silicon showed it.
- `data.twilight` files made with 2.0 are still good. There is no need to make them again.

## [v2.0](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v2.0)

- New port: Twilight Princess 3D, the new name of DuskLight from v1.0 on. It makes `data.twilight`, one file with everything already prepared for the 3DS, from your ISO or RVZ. For now it needs a Mac with Apple silicon.
- With the European disc the game has five languages: English, German, French, Spanish and Italian. The USA disc is in English only.
- A Twilight Princess 3D conversion that was stopped goes on from where it was, and the computer stays awake until it ends.
- DuskLight is no longer a port of the converter. For Beta 01 to 03, use [v1.6](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.6) and choose **Not now** when it offers the update.

## [v1.6](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.6)

- Super Mario 64 DS makes `data.sm64ds` for Super Mario 64 3DS v1.0, with each level's preload. Files from 1.5 or earlier do not work with v1.0; make it again.
- Opening a port no longer blinks: the drop zone and status appear once, with the screen.

## [v1.5](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.5)

- On launch the app checks GitHub Releases and offers newer versions with their notes. **Update** downloads the archive for your computer, checks its SHA-256 against the release manifest, replaces the app and reopens it. If anything fails, the current version is kept.
- **Not now** warns that files made with an old version may not work with the latest ports, and leaves an **Update available** badge.
- Animated screens, port cards, drop zone, progress, success and errors. Motion is reduced when the system asks for it.
- Super Mario 64 DS makes `data.sm64ds`, the game data and the native models in one file. Super Mario 64 3DS v1.0 needs the file from 1.6 or later.

## [v1.4](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.4)

- DuskLight conversions also write `zelda.lod`, the model detail levels that make the game faster. Copy it to `/3ds/DuskLight/` next to `zelda.twilight`.
- The builder is the DuskLight developer tool compiled once to WebAssembly, so every platform makes the same file. If it fails, `zelda.twilight` is still finished and the app shows why.

## [v1.3](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.3)

- Open GameCube RVZ files directly for DuskLight and Worms 3D, including RVZ images saved with an ISO extension.
- The bundled decoder expands the disc locally before the existing game-specific verification runs.

## [v1.2](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.2)

- Added European Worms 3D disc support and verification of the finished assets.worms package.
- The four original desktop archives and their SHA-256 manifest are preserved in this release.

## [v1.1](https://github.com/EstebanPdN/forge-3ds-converter/releases/tag/v1.1)

- Desktop game picker for DuskLight, Mario Kart 64 and Super Mario 64 DS.
- Desktop packages rebuilt from the historical source in [the DuskLight repository](https://github.com/EstebanPdN/dusklight-3ds/commit/c35b4e9b07d4fa9ec36aff842a089edfd97d4ec3).
