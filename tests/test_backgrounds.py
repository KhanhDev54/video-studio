"""Bộ nền truyện cổ tích: [nền: lâu đài] trong kịch bản."""

import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from video_studio import backgrounds as bg, scenes  # noqa: E402
from video_studio.settings import RenderSettings  # noqa: E402


def test_scene_names():
    assert bg.scene_key("Lâu đài") == "lau_dai"
    assert bg.scene_key("lau dai") == "lau_dai"
    assert bg.scene_key("bên giếng") == "ao"
    assert bg.scene_key("TRONG CUNG ĐIỆN") == "cung_dien"
    assert bg.scene_key("sao hoả") is None


@pytest.mark.parametrize("key", list(bg.SCENES))
@pytest.mark.parametrize("size", [(360, 640), (640, 360)])
def test_every_scene_draws_something(key, size):
    img = bg.render(key, *size)
    assert (img.width(), img.height()) == size
    colors = {img.pixelColor(x, y).name() for x in range(0, size[0], 37) for y in range(0, size[1], 41)}
    assert len(colors) > 20  # có trời, đất, đồ vật chứ không phải một mảng màu


def test_expand_script_and_render(tmp_path):
    script = "[nền: bên ao]\nẾch: Chào!\n\n[nền: Lâu đài]\nẾch: Đi thôi."
    out = bg.expand_script(script, 320, 180, tmp_path)
    paths = re.findall(r"^\[(.+)\]$", out, re.M)
    assert len(paths) == 2 and all(os.path.isfile(p) for p in paths)
    assert "Ếch: Chào!" in out
    with pytest.raises(ValueError, match="Không có nền"):
        bg.expand_script("[nền: sao hoả]\nA", 320, 180, tmp_path)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.fps = 320, 180, 10
    s.voice.enabled = s.title.enabled = s.subtitle.enabled = False
    s.scene.script, s.scene.seconds_per_scene, s.scene.thumbnail = script, 1.0, False
    video = scenes.render_scenes(s, tmp_path / "nen.mp4")
    assert video.is_file() and video.stat().st_size > 1000


def test_unknown_background_warning():
    s = RenderSettings()
    s.scene.script = "[nền: sao hoả]\nKể: Ngày xưa."
    assert any("sao hoả" in w for w in scenes.check_script(s))
