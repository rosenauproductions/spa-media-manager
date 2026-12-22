# SpaCast Music and Video

A light, self-contained media manager for a Raspberry Pi 3B (or newer) on a TV:

- **Screen:** silent videos and images on HDMI, with playlists, schedules, date windows, enable/disable, "play now", downloads, and a Google Drive drop folder.
- **Music:** plays through the **3.5 mm jack** by default (or HDMI or USB). It has a library (upload, delete, download), playlists, web radio, YouTube audio and Spotify Connect, and it plays to AirPlay speakers (including Sonos).
- **Works offline:** it boots straight into playback with no Wi-Fi or internet. If there's no network, it makes its own Wi-Fi so you can still reach the admin page.
- **One web app** for phone and desktop. It can be installed like an app on iPhone, Android, Windows and Mac, and reached from anywhere through a private Cloudflare link with logins.
- **Easy updates:** tap **Admin → Update now**, or run `sudo ./update.sh`.

It replaces Screenly/Anthias: it's much lighter (no Docker), so the Pi 3's 1 GB of memory is plenty.

---

## 1. Install (about 15 minutes)

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In the Imager settings, set a user name and password, your Wi-Fi, and turn on SSH. A fresh card is cleanest. The installer also works on the old Screenly card and stops Anthias so the two don't fight over the screen.
2. Boot the Pi with internet, then SSH in (`ssh youruser@raspberrypi.local`) and run:

   ```bash
   sudo apt-get install -y git
   git clone https://github.com/rosenauproductions/spa-media-manager.git ~/spa-media-manager
   cd ~/spa-media-manager && sudo ./install.sh
   sudo reboot
   ```

   If the repository is private, the Pi needs a GitHub login to clone and update. The easiest fix is to make the repo public, since it contains no secrets. Your settings, accounts and media live on the Pi in `/var/lib/spa-media-manager`, not in the repo.

3. On your phone or computer, open **http://spacast.local** (or the Pi's IP address, which shows on the TV for 15 seconds after boot). The first visit asks you to **create the admin account**.

## 2. Day-to-day

