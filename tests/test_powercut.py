import json
import os
import time

from spa import backups, config


def test_last_good_copy_and_restore():
    config.ensure_dirs()
    p = config.DATA_DIR / "pc-test.json"
    config.write_json(p, {"v": 1})
    config.write_json(p, {"v": 2})
    lg = p.with_name(p.name + ".last-good")
    assert json.loads(lg.read_text()) == {"v": 1}
    p.write_text('{"v": 2, "broken')  # a power cut at the worst moment
    assert config.read_json(p, {}) == {"v": 1}
    assert json.loads(p.read_text()) == {"v": 1}  # put back on disk too
    p.write_text("")  # an empty file (ext4 after a crash) counts as damaged
    assert config.check_files() == ["pc-test.json"]
    p.unlink()
    assert config.read_json(p, {"x": 0}) == {"v": 1}  # missing: comes back from the last-good copy
    p.unlink(); lg.unlink()
    assert config.read_json(p, {"x": 0}) == {"x": 0}


def test_private_file_stays_private():
    p = config.DATA_DIR / "pc-private.json"
    config.write_json(p, [1])
    os.chmod(p, 0o600)
    config.write_json(p, [2])
    assert (p.stat().st_mode & 0o777) == 0o600
    assert (p.with_name(p.name + ".last-good").stat().st_mode & 0o777) == 0o600
    p.unlink(); p.with_name(p.name + ".last-good").unlink()


def test_busy_files_not_on_the_card():
    from spa import alwaysplay, intro, nowplaying, player

    for f in (alwaysplay.STATUS, alwaysplay.USER_PAUSE, intro.REQUEST, nowplaying.TRIGGER, player.IDLE_IMAGE,
              player.EDGE_TEST, player.OVERLAY_RAW, config.SIGNAGE_STATE):
        assert f.parent == config.RUN_DIR


def test_weekly_backup_keeps_four(monkeypatch):
    config.ensure_dirs()
    config.save_settings({"spotify_name": "BackupTest"})
    for i in range(6):
        p = config.BACKUP_DIR / f"spacast-backup-2026-01-0{i + 1}.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(backups.make_zip())
        os.utime(p, (time.time() - (14 - i) * 86400,) * 2)
    assert backups.due()
    newest = backups.save_now()
    assert len(backups.listing()) == backups.KEEP and newest["name"].startswith("spacast-backup-")
    assert not backups.due()
    config.save_settings({"spotify_name": "Changed"})
    backups.restore_zip(backups.path_for(newest["name"]).read_bytes())
    assert config.load_settings()["spotify_name"] == "BackupTest"
    assert backups.path_for("../settings.json") is None
