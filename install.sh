#!/bin/bash
# SpaCast Music and Video installer for Raspberry Pi OS Lite (Bookworm or newer; 64-bit recommended).
#   git clone https://github.com/rosenauproductions/spa-media-manager.git ~/spa-media-manager
#   cd ~/spa-media-manager && sudo ./install.sh
# Safe to run again; update.sh runs it with --update.
set -euo pipefail

APP="$(cd "$(dirname "$0")" && pwd)"
MODE=${1:-install}
[ "$(id -u)" -eq 0 ] || { echo "Run with sudo: sudo ./install.sh"; exit 1; }

if [ -f /etc/spa-media-manager.env ]; then . /etc/spa-media-manager.env; fi
SPA_USER=${SPA_USER:-${SUDO_USER:-$(stat -c %U "$APP")}}
SPA_DATA=${SPA_DATA:-/var/lib/spa-media-manager}
STREAM_PORT=8000
say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
render() {  # render TEMPLATE DEST
  sed -e "s|@USER@|$SPA_USER|g" -e "s|@APP@|$APP|g" -e "s|@DATA@|$SPA_DATA|g" \
      -e "s|@STREAM_PORT@|$STREAM_PORT|g" "$1" > "$2"
}
[ "$SPA_USER" != root ] || { echo "Run as a normal user with sudo, not as root."; exit 1; }

# ---------------------------------------------------------------- packages
PKGS="fonts-dejavu-core mpv mpd mpc ffmpeg python3-venv python3-pip git alsa-utils avahi-daemon network-manager iw rclone fake-hwclock curl unattended-upgrades"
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

# Spotify Connect via raspotify (librespot). Optional: SPA_SPOTIFY=0 to skip.
if [ "${SPA_SPOTIFY:-1}" = 1 ] && ! dpkg -s raspotify >/dev/null 2>&1; then
  say "Installing raspotify (Spotify Connect, needs Spotify Premium)"
  curl -fsSL https://dtcooper.github.io/raspotify/install.sh | sh || echo "raspotify install failed; Spotify will be unavailable."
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
  # Optional: SPA_AIRPLAY_IN=1 also makes SpaCast an AirPlay speaker (receiver). Off by default.
  if [ "${SPA_AIRPLAY_IN:-0}" = 1 ] && ! dpkg -s shairport-sync >/dev/null 2>&1; then
    say "Installing shairport-sync (SpaCast as an AirPlay speaker)"
    DEBIAN_FRONTEND=noninteractive apt-get install -y shairport-sync || echo "shairport-sync install failed."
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
mkdir -p "$SPA_DATA"/{music/Uploads,music/YouTube,signage,thumbs,state,playlists,mpd} /etc/spa-media-manager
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
install -m 0755 -o root -g root "$APP/system/spotify-event.sh" /usr/local/bin/spa-spotify-event
render "$APP/system/sudoers" /tmp/spa-sudoers
visudo -cf /tmp/spa-sudoers >/dev/null && install -m 0440 /tmp/spa-sudoers /etc/sudoers.d/spa-media-manager

# ---------------------------------------------------------------- audio: 3.5 mm jack by default
say "Audio: music to the 3.5 mm jack"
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
  [ -f /etc/owntone.conf.orig ] || cp /etc/owntone.conf /etc/owntone.conf.orig 2>/dev/null || true
  install -m 0644 "$APP/system/owntone.conf" /etc/owntone.conf
  systemctl enable owntone >/dev/null 2>&1; systemctl restart owntone || true
fi
if dpkg -s shairport-sync >/dev/null 2>&1; then
  install -m 0755 -o root -g root "$APP/system/airplay-in.sh" /usr/local/bin/spa-airplay-in
  [ -f /etc/shairport-sync.conf.orig ] || cp /etc/shairport-sync.conf /etc/shairport-sync.conf.orig 2>/dev/null || true
  sed "s/@NAME@/SpaCast/" "$APP/system/shairport-sync.conf" > /etc/shairport-sync.conf
  systemctl enable shairport-sync >/dev/null 2>&1; systemctl restart shairport-sync || true
fi

# MPD (music)
[ -f /etc/mpd.conf.orig ] || cp /etc/mpd.conf /etc/mpd.conf.orig 2>/dev/null || true
render "$APP/system/mpd.conf" /etc/mpd.conf
systemctl disable --now mpd.socket >/dev/null 2>&1 || true
systemctl enable mpd.service >/dev/null 2>&1
systemctl restart mpd.service

# Spotify settings
if [ -f /etc/raspotify/conf ]; then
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

# ---------------------------------------------------------------- services
say "Services"
for u in spa-web.service spa-player.service spa-update.service spa-hotspot.service spa-hotspot.timer \
         spa-remote.service spa-remote-quick.service; do
  render "$APP/system/$u" "/etc/systemd/system/$u"
done
systemctl daemon-reload
systemctl enable spa-web.service spa-player.service spa-hotspot.timer >/dev/null
systemctl disable getty@tty1.service >/dev/null 2>&1 || true
systemctl restart spa-web.service
systemctl restart spa-player.service
systemctl start spa-hotspot.timer
for s in spa-remote spa-remote-quick; do systemctl is-enabled --quiet $s 2>/dev/null && systemctl restart $s || true; done

IP=$(hostname -I | awk '{print $1}')
say "Done!"
echo "Open  http://$(hostname).local  or  http://${IP:-<pi-address>}  on your phone or computer."
echo "First visit: create your admin account."
echo "No Wi-Fi? Join the '$(python3 -c "import json;print(json.load(open('$SPA_DATA/settings.json')).get('hotspot',{}).get('ssid','SpaCast'))" 2>/dev/null || echo SpaCast)' network and open http://10.42.0.1"
if [ "$MODE" = install ]; then echo "A reboot is recommended: sudo reboot"; fi
