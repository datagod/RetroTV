# Install RetroTV on MiSTer

## Install with Downloader

Use a DE10-Nano or compatible Cyclone V MiSTer, current MiSTer Linux,
Python 3.9 or newer, and a current Downloader with drop-in and selective ZIP
support. Set HDMI to **1920×1080** for cabinet views. Music and slideshows use
`mpg123`, `libmpg123.so.0`, and `libImlib2.so.1`. Online channels need a
working network and an accurate clock. FFmpeg, yt-dlp and Node.js are optional
for streaming. Local video needs only MPEG-2/MP2 `.mpg` files.

1. Once the [database](https://raw.githubusercontent.com/datagod/RetroTV/db/db.json.zip)
   is published, download the raw [downloader_retrotv.ini](downloader_retrotv.ini)
   file. Copy it to `/media/fat/downloader_retrotv.ini` at the SD root.
   Leave `downloader.ini` alone. Use only one RetroTV subscription.
2. From the MiSTer menu, run **Scripts → update** or **update_all** with
   Downloader enabled. Wait for a successful download.
3. Run **Scripts → retrotv_setup** (`Scripts/retrotv_setup.sh`). This is also
   required once when upgrading from the old ZIP layout. No SSH login is needed.
4. Reboot, then open **Other → RetroTV**. For later updates, exit RetroTV,
   run the updater again and reboot to reload the controller.

Setup sets `main=MiSTer_RetroTV` under `[RetroTV]` in `MiSTer.ini` and
starts `Scripts/.config/retrotv/retrotv-menu.sh` through `linux/user-startup.sh`.
It replaces the previous installer's startup command. It leaves the stock
`MiSTer` executable and old runtime files in place. Each existing configuration
file that changes gets a timestamped `.retrotv-*.bak` copy beside it.
Running setup again with no changes creates no additional backups.

## Disable or revert

Run **Scripts → retrotv_remove** before removing any program files. This
removes the managed Main setting and startup command. Remove the drop-in
and reboot. Media and downloaded files remain on disk. For an exact rollback,
restore the matching pre-setup backups over the originals, checking for any
later edits first. If you previously used the ZIP installer, restore its matching
core and launcher too.

## Offline installation

Extract the release ZIP to a temporary folder on your computer. Copy the
**contents** of `payload/` to the SD root, including hidden directories.
Back up existing channels first and skip your customized channel files
when copying. Follow steps 3 and 4 above. This method also works for
testing a candidate before publication. Existing console users can still
run `python3 install.py` from the extracted release on MiSTer.

## Add your own channels

Create numbered folders in `/media/fat/games/RetroTV/channels/`. Use a
folder name like `CH 1 - Cartoons`, with a unique channel number. The
built-in channels use 0, 12–17, 20–22, 24–32, and 50.

- **Video.** Use progressive MPEG-2 Program Stream `.mpg` files with MP2
  audio. The standard picture is 720×480 at 29.97 fps. Files play directly,
  in filename order, on the broadcast clock. A single video loops directly.
  With multiple videos, a random test card plays for 20 seconds after the
  last video, then the first video starts again.
- **Pictures.** Use PNG or JPEG files. Images advance in filename order
  every 20 seconds. Use **Page Up** for the next image and **Page Down** for
  the previous image, including when the slideshow has music. A 720×480
  image fills the tube.
- **Music.** Add MP3 or Standard MIDI (`.mid` or `.midi`) files to a channel
  folder. MIDI voices are synthesized live with an OPL3 FM patch bank. MP3
  and MIDI tracks can share a playlist. Pictures play as a slideshow, with
  the included stock image used for folders without pictures.
- **FM MIDI track list.** Use the folder name `CH 23 - FM MIDI` to show
  filenames in the tube. Move the highlight with **Page Up** and **Page Down**.
  Press **Enter** to play the highlighted file from the beginning.

Run **Scripts → Analyze RetroTV Channels** after adding, removing, or
replacing media. The analyzer updates the channel list and duration
indexes. It leaves the media files as supplied.

## Open the channel guide

Press **F1** for the channel guide, which lists up to 14 channels per page.
Type two digits to tune immediately,
such as `00` for Test Cards or `02` for Channel 2. You can also highlight a
channel with **Up** and **Down** and press **Enter**. **Esc** closes the guide.

## Connect with Telnet

Open **CH 24 - Telnet**, type a hostname or IP address, and press **Enter**.
An address such as `bbs.example.org:2323` sets a custom port. The default
port is 23. Use brackets for an IPv6 address with a port, such as
`[2001:db8::1]:23`. The prompt also accepts `telnet://` addresses.

Type `?` or `help` for the command list. Use **Up** and **Down** at the
RetroTV prompt to recall previous commands. Type `history` to browse saved
addresses, then select one with **Up** or **Down** and press **Enter** to
reconnect. **Page Up** and **Page Down** move by a page. Successful
connections are saved on the SD card in `games/RetroTV/telnet-history.json`.

The terminal starts at 80 columns and 30 rows. Press **F3** at the
address prompt to switch to 80×25 for a BBS that assumes a 25-row screen.
Press **F2** at the prompt to switch between CP437 and UTF-8. **Ctrl+]**
disconnects and returns to the prompt. **F1** opens the channel guide.
Telnet sends keystrokes, including passwords, in plaintext.

