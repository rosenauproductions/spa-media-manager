"""Thin wrapper over MPD (Music Player Daemon)."""
from __future__ import annotations

import contextlib
import time
import threading

from mpd import MPDClient, CommandError

from . import config

JACK_OUTPUT = "Speakers (3.5 mm)"
SONOS_OUTPUT = "Sonos stream"
AIRPLAY_OUTPUT = "AirPlay stream"

_lock = threading.Lock()


class MusicError(Exception):
    pass


@contextlib.contextmanager
def mpd():
    """One short-lived connection per call keeps things simple and thread safe."""
    client = MPDClient()
    client.timeout = 10
    with _lock:
        try:
            client.connect(config.MPD_HOST, config.MPD_PORT)
        except OSError as e:
            raise MusicError(f"Music player is not running ({e})") from e
        try:
            yield client
        except CommandError as e:
            raise MusicError(str(e)) from e
        finally:
            with contextlib.suppress(Exception):
                client.close()
                client.disconnect()


def _track(d: dict) -> dict:
    f = d.get("file", "")
    return {
        "file": f,
        "title": d.get("title") or d.get("name") or f.rsplit("/", 1)[-1],
        "artist": d.get("artist", ""),
        "album": d.get("album", ""),
        "name": d.get("name", ""),
        "albumartist": d.get("albumartist", ""),
        "track": _num(d.get("track")),
        "disc": _num(d.get("disc")),
        "genre": d.get("genre", ""),
        "year": str(d.get("date") or d.get("originaldate") or "")[:4],
        "added": d.get("added") or d.get("last-modified", ""),
        "duration": float(d.get("duration") or d.get("time") or 0),
        "pos": int(d["pos"]) if "pos" in d else None,
        "stream": "://" in f,
    }


def _num(v) -> int:
    """'3/12' -> 3; anything odd -> 0."""
    try:
        return int(str(v).split("/")[0])
    except (TypeError, ValueError):
        return 0


def _first(v):
    return v[0] if isinstance(v, list) else v


def status() -> dict:
    with mpd() as c:
        st = c.status()
        song = c.currentsong()
        outs = c.outputs()
    return {
        "state": st.get("state", "stop"),
        "volume": int(st.get("volume", -1)),
        "elapsed": float(st.get("elapsed", 0)),
        "duration": float(st.get("duration", 0)),
        "random": st.get("random") == "1",
        "repeat": st.get("repeat") == "1",
        "queue_length": int(st.get("playlistlength", 0)),
        "song": _track({k: _first(v) for k, v in song.items()}) if song else None,
        "updating": "updating_db" in st,
        "crossfade": int(st.get("xfade", 0) or 0),
        "outputs": [
            {"id": int(o["outputid"]), "name": o["outputname"], "label": output_label(o["outputname"]),
             "enabled": o["outputenabled"] == "1"}
            for o in outs
        ],
    }


def output_label(name: str) -> str:
    """What people see: the built-in output is named after the sound card it really uses
    (the MPD output keeps its old internal name, "Speakers (3.5 mm)", whatever the card)."""
    if name == JACK_OUTPUT:
        from . import sysinfo

        card = sysinfo.current_audio_card()
        for c in sysinfo.audio_cards():
            if c["id"] == card:
                return c["label"]
        return "Built-in output"
    return {"Sonos stream": "Sonos", "AirPlay stream": "AirPlay speakers"}.get(name, name)


def control(action: str) -> None:
    with mpd() as c:
        if action == "play":
            c.play()
        elif action == "pause":
            c.pause(1)
        elif action == "toggle":
            st = c.status().get("state")
            c.pause(1) if st == "play" else c.play()
        elif action == "next":
            c.next()
        elif action == "previous":
            c.previous()
        elif action == "stop":
            c.stop()
        else:
            raise MusicError(f"Unknown action {action}")


def set_crossfade(seconds: int) -> None:
    with mpd() as c:
        c.crossfade(max(0, min(12, int(seconds))))


