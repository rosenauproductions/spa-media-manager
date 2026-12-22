#!/bin/bash
# SpaCast Music and Video installer for Raspberry Pi OS Lite (Bookworm or newer; 64-bit recommended).
#   git clone https://github.com/rosenauproductions/spa-media-manager.git ~/spa-media-manager
#   cd ~/spa-media-manager && sudo ./install.sh
# Safe to run again; update.sh runs it with --update.
set -euo pipefail

APP="$(cd "$(dirname "$0")" && pwd)"
MODE=${1:-install}
MODE=${MODE#--}  # update.sh passes --update
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo ./install.sh"; exit 1; }

if [ -f /etc/spa-media-manager.env ]; then . /etc/spa-media-manager.env; fi
SPA_USER=${SPA_USER:-${SUDO_USER:-$(stat -c %U "$APP")}}
SPA_DATA=${SPA_DATA:-/var/lib/spa-media-manager}
STREAM_PORT=8000
# During updates the TV shows an update screen fed by this file (see update.sh, spa/splash.py).
UPDATE_STATUS=/run/spacast-update.json
STEP_N=0
STEP_TOTAL=$(cat "$SPA_DATA/state/update-steps" 2>/dev/null || grep -cE '^\s*say "' "$0" || echo 10)
update_status() {  # update_status KEY=VALUE...  (merged into the file; no-op when no update runs)
  [ "$MODE" = update ] && [ -f "$UPDATE_STATUS" ] || return 0
  python3 - "$UPDATE_STATUS" "$@" <<'PY' 2>/dev/null || true
import json, sys
f = sys.argv[1]
try:
    d = json.load(open(f))
except Exception:
    d = {}
for kv in sys.argv[2:]:
    k, v = kv.split("=", 1)
    d[k] = int(v) if v.isdigit() else v
json.dump(d, open(f, "w"))
PY
}
say() {
  printf '\n\033[1;36m==> %s\033[0m\n' "$*"
  STEP_N=$((STEP_N + 1))
  update_status "step=$*" "n=$STEP_N" "total=$STEP_TOTAL"
}
finish_update() {  # keep how the last update went for the Admin page, then drop the live status
  local code=$?
  python3 - "$UPDATE_STATUS" "$SPA_DATA/state/last-update.json" "$code" <<'PY' 2>/dev/null || true
import json, sys, time
src, out, code = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    d = json.load(open(src))
except Exception:
    d = {}
d.update(finished=int(time.time()), ok=code == 0, code=code)
json.dump(d, open(out, "w"))
PY
  rm -f "$UPDATE_STATUS"
}
if [ "$MODE" = update ]; then trap finish_update EXIT; fi
render() {  # render TEMPLATE DEST
  sed -e "s|@USER@|$SPA_USER|g" -e "s|@APP@|$APP|g" -e "s|@DATA@|$SPA_DATA|g" \
      -e "s|@STREAM_PORT@|$STREAM_PORT|g" "$1" > "$2"
}
[ "$SPA_USER" != root ] || { echo "Run as a normal user with sudo, not as root."; exit 1; }

# ---------------------------------------------------------------- packages
PKGS="fonts-dejavu-core v4l-utils mpv mpd mpc ffmpeg python3-venv python3-pip git alsa-utils avahi-daemon network-manager iw rclone fake-hwclock curl unattended-upgrades"
missing=""
for p in $PKGS; do dpkg -s "$p" >/dev/null 2>&1 || missing="$missing $p"; done
if [ -n "$missing" ]; then
  say "Installing packages:$missing"
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y $missing
fi

# cloudflared (remote access). Optional; skipped quietly when offline.
if ! command -v cloudflared >/dev/null; then
  arch=$(dpkg --print-architecture)
  say "Installing cloudflared (remote access)"
  if curl -fsSL -o /tmp/cloudflared.deb \
      "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-${arch}.deb"; then
    dpkg -i /tmp/cloudflared.deb || true
  else
    echo "Could not download cloudflared; remote access will be unavailable until the next update."
  fi
fi

# Spotify via go-librespot: Spotify Connect plus a local API, so SpaCast can start a playlist
# from a pasted link and fall back to local music. Needs Spotify Premium. SPA_SPOTIFY=0 to skip.
if [ "${SPA_SPOTIFY:-1}" = 1 ]; then
  for pkgs in "libogg0 libvorbis0a libvorbisfile3 libflac14 libmpg123-0t64 libasound2t64" \
              "libogg0 libvorbis0a libvorbisfile3 libflac12 libmpg123-0 libasound2"; do
    DEBIAN_FRONTEND=noninteractive apt-get install -y $pkgs >/dev/null 2>&1 && break
  done
  want_glr=0
  [ -x /usr/local/bin/go-librespot ] || want_glr=1
  [ "$MODE" = update ] && [ ! -f /usr/local/lib/go-librespot.version ] && want_glr=1
  if [ "$want_glr" = 1 ] || [ "${SPA_SPOTIFY_REFRESH:-0}" = 1 ]; then
    say "Installing go-librespot (Spotify)"
    case "$(uname -m)" in aarch64|arm64) a="arm64" ;; armv7l|armv6l) a="arm" ;; x86_64) a="x86_64|amd64" ;; *) a="$(uname -m)" ;; esac
    rel=$(curl -fsSL https://api.github.com/repos/devgianlu/go-librespot/releases/latest || true)
    url=$(printf '%s' "$rel" | A="$a" python3 -c '
import json, os, re, sys
try:
    d = json.load(sys.stdin)
except Exception:
    sys.exit()
arch = re.compile(os.environ["A"])
for x in d.get("assets", []):
    n = x["name"].lower()
    if "linux" in n and arch.search(n) and n.endswith((".tar.gz", ".tgz")):
        print(x["browser_download_url"]); break' || true)
    tag=$(printf '%s' "$rel" | python3 -c 'import json,sys
try: print(json.load(sys.stdin).get("tag_name",""))
except Exception: pass' || true)
    tmp=$(mktemp -d)
    if [ -n "$url" ] && curl -fsSL -o "$tmp/glr.tgz" "$url" && tar -xzf "$tmp/glr.tgz" -C "$tmp" \
        && bin=$(find "$tmp" -type f -name go-librespot | head -1) && [ -n "$bin" ]; then
      install -m 0755 "$bin" /usr/local/bin/go-librespot
      echo "$tag" > /usr/local/lib/go-librespot.version
      echo "go-librespot $tag installed"
    else
      echo "Could not download go-librespot; Spotify will use raspotify (phone only) if it's installed."
    fi
    rm -rf "$tmp"
  fi
  if [ ! -x /usr/local/bin/go-librespot ] && ! dpkg -s raspotify >/dev/null 2>&1; then
    say "Installing raspotify (Spotify Connect fallback)"
    curl -fsSL https://dtcooper.github.io/raspotify/install.sh | sh || echo "raspotify install failed; Spotify will be unavailable."
  fi
fi

# AirPlay out (OwnTone: plays SpaCast music to Sonos/HomePod/AirPlay speakers). SPA_AIRPLAY=0 to skip.
if [ "${SPA_AIRPLAY:-1}" = 1 ]; then
  if ! dpkg -s owntone >/dev/null 2>&1; then
    say "Installing OwnTone (AirPlay speakers, incl. Sonos)"
    codename=$(. /etc/os-release && echo "$VERSION_CODENAME")
    if curl -fsSL https://raw.githubusercontent.com/owntone/owntone-apt/refs/heads/master/repo/rpi/owntone.gpg \
         | gpg --dearmor --yes -o /usr/share/keyrings/owntone-archive-keyring.gpg; then
      echo "deb [signed-by=/usr/share/keyrings/owntone-archive-keyring.gpg] http://www.gyfgafguf.dk/raspbian/owntone/ $codename contrib" \
        > /etc/apt/sources.list.d/owntone.list
      (apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y owntone) || echo "OwnTone install failed; AirPlay speakers unavailable for now."
    fi
  fi
  # AirPlay *to* SpaCast: shairport-sync (music) and UxPlay (music + screen mirroring).
  # Which one runs is chosen in Admin (Speakers → AirPlay to SpaCast); SPA_AIRPLAY_IN=0 skips both.
  if [ "${SPA_AIRPLAY_IN:-1}" = 1 ]; then
    ap_missing=""
    for p in shairport-sync uxplay gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-alsa; do
      dpkg -s "$p" >/dev/null 2>&1 || ap_missing="$ap_missing $p"
    done
    if [ -n "$ap_missing" ]; then
      say "Installing AirPlay receiver (iPhone → SpaCast):$ap_missing"
      DEBIAN_FRONTEND=noninteractive apt-get install -y $ap_missing || echo "AirPlay receiver install failed; try Update again later."
    fi
  fi
fi

# yt-dlp needs a JavaScript runtime (deno) for YouTube. Available for 64-bit Pi OS only.
if [ "$(uname -m)" = aarch64 ] && ! command -v deno >/dev/null && [ ! -x /usr/local/bin/deno ]; then
  say "Installing deno (helps YouTube downloads)"
  curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh -s -- -y >/dev/null 2>&1 || echo "deno install skipped"
fi

# ---------------------------------------------------------------- python app
say "Setting up the app (Python packages)"
sudo -u "$SPA_USER" python3 -m venv "$APP/.venv"
sudo -u "$SPA_USER" "$APP/.venv/bin/pip" install --quiet --upgrade pip
sudo -u "$SPA_USER" "$APP/.venv/bin/pip" install --quiet --upgrade -r "$APP/requirements.txt" \
  || echo "pip install had problems (offline?). Existing packages kept."

# ---------------------------------------------------------------- folders & user
say "Folders and permissions"
mkdir -p "$SPA_DATA"/{music/Uploads,music/YouTube,signage,thumbs,state,playlists,mpd,tmp} /etc/spa-media-manager
chown -R "$SPA_USER:$SPA_USER" "$SPA_DATA"
chmod 750 "$SPA_DATA"
usermod -aG audio,video,render,input,tty,systemd-journal "$SPA_USER"
cat > /etc/spa-media-manager.env <<EOF
SPA_USER=$SPA_USER
SPA_APP=$APP
SPA_DATA=$SPA_DATA
EOF

install -m 0755 -o root -g root "$APP/bin/spa-admin" /usr/local/sbin/spa-admin
install -m 0755 -o root -g root "$APP/bin/spa-hotspot" /usr/local/sbin/spa-hotspot
mkdir -p /usr/lib/systemd/system-shutdown
install -m 0755 -o root -g root "$APP/system/spacast-shutdown-hook" /usr/lib/systemd/system-shutdown/spacast-safe
install -m 0755 -o root -g root "$APP/system/spotify-event.sh" /usr/local/bin/spa-spotify-event
render "$APP/system/sudoers" /tmp/spa-sudoers
visudo -cf /tmp/spa-sudoers >/dev/null && install -m 0440 /tmp/spa-sudoers /etc/sudoers.d/spa-media-manager

# ---------------------------------------------------------------- audio: 3.5 mm jack by default
say "Audio: music output (keeps your choice: jack, HDMI or USB)"
CONFIG_TXT=/boot/firmware/config.txt; [ -f "$CONFIG_TXT" ] || CONFIG_TXT=/boot/config.txt
if [ -f "$CONFIG_TXT" ] && ! grep -q '^dtparam=audio=on' "$CONFIG_TXT"; then
  echo 'dtparam=audio=on' >> "$CONFIG_TXT"
fi
CARD=""
if [ -f /etc/asound.conf ]; then CARD=$(grep -oE '(hw|hdmi):CARD=[^,"]*' /etc/asound.conf | head -1 | cut -d= -f2 || true); fi
if [ -z "$CARD" ]; then
  if grep -q '\[Headphones' /proc/asound/cards 2>/dev/null; then CARD=Headphones
  else CARD=$(awk -F'[][]' '/^ *[0-9]+ \[/ && $2 !~ /vc4hdmi|HDMI/ {gsub(/ /,"",$2); print $2; exit}' /proc/asound/cards)
  fi
  CARD=${CARD:-Headphones}
fi
ASOUND_TPL="$APP/system/asound.conf"
case "$CARD" in *[Hh][Dd][Mm][Ii]*) ASOUND_TPL="$APP/system/asound-hdmi.conf" ;; esac
sed "s/@CARD@/$CARD/g" "$ASOUND_TPL" > /etc/asound.conf
amixer -q -c "$CARD" sset PCM 100% unmute 2>/dev/null || true
alsactl store 2>/dev/null || true

# AirPlay pipe: MPD writes music here, OwnTone reads it.
mkdir -p /srv/spacast-airplay
chown "$SPA_USER:$SPA_USER" /srv/spacast-airplay; chmod 755 /srv/spacast-airplay
[ -p /srv/spacast-airplay/SpaCast ] || { rm -f /srv/spacast-airplay/SpaCast; mkfifo -m 0666 /srv/spacast-airplay/SpaCast; }
chown "$SPA_USER:$SPA_USER" /srv/spacast-airplay/SpaCast
if dpkg -s owntone >/dev/null 2>&1; then
  # Some OwnTone packages don't create their user; without it OwnTone won't start.
  id owntone >/dev/null 2>&1 || useradd --system --no-create-home --home-dir /var/cache/owntone --shell /usr/sbin/nologin owntone
  usermod -a -G audio owntone 2>/dev/null || true
  mkdir -p /var/cache/owntone; chown -R owntone: /var/cache/owntone
  touch /var/log/owntone.log; chown owntone: /var/log/owntone.log
  [ -f /etc/owntone.conf.orig ] || cp /etc/owntone.conf /etc/owntone.conf.orig 2>/dev/null || true
  install -m 0644 "$APP/system/owntone.conf" /etc/owntone.conf
  systemctl enable owntone >/dev/null 2>&1; systemctl restart owntone || true
fi
if dpkg -s shairport-sync >/dev/null 2>&1; then
  install -m 0755 -o root -g root "$APP/system/airplay-in.sh" /usr/local/bin/spa-airplay-in
  [ -f /etc/shairport-sync.conf.orig ] || cp /etc/shairport-sync.conf /etc/shairport-sync.conf.orig 2>/dev/null || true
fi
# Bluetooth to SpaCast (phones play to it like a Bluetooth speaker). Off unless turned on in Admin.
BT_IN=$(python3 -c "import json;print(1 if json.load(open('$SPA_DATA/settings.json')).get('bluetooth_in',{}).get('enabled') else 0)" 2>/dev/null || echo 0)
BT_NAME=$(python3 -c "import json;print(json.load(open('$SPA_DATA/settings.json')).get('bluetooth_in',{}).get('name','SpaCast'))" 2>/dev/null || echo SpaCast)
if [ "${SPA_BLUETOOTH_IN:-1}" = 1 ]; then
  bt_missing=""; for p in bluez bluez-alsa-utils bluez-tools; do dpkg -s "$p" >/dev/null 2>&1 || bt_missing="$bt_missing $p"; done
  if [ -n "$bt_missing" ]; then
    say "Installing Bluetooth receiver (phones → SpaCast):$bt_missing"
    DEBIAN_FRONTEND=noninteractive apt-get install -y $bt_missing || echo "Bluetooth install failed; try Update again later."
  fi
  getent group bluetooth >/dev/null && usermod -aG bluetooth "$SPA_USER" || true  # read phones' play/pause state
  for u in spa-bt-aplay spa-bt-agent; do install -m 0644 "$APP/system/$u.service" /etc/systemd/system/$u.service; done
  systemctl daemon-reload
  # bluez-alsa-utils turns its own services on when installed; SpaCast decides.
  if [ "$BT_IN" = 1 ]; then /usr/local/sbin/spa-admin bluetooth on "$BT_NAME" || true
  else systemctl disable --now bluealsa bluealsa-aplay spa-bt-aplay spa-bt-agent >/dev/null 2>&1 || true; fi
fi
# Turn on the AirPlay receiver the way Admin has it (default: music only).
AP_IN=$(python3 -c "import json;a=json.load(open('$SPA_DATA/settings.json')).get('airplay_in',{});print(a.get('mode','music'),a.get('name','SpaCast'))" 2>/dev/null || echo "music SpaCast")
render "$APP/system/spa-airplay-screen.service" /etc/systemd/system/spa-airplay-screen.service
systemctl daemon-reload
# shellcheck disable=SC2086
/usr/local/sbin/spa-admin airplay-in ${AP_IN%% *} "${AP_IN#* }" || true

# MPD (music)
[ -f /etc/mpd.conf.orig ] || cp /etc/mpd.conf /etc/mpd.conf.orig 2>/dev/null || true
render "$APP/system/mpd.conf" /etc/mpd.conf
systemctl disable --now mpd.socket >/dev/null 2>&1 || true
# Debian also ships a per-user MPD (socket on port 6600) that starts when you log in over SSH
# or Raspberry Pi Connect. It steals SpaCast's port, so turn it off for every user.
systemctl --global disable mpd.socket mpd.service >/dev/null 2>&1 || true
SPA_UID=$(id -u "$SPA_USER")
if [ -d "/run/user/$SPA_UID" ]; then
  sudo -u "$SPA_USER" XDG_RUNTIME_DIR="/run/user/$SPA_UID" systemctl --user disable --now mpd.socket mpd.service >/dev/null 2>&1 || true
fi
systemctl enable mpd.service >/dev/null 2>&1
if command -v ss >/dev/null && ss -ltn 'sport = :6600' | grep -q LISTEN && ! systemctl is-active --quiet mpd.service; then
  echo "Port 6600 is in use by: $(ss -ltnp 'sport = :6600' | grep -o 'users:(([^)]*' | head -1)"
fi
if ! systemctl restart mpd.service; then
  # Last resort: free the port from OwnTone or a leftover per-user MPD, then try again.
  if ss -ltnp 'sport = :6600' 2>/dev/null | grep -q owntone; then systemctl stop owntone; fi
  pkill -u "$SPA_USER" -x mpd 2>/dev/null || true
  sleep 3
  systemctl reset-failed mpd.service 2>/dev/null || true
  if ! systemctl restart mpd.service; then
    echo "Music player (MPD) didn't start. Its last messages:"
    journalctl -u mpd.service -n 15 --no-pager -o cat || true
  fi
fi

# Spotify settings
SPOT_DIR="$SPA_DATA/spotify"
if [ -x /usr/local/bin/go-librespot ]; then
  mkdir -p "$SPOT_DIR"
  name=$(python3 -c "import json;print(json.load(open('$SPA_DATA/settings.json')).get('spotify_name','SpaCast'))" 2>/dev/null || echo SpaCast)
  [ -f "$SPOT_DIR/config.yml" ] || sed "s/@NAME@/$name/" "$APP/system/go-librespot.yml" > "$SPOT_DIR/config.yml"
  chown -R "$SPA_USER:$SPA_USER" "$SPOT_DIR"; chmod 700 "$SPOT_DIR"
  render "$APP/system/spa-spotify.service" /etc/systemd/system/spa-spotify.service
  systemctl daemon-reload
  # One Spotify speaker only: go-librespot replaces raspotify.
  systemctl disable --now raspotify >/dev/null 2>&1 || true
  if [ ! -f "$SPA_DATA/state/spotify-off" ]; then
    systemctl enable spa-spotify.service >/dev/null 2>&1; systemctl restart spa-spotify.service || true
  fi
elif [ -f /etc/raspotify/conf ]; then
  sed -i -e '/^#\?LIBRESPOT_BACKEND=/d' -e '/^#\?LIBRESPOT_DEVICE=/d' -e '/^#\?LIBRESPOT_ONEVENT=/d' \
         -e '/^#\?LIBRESPOT_BITRATE=/d' /etc/raspotify/conf
  grep -q '^LIBRESPOT_NAME=' /etc/raspotify/conf || echo 'LIBRESPOT_NAME="SpaCast"' >> /etc/raspotify/conf
  cat >> /etc/raspotify/conf <<'EOF'
LIBRESPOT_BACKEND="alsa"
LIBRESPOT_DEVICE="spa_out"
LIBRESPOT_BITRATE="320"
LIBRESPOT_ONEVENT="/usr/local/bin/spa-spotify-event"
EOF
  systemctl is-enabled --quiet raspotify && systemctl restart raspotify || true
fi

# ---------------------------------------------------------------- boot without network
say "Boot: never wait for network, screen stays clean"
systemctl disable NetworkManager-wait-online.service systemd-networkd-wait-online.service >/dev/null 2>&1 || true
CMDLINE=/boot/firmware/cmdline.txt; [ -f "$CMDLINE" ] || CMDLINE=/boot/cmdline.txt
if [ -f "$CMDLINE" ]; then
  for opt in consoleblank=0 logo.nologo vt.global_cursor_default=0; do
    grep -q "$opt" "$CMDLINE" || sed -i "1 s/\$/ $opt/" "$CMDLINE"
  done
fi
# Friendly name: http://spacast.local works on most phones and computers.
if [ "$(hostname)" = raspberrypi ] && [ "$MODE" = install ]; then
  hostnamectl set-hostname spacast
  sed -i 's/\braspberrypi\b/spacast/g' /etc/hosts
fi
systemctl enable --now avahi-daemon >/dev/null 2>&1 || true

# ---------------------------------------------------------------- power-cut safety
say "Power-cut safety: small system logs, check the card at boot"
mkdir -p /etc/systemd/journald.conf.d
cat > /etc/systemd/journald.conf.d/spacast.conf <<'EOF2'
# SpaCast: keep the system log small so it can't fill or churn the SD card.
[Journal]
SystemMaxUse=40M
SystemMaxFileSize=8M
RuntimeMaxUse=16M
MaxRetentionSec=1month
EOF2
systemctl restart systemd-journald >/dev/null 2>&1 || true
journalctl --vacuum-size=40M >/dev/null 2>&1 || true
# Repair the file system by itself at boot after a power cut (Pi OS normally has this already).
if [ -f "$CMDLINE" ] && ! grep -q 'fsck.repair' "$CMDLINE"; then
  sed -i "1 s/\$/ fsck.repair=yes/" "$CMDLINE"
fi

# Turn off Screenly / Anthias if it's here (not deleted; just stopped).
if systemctl list-unit-files 2>/dev/null | grep -q '^anthias'; then
  say "Stopping Anthias (Screenly) so it doesn't fight for the screen"
  systemctl disable --now anthias-wifi-connect.timer >/dev/null 2>&1 || true
fi
if command -v docker >/dev/null && docker ps -a --format '{{.Names}}' 2>/dev/null | grep -qi -e anthias -e screenly; then
  docker ps -a --format '{{.Names}}' | grep -i -e anthias -e screenly | xargs -r docker update --restart=no >/dev/null || true
  docker ps --format '{{.Names}}' | grep -i -e anthias -e screenly | xargs -r docker stop >/dev/null || true
fi

# Automatic security updates.
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true

# ---------------------------------------------------------------- faster boot
# Turn off things SpaCast never uses. Each one is listed in /etc/spacast-trimmed so
# `sudo spa-admin untrim` can turn them back on. SPA_TRIM=0 skips this.
if [ "${SPA_TRIM:-1}" = 1 ]; then
  say "Faster boot: turning off unused services"
  touch /etc/spacast-trimmed
  BT_KEEP=""; [ "$BT_IN" = 1 ] && BT_KEEP="bluetooth.service hciuart.service"
  for u in NetworkManager-wait-online.service ModemManager.service bluetooth.service hciuart.service \
           triggerhappy.service triggerhappy.socket cups.service cups-browsed.service cups.socket cups.path \
           man-db.timer e2scrub_reap.service keyboard-setup.service; do
    case " $BT_KEEP " in *" $u "*) continue ;; esac
    if systemctl is-enabled --quiet "$u" 2>/dev/null; then
      systemctl disable --now "$u" >/dev/null 2>&1 && { grep -qx "$u" /etc/spacast-trimmed || echo "$u" >> /etc/spacast-trimmed; echo "  off: $u"; }
    fi
  done
  # Nothing waits for the network at boot: SpaCast works offline and connects when it can.
  systemctl mask NetworkManager-wait-online.service >/dev/null 2>&1 || true
fi
CONFIGTXT_T=""; for c in /boot/firmware/config.txt /boot/config.txt; do [ -f "$c" ] && { CONFIGTXT_T=$c; break; }; done
if [ "${SPA_TRIM:-1}" = 1 ] && [ -n "$CONFIGTXT_T" ]; then
  # No boot delay, no Bluetooth chip (SpaCast doesn't use it; frees the fast serial port).
  grep -q '^boot_delay=' "$CONFIGTXT_T" || echo "boot_delay=0" >> "$CONFIGTXT_T"
  # (kept on when "Bluetooth to SpaCast" is turned on in Admin)
  [ "$BT_IN" = 1 ] || grep -q '^dtoverlay=disable-bt' "$CONFIGTXT_T" || echo "dtoverlay=disable-bt" >> "$CONFIGTXT_T"
fi

# ---------------------------------------------------------------- TV profile
# If the Pi can't read the TV's profile (EDID) over HDMI, Linux treats it as a plain monitor:
# no HDMI sound and the screen keeps being re-checked. Then use SpaCast's fixed HD TV profile.
# SPA_TV_PROFILE=0 never does this; Screen settings can switch it either way.
for c in /sys/class/drm/card*-HDMI-A-1; do
  [ -d "$c" ] || continue
  if [ "${SPA_TV_PROFILE:-auto}" = 1 ] || { [ "${SPA_TV_PROFILE:-auto}" = auto ] && [ "$(cat "$c/status" 2>/dev/null)" = connected ] \
       && { [ "$(wc -c < "$c/edid")" -lt 128 ] || dmesg 2>/dev/null | grep -q 'EDID block 0 .*checksum is invalid'; }; }; then
    if ! grep -q 'drm.edid_firmware=' /boot/firmware/cmdline.txt /boot/cmdline.txt 2>/dev/null; then
      say "TV profile"
      echo "The Pi can't read your TV's profile over HDMI (no HDMI sound, screen re-checks). Using SpaCast's fixed HD TV profile."
      /usr/local/sbin/spa-admin tv-profile on || true
      echo "Reboot to use it. (Screen settings → TV profile switches it back.)"
    fi
  fi
done

# ---------------------------------------------------------------- boot splash
# SpaCast logo from power-on to the player, and no Linux text on the TV.
CMDLINE=""; for c in /boot/firmware/cmdline.txt /boot/cmdline.txt; do [ -f "$c" ] && { CMDLINE=$c; break; }; done
CONFIGTXT=""; for c in /boot/firmware/config.txt /boot/config.txt; do [ -f "$c" ] && { CONFIGTXT=$c; break; }; done
if [ -n "$CMDLINE" ] && [ "${SPA_SPLASH:-1}" = 1 ]; then
  say "Boot logo"
  mkdir -p /usr/local/share/spacast
  SPLASH=/usr/local/share/spacast/splash.tga
  SPA_DATA="$SPA_DATA" "$APP/.venv/bin/python" -m spa.splash --tga "$SPLASH.new" || true
  if [ -s "$SPLASH.new" ]; then
    if ! cmp -s "$SPLASH.new" "$SPLASH" || ! grep -q fullscreen_logo=1 "$CMDLINE"; then
      mv "$SPLASH.new" "$SPLASH"
      if dpkg -s rpi-splash-screen-support >/dev/null 2>&1 || DEBIAN_FRONTEND=noninteractive apt-get install -y rpi-splash-screen-support >/dev/null 2>&1; then
        cp "$CMDLINE" "$CMDLINE.spacast-backup"
        configure-splash "$SPLASH" && echo "Boot logo set (shows from the next reboot)." || {
          echo "Couldn't set the boot logo; the boot text is still hidden."; cp "$CMDLINE.spacast-backup" "$CMDLINE"; }
      else
        echo "rpi-splash-screen-support isn't available; the boot text is still hidden."
      fi
    fi
    rm -f "$SPLASH.new"
  fi
  # Boot in the player's screen mode, so the TV doesn't blank again when the player starts.
  RES=$(python3 -c "import json;print(json.load(open('$SPA_DATA/settings.json')).get('signage',{}).get('resolution','auto'))" 2>/dev/null || echo auto)
  /usr/local/sbin/spa-admin boot-mode "${RES:-auto}" || true
  # Hide kernel and systemd messages and the blinking cursor; keep the console off the TV.
  sed -i '1 s/console=tty1/console=tty3/' "$CMDLINE"
  for opt in loglevel=3 systemd.show_status=false rd.udev.log_level=3 vt.global_cursor_default=0 consoleblank=0 logo.nologo; do
    key=${opt%%=*}
    [ "$opt" = logo.nologo ] && grep -q fullscreen_logo=1 "$CMDLINE" && continue  # the fullscreen logo replaces the raspberries
    grep -qE "(^| )$key(=| |$)" "$CMDLINE" || sed -i "1 s/\$/ $opt/" "$CMDLINE"
  done
  # logo.nologo would also hide the SpaCast boot logo
  grep -q fullscreen_logo=1 "$CMDLINE" && sed -i '1 s/ logo\.nologo//' "$CMDLINE"
  # No rainbow square at power-on.
  [ -n "$CONFIGTXT" ] && { grep -q '^disable_splash=' "$CONFIGTXT" || echo "disable_splash=1" >> "$CONFIGTXT"; }
fi

# ---------------------------------------------------------------- services
say "Services"
# Auto recovery: if the music player crashes, systemd brings it back.
mkdir -p /etc/systemd/system/mpd.service.d
printf '[Service]\nRestart=always\nRestartSec=3\n' > /etc/systemd/system/mpd.service.d/spacast-restart.conf
for u in spa-web.service spa-player.service spa-update.service spa-hotspot.service spa-hotspot.timer \
         spa-remote.service spa-remote-quick.service; do
  render "$APP/system/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable spa-web.service spa-player.service spa-hotspot.timer >/dev/null
# (Older versions had a separate startup-screen service; the screen player draws it now.)
systemctl disable spa-boot.service >/dev/null 2>&1 || true; rm -f /etc/systemd/system/spa-boot.service
systemctl disable getty@tty1.service >/dev/null 2>&1 || true
systemctl restart spa-web.service
# Restarting the screen player blanks the TV for a few seconds: on updates, only when screen code changed.
if [ "$MODE" = update ] && [ -n "${SPA_CHANGED:-}" ] && \
   ! echo "$SPA_CHANGED" | grep -qE 'spa/(player|nowplaying|idlescreen|splash|library|config|sysinfo|media_tools|artwork|music|spotify)\.py|system/spa-player'; then
  echo "Screen player not restarted (no screen changes in this update)."
else
  [ "$MODE" = update ] && echo "Updating SpaCast…" > /run/spacast-splash
  systemctl restart spa-player.service
  rm -f /run/spacast-splash
fi
systemctl start spa-hotspot.timer
for s in spa-remote spa-remote-quick; do systemctl is-enabled --quiet $s 2>/dev/null && systemctl restart $s || true; done

IP=$(hostname -I | awk '{print $1}')
say "Done!"
[ "$MODE" = update ] && echo "$STEP_N" > "$SPA_DATA/state/update-steps" 2>/dev/null || true
echo "Open  http://$(hostname).local  or  http://${IP:-<pi-address>}  on your phone or computer."
echo "First visit: create your admin account."
echo "No Wi-Fi? Join the '$(python3 -c "import json;print(json.load(open('$SPA_DATA/settings.json')).get('hotspot',{}).get('ssid','SpaCast'))" 2>/dev/null || echo SpaCast)' network and open http://10.42.0.1"
if [ "$MODE" = install ]; then echo "A reboot is recommended: sudo reboot"; fi
