from spa import power


def test_dips_are_logged_with_duration():
    w = power.Watcher()
    w.step(False, 100)
    w.step(True, 200)
    w.step(True, 201)
    assert power.events()[0] == {"start": 200, "end": None, "seconds": None}
    w.step(False, 204.5)
    w.step(True, 300)
    w.step(False, 300.2)
    ev = power.events()
    assert [e["start"] for e in ev] == [300, 200]
    assert ev[1]["seconds"] == 4.5 and ev[0]["seconds"] == 0.5
