#!/bin/sh
# Called by librespot (raspotify) on player events: pause local music when Spotify starts.
case "$PLAYER_EVENT" in
  playing|started|session_connected) mpc -q pause 2>/dev/null ;;
esac
exit 0
