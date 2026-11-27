import asyncio
import copy
import json
import subprocess
import threading
import time

import h3
import numpy as np
import pytest

from threatmap import animation
from threatmap.animation import AnimationCache, alert_view, recent_points, render_animation
from threatmap.bot import Animation, TelegramBot
from threatmap.models import PlaceRole
from threatmap.risk import default_risk_model
from threatmap.tracker import TrackPoint
from threatmap.users import User


@pytest.fixture
def animated_alert(track, tmp_path):
    now = track.updated_ts
    track.points.insert(0, TrackPoint(now - 600, 51.85, 31.5, "", PlaceRole.AT, "alpha", "alpha:0"))
    recipient = (51.5, 31.29)
    ellipse = default_risk_model().ellipse(track)
    mp4 = render_animation(track, recipient, ellipse, now)
    path = tmp_path / "alert.mp4"
    path.write_bytes(mp4)
    return path, track, recipient, ellipse, now


def test_mp4_is_small_h264_yuv420p_silent_faststart_animation(animated_alert):
    path, *_ = animated_alert
    result = subprocess.run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
                             capture_output=True, check=True)
    metadata = json.loads(result.stdout)
    assert len(metadata["streams"]) == 1
    video = metadata["streams"][0]
    assert video["codec_type"] == "video"
    assert video["codec_name"] == "h264"
    assert video["pix_fmt"] == "yuv420p"
    assert video["width"] <= 720
    assert 0 < float(metadata["format"]["duration"]) <= 8
    assert path.stat().st_size <= 2_000_000
    mp4 = path.read_bytes()
    assert mp4.index(b"moov") < mp4.index(b"mdat")
    assert int(video["nb_frames"]) > 1


def test_recipient_marker_survives_encoding_at_projected_location_and_track_moves(animated_alert):
    path, track, recipient, ellipse, now = animated_alert
    decoded = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                              capture_output=True, check=True).stdout
    frames = np.frombuffer(decoded, dtype=np.uint8).reshape(-1, animation.HEIGHT, animation.WIDTH, 3)
    x, y = map(round, alert_view(track, recipient, ellipse, now).project(*recipient))
    for frame in (frames[0], frames[-1]):
        pixel = frame[y, x].astype(int)
        assert np.max(np.abs(pixel - animation.RECIPIENT_COLOR)) < 35
    assert np.count_nonzero(np.any(frames[0, 60:-45] != frames[-1, 60:-45], axis=2)) > 200


def test_animation_history_only_includes_last_fifteen_minutes(track):
    old = copy.copy(track.last)
    old.ts -= 901
    track.points.insert(0, old)
    assert recent_points(track, track.updated_ts) == [track.last]
    assert recent_points(track, track.updated_ts + 3600) == [track.last]


def test_animation_cache_reuses_revision_and_cell_and_invalidates_changes(track, monkeypatch):
    calls = []

    def render(*args):
        calls.append(args)
        return b"mp4"

    monkeypatch.setattr(animation, "render_animation", render)
    ellipse = default_risk_model().ellipse(track)
    lat, lon = track.last.latlon
    user = User(1, latitude=lat, longitude=lon)
    same_cell = User(2, latitude=lat + 0.000001, longitude=lon)
    other_cell = User(3, latitude=lat + 0.01, longitude=lon)

    async def run():
        cache = AnimationCache(capacity=2)
        first, duplicate = await asyncio.gather(cache.get(track, user, ellipse, track.updated_ts),
                                                cache.get(track, same_cell, ellipse, track.updated_ts))
        assert first is duplicate
        first.file_id = "cached-animation"
        assert (await cache.get(track, user, ellipse, track.updated_ts)).file_id == "cached-animation"
        await cache.get(track, other_cell, ellipse, track.updated_ts)
        track.updated_ts += 1
        await cache.get(track, user, ellipse, track.updated_ts)
        assert len(cache.entries) == 2

    asyncio.run(run())
    assert len(calls) == 3
    assert calls[0][1] == h3.cell_to_latlng(h3.latlng_to_cell(lat, lon, 10))


def test_render_runs_off_event_loop(track, monkeypatch):
    entered, release = threading.Event(), threading.Event()
    event_loop_thread = threading.get_ident()

    def render(*args):
        assert threading.get_ident() != event_loop_thread
        entered.set()
        assert release.wait(1)
        return b"mp4"

    monkeypatch.setattr(animation, "render_animation", render)
    user = User(1, latitude=51.5, longitude=31.29)

    async def run():
        task = asyncio.create_task(AnimationCache().get(track, user, default_risk_model().ellipse(track), track.updated_ts))
        try:
            async with asyncio.timeout(1):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
            assert not task.done()
        finally:
            release.set()
        assert (await task).mp4 == b"mp4"

    asyncio.run(run())


def test_render_timeout_returns_before_worker_and_does_not_retry(track, monkeypatch):
    finished = threading.Event()
    calls = []

    def render(*args):
        calls.append(args)
        time.sleep(0.15)
        finished.set()
        return b"mp4"

    monkeypatch.setattr(animation, "render_animation", render)
    user = User(1, latitude=51.5, longitude=31.29)

    async def run():
        cache = AnimationCache(timeout=0.02)
        ellipse = default_risk_model().ellipse(track)
        assert await cache.get(track, user, ellipse, track.updated_ts) is None
        assert not finished.is_set()
        assert await cache.get(track, user, ellipse, track.updated_ts) is None

    asyncio.run(run())
    assert len(calls) == 1


def test_telegram_animation_uploads_cache_file_ids_and_edit_the_same_message(track):
    calls = []

    async def run():
        bot = TelegramBot("[BOT_TOKEN]", "1")

        async def multipart(method, data, files):
            calls.append((method, data, files))
            return {"message_id": 12, "animation": {"file_id": "cached-animation"}}

        bot._call_multipart = multipart
        try:
            media = Animation(b"mp4")
            assert await bot.send_animation(media, "first", silent=False, chat=2) == 12
            assert media.file_id == "cached-animation"
            await bot.send_animation(media, "second", chat=3)
            assert await bot.edit_animation(12, media, "revision", chat=2)
            updated = Animation(b"updated")
            assert await bot.edit_animation(12, updated, "new revision", chat=2)
            assert updated.file_id == "cached-animation"
        finally:
            await bot.close()

    asyncio.run(run())
    assert [method for method, _, _ in calls] == ["sendAnimation", "sendAnimation", "editMessageMedia", "editMessageMedia"]
    assert calls[0][1]["disable_notification"] == "false"
    assert calls[0][2]["animation"] == ("alert.mp4", b"mp4", "video/mp4")
    assert calls[1][1]["animation"] == "cached-animation"
    assert calls[1][2] == calls[2][2] == {}
    for _, data, _ in calls[2:]:
        assert data["message_id"] == "12"
        assert json.loads(data["media"])["type"] == "animation"
    assert json.loads(calls[2][1]["media"])["media"] == "cached-animation"
    assert json.loads(calls[3][1]["media"])["media"] == "attach://animation"
    assert calls[3][2]["animation"][1] == b"updated"
