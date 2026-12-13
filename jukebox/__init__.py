"""Jukebox: a headless "brain" (queue, votes, rules) that plays no audio itself.

The TV app asks the brain what to play next and streams it straight from the media source
(Jellyfin first). Phones pick, request and vote through the brain.
Shared rules (session timer, open hours) come from SpaCast's `spa` package so both stay in sync.
"""
