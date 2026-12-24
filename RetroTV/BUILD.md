# Build and package RetroTV

## FPGA

Use Quartus Prime Lite 17.0 (the initial RetroTV build uses 17.0.0 Build
595). From the repository root run `quartus_sh --flow compile Raster`.
Keep the reports for the build you ship. The output is
`output_files/Raster.rbf`.

## MiSTer Main

Use the source archive attached to the corresponding RetroTV release, or
check out [MiSTer Main](https://github.com/MiSTer-devel/Main_MiSTer) at
`738cb7acc246c830739d02d862c0cc2a275738bb`. For a fresh checkout, apply
`mister-main/integration.patch` and copy `mister-main/retrotv_mount.cpp` to
the Main source root. With the Arm GNU Toolchain
`10.2-2020.11` for `arm-none-linux-gnueabihf` on PATH, run `make`
in that directory. The build writes `bin/MiSTer`.

## TV frame compositor

From the repository root, use the same ARM toolchain to build the shared library
before packaging. RetroTV falls back to its Python renderer if the library is missing.

~~~sh
mkdir -p dist
arm-none-linux-gnueabihf-gcc -O3 -mcpu=cortex-a9 -mfpu=neon -mfloat-abi=hard -fPIC -shared -s RetroTV/retrotv_overlay.c -o dist/retrotv_overlay.so
~~~

## FM MIDI library

With CMake, make, curl, and the ARM toolchain on PATH, run this on Linux or WSL.

```sh
sh RetroTV/build_midi_library.sh dist/midi
```

The build pins libADLMIDI, uses the DOSBox OPL3 engine, and produces the
ARM hard-float library and its corresponding source archive.

## Installer package

Download the
[November 5, 2026 CA bundle](https://curl.se/ca/cacert-2026-11-05.pem),
then run this from the RetroTV repository root:

```sh
python3 RetroTV/package_release.py output_files/Raster.rbf /path/to/Main_MiSTer/bin/MiSTer cacert-2026-11-05.pem dist/RetroTV-mister.zip --midi-dir dist/midi
```

The packager uses an explicit list of program files and artwork assets.
To bundle CH 52 with its credits, download the licensed clip and pass
`--fireplace /path/to/RetroTV-Fireplace.mpg` when packaging.
[Download the Fireplace clip](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Fireplace.mpg).
The release also supplies the patched MiSTer Main tree, including its
Makefile and license, and GitHub's tagged RetroTV source archive.

## Publish the Downloader database

Test the extracted payload on hardware before tagging. Use the matching
source checkout and the exact final ZIP bytes. Use the retrotv- tag prefix to avoid inherited Media Player tags.
Never replace an asset in
place. The Main patch and mount helper contain no legacy runtime paths.
Use a Main built with the audio.cpp volume hook and matching retrotv_mount.cpp.
Older builds need a local rebuild to display the volume meter.

1. Run `python3 -m unittest discover -s RetroTV`. Package as above and upload
   `RetroTV-mister.zip` (or `RetroTV-<version>-mister.zip`) to a release
   such as `retrotv-v0.2.0`, along with the corresponding sources.
2. Run the following from the repository root, substituting the actual
   tag and filename. The generator indexes only the expected payload from
   that checkout. It hashes the ZIP and individual files, and protects
   existing channel files with `overwrite=false`.

   ```sh
   python3 RetroTV/generate_db.py dist/RetroTV-mister.zip retrotv-v0.2.0
   ```

3. Verify the published asset URL and hash against
   `archives.retrotv.archive_file` in `dist/db/db.json`. Publish
   `db.json` and `db.json.zip` together at the root of the dedicated
   `db` branch of `datagod/RetroTV`. For the first publication use
   `git worktree add --orphan -b db ../retrotv-db` with recent Git.
   For subsequent releases check out that branch in the worktree and
   fast-forward it before copying.

   ```sh
   cp dist/db/db.json dist/db/db.json.zip ../retrotv-db/
   git -C ../retrotv-db add db.json db.json.zip
   git -C ../retrotv-db commit -m "Publish RetroTV v0.2.0 database"
   git -C ../retrotv-db push origin db
   ```

4. Verify the drop-in on a spare card. Keep the discovery URL and
   `datagod/RetroTV` ID permanent. Only the release payload URL changes.
   Repeat publication for each release.

A [MultiDatabases entry](https://github.com/theypsilon/MultiDatabases_MiSTer/blob/main/GUIDELINES.md)
is a separate contribution using its shared helpers and
`MultiDatabases/retrotv` ID. Supply the tagged ZIP and the payload map.
Avoid enabling both feeds on the same card.

## Cabinet artwork

The source PNGs and generated frames are included. With Pillow installed,
regenerate the cabinet gallery and startup frame using
`python3 RetroTV/make_xbr_cabinets.py`. Pack the 1080p cabinet overlays and
background photographs with `python3 RetroTV/make_scene_assets.py` before
building the installer.

For a cabinet that uses the full 1080p canvas, start with a 1920×1080
RGBA PNG. Leave the exterior transparent and cut a fully transparent
720×480 rectangle at (600, 290). The opening ends before column 1320
and row 770. Draw the cabinet anywhere else on the canvas. Save it as
`RetroTV/cabinets/<name>-1080p.png`, add the name to `FULL_HD_CABINETS`
in `retrotv_scenes.py`, and run `python3 RetroTV/make_scene_assets.py`.
The 1080p compositor uses the original pixel positions and the PNG alpha
mask to show the background around the cabinet. The FPGATron upright
is an example.

Keep the Linux and FPGA DDR addresses in sync. These reserved ranges are
contiguous, with each upper bound exclusive.

| Content | Physical byte range |
| --- | --- |
| Blue-channel pages (two banks per layout) | `0x32800000`–`0x35800000` |
| Four additional cabinet frames for the fallback view | `0x35800000`–`0x36000000` |
| Full-HD scenery (two banks) | `0x36000000`–`0x36800000` |
| Five game-company cabinet frames for the fallback view | `0x36800000`–`0x37200000` |
| Five arcade cabinet frames for the fallback view | `0x37200000`–`0x37C00000` |
| Three classic-title arcade frames for the fallback view | `0x37C00000`–`0x38200000` |
| CH 25 packed YUYV frames (three 512 KiB banks) | `0x38200000`–`0x38380000` |

Install the core and Python player together for CH 25. Its live worker uses
the source's 568×320 at 30 fps and publishes a bank with UART bytes
`0xDC`–`0xDE`. The FPGA uses BT.601 limited-range YUYV, in byte order
Y0, Cb, Y1, Cr. Set `RETROTV_LIVE_RGB=1` in the worker's environment to
use the previous 320×180 RGB555 path with an older core.