| Tab | What it does |
| --- | --- |
| **Music** | Now playing, play/pause/skip, volume, **random order** and repeat buttons, the queue (**Mix up** reorders what's coming). **Rate what's playing**: the current song and the last 3, each with ❤️ Favorite (adds it to the Favorites playlist), 👎 Play less (skipped 2 times in 3) and 🚫 Never again (always skipped). A song you start yourself always plays. **All votes** lists and clears them. |
| **Library** | Upload songs, or a **.zip of folders** (Artist / Album / songs, kept as they are; songs already there are skipped), search, **sort** (title, artist, album, folder, genre, year, recently added, length; album/artist/folder views group songs with Play and Select per group), play, add to queue or playlists, download, delete. Paste a **YouTube** link to save its audio, or play it without saving. **Album artwork**: albums with no art get a cover found online (iTunes / MusicBrainz). The album's own art always comes first; **Change** fixes a wrong match, **Use local artwork** forces the album's own art. Found covers are saved as `cover-spacast.jpg`, so your files are never changed. |
| **Playlists** | Music playlists: play, shuffle, rename, remove songs. |
| **Radio** | Internet radio and stream links. Tap to play, or add them to playlists. |
| **Screen** | Videos and images: upload, download, enable/disable, date windows, per-item times, video playlists, schedules, "play now", skip, blank screen. |
| **Speakers** | Choose the **primary speakers**: the 3.5 mm jack, any Sonos speakers, or both. Also has Sonos volumes and Spotify. |
| **Admin** | Updates, **Monitor** (temperature, overheating/power warnings, CPU, memory, storage, video FPS, services), Wi-Fi, hotspot, remote access, users, Google Drive, sound card, clock, backup, logs, reboot. |

**Session timer (Music tab):** tap 30–120 min. The music eases in, gets softer in the last minutes and fades out at the end, then the volume is put back for next time. **+5 / +10 min** and **End now** while it runs. Optional: the time left, small in a corner of the TV.

**Appointments (Admin → Hours & bookings):** paste your booking calendar's private iCal (.ics) link (Google Calendar, Square, Acuity, Vagaro, MassageBook, Calendly…). The Music tab shows who's next with a one-tap **Start** for its length; optionally "Next: 3:00 PM" on the TV in the hour before, and the session timer can start by itself when an appointment begins. Choose **Time only** if clients can see the TV.

**Open hours (Admin → Hours & bookings):** outside them the music fades out, the TV goes black and (with HDMI-CEC turned on in the TV) the TV goes to standby; at opening time it all comes back. **Sleep now / Wake up now** overrides until the next change.

**Always play (Music tab):** music all day, looping forever (random order if you like). Every 15 s SpaCast checks it is really playing (song time moving, repeat on, a speaker on, volume above 0) and fixes it if not; the card shows a green tick, when it last checked and the last fix. It stays quiet on purpose during closed hours, Spotify, AirPlay/Bluetooth from a phone and videos with sound, and after you press pause it starts again after 10 min (or your choice, or never).

**How songs change (Music tab):** crossfade between songs (0–12 s) and soft pause/play.

**Auto recovery:** stuck music is skipped and then the music player restarted; a frozen screen player is restarted by systemd; crashed services come back by themselves; old half-finished uploads are cleaned up and low storage is flagged. Everything it did is listed in **Admin → Monitor → Auto-fixes**.

**AirPlay to SpaCast (Speakers tab):** iPhones, iPads and Macs see "SpaCast" in their AirPlay list. **Music only** (default) plays their music on SpaCast's speakers. **Music and screen mirroring** also shows their screen on the TV (UxPlay; the video is handed to SpaCast's screen player, so your videos come back when they stop). SpaCast's own music pauses while they play and carries on afterwards. **Off** hides SpaCast from AirPlay.

**Bluetooth to SpaCast (Speakers tab, off by default):** phones play to SpaCast like a Bluetooth speaker. Tap **Pair a phone** to let a new phone pair for 3 minutes; paired phones reconnect any time. **Music only** (default) plays a phone's sound only while it reports music playing (AVRCP), so notification sounds stay silent; calls are never offered. Turning it on the first time needs one reboot (the faster-boot setup had the Bluetooth chip off).

**TV edges (Screen → Screen settings):** if the TV cuts off the edges, tap **Show the edge test on the TV** and move the sliders (all edges together, or each one) until the whole frame shows. Videos, pictures, the logo, the CD overlay and on-screen text all move inside, live, no restart. Better still if the TV has it: "Just Scan" / "Screen Fit" / "Overscan off".

**Videos never make sound.** Music owns the speakers.

**Nothing to play?** The TV shows the SpaCast logo with the web address and a QR code to scan. When the setup Wi-Fi is on, it shows step-by-step instructions to join it, with a QR code for the Wi-Fi itself. Upload your own logo in **Screen → Branding**.

**Long song titles** scroll sideways on the TV (and on the Music tab) instead of being cut off; Screen → Now playing → "Scroll long titles".

**Logo on screen:** in **Screen → Branding** you can show your logo in a corner on top of every video and picture. Pick the corner, size, opacity and distance from the edge, with a live preview.