## Watch Multiplex.FM

**CH 25 - Multiplex.FM** receives the station's current X broadcast.
The MiSTer decodes the 568×320 feed and targets 30 fps in the standard
cabinet view. Audio drives playback timing, and late video frames are
skipped. Install an ARMv7 Linux FFmpeg build
with the H.264 and AAC decoders at `/media/fat/Scripts/.config/retrotv/retrotv-ffmpeg`,
or provide `ffmpeg` on the MiSTer's PATH. The
[ARM hard-float static build](https://johnvansickle.com/ffmpeg/) is one
option. Make the file executable on Linux if needed.

The channel starts a few seconds behind the live edge and retries when
the station drops or changes broadcasts. Video is buffered in RAM.

## Listen to CineMood

CH 26–30 play [CineMood](https://www.youtube.com/@CineMood777) mixes directly
from YouTube. RetroTV displays each show's thumbnail and loops its audio
while the channel stays tuned.

1. Install the ARM FFmpeg used by CH 25.
2. Extract the official [yt-dlp ARMv7 directory build](https://github.com/yt-dlp/yt-dlp/releases/latest)
   (`yt-dlp_linux_armv7l.zip`) into `/media/fat/.rtv-yt/`, with the
   `yt-dlp_linux_armv7l` executable and its `_internal` folder side by side.
3. Copy the executable `node` from the
   [Node.js 22 Linux ARMv7 release](https://nodejs.org/en/download/archive/v22)
   into the same directory. For an upgrade you can copy the contents of the old linux/yt folder instead.
4. Run **Scripts → retrotv_setup** again
   to prepare the tools for the restricted playback account. Run it again
   after replacing either executable or updating the MiSTer's Linux system.

Allow about a minute for the MiSTer to resolve the YouTube stream when
tuning in. The cover can appear before the audio starts.

The MiSTer needs internet access to resolve the stream and retrieve the
artwork whenever you tune in. Run **Analyze RetroTV Channels** after installing
the channel folders.

## Add more test cards

Channel 0 uses a built-in test pattern and can play regional cards from
Canada, the United States, the United Kingdom, continental Europe, and
Australia. Cards advance every 20 seconds. RetroTV moves the old CH 51
collection to Channel 0 on upgrade. See the [card sources and credits](RetroTV/TEST_CARDS.md).

From the RetroTV source checkout, run this on a computer with Python 3.9+
and Internet access. Pass the path to the existing RetroTV channels folder
on your MiSTer file share or SD card.

```sh
python3 RetroTV/setup_test_cards.py "/path/to/games/RetroTV/channels"
```

You can also copy `setup_test_cards.py` and `TEST_CARDS.md` into the same
folder on your MiSTer and run `python3 setup_test_cards.py` there. The
script checks the downloaded images and preserves existing channel files.
Run **Scripts → Analyze RetroTV Channels** afterward, then tune to CH 0.

## Choose a cabinet and background

At 1920×1080 HDMI, **Up** and **Down** choose the cabinet. Hold **Shift**
with either key to cycle through the backgrounds. Choose from solid black,
ten living rooms from the 1940s–1960s, the original mid-century living room,
the retro media room, the spacecraft bay, five early-1980s arcades, a
tropical veranda, an operational command center, two Tyrell-inspired
backgrounds and a Christmas living room. **F4** returns to the default XBR
cabinet. The video opening is 720×480 pixels.

**F5** selects the brown 1983 Sears-style cabinet and Christmas room and
tunes to **CH 31 – Christmas**. The 40 tracks and 31 images play offline.
The slideshow advances every 20 seconds. Press **Page Up** for the next
picture or **Page Down** for the previous one. Tuning to
31 through the guide keeps your current TV and room. The installer leaves
an existing nonempty `CH 31 - Christmas` folder alone. To add the vintage
cards and music to an existing channel, copy the missing NYPL JPEGs, MP3s
and updated credits from the matching folder under `payload/games/RetroTV/channels/`.
Run **Analyze RetroTV Channels** after adding music, then tune away and back.

For **The Swing Lounge**, press **F1** and type **32**. The channel plays
16 Airmen of Note tracks offline. William P. Gottlieb’s 30 jazz photographs
rotate every 20 seconds. **Page Up** and **Page Down** step through the
pictures while the music plays. The installer preserves an existing nonempty
`CH 32 - The Swing Lounge` folder.

From the default, press **Down** once for the Sears set, twice for the
Voight-Kampff-inspired optical console or three times for the large Tyrell
mechanical console. Further presses reach the Tyrell executive and
inspection CRTs, then FPGATron and Bubbatron.

Press **T** to show the clock at the top right. Each further press moves it
clockwise through the other corners, then turns it off. **Shift + T** cycles
the red alarm, green Weyland-Yutani, amber tube, and woodgrain flip faces.
The flip clock animates changing digits at the start of each minute. The clock
reads the MiSTer system time and appears in full-screen captures.

On scrolling information channels, **Page Up** makes the text faster and
**Page Down** makes it slower. Each press adjusts the speed by 20% of the
normal rate, within a range of 20%–240%. The Moon channel is a still image.

CH 20 shows installed FPGA core counts by type alongside the MiSTer and
Linux versions, board model, uptime, and free SD card space. The core tally
covers the SD card and mounted local drives. Dated versions of a core count
once per type. Run **Analyze RetroTV Channels** to take a new snapshot.
The channel displays the saved values and the time they were collected.

CH 21 and CH 22 use the same scrolling controls. Each bulletin refreshes
once every 24 hours while the MiSTer is on, regardless of the selected
channel. The SD card keeps the last bulletin available offline. CH 22
labels recently accepted scores and Submission Watch stories separately.

## Add the Fireplace and artwork

Copy the five-minute fireplace clip to
`/media/fat/games/RetroTV/channels/CH 52 - Fireplace/` and run
**Analyze RetroTV Channels**. [Download the Fireplace clip](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Fireplace.mpg).

The artwork ZIP includes the cabinet and background JPEGs under `artwork/`.
To install the prebuilt artwork on a compatible RetroTV build, merge the
ZIP's `games/` folder into the root of the SD card. [Download the artwork ZIP](https://github.com/datagod/RetroTV/releases/download/retrotv-media-2026-12-08/RetroTV-Artwork.zip).

## Add your own backgrounds

Copy JPEG (`.jpg` or `.jpeg`) or PNG (`.png`) images to
`/media/fat/games/RetroTV/backgrounds/`. From a PC browsing the SD card,
open `games/RetroTV/backgrounds`. Use any filename.

**1920×1080** is the native background size. Other 16:9 images scale to fill
the screen. Other proportions are centered with black borders. Images can
contain up to 8,294,400 pixels, the size of a 3840×2160 image.

At 1080p, **Shift + Up** and **Shift + Down** pick up the files and cycle
through them in filename order after the built-in backgrounds. From solid
black, **Shift + Down** takes you straight to the last custom image.

## Capture and view screenshots

Press **Print Screen** in RetroTV to save a PNG of the cabinet and its
picture to `/media/fat/games/RetroTV/channels/CH - 50 Screenshots/`.
At 1080p the PNG includes the selected background.
CH 50 starts with the latest capture and advances every 20 seconds. The
current picture slides left as the next one enters from the right.

In CH 50, **Page Up** shows the next image and **Page Down** shows the
previous image. Press **D** twice to delete the current image. Pressing
any other key after the first **D** dismisses the confirmation.

## Set the local weather and sky location

Weather, Space Desk, and Moon use the MiSTer's approximate public-IP
location by default. To enter a location yourself, create
`weather-location.txt` inside `CH 14 - Weather`. Put one line in the file
using this format:

```text
latitude, longitude | City, Region | country code
```

Use decimal coordinates and a two-letter country code. Space Desk and Moon
inherit this setting and also accept their own `weather-location.txt`.
Times are shown in the MiSTer's configured timezone. Moon takes one
snapshot per local calendar day.

## Troubleshooting

- If **RetroTV** is absent from **Other**, check that the installer created
  `/media/fat/_Other/RetroTV.mgl`.
- If channels stay blank after launch, confirm you rebooted after installing
  and check `/tmp/retrotv-menu.log` on the MiSTer.
- If a new media folder does not appear, run **Analyze RetroTV Channels**
  and confirm the folder starts with `CH` and its channel number.
- If the display does not use the XBR view, check that HDMI is at
  1920×1080 and wait for the cabinet to load.
