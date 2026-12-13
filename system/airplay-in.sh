#!/bin/sh
# shairport-sync hook: someone started AirPlaying to SpaCast, so pause SpaCast music.
mpc -q pause 2>/dev/null
exit 0