**Brand intro (Screen → Branding):** pick a video and SpaCast plays it with its own animation on top: the screen dims, a big CD case (with the intro cover) slides in from the left, the CD comes out, spins up to full speed and goes back in, while "You are listening to / SpaCast / Video and Music System / spacast.ashurose.com" fades in beside it. The case then slides away, the video plays to its end, and the screen goes back to normal (the now-playing CD comes back for the song that's on). Plays at power-on, every N minutes if you like, or with **Play on the TV now**. The words, the cover picture and the case size can be changed.

**Fades:** videos and pictures fade in from black and out to black (1 s; on by default, Screen → Screen settings). Each video can override it (Edit → Fade in and out).

**Now playing (CD animation):** in **Screen → Now playing**, turn on an overlay that plays when a song starts: a CD case with the album cover slides in, the CD comes out and spins, then goes back in. You can set the corner, size, how far the CD comes out, spin time and speed, how long it stays, which song info shows (title, artist, album, time), opacity and smoothness. It has a live preview and a "Show it on the TV now" button.

**TV picture:** in **Screen → Screen settings**, choose the resolution (720p is smoothest on a Pi 3), fit (Fill removes black bars), decoding and drawing mode. Turn on the **FPS meter** to see frames per second and dropped frames on the TV and in the page.

**Schedules:** each schedule plays one video playlist on chosen days between two times (an end time before the start time runs overnight). The first matching schedule wins. When nothing matches, the **default playlist** plays. Disabled items and items outside their dates never play.

**Optimize videos for this Pi:** in **Screen → Screen settings**, SpaCast makes a copy of each video that's exactly right for the Pi at each TV resolution you use (720p and 1080p by default): H.264, the TV's size, 30 fps or less, a steady bitrate. The screen plays the copy that matches your TV picture setting. Originals are kept, and a video that's already perfect isn't copied. New uploads are done automatically in the background, using the Pi's hardware encoder.

**Video sound:** off by default, so the music is the only sound. Turn it on for all videos (Screen settings) or for one video (Edit). While a video with sound plays, the music pauses, then picks up again.

**Video tips for a Pi 3:** H.264 MP4 at 1080p or lower, 30 fps or less, plays smoothly. 60 fps is often too much. 4K or HEVC/H.265 will stutter, and the app warns you when a file looks like that. "Download to Pi" automatically picks an H.264 version when a site offers one.

## 3. At a new location (no known Wi-Fi)

Playback starts as normal. After about 2 minutes with no network, the Pi turns on its own Wi-Fi:

- Network: **SpaCast**, password **spacast123**. Change both in Admin → Wi-Fi & remote.
- Join it on your phone and open **http://10.42.0.1**.
- Go to **Admin → Wi-Fi & remote → Scan**, pick the venue's Wi-Fi and enter its password. The Pi joins it and drops the hotspot, so switch your phone to the same Wi-Fi and open http://spacast.local. If the password was wrong, the hotspot comes back within a couple of minutes.

The TV briefly shows how to reach the admin page whenever the network changes. It never interrupts what's playing.

**Clock:** schedules need the right time, and offline the Pi can't fetch it. Use **Admin → Set Pi clock from this device**, or add a DS3231 RTC clock module (about $5) so it keeps time unplugged.

## 4. Spotify, YouTube and Sonos

- **Spotify** (needs **Spotify Premium**):
  - **Sign in once:** on the Music page, SpaCast shows a short code. Enter it at spotify.com/pair on your phone or computer (Google, Apple and Facebook logins work). SpaCast never sees your password.
  - **Paste a link:** paste any Spotify playlist, album or song link on the Music page and tap Play, or Save it for one-tap play later. "Show my Spotify playlists" lists your account's playlists.
  - **From your phone:** in the Spotify app, tap the speaker icon and choose **SpaCast**.
  - Spotify and SpaCast music take turns: starting one pauses the other.
  - **If Spotify fails** (internet down, signed out, or it stops), local music starts automatically. Choose what plays in **Speakers → Spotify**.
  - Spotify plays through the built-in output. To use Spotify on Sonos, pick the Sonos speaker in Spotify directly.
- **YouTube audio:** paste a link in Library. The audio is saved to the `YouTube` folder. It occasionally breaks when YouTube changes things, and **Update** refreshes the downloader (yt-dlp). For personal use; downloading is against YouTube's terms.
- **AirPlay speakers (including Sonos):** tick them under **Speakers → AirPlay speakers**. SpaCast sends the music through [OwnTone](https://owntone.github.io/owntone-server/), a couple of seconds behind the built-in output. HomePods, AirPlay TVs and any other AirPlay 2 speaker work the same way.
- **Sonos (direct):** older Sonos speakers without AirPlay can be ticked under **Sonos (direct)** instead. SpaCast streams to them over your network. Pick a speaker in one list, not both.
- **Built-in output:** choose the 3.5 mm jack, **HDMI (the TV's speakers)** or a USB sound card in **Speakers** or **Admin → Music output**. Videos stay silent either way. On HDMI, SpaCast music and Spotify take turns rather than mixing.

## 5. Google Drive drop folder

Put videos or images in a Drive folder, and the Pi copies new ones in whenever it's online. It checks every 15 minutes by default. The Pi's library stays the main copy, and nothing on Drive is changed.

Setup is in **Admin → Google Drive**. In short: install [rclone](https://rclone.org/downloads/) on any computer and run
`rclone authorize "drive" "eyJzY29wZSI6ImRyaXZlLnJlYWRvbmx5In0"` (read-only access). Then paste the token it prints into the admin page, along with the folder's link.

## 6. Remote access from anywhere (safely)

Remote access uses a free **Cloudflare Tunnel**. The Pi makes an outgoing connection to Cloudflare, so nothing is opened on the router and only the SpaCast web page is reachable. SSH, the music service and the Sonos stream are **not** exposed.

**Permanent link (recommended), one time, about 10 minutes:**

1. Create a free Cloudflare account and add a domain you own (a cheap one is fine).
2. Cloudflare dashboard → **Zero Trust → Networks → Tunnels → Create a tunnel** (type *Cloudflared*). Name it `spacast`.
3. Copy the token from the install command it shows (the long string after `--token`).
4. In the tunnel's **Public hostname** tab, add a hostname such as `spa.yourdomain.com` with service **HTTP → `localhost:80`**.
5. **Lock it down with Cloudflare Access** (free for up to 50 people): Zero Trust → **Access → Applications → Add → Self-hosted**, domain `spa.yourdomain.com`. Add a policy **Allow → Emails →** the addresses you invite. Visitors must then enter a one-time code emailed to them *before* anything reaches the Pi.
6. In SpaCast: **Admin → Wi-Fi & remote → Remote access**, paste the token and your address, then tap **Turn on**.

Invite people in **Admin → Users** (and add their email to the Cloudflare Access policy). A **Member** can control music and the screen. An **Admin** can also change system settings.

**Quick test link:** "Start quick link" gives a random `trycloudflare.com` address with no account needed. It changes on every restart and can't use Cloudflare Access, so use it only to try things out.

### Security, in layers

1. No open ports on your router (outbound tunnel only); only the web page goes through it.
2. Cloudflare Access emails a one-time code to invited addresses before anything reaches the Pi.
3. SpaCast's own login: scrypt-hashed passwords, a lockout after 10 wrong tries, signed 30-day session cookies (changing a password logs out old sessions), and admin/member roles. Remote visitors **always** have to log in.
4. Requests from other websites are blocked (CSRF guard and strict security headers). Uploads and downloads can't leave their folders. The app runs as a normal user, and root actions go through one small, checked script (`bin/spa-admin`).
5. Automatic security updates are on (`unattended-upgrades`).
6. **Your part:** change the Pi's own login password (`passwd`), or turn SSH off if you don't use it (`sudo systemctl disable --now ssh`).

## 7. Install as an app

**Admin → Install app** shows the steps for the device you're on:

- **iPhone/iPad:** Safari → Share → *Add to Home Screen*.
- **Android:** Chrome → ⋮ → *Install app* / *Add to Home screen*.
- **Windows:** Chrome/Edge install icon in the address bar, or download the `SpaCast.url` desktop shortcut.
- **Mac:** Safari → File → *Add to Dock*, or download the `SpaCast.webloc` shortcut.

The fullest app install (offline shell, app window) needs https, which your remote link provides.

## 8. Updating

- **Admin → Check for updates / Update now**, or
- SSH: `cd ~/spa-media-manager && sudo ./update.sh`

An update pulls the newest version from GitHub, refreshes Python packages (including yt-dlp) and restarts the services. Your media and settings are untouched. **Admin → Backup** downloads your settings, schedules and playlists.

## 9. Troubleshooting

- **Boot logo:** the TV shows the SpaCast logo from power-on, then a progress bar with what's starting (Wi-Fi and address, music, admin page, Spotify, AirPlay, screen), during restarts and updates, and while rebooting; Linux boot text is hidden. To turn it off, install with `SPA_SPLASH=0`.
- **Unplugging:** Admin → General → *Shut down to unplug safely*. The page and the TV say "Safe to unplug" when it's done (or wait for the Pi's green light to stop flashing). Pulling the plug while it runs can damage the SD card.
- **Power cuts:** setup files (settings, videos list, users, streams) are written safely (temporary file + rename, flushed to the card) and each keeps a `.last-good` copy that comes back by itself if a file is ever damaged (listed in Admin → Monitor → Auto-fixes). Status that changes every few seconds lives in memory (`/dev/shm/spacast`), the system log is capped at 40 MB, the card is checked at boot, and a settings backup is saved on the Pi every week (Admin → General → Backup; the newest 4 are kept). A High Endurance SD card helps most.
- **TV profile:** if the Pi can't read the TV's profile over HDMI (no HDMI sound, screen blanks), the installer switches to a fixed HD TV profile with stereo sound. Screen settings → *TV profile* switches it back (`sudo spa-admin tv-profile off`).
- **Faster boot:** the installer turns off services SpaCast doesn't use (Bluetooth, modem manager, printers, waiting for the network, and a few more; listed in `/etc/spacast-trimmed`). `sudo spa-admin untrim` turns them back on, and installing with `SPA_TRIM=0` skips this.
- **Admin → Logs → Download report** saves one text file with health, all logs and warnings (secrets masked). Over SSH: `sudo spa-admin diag > ~/spacast-report.txt`.
- **Admin → Logs** shows each service's log. Over SSH: `journalctl -u spa-web -u spa-player -u mpd -e`.
- No sound from the jack: Admin → Music output → choose `Headphones`. If it hisses, a cheap USB sound card sounds better; pick it there.
- Black screen: Admin → *Restart screen player*. Check that some items are enabled and in their date window, and that the screen isn't blanked.
- Find the Pi: it shows its address on the TV after boot. Or try http://spacast.local, or look in your router's device list.

## How it's built

| Part | What |
| --- | --- |
| `spa/web.py` | FastAPI web app and JSON API (`/api/docs` when logged in) |
| `spa/player.py` | Screen player: one `mpv` on HDMI via DRM, `--no-audio`, controlled over IPC |
| `spa/library.py` | Video library, playlists, schedules, "what's on screen now" |
| `spa/music.py` | MPD (Music Player Daemon) wrapper |
| `spa/outputs.py`, `spa/sonos.py` | Primary-speaker manager and Sonos control (SoCo + MPD's MP3 stream) |
| `spa/youtube.py`, `spa/media_tools.py` | yt-dlp audio and video downloads, ffprobe checks, thumbnails |
| `spa/drive.py` | Google Drive drop folder (rclone, read-only) |
| `spa/auth.py` | Accounts, sessions, roles |
| `bin/spa-admin`, `bin/spa-hotspot` | Root helpers: Wi-Fi, hotspot, audio card, clock, remote, update |
| `system/` | systemd units, MPD and ALSA config templates |

Development: `pip install -r requirements-dev.txt && pytest`.
