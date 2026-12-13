import datetime as dt

from spa import appointments, config, recovery, session, sleep


# ---- session timer ----
def test_session_volume_curve():
    s = {**session.DEFAULTS, "fade_in": 20, "wind_down": 5, "wind_to": 60, "fade_out": 45}
    st = {"started": 0, "ends": 3600, "volume": 80, "phase": "fade_in"}
    assert session.target_volume(st, s, 10) == (40, "fade_in")
    assert session.target_volume({**st, "phase": "playing"}, s, 1800) == (None, "playing")
    v, ph = session.target_volume({**st, "phase": "playing"}, s, 3600 - 45 - 150)  # half-way through the wind-down
    assert ph == "wind_down" and v == 64
    v, ph = session.target_volume({**st, "phase": "wind_down"}, s, 3600 - 20)
    assert ph == "fade_out" and 0 < v < 48


def test_session_start_and_tick(monkeypatch):
    config.ensure_dirs()
    calls = []
    monkeypatch.setattr(session.music, "status", lambda: {"state": "pause", "volume": 70, "queue_length": 5})
    monkeypatch.setattr(session.music, "set_volume", lambda v: calls.append(("vol", v)))
    monkeypatch.setattr(session.music, "control", lambda a: calls.append(a))
    p = session.start(60, now=1000)
    assert p["active"] and p["minutes"] == 60 and ("vol", 0) in calls and "play" in calls
    session.tick(now=1010)
    assert calls[-1] == ("vol", 35)
    session.tick(now=1000 + 3600)
    assert "pause" in calls and calls[-1] == ("vol", 70)  # volume put back for next time
    assert not session.public()["active"]


# ---- sleep schedule ----
def test_sleep_schedule_windows():
    s = {**sleep.DEFAULTS, "enabled": True, "wake": "08:00", "sleep": "21:00", "days": [0, 1, 2, 3, 4]}
    mon = dt.datetime(2026, 12, 14, 9, 0)  # Monday
    assert sleep.scheduled_awake(s, mon)
    assert not sleep.scheduled_awake(s, mon.replace(hour=22))
    assert not sleep.scheduled_awake(s, dt.datetime(2026, 12, 13, 9, 0))  # Sunday: closed
    assert sleep.next_change(s, mon) == dt.datetime(2026, 12, 14, 21, 0)
    late = {**s, "wake": "18:00", "sleep": "01:00"}
    assert sleep.scheduled_awake(late, dt.datetime(2026, 12, 15, 0, 30))  # Tuesday 00:30, open since Monday
    assert not sleep.scheduled_awake({**s, "enabled": True}, dt.datetime(2026, 12, 14, 7, 59))
    assert sleep.scheduled_awake({**s, "enabled": False}, dt.datetime(2026, 12, 14, 3, 0))


def test_sleep_blanks_the_screen(monkeypatch):
    from spa import library

    config.ensure_dirs()
    monkeypatch.setattr(sleep, "awake", lambda now=None: False)
    config.save_settings({"sleep": {**sleep.DEFAULTS, "enabled": True}})
    assert library.resolve(library.load())["label"] == "Screen blanked"
    config.save_settings({"sleep": {**sleep.DEFAULTS, "enabled": True, "screen": False}})
    assert library.resolve(library.load())["label"] != "Screen blanked"


# ---- appointments ----
ICS = """BEGIN:VCALENDAR\r
BEGIN:VEVENT\r
UID:a1\r
DTSTART;TZID=America/Chicago:20261214T150000\r
DTEND;TZID=America/Chicago:20261214T160000\r
SUMMARY:Sarah - 60 min\r
 deep tissue\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:a2\r
DTSTART:20261214T230000Z\r
DURATION:PT90M\r
SUMMARY:Mike\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:a3\r
DTSTART;VALUE=DATE:20261214\r
SUMMARY:Holiday\r
END:VEVENT\r
BEGIN:VEVENT\r
UID:a4\r
DTSTART:20261214T170000\r
STATUS:CANCELLED\r
SUMMARY:Gone\r
END:VEVENT\r
END:VCALENDAR\r
"""


def test_ics_parse_and_next(monkeypatch):
    from zoneinfo import ZoneInfo

    ev = appointments.parse(ICS, ZoneInfo("America/Chicago"))
    assert [e["uid"] for e in ev] == ["a1", "a2"]
    assert ev[0]["title"] == "Sarah - 60 mindeep tissue"
    assert ev[1]["start"] == dt.datetime(2026, 12, 14, 17, 0) and ev[1]["end"] == dt.datetime(2026, 12, 14, 18, 30)
    config.ensure_dirs()
    config.save_settings({"appointments": {**appointments.DEFAULTS, "ics_url": "https://x/cal.ics", "on_tv": True}})
    appointments._store(ev)
    n = appointments.next_up(dt.datetime(2026, 12, 14, 14, 30))
    assert n["label"].startswith("3:00 PM · Sarah") and n["minutes"] == 60 and n["starts_in"] == 30
    assert appointments.tv_text(dt.datetime(2026, 12, 14, 14, 30)).startswith("Next: 3:00 PM")
    assert appointments.tv_text(dt.datetime(2026, 12, 14, 15, 10)) == ""  # not during the massage
    started = []
    monkeypatch.setattr(session, "start", lambda m: started.append(m))
    monkeypatch.setattr(session, "public", lambda: {"active": False})
    config.save_settings({"appointments": {"auto_session": True}})
    assert appointments.auto_session_tick(dt.datetime(2026, 12, 14, 15, 1)) == "a1"
    assert started == [59]
    assert appointments.auto_session_tick(dt.datetime(2026, 12, 14, 15, 2)) is None  # only once


# ---- auto recovery ----
def test_recovery_skips_then_restarts_stuck_music(monkeypatch):
    config.ensure_dirs()
    wd = recovery.Watchdog()
    st = {"state": "play", "elapsed": 12.0, "song": {"file": "a.mp3"}}
    actions = []
    monkeypatch.setattr(recovery.music, "status", lambda: st)
    monkeypatch.setattr(recovery.music, "control", lambda a: actions.append(a))
    monkeypatch.setattr(wd, "mpd_error", lambda: 'Failed to open "spa_out"')
    monkeypatch.setattr(recovery.sysinfo, "admin", lambda *a, **k: actions.append(a) or {"ok": True})
    monkeypatch.setattr(recovery.time, "sleep", lambda s: None)
    for _ in range(6):
        wd.check_music(1000)
    assert actions[0] == "next" and ("restart-service", "mpd") in actions
    assert any("stuck" in e["what"] for e in recovery.events())
