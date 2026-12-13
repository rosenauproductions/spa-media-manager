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

## TV remote

◀ ▶ browse the CD carousel · OK open the album · ▲ ▼ pick a song · OK plays it next · Back closes.
Play/pause and next on the remote work too.

## Codes

Albums get letters in Jellyfin's order (A–Z, then AA, AB…), songs a number: **C2** is the 2nd song
of album C. Type it on the phone keypad.

## Settings worth knowing (Owner page)

Picks per phone per hour, skip votes needed, a join code shown on the TV, line order (most votes or
first come), and what plays when nobody picked (shuffle or favorites).
