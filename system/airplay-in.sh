#!/bin/sh
# shairport-sync hooks: someone started AirPlaying to SpaCast (pause SpaCast music), or stopped
# (carry on with SpaCast music if we paused it).
FLAG=/dev/shm/spacast-airplay-paused
case "${1:-start}" in
  start) if mpc status 2>/dev/null | grep -q '^\[playing\]'; then mpc -q pause; touch "$FLAG" 2>/dev/null; fi ;;
  end)   if [ -f "$FLAG" ]; then rm -f "$FLAG"; mpc -q play; fi ;;
esac
exit 0
