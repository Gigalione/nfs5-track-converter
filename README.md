# Unleashed Stakes

A fan-made tool that installs the tracks from **Need for Speed 4: High Stakes** (1999) PC version
into **Need for Speed: Porsche Unleashed** (2000) for PC, as plain data for the unmodified game.

## What it is

- A converter (pure Python, standard library only) and a simple UI to drive it.
- It builds each track at install time **from your own copies of the two games**: geometry, textures,
  skies, sounds and track names are all read from your files. The result plays in the original
  game executable without any patch, DLL or hook.

## What this repository does NOT contain

- **No game files, no game data, no game code, no executable or part of one is in this repository.**

## Requirements

- A legitimate copy of **Need For Speed 4: High Stakes** (PC): the installed game or the CD.
- A legitimate copy of **Need For Speed: Porsche Unleashed** (PC), installed.
- Python 3.8 or newer (can be downloaded from python.org). No extra libraries needed.

## Compatibility

The outputs of this utility have been confirmed to work correctly on:
- The v3.5 patch on a modern PC
- The v3.0 version retail shipped with, on a Pentium 4 PC

## Use

1. Close Need For Speed 5.
2. Double-click `install.py` (or run `python install.py`).
3. Choose your NFS4 folder (install folder or CD root) and your NFS5 folder, click **Scan**, tick the
   tracks, click **Install**.

   Or on the command line:

       python cli.py --nfs4 "\path\to\nfs4" --nfs5 "\path\to\nfs5" --list
       python cli.py --nfs4 "\path\to\nfs4" --nfs5 "\path\to\nfs5"

4. Start the game; the tracks should appear in the track list.

The install writes into the NFS5 folder (the generated track files, track list, string table, sound
archive, the auto-generated loading-screen art). Before the first write it keeps pristine copies of
the four game files it replaces in `unleashed_stakes_backup` inside that folder, and a list of every
file it adds.

- **Uninstall** (button, or `python cli.py --nfs5 "\path\to\nfs5" --uninstall`) puts the four game
  files back and deletes every file the tool added. The game is as it was before.
- **Install again** over an existing install (the window asks; `--reinstall` on the command line):
  the game's own files are restored from the backup first, then every installed track is built again -
  the ones you did not select too. Use it after an update of this tool.
- Tracks can also be added one at a time to an existing install.
- **Generate .edg collision files** (off by default; `--edg` on the command line; **EXPERIMENTAL**) also writes,
  beside each track, the wall list the game would otherwise derive from the track at load. OpenUnleashed
  does not have the derived collision logic as of now, so this option is REQUIRED for collisions to work there.
  However, for the stock game, the derived collisions currently work better, so the option is off by default.

Changes any OTHER tool makes to those four files after the install are not kept by Uninstall or
Install again: they are restored to the state of the first install. Compatibility with any other
tools is NOT GUARANTEED.

A track whose hash sum does not match the table (another edition or patch of the game) is listed as
"not recognised" and skipped; the tool never guesses.

## [EXPERIMENTAL] Custom tracks

An add-on track for Need For Speed 4 (not one of the game's own) can be added as a track of its own:
**Add a custom track...**, choose the folder that holds the track's `TR.FRD` and `TR0.QFS` (whatever
their case), type the name it gets in the menu, **Install**. Or you can use the command line:

    python cli.py --nfs5 "\path\to\nfs5" --custom "\path\to\the\track" --name "Its name"

- The name is yours to type: nothing in the track's files names it (the field is prefilled from the
  readme when there is one).
- The track takes the lowest free id of 50..69. An add-on that replaces one of the game's own tracks
  (it is installed into that track's folder) makes that track "not recognised" - add it by its folder.
- A custom track is converted with collisions auto-generated. NFS5 collisions do not work the same as NFS4.
  Expect places where the cars hit scenery that stands on their line, or leave the road. This will be improved
  in future releases.
- The track's own sky picture (`SKY.QFS`) is used when its folder has one, else the stock sky.
  A track without its own sound gets no ambience.
- Add-on tracks are installed, installed again and uninstalled like the others.

## Notes

- Converting a track takes from a few seconds to about a minute each; the log shows the progress.
- Not affiliated with, endorsed by or sponsored by Electronic Arts. "Need for Speed" and "Porsche"
  are trademarks of their respective owners. You need your own copies of both games; nothing of the
  games is distributed here.

## Licence

Released under the **GNU General Public License, version 3** (the licence text is in the `LICENSE` file).

## Acknowledgements

- [OpenUnleashed - documentation on 3D renderer, headless testing](https://github.com/Second-Boot/Open-Unleashed)
- [OpenNFS - documentation and reference on NFS4 map formats](https://github.com/OpenNFS/OpenNFS)
- [nfs5-track-tools - documentation on NFS5 sound banks](https://github.com/12dm1/nfs5-track-tools)
