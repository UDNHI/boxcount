# boxcount developer notes

[繁體中文](DEVELOPMENT.md) | **English**

If you just want to use boxcount, see the [README](README.en.md). This is for running from source, using the command line, or changing the program.

## Install from source (Windows, Intel Mac)

Needs Python 3.11 or later.

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[heic]'      # heic: read iPhone HEIC photos directly
.venv/bin/boxcount                       # opens the interface in your browser
```

## Workspace

Data is stored in a workspace folder. The app always uses `~/Documents/boxcount` (change it with the `BOXCOUNT_WORKSPACE` environment variable; a `~/boxcount` made by an older version keeps being used while it has data and `~/Documents/boxcount` doesn't exist).
On the command line, boxcount uses the folder containing `boxcount.toml` (or a parent of the current folder that has one), otherwise that default folder; you can also pass `boxcount --workspace <folder>`.

```
boxcount.toml            workspace settings (icon path, language)
boxcount.log             the app's message log
icons/                   reference icons (yours; ones chosen in the app are copied to icons/gen5/)
calibration/<game>/      UI template, slot positions (boxcount calibrate)
saves/<name>/            one per cartridge
  save.json              {"game": "b2w2", "name": "White 2"}
  photos/                photos
  corners.json           manual alignment corners (optional)
  labels.csv             answers saved from Review slots
  overrides.csv          hand-written corrections (optional): photo,row,col,correct
  out/                   cells.csv, report.html, debug images…
```

## Command line

Everything in the app has a matching command, working on the same folders:

```bash
boxcount games                                           # supported games and their ids (b2w2, bw)
boxcount init saves/white2 --game b2w2 --name "White 2"   # create a cartridge folder; put photos in saves/white2/photos/
boxcount calibrate saves/white2                          # calibrate (once per game)
boxcount run saves/white2                                # scan
boxcount review saves/white2                             # review slots
boxcount summarize saves/white2                          # report → saves/white2/out/report.html
boxcount evaluate saves/white2                           # accuracy details (which slots were wrong)
```

- The icon path is set in `boxcount.toml` (template: `boxcount.example.toml`).
- Messages follow the language chosen in the app (or your system language). The `--help` text is in Chinese only for now.
- Manual alignment: in the save folder's `corners.json`, write
  `{"IMG_0001.jpg": [[top-left x, y], [top-right x, y], [bottom-right x, y], [bottom-left x, y]]}` in original photo pixels.

## Reference icon format

The app searches the chosen folder for the Generation V set by itself. Sources other than the veekun pack work too, as long as there's a folder that looks like this (32×32 PNGs with transparent backgrounds):

```
1.png … 649.png              National Dex number (required)
201-b.png, 585-autumn.png …   forms that look different: <number>-<form>.png
egg.png                      egg (recommended)
female/521.png …             female versions where they look different (recommended)
```

## How it works

1. **Find the screen**: for a calibrated game, SIFT features from the UI template locate the screen in the original photo; failing that, Canny / Otsu contours → convex hull approximated to a quadrilateral → the 4:3 one lower in the picture.
   The screen is perspective-corrected to 4× 256×192. Photos where all of this fails get a red frame in the app, and you can drag the four corners by hand
2. **Fine alignment**: an ECC homography on the UI that is the same in every box (buttons, frames), aligned to the UI template
3. **Matching**: each slot is compared with every reference icon using masked `TM_CCOEFF_NORMED`; the top 12 are re-ranked by the residual after a per-channel gain/offset fit
4. **Empty slots**: how much of the slot's centre has "colours the surrounding wallpaper doesn't", plus a z-score of the match score against the empty slots in the same box
5. **Calibration**: after aligning every photo, the median becomes the UI template; slot positions come from an exhaustive search over origin and spacing for "how much each position looks like some icon", with fixed UI regions suppressed by "how much it varies between photos"

## Development

```bash
boxcount synth /tmp/synth -n 6 && boxcount run /tmp/synth --no-register && boxcount evaluate /tmp/synth
```

Synthetic photos need no real data and are for checking program logic; judge accuracy on real photos that weren't used to tune parameters.

Building the Mac app (needs Python 3.11+ with tkinter):

```bash
PYTHON=python3 packaging/build_mac.sh     # → dist/boxcount.app, dist/boxcount-<version>-mac-<arch>.dmg
```

- **Adding a game**: add a profile in `boxcount/games/` (icon set, regional Dex, regions to exclude from alignment, slot defaults), then run `calibrate` on real photos.
- **Name and Dex data**: for a new regional Dex, regenerate the built-in data with `boxcount data` (downloads the raw PokeAPI tables to `build/pokeapi-raw/` and writes the result to `boxcount/pokeapi/`). The data comes from [PokeAPI](https://github.com/PokeAPI/pokeapi) under BSD-3-Clause (full text in `boxcount/pokeapi/NOTICE.txt`).
- **Translations**: interface text lives in `boxcount/locales/` (one JSON file per language; `{name}` is filled in by the program, and keys ending in `_one` are used when the count is 1). Missing keys fall back to Traditional Chinese. Translation fixes and new languages are welcome.
