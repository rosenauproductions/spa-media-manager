# Jukebox (SpaCast spin-off)

A jukebox for your Jellyfin music. Three parts:

- **Brain** (this folder, Python): the queue, codes like **B7**, picks from phones, upvotes, Love/Less/Never,
  skip votes, the session timer and open hours. It plays no audio. Run it next to Jellyfin.
- **TV app** (`android/`): a Fire TV / Android TV app that shows the CD carousel and plays the songs
  straight from Jellyfin.
- **Phones**: open the address shown on the TV (or scan its QR code). Jukebox buttons, the line, albums,
  and the owner's settings.

The session timer and open hours are SpaCast's own code (`spa/session.py`, `spa/sleep.py`), so both
apps behave the same. Vote rules match `spa/votes.py`.

## 1. Run the brain

On the Jellyfin computer, with Docker Desktop:

```
docker compose -f jukebox/docker-compose.yml up -d --build
```

Or with Python 3.11+ (no Docker):

```
pip install -r jukebox/requirements.txt
python -m jukebox            # listens on port 8097
```

Then open `http://<that computer>:8097` on your phone → **Owner** → choose a PIN →
**Music source**: Jellyfin address (e.g. `http://192.168.68.127:8096`) and an API key
(Jellyfin → Dashboard → API Keys → +) → **Save**. **Test** says how many albums it found.

Windows: allow port 8097 in the firewall the first time it asks.

## 2. Install the TV app (sideload)

Every push to the `jukebox` branch builds `jukebox-tv.apk` (Actions → "Jukebox TV app"; also the
**jukebox-latest** release). Two easy ways onto a Fire TV:

- Put `jukebox-tv.apk` in the brain's data folder, then on the Fire TV open **Downloader** and go to
  `http://<brain>:8097/apk`.
- Or `adb connect <fire-tv-ip>` and `adb install -r jukebox-tv.apk`.

(Fire TV: Settings → My Fire TV → Developer options → install unknown apps for Downloader.)

Open **Jukebox**, type the brain's address. The first TV pairs by itself; more TVs show a 4-digit code
to enter on the phone (Owner → TVs). Menu button or holding OK goes back to the address screen.

## The TV

`/tv` is the 3D jukebox: you look through the cabinet's glass into the box. Every album is a caseless
CD standing in a circular tray; when a song comes up, the robot arm puts the last CD back, the tray
turns, and the arm lays the next CD on the turntable (the music starts when it lands). Under the
window are the selection cards, ten per page.

Remote: ◀ ▶ turn the card pages · ▲ ▼ choose a card · OK plays it next · Back clears.
Play/pause and next on the remote work too.

`/tv?look=classic` is the flat CD carousel (used automatically when the TV has no WebGL).

## Selection cards (card mode)

Owner → Selection cards: turn card mode on and choose what the cards show: All songs, Favorites,
a Jellyfin genre or a Jellyfin playlist (e.g. a "Christmas" playlist). Phones then get page ◀ ▶
(turns the pages on the TV for everyone) and number buttons 1–10. With card mode off, phones use
album letters + song number (B7).

## Credits

Cabinet: “Wurlitzer Jukebox 412” by Osho (https://sketchfab.com/Crysis007-94), CC BY 4.0, shown with
the jukebox's own name plate over the maker's logo. three.js (MIT).

## Codes

Albums get letters in Jellyfin's order (A–Z, then AA, AB…), songs a number: **C2** is the 2nd song
of album C. Type it on the phone keypad.

## Settings worth knowing (Owner page)

Picks per phone per hour, skip votes needed, a join code shown on the TV, line order (most votes or
first come), and what plays when nobody picked (shuffle or favorites).

## Demo library

No music handy? Set the source to **Demo library** (Owner → Music source, or `JUKEBOX_SOURCE=demo`):
320 made-up albums with printed labels and short tunes, enough to fill both carousel rings.

## The mechanism

The CDs stand on edge in a track: a half circle inside the cabinet whose two straight lines run
out through holes in the back wall and round, so the loop holds the whole library (hundreds).
The track moves the chosen disc to the front. A C-shaped grabber closes on the disc's edge from both sides, lifts it out,
swings it forward over its pivot and rolls it flat onto the turntable in front. The pivot has two
axes (swing and roll) and the arm slides in and out as it swings.

## Install on a Windows PC (no Docker)

Open PowerShell as administrator and run:

    irm https://raw.githubusercontent.com/rosenauproductions/spa-media-manager/jukebox/jukebox/install-windows.ps1 | iex

It installs Python 3.12 if needed, puts the jukebox in C:\ProgramData\Jukebox, starts it with
Windows (scheduled task "Jukebox Brain"), opens port 8097 in the firewall and prints the addresses
for your phone and the Fire TV. Run the same line again to update. Log: C:\ProgramData\Jukebox\data\brain.log.

## Music sources

Owner → Music source:

- **Jellyfin**: address + API key. The TV streams straight from Jellyfin.
- **Network share**: a shared folder on a Windows PC or NAS (SMB). Type the computer (or paste
  `\\PC\Share`), the share and folder, and a Windows user and password. Names come from the
  folders (Artist/Album/01 Title.mp3); covers from folder.jpg/cover.jpg. Top folders such as
  *Christmas* show up as categories for the selection cards. Songs stream through the brain.
- **Google Drive folder** (read-only): paste the folder link and the token from
  `rclone authorize "drive"` (same as SpaCast's Drive import).
- **Kodi**: Kodi's web remote address (Settings → Services → Control → allow HTTP), user, password.
- **Music on the TV itself or a USB stick in it**: the Fire TV app reads what Android has indexed
  (it asks once for permission), sends the list and album pictures to the brain, and plays each
  song from its own storage. Only that TV can play them.
- **Folder or USB drive** on the brain's computer, or the **Demo library**.

Rescan reads the whole library again (shares keep a saved list and refresh it every 6 hours).

## TV look

Owner → TV look on a phone: the lights inside the cabinet (bubble tubes with a turning color wheel,
Christmas: lights, a tree, presents, Santa and friends and a train on a shelf; neon, classic warm, dim), falling snow, and the camera (look down from above, from the side,
zoom, and whether it moves in close while the arm works). Changes show on the TV within seconds.

Christmas models: “Stylized Christmas Pack” by WillowBoxArt (sketchfab.com/willowboxart), CC BY 4.0.

## Slow TV? Let the media server draw the 3D

Owner → TV look → **Draw the 3D on the media server**. The brain starts a hidden Edge (or Chrome) on
its own computer that draws the jukebox on that computer's graphics card and sends it to the TV as
live video over the home network (WebRTC, H.264). The TV still plays the music and shows the song
info. The phone shows the media server's frames per second and graphics chip under that switch.
Re-run the Windows install line once so the firewall lets the video out. Code: `stream.py`.
The disc pictures are also put together on the brain into one sheet (`/api/screen/atlas`), made
when the brain starts, so a TV loads one picture instead of one per album.

## Internet radio

Owner → Internet radio: list stations (`name | stream address`), pick one, and set "When nobody
picked" to Internet radio. The brain listens to the station and passes it to the TV about 20 seconds
behind live (`radio.py`). Each song the station announces (ICY StreamTitle) is looked up on Apple's
music search for its cover during those 20 seconds, so the arm loads a disc wearing that cover as
the song starts. A guest's pick, or the "every so many minutes" card song, interrupts the radio.
