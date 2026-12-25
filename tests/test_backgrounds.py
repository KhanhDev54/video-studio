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
    assert bg.scene_key("Lớp học") == "lop_hoc" and bg.scene_key("trường học") == "lop_hoc"
    assert bg.scene_key("đường phố") == "thanh_pho" and bg.scene_key("Thành phố") == "thanh_pho"
    assert bg.scene_key("công viên") == "cong_vien"
    assert bg.scene_key("phòng ngủ") == "phong_ngu" and bg.scene_key("trong nhà") == "phong_khach"
    assert len(bg.SCENES) == 12 and "lớp học" in bg.names()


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


def test_animated_background_has_moving_layers(tmp_path):
    path = bg.save("rung", 360, 640, tmp_path)
    assert bg.animated_key(path) == ("rung", 360, 640)
    assert bg.animated_key(tmp_path / "anh_cua_toi.png") is None
    sprites = bg.ambient(path)
    names = {os.path.basename(str(s["path"])).split("_")[1] for s in sprites}
    assert {"la", "bui"} <= names and all(os.path.isfile(s["path"]) for s in sprites)
    static = bg.save("lau_dai", 360, 640, tmp_path, animated=False)
    assert bg.ambient(static) == []
    moving = bg.ambient(bg.save("lau_dai", 360, 640, tmp_path))
    assert any(os.path.basename(str(s["path"])).startswith("hat_may") for s in moving)  # mây tách khỏi nền để trôi
    x, y = scenes._sprite_xy(moving[0], 1.5)
    assert "t+1.500" in x and "mod(" in x and "'" not in x


def test_ambient_layers_in_filter_graph(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(scenes, "_run", lambda cmd, cancel=None: calls.append(cmd))
    s = RenderSettings()
    s.output.width, s.output.height, s.output.fps = 360, 640, 10
    image = bg.save("dem", 360, 640, tmp_path)
    scene = scenes.Scene([scenes.Line(None, "Đêm.")], image)
    scenes._render_scene("ffmpeg", scene, "none", 1.0, None, s, tmp_path / "x.mp4", None)
    cmd = calls[0]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert graph.count("overlay=x='") >= 16  # đom đóm bay
    assert cmd.count("-loop") >= 16


@pytest.mark.parametrize("key", ["lop_hoc", "thanh_pho", "cong_vien", "phong_ngu", "phong_khach"])
def test_everyday_scenes_have_moving_layers(key, tmp_path):
    sprites = bg.ambient(bg.save(key, 360, 640, tmp_path))
    assert sprites and all(os.path.isfile(s["path"]) for s in sprites)