def smooth_control(action: str, seconds: float = 1.2) -> None:
    """Pause and play with a short fade instead of a hard cut (volume is put back afterwards)."""
    try:
        st = status()
    except MusicError:
        return control(action)
    playing = st["state"] == "play"
    if action == "toggle":
        action = "pause" if playing else "play"
    vol = st["volume"]
    if vol <= 0 or (action == "pause" and not playing) or (action == "play" and playing) or action not in ("pause", "play"):
        return control(action)
    steps = 8
    if action == "pause":
        for i in range(1, steps + 1):
            set_volume(int(vol * (1 - i / steps)))
            time.sleep(seconds / steps)
        control("pause")
        set_volume(vol)
    else:
        set_volume(0)
        control("play")
        for i in range(1, steps + 1):
            time.sleep(seconds / steps)
            set_volume(int(vol * i / steps))


def set_volume(v: int) -> None:
    with mpd() as c:
        c.setvol(max(0, min(100, int(v))))


def seek(seconds: float) -> None:
    with mpd() as c:
        c.seekcur(float(seconds))


def set_mode(random: bool | None = None, repeat: bool | None = None) -> None:
    with mpd() as c:
        if random is not None:
            c.random(int(random))
        if repeat is not None:
            c.repeat(int(repeat))


def shuffle_queue() -> None:
    """Mix up the order of what's still to come (the song playing now stays where it is)."""
    with mpd() as c:
        st = c.status()
        n = int(st.get("playlistlength", 0))
        start = int(st["song"]) + 1 if "song" in st else 0
        if n - start > 1:
            c.shuffle(f"{start}:{n}")


def queue() -> list[dict]:
    with mpd() as c:
        return [_track(t) for t in c.playlistinfo()]


def queue_add(uris: list[str], play_now: bool = False) -> None:
    with mpd() as c:
        if play_now:
            c.clear()
        for u in uris:
            c.add(u)
        if play_now:
            c.play(0)


def queue_play(pos: int) -> None:
    with mpd() as c:
        c.play(int(pos))


def queue_remove(pos: int) -> None:
    with mpd() as c:
        c.delete(int(pos))


def queue_move(frm: int, to: int) -> None:
    with mpd() as c:
        c.move(int(frm), int(to))


def queue_clear() -> None:
    with mpd() as c:
        c.clear()


def library() -> list[dict]:
    with mpd() as c:
        items = c.listallinfo()
    return [_track({k: _first(v) for k, v in i.items()}) for i in items if "file" in i]


def update_library() -> None:
    with mpd() as c:
        c.update()


def playlists() -> list[dict]:
    with mpd() as c:
        names = sorted(p["playlist"] for p in c.listplaylists())
        return [{"name": n, "count": len(c.listplaylist(n))} for n in names]


def playlist_tracks(name: str) -> list[dict]:
    with mpd() as c:
        return [dict(_track(t), pos=i) for i, t in enumerate(c.listplaylistinfo(name))]


def playlist_create(name: str, uris: list[str]) -> None:
    with mpd() as c:
        existing = {p["playlist"] for p in c.listplaylists()}
        if name in existing:
            raise MusicError("A playlist with that name already exists")
        if not uris:
            # MPD has no "create empty" command: add a placeholder, then remove it.
            c.playlistadd(name, "http://placeholder.invalid/")
            c.playlistdelete(name, 0)
        for u in uris:
            c.playlistadd(name, u)


def playlist_save_queue(name: str) -> None:
    with mpd() as c:
        with contextlib.suppress(CommandError):
            c.rm(name)
        c.save(name)


def playlist_add(name: str, uris: list[str]) -> None:
    with mpd() as c:
        for u in uris:
            c.playlistadd(name, u)


def playlist_remove(name: str, pos: int) -> None:
    with mpd() as c:
        c.playlistdelete(name, int(pos))


def playlist_rename(name: str, new: str) -> None:
    with mpd() as c:
        c.rename(name, new)


def playlist_delete(name: str) -> None:
    with mpd() as c:
        c.rm(name)


def playlist_play(name: str, shuffle: bool = False) -> None:
    with mpd() as c:
        if not c.listplaylist(name):
            raise MusicError(f"“{name}” is empty. Add songs to it from the Library first.")
        c.clear()
        c.load(name)
        if shuffle:
            c.shuffle()
        c.play(0)


def set_output(name: str, enabled: bool) -> None:
    with mpd() as c:
        for o in c.outputs():
            if o["outputname"] == name:
                (c.enableoutput if enabled else c.disableoutput)(int(o["outputid"]))
                return
    raise MusicError(f"No output named {name}")


def output_enabled(name: str) -> bool:
    with mpd() as c:
        return any(o["outputname"] == name and o["outputenabled"] == "1" for o in c.outputs())
