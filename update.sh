#!/bin/bash
# Pull the newest version from GitHub and re-apply it. Run: sudo ./update.sh
# (The Update button in Admin runs this too.)
set -euo pipefail
APP="$(cd "$(dirname "$0")" && pwd)"
[ "$(id -u)" -eq 0 ] || exec sudo "$0" "$@"
. /etc/spa-media-manager.env
cd "$APP"
before=$(sudo -u "$SPA_USER" git rev-parse HEAD)
# The TV shows an update screen while this file exists (install.sh keeps it current and removes it).
STATUS=/run/spacast-update.json
trap 'rm -f "$STATUS"' EXIT
printf '{"started": %s, "from": "%s", "step": "Downloading the update"}\n' \
  "$(date +%s)" "$(sudo -u "$SPA_USER" git rev-parse --short HEAD)" > "$STATUS"
chmod 644 "$STATUS"
echo "Updating from $(sudo -u "$SPA_USER" git rev-parse --short HEAD)…"
if ! sudo -u "$SPA_USER" git pull --ff-only; then
  echo "git pull failed (offline, or local changes). Nothing changed."
  exit 1
fi
after=$(sudo -u "$SPA_USER" git rev-parse HEAD)
if [ "$before" = "$after" ]; then
  echo "Already up to date. Refreshing yt-dlp only."
  sudo -u "$SPA_USER" "$APP/.venv/bin/pip" install --quiet --upgrade yt-dlp || true
  systemctl restart spa-web.service
  exit 0
fi
sudo -u "$SPA_USER" git log --oneline "$before..$after"
python3 - "$STATUS" "$(sudo -u "$SPA_USER" git rev-parse --short HEAD)" \
  "$(sudo -u "$SPA_USER" git rev-list --count "$before..$after")" <<'PY' || true
import json, sys
f, to, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
d = json.load(open(f)); d.update(to=to, changes=n, step="Applying the update"); json.dump(d, open(f, "w"))
PY
export SPA_CHANGED="$(sudo -u "$SPA_USER" git diff --name-only "$before" "$after" | tr '\n' ' ')"
exec "$APP/install.sh" --update
