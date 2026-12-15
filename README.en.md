# boxcount

**Count the Pokémon in your DS PC boxes from photos**: a Mac app for *Pokémon Black / White* and *Black 2 / White 2*

[繁體中文](README.md) | **English**

![Three steps: photograph a PC box on your DS, every slot is recognized, then see counts and what your Pokédex is missing](docs/images/overview.en.jpg)

Photograph your DS PC box screens with a phone, and boxcount counts which Pokémon are in your boxes and how many of each, then checks them against the regional and National Pokédex and lists what you're still missing.

No save-file reading and no homebrew: if you can take a photo, you can use it.

Currently supported:

| Game | Tested |
|---|---|
| Black 2 / White 2 | 15 real boxes, 99.6% of 450 slots right |
| Black / White | 6 real boxes, 99% of 180 slots right |

The app is available in English, Traditional Chinese and Japanese. It follows your Mac's language the first time; change it with the menu at the top right of the window.

## What it can and can't do

- ✅ Which Pokémon is in each slot (including forms that look different, such as Unown, Deerling and species whose males and females look different), and eggs
- ✅ How many of each, what's still missing from the regional and National Dex, and which box each one is in
- ❌ Shininess, gender (for species where both look the same), nature and IVs: the box icons don't show them
- ⚠️ It counts what is actually in your boxes. It doesn't include your party, and it isn't the in-game Pokédex "seen/caught" count

## Download and install (Mac)

1. Download `boxcount-<version>-mac-arm64.dmg` from the Releases page (for Apple silicon Macs: M1 or later)
2. Open the dmg and drag boxcount into Applications
3. **The first time you open it**: the app isn't signed with a paid Apple certificate, so macOS says it "can't verify the developer" and blocks it.
   Go to System Settings → Privacy & Security, scroll down to Security, and click "Open Anyway" next to boxcount.
   You only need to do this once.
4. Everything happens in the app window; close the window to quit. boxcount never goes online.
   Help → boxcount Help in the menu bar has the full instructions; while scanning, the Dock icon shows the progress.

There's no ready-made app for Windows or Intel Macs yet. If you're comfortable with Python, you can run it from source by following the [developer notes](DEVELOPMENT.en.md).

## Before you start: reference icons

boxcount compares every slot with the Pokémon box icons. The icons belong to the game's rights holders, so they aren't included in the app; you need to download them once:

1. On [veekun's download page](https://veekun.com/dex/downloads), download "Pokémon icons" under "Others" (about 450 KB)
2. Open the downloaded file (on a Mac, double-click it to unpack it)
3. The first time you open boxcount, click "Choose icon folder…" and choose the unpacked folder. boxcount finds the set it needs by itself

The first-time screen in the app has the same link.

Pokémon names and Dex data are built in, so nothing else needs downloading.

## Step by step

1. **Add a cartridge**: one per cartridge (save file). Give it a name (for example "White 2") and pick the game.
2. **Add photos**: one photo per box. Drag them into the window, or click to choose files. iPhone HEIC photos work as they are.
3. **Start scan**: the first time you use a game, boxcount calibrates first (about 1–2 minutes; needs at least 3, ideally 5 or more different boxes). After that, cartridges of the same game are scanned straight away.
4. **Review slots** (recommended): go through the slots against the game screen, fix any that are wrong and click "Save". Your corrections go straight into the report.
5. **View report**:
   - Dex: have / missing / duplicates; click one to see which box it's in
   - Boxes: what was found in each box, searchable by name or number
   - Stats: progress by generation, most duplicated, form details

**Name your boxes**: photos start out with their file names (such as IMG_2448.HEIC). Click the name under a thumbnail to give it the box's name from the game, and the report and Review slots use that name instead. When you enlarge a thumbnail, you can type the name while looking at the box name in the photo; Enter saves it and moves to the next photo. The photo files themselves are never renamed.

For a bad or wrong photo, click "Remove" under its thumbnail: the photo goes to the Trash and its results are removed, without re-scanning the others.
Caught more Pokémon later? Just add new photos and scan again.

## Photo tips

- Shoot straight on, with the whole lower screen in frame and no glare; it doesn't have to be perfectly square, boxcount corrects the angle
- Photographing both screens together is fine too; boxcount picks the lower one
- The fuller the boxes, the better the first calibration
- When playing DS games on a 3DS, the picture is scaled up and blurry by default; holding START or SELECT while launching the game shows it at the original resolution (untested)

**A photo has a red frame?** boxcount couldn't find the screen properly, so that box's results may be wrong. Click "Align manually" and drag the four yellow dots to the corners of the lit lower screen; only that photo is re-scanned after saving. Being slightly off is fine; boxcount fine-tunes it.

**How do I check the alignment?** Click a thumbnail to enlarge it: each yellow cross should sit in the middle of a Pokémon icon.

## Tips for reviewing slots

- Yellow-framed slots are ones boxcount isn't sure about; "Only unsure ones" shows just those
- Click a slot to open the panel: Enter = boxcount is right, 1 / 2 / 3 = pick a candidate, 0 = empty, ? = not sure
- If none of the candidates is right, type an English, Japanese or Chinese name or a number to search
- The more slots you confirm, the more meaningful the "how many boxcount got right" figure on the cartridge page

## Where your data is kept

In the `boxcount` folder in your Documents folder (File → Open Folder in the menu bar). If iCloud Drive's Desktop & Documents syncing is on, this folder (photos included) syncs to iCloud too. The report data is also saved as CSV files in each cartridge's `out` folder, for Excel or Numbers.

If something goes wrong, `boxcount.log` there has the program's messages; attaching it to a bug report helps a lot.

## License

The code is released under the [MIT License](LICENSE): you may use, modify and redistribute it freely. Name and Dex data come from [PokeAPI](https://github.com/PokeAPI/pokeapi) (BSD-3-Clause). Pokémon names and images belong to their rights holders. The app and the code contain no game images; game screens and icons appear only in the example screenshots in this README. This is a fan-made tool, not affiliated with Nintendo, Creatures, GAME FREAK or The Pokémon Company.

To run from source, use the command line or change the program, see the [developer notes](DEVELOPMENT.en.md).
