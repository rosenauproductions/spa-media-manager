import datetime as dt

from spa import library

MON = dt.datetime(2026, 12, 14, 10, 0)  # a Monday


def data(**kw):
    d = {
        "assets": [
            {"id": "a", "name": "A", "filename": "a.mp4", "kind": "video", "enabled": True},
            {"id": "b", "name": "B", "filename": "b.jpg", "kind": "image", "enabled": True},
            {"id": "c", "name": "C", "filename": "c.mp4", "kind": "video", "enabled": False},
        ],
        "playlists": [
            {"id": "p1", "name": "Morning", "items": [{"asset_id": "b"}, {"asset_id": "c"}, {"asset_id": "a", "duration": 30}]},
            {"id": "p2", "name": "Evening", "items": [{"asset_id": "a"}]},
        ],
        "schedules": [],
        "default_playlist": "all",
        "override": None,
        "blank": False,
    }
    d.update(kw)
    return d


def ids(plan):
    return [a["id"] for a in plan["items"]]


def test_default_skips_disabled():
    assert ids(library.resolve(data(), MON)) == ["a", "b"]


def test_playlist_order_and_override_duration():
    plan = library.resolve(data(default_playlist="p1"), MON)
    assert ids(plan) == ["b", "a"]
    assert plan["items"][1]["duration"] == 30


def test_schedule_match_and_priority():
    s = [
        {"id": "s1", "playlist_id": "p2", "days": [0], "start": "09:00", "end": "11:00"},
        {"id": "s2", "playlist_id": "p1", "days": [0], "start": "08:00", "end": "12:00"},
    ]
    assert library.resolve(data(schedules=s), MON)["schedule_id"] == "s1"
    assert library.resolve(data(schedules=s), MON.replace(hour=11, minute=30))["schedule_id"] == "s2"
    assert library.resolve(data(schedules=s), MON.replace(hour=13))["source"] == "default"
    tue = MON + dt.timedelta(days=1)
    assert library.resolve(data(schedules=s), tue)["source"] == "default"


def test_overnight_schedule_belongs_to_start_day():
    s = [{"id": "n", "playlist_id": "p2", "days": [0], "start": "22:00", "end": "02:00"}]
    assert library.resolve(data(schedules=s), MON.replace(hour=23))["source"] == "schedule"
    assert library.resolve(data(schedules=s), (MON + dt.timedelta(days=1)).replace(hour=1))["source"] == "schedule"
    assert library.resolve(data(schedules=s), MON.replace(hour=1))["source"] == "default"  # Sunday night not set


def test_disabled_schedule_and_date_window():
    s = [{"id": "s", "playlist_id": "p2", "days": [0], "start": "00:00", "end": "00:00", "enabled": False}]
    assert library.resolve(data(schedules=s), MON)["source"] == "default"
    s[0]["enabled"] = True
    s[0]["end_date"] = "2026-12-01"
    assert library.resolve(data(schedules=s), MON)["source"] == "default"


def test_asset_date_window():
    d = data()
    d["assets"][1]["start_date"] = "2026-12-20"
    assert ids(library.resolve(d, MON)) == ["a"]


def test_override_and_expiry_and_blank():
    d = data(override={"kind": "asset", "id": "b", "until": (MON + dt.timedelta(minutes=5)).isoformat()})
    assert ids(library.resolve(d, MON)) == ["b"]
    assert library.resolve(d, MON + dt.timedelta(minutes=10))["source"] == "default"
    assert library.resolve(data(blank=True), MON)["items"] == []
