# RetroTV

RetroTV turns a MiSTer FPGA into a channel-surfing CRT. Play your own movies,
MP3s, MIDI files, and pictures. Built-in channels include live TV, streaming
music, a Telnet terminal, and the blue information channels.
Movies on each channel run on a shared broadcast clock, so switching back
joins the program already in progress. A channel with one video loops
directly. A channel with multiple videos shows a random test card for
20 seconds after the last video, then starts again.

[Download RetroTV for MiSTer](https://github.com/datagod/RetroTV/releases/latest) ·
[Installation and setup](INSTALL.md) ·
[Artwork ZIP](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Artwork.zip) ·
[Five-minute Fireplace clip](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Fireplace.mpg)

## Install with Downloader or Update All

Once the [RetroTV database](https://raw.githubusercontent.com/datagod/RetroTV/db/db.json.zip)
is published, save [downloader_retrotv.ini](downloader_retrotv.ini) at the SD
card root. Run **update** or **update_all**, then **Scripts → retrotv_setup**
once. Reboot and select **Other → RetroTV**. Keep the drop-in for future
updates. This direct subscription works independently of a MultiDatabases listing.

Use a DE10-Nano or compatible Cyclone V MiSTer with current Linux and
Python 3.9+. Cabinet views require 1080p HDMI. For video, supply progressive
MPEG-2 Program Stream `.mpg` files with MP2 audio. FFmpeg is optional for
live streams. YouTube channels also need yt-dlp and Node.js.
See [installation and removal](INSTALL.md) for details.

## Cabinet views

On 1080p HDMI, RetroTV opens on a late-1980s Trinitron XBR-inspired set.
The tube opening displays a 720×480 picture pixel-for-pixel. Up and Down
cycle through 30 cabinet views, including full-height FPGATron and Bubbatron
uprights, a separate flat Robotron bezel, original Defender and Pac-Man designs,
and TV sets inspired by Nintendo, Sega, Atari,
Sony PlayStation, and NEC TurboGrafx. The Tyrell homage includes executive and
inspection CRTs, a mechanical console, and a Voight-Kampff-inspired
optical console. Hold Shift with Up or Down to cycle through 24
backgrounds, including solid black, period living rooms, arcades, and a Tyrell
sunset atrium and rainy observation terrace. F4 returns
to the default cabinet. The startup screen shows the keyboard controls.

When a channel takes more than a second to load, its banner shows the
elapsed wait, for example `CH 26 LOADING 00:04`. The timer clears when the
channel is ready and resets when you tune to another channel.

Three CRT lounges come with matching Sony frames. From the default TV and
black background on a fresh installation, use these shortcuts.

| Room | TV | TV key | Background key |
| --- | --- | --- | --- |
| [Rob's CRT Lounge](RetroTV/backgrounds/robs-crt-lounge.jpg) | [Sony WEGA KV-27FV310](RetroTV/cabinets/sony-wega-kv-27fv310-1080p.png) | Down | Shift + Down |
| [Rob's CRT Lounge with pixel-art pinups](RetroTV/backgrounds/robs-crt-lounge-pinups.jpg) | Sony PVM-20L5 | Down twice | Shift + Down twice |
| [CRT Lounge](RetroTV/backgrounds/crt-lounge.jpg) | [Sony PVM-20L5](RetroTV/cabinets/sony-pvm-20l5-1080p.png) | Down twice | Shift + Down three times |

The frames and rooms are interchangeable. Adding your own artwork can change
the selection order.

### Sony front panels

From the default TV on a fresh installation, press Down three times for the
[KV-13FS100](RetroTV/cabinets/sony-kv-13fs100-1080p.png) or four times for
the [BVM-D20F1U](RetroTV/cabinets/sony-bvm-d20f1u-1080p.png). Both drawings
preserve the 720x480 window with dark glass above and below the active picture.

* The silver Trinitron has its curved control door closed. The exposed sensor,
  standby/timer light and power button follow the [production photos](https://crtdatabase.com/crts/sony/sony-kv-13fs100).
  The [BA-6 service manual](https://archives.doctsf.com/documents/afficher_document.php?num_doc=98637&num_fic=1)
  gives the 407 by 340 mm cabinet dimensions.
* The [BVM photos](https://crtdatabase.com/crts/sony/sony-bvm-d20f1u) and
  [Sony manual](https://www.crt-mon.com/pdf/SONY/SONY-BVM-D24E1WU-Service-Manual.pdf#page=43)
  show a standalone 444 by 414 mm display with feet. The optional external
  controller is omitted. The top tally lamp, OPTION socket and three indicators
  follow the [front-panel diagram](https://www.crt-mon.com/pdf/SONY/SONY-BVM-D24E1WU-Service-Manual.pdf#page=15).

### Custom TV frames

Save a **1920×1080 RGBA PNG** in `games/RetroTV/frames/` on the SD card.
Use any filename ending in .png. Keep the area around the cabinet transparent
so the room shows through. RetroTV treats alpha values below 128 as transparent
and the rest as solid. It always cuts out the **720×480** video window at
**X 600, Y 290** from the top left. Put the bezel outside that rectangle.
Leave 600 pixels on either side, 290 above and 310 below. Export the whole
canvas without trimming transparent edges.

Up / Down rescans the folder and cycles through installed cabinets followed
by custom frames in filename order. F4 returns to the first available frame.
Missing or unreadable frames are skipped. To take a built-in cabinet out of
rotation, move its matching .cab.gz file out of `games/RetroTV/scenes/`.
Keep the .bg.gz backgrounds there.

### TV shadows

RetroTV saves one compressed shadow per TV in `games/RetroTV/shadows/` on
the SD card. The shape follows the lower cabinet and feet. It darkens the
selected surface while keeping the wood grain or other texture visible.

RetroTV preloads the built-in cabinets and up to six custom frames in RAM.
The ARM compositor applies saved shadows to the current background when
you switch sets. Switching during the initial preload can still take longer.

A low-priority process prepares missing shadows at startup. RetroTV checks
for new or changed frames every 10 seconds while running. If you select a
frame before its shadow is ready, RetroTV prepares it on demand. Replacing
a frame with a different file size or modification time refreshes its shadow.
The folder is safe to keep across upgrades. No channel rebuild is needed.

### Backgrounds

Drop JPEG or PNG images into `games/RetroTV/backgrounds` on the MiSTer
SD card. Use a 1920×1080 image for a full-screen fit. Other 16:9 sizes also
fill the screen. Shift + Up / Down cycles through your images. The December 8 artwork
ZIP includes 29 cabinet PNGs, 22 background JPEGs, and the matching files
for MiSTer. The Christmas set and room are included in the source folders below.
[Cabinet PNGs](RetroTV/cabinets) · [Background JPEGs](RetroTV/backgrounds)

![RetroTV Moon channel on the Sony Trinitron XBR cabinet](docs/images/retrotv-moon-xbr.png)

![Red Dwarf playing on the Zenith Space Command cabinet in RetroTV](docs/images/retrotv-zenith-red-dwarf.png)

| Key | Action |
| --- | --- |
| Left / Right | Change channel immediately, including while another channel loads |
| Up / Down | Change cabinet |
| Shift + Up / Down | Change the background at 1080p |
| T | Show the scene clock, move it through all four corners, or hide it |
| Shift + T | Cycle the red alarm, green Weyland-Yutani, amber tube, and 1970s flip clock faces |
| F1 | Open the channel guide. Type two digits to tune, such as `00` or `13` |
| F4 | Return to the default XBR cabinet |
| F5 | Tune to Christmas and select the brown 1983 Sears set and Christmas living room |
| N / P | Next / previous video or song |
| Space | Pause or resume |
| M | Mute or unmute |
| Home / End | Raise or lower the volume. A green meter appears inside the TV for two seconds after the last change. |
| Page Up / Page Down | Select a track on CH 23, advance a slideshow, or adjust text scrolling speed |
| Enter | Play the highlighted track on CH 23 |
| R | Start shuffle on CH 23 and play a random track right away. Press again to return to ordered playback |
| Print Screen | Save the TV picture to CH 50 |
| Esc | Return to the MiSTer menu |

## Built-in channels

| Channel | What it shows |
| --- | --- |
| 0 · Test Cards | Broadcast test patterns. Add regional cards with the [test-card setup](INSTALL.md#add-more-test-cards) |
| 12 · News | World headlines from BBC, NPR, and Deutsche Welle |
| 13 · Stock News | Tech, AI and space headlines, with available market quotes |
| 14 · Weather | Nearby observations and a local forecast |
| 15 · What's On Now | The schedule for your own channels |
| 16 · Space Desk | Launches, ISS passes, and space headlines |
| 17 · Moon | Local phase, sky position, moonrise and moonset in one still snapshot per day |
| 20 · MiSTer Stats | Installed core counts, MiSTer and Linux versions, and free SD card space |
| 21 · MiSTer Watch | Daily scrolling bulletin with new cores, arcade builds, developer notes, and utility releases |
| 22 · Twin Galaxies | Daily gaming headlines, Submission Watch, and recently accepted scores |
| 24 · Telnet | Interactive color terminal for BBSes and other Telnet hosts. |
| 25 · Multiplex.FM | Live audio and video from [Multiplex.FM](https://readmultiplex.com/x-live.html). [Setup](INSTALL.md#watch-multiplexfm) |
| 26 · CineMood | 1960s spy-jazz. [Uncle’s Midnight Lounge](https://www.youtube.com/watch?v=gzKa0BiRszI) |
| 27 · CineMood | French noir lounge. [The Ghost Café of Paris](https://www.youtube.com/watch?v=0ZxXL0ZpX-I) |
| 28 · CineMood | Retro space jazz. [Orbital Lounge Vol. 3](https://www.youtube.com/watch?v=4P3JXJln_1c) |
| 29 · CineMood | British spy-jazz. [On Her Majesty’s Service](https://www.youtube.com/watch?v=mGAYpjpCTo8) |
| 30 · CineMood | 1970s Cold War noir. [The Untouchable Department](https://www.youtube.com/watch?v=vzIf36CtY60) |
| 31 · Christmas | A snowy village, [30 vintage Christmas postcards](RetroTV/channels/CH%2031%20-%20Christmas/POSTCARDS.md) and 40 recordings featuring piano, organ, the United States Army Chorus and the Airmen of Note big band. [Recordings and credits](RetroTV/channels/CH%2031%20-%20Christmas/SOURCES.md) |
| 32 · The Swing Lounge | 16 Airmen of Note recordings and 30 jazz photographs by William P. Gottlieb. [Playlist and photo credits](RetroTV/channels/CH%2032%20-%20The%20Swing%20Lounge/SOURCES.md) |
| 50 · Screenshots | Saved TV pictures with slide transitions |

Channels 26–30 stream CineMood’s stereo audio from YouTube with still cover
art. Allow about a minute for the MiSTer to resolve the stream. See the
[CineMood setup instructions](INSTALL.md#listen-to-cinemood).

The RetroTV installer includes these channels, the cabinet and background
artwork, and a stock image for music channels. On scrolling channels, each
Page Up or Page Down press changes the text speed by 20% of the normal
rate. The speed carries over between scrolling channels until RetroTV is
restarted.

## Optional channels

| Channel | What it shows |
| --- | --- |
| 23 · FM MIDI | Compact track list for your own MIDI or MP3 files. [Channel setup](INSTALL.md#add-your-own-channels) |
| 52 · Fireplace | A five-minute excerpt of a crackling wood fire from Berkeley Community Media. [Download the clip](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Fireplace.mpg) · [Credits](RetroTV/FIREPLACE.md) |

To add the fireplace clip, copy it to `games/RetroTV/channels/CH 52 - Fireplace/`
on your MiSTer SD card and run **Analyze RetroTV Channels**. See the
[media setup instructions](INSTALL.md#add-the-fireplace-and-artwork) for the artwork pack.

## Building

Build the FPGA source with Quartus Prime Lite 17.0 using
`quartus_sh --flow compile Raster`. The Quartus project retains its upstream
filename and writes `output_files/Raster.rbf`. The installer ships the
bitstream as `RetroTV.rbf`. See the [build and package instructions](RetroTV/BUILD.md).

## Changes from Raster

The initial RetroTV release adds timed channels, direct MPG mounts,
slideshow and MP3 playback, six CRT cabinets, and six information
channels. See the [RetroTV release notes](https://github.com/datagod/RetroTV/releases)
for dated builds.

## Credits and license

RetroTV is based on [aquasock's MiSTer-Raster v0.10.0](https://github.com/aquasock/MiSTer-Raster/tree/v0.10.0)
at commit `08effcd8b27f334ad736ba7fb1fcc2863a579b91`. Thank you to aquasock
and the Raster, Phosphor, and MiSTer contributors for the MPEG-2 and MP2
player, the MiSTer framework, and the work that made RetroTV possible.

The complete FPGA design is distributed under GPL-3.0-or-later. Original
Raster code retains GPL-2.0-or-later, and individual LGPL and vendor
components retain their terms. The release includes a patched MiSTer Main
for direct file mounting and links to its matching source. See
[upstream attributions](ATTRIBUTIONS.md), [GPLv3](COPYING),
[GPLv2](LICENSE.txt), [LGPLv3](COPYING.LESSER), and
[additional credits and licenses](RetroTV/THIRD_PARTY.md).
