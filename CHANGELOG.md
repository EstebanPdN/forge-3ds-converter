# Version history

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
