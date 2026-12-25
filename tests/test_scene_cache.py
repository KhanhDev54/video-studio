"""Bộ đệm cảnh: dựng lại sau khi sửa kịch bản thì chỉ cảnh đổi được dựng lại."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from video_studio import scene_cache, scenes, voice
from video_studio.captions import Cue
from video_studio.settings import RenderSettings

CAST = Path(__file__).parent.parent / "examples" / "dan_nhan_vat"


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def _md5(path: Path) -> str:
    return subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:v", "-f", "md5", "-"],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def studio(tmp_path, monkeypatch):
    """Dựng nhanh (khung nhỏ, giọng giả), đếm số đoạn cảnh thật sự được dựng."""
    def fake_tts(text, name, rate, out_path, retries=2, pitch="+0Hz"):
        _ffmpeg("-f", "lavfi", "-i", f"sine=f=300:d={0.25 * len(text.split()) + 0.2}",
                "-c:a", "libmp3lame", str(out_path))
        return [Cue(0.25 * i, 0.25 * i + 0.25, w) for i, w in enumerate(text.split())]

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    rendered: list[str] = []
    real = scenes._render_scene

    def counting(ffmpeg, scene, motion, duration, voice_path, settings, out, *a, **kw):
        rendered.append(scene.text)
        return real(ffmpeg, scene, motion, duration, voice_path, settings, out, *a, **kw)

    monkeypatch.setattr(scenes, "_render_scene", counting)
    cast = tmp_path / "dàn"
    shutil.copytree(CAST, cast)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 320, 180, "ultrafast", 25
    s.title.enabled, s.subtitle.font_size, s.scene.thumbnail = False, 14, False
    s.scene.image_dir, s.scene.character_dir = "", str(cast)
    s.scene.lipsync, s.voice.enabled = "loudness", True
    s.scene.script = ("[nền: khu rừng]\nMèo: Đi câu cá nhé!\nChó: Được thôi.\n\n"
                      "[nền: bên ao]\nKể: Hai bạn tới bờ ao.\n\n"
                      "[nền: làng quê]\nMèo: Về nhà thôi.")
    return s, rendered, cast, tmp_path


def test_unchanged_scenes_are_reused(studio):
    s, rendered, _cast, tmp = studio
    first = scenes.render_scenes(s, tmp / "a.mp4")
    assert len(rendered) == 3
    rendered.clear()
    again = scenes.render_scenes(s, tmp / "b.mp4")
    assert rendered == []  # không đổi gì: không dựng lại cảnh nào
    assert _md5(first) == _md5(again)

    s.scene.script = s.scene.script.replace("Hai bạn tới bờ ao.", "Hai bạn đi tới bờ ao xanh.")
    s.title.enabled, s.title.text = True, "Đi câu"  # tiêu đề vẽ ở bước ghép: không làm dựng lại cảnh
    edited = scenes.render_scenes(s, tmp / "c.mp4")
    assert rendered == ["Hai bạn đi tới bờ ao xanh."]
    assert scenes.probe(edited).duration > scenes.probe(first).duration  # câu dài hơn


def test_settings_and_character_changes_invalidate(studio):
    s, rendered, cast, tmp = studio
    scenes.render_scenes(s, tmp / "a.mp4")
    rendered.clear()
    s.scene.character_height = 0.5  # cỡ nhân vật đổi: mọi cảnh có nhân vật dựng lại
    scenes.render_scenes(s, tmp / "b.mp4")
    assert len(rendered) == 3
    rendered.clear()
    # Vẽ lại Chó (sửa file hình): chỉ cảnh có Chó dựng lại
    body = cast / "Chó" / "body.png"
    body.write_bytes(body.read_bytes() + b"\0")
    scenes.render_scenes(s, tmp / "c.mp4")
    assert rendered == ["Đi câu cá nhé! Được thôi."]


def test_adding_mascot_greetings_keeps_story_scenes(studio):
    s, rendered, _cast, tmp = studio
    scenes.render_scenes(s, tmp / "a.mp4")
    rendered.clear()
    s.scene.mascot, s.scene.intro, s.scene.outro = "Mèo", "Chào các bạn!", "Tạm biệt!"
    scenes.render_scenes(s, tmp / "b.mp4")
    assert rendered == ["Chào các bạn!", "Tạm biệt!"]  # chỉ dựng hai cảnh chào mới


def test_cache_can_be_turned_off(studio, monkeypatch):
    s, rendered, _cast, tmp = studio
    monkeypatch.setenv("VSTUDIO_SCENE_CACHE", "off")
    scenes.render_scenes(s, tmp / "a.mp4")
    scenes.render_scenes(s, tmp / "b.mp4")
    assert len(rendered) == 6


def test_prune_drops_least_recently_used(tmp_path):
    for k, age in (("a" * 64, 300), ("b" * 64, 100), ("c" * 64, 200)):
        (tmp_path / f"{k}_00.mp4").write_bytes(b"x" * 1000)
        meta = tmp_path / f"{k}.json"
        meta.write_text('{"parts": 1}')
        os.utime(meta, (1e9 - age, 1e9 - age))
    scene_cache.prune(tmp_path, limit=2100)
    left = sorted(p.name[:1] for p in tmp_path.glob("*.json"))
    assert left == ["b", "c"]  # "a" dùng lâu nhất bị xoá


def test_broken_entry_is_a_miss(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_SCENE_CACHE", str(tmp_path / "c"))
    part = tmp_path / "p.mp4"
    part.write_bytes(b"video")
    scene_cache.put("k" * 64, [part, part])
    work = tmp_path / "w"
    work.mkdir()
    assert len(scene_cache.get("k" * 64, 2, work, "scene_000")) == 2
    assert scene_cache.get("k" * 64, 1, work, "scene_000") is None  # số đoạn quay khác
    (tmp_path / "c" / f"{'k' * 64}_01.mp4").unlink()
    assert scene_cache.get("k" * 64, 2, work, "scene_000") is None
