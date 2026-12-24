"""Hoá trang theo kịch bản: dòng "Tên = mô tả" tự tạo nhân vật."""

import os
import subprocess

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from video_studio import costume, lipsync, scenes  # noqa: E402
from video_studio import character_maker as cm  # noqa: E402
from video_studio.settings import RenderSettings  # noqa: E402

SCRIPT = """Ếch = slime xanh lá, mắt ếch, vương miện, giọng nam
Công chúa = slime hồng, tóc vàng, vương miện công chúa, mắt to
Phù thuỷ = mũ phù thuỷ, giọng bà già, váy lấp lánh

[nen.png]
Ếch: Chào công chúa!
Công chúa (vui): Ôi, một chú ếch biết nói!
Phù thuỷ: Hừ, để xem."""


def test_split_script_takes_out_costume_lines():
    found, rest = costume.split_script(SCRIPT + "\nBíp: 1 + 1 = 2\n1 + 1 = 2")
    assert [c.name for c in found] == ["Ếch", "Công chúa", "Phù thuỷ"]
    assert rest.startswith("[nen.png]") and "Bíp: 1 + 1 = 2" in rest and rest.endswith("1 + 1 = 2")


def test_description_to_spec():
    found, _ = costume.split_script(SCRIPT)
    frog, princess, witch = (costume.to_spec(c) for c in found)
    assert frog.kind == "slime" and frog.color == costume.COLORS["xanh lá"]
    assert frog.accessory == "mat_ech+vuong_mien" and frog.voice == "vi-VN-NamMinhNeural"
    assert princess.hair == costume.COLORS["vàng"] and princess.eyes == "long_lanh"
    assert cm.accessory_items(princess) == ["toc_dai", "vuong_mien_nho"]
    assert witch.accessory == "mu_phu_thuy" and witch.pitch == "-10Hz"
    assert found[2].unknown == ["váy lấp lánh"]
    hat = costume.to_spec(costume.Costume("Bé", "mèo cam, mũ đỏ"))
    assert hat.kind == "meo" and hat.color == costume.COLORS["cam"]  # "đỏ" là màu mũ, không đổi màu mèo
    assert costume.to_spec(costume.Costume("Lá", "slime xanh lá")).accessory == "none"


def test_costume_warnings_and_check_script():
    s = RenderSettings()
    s.scene.script = SCRIPT
    warns = scenes.check_script(s)
    assert any("Phù thuỷ" in w and "váy lấp lánh" in w for w in warns)
    assert not any("không khớp nhân vật" in w for w in warns)


def test_build_cast_reuses_folder():
    found, _ = costume.split_script(SCRIPT)
    folder = costume.build_cast(found)
    cast = lipsync.load_cast(folder)
    assert set(cast) == {"ếch", "công chúa", "phù thuỷ"}
    assert cast["ếch"].voice == "vi-VN-NamMinhNeural"
    assert costume.build_cast(found) == folder


def test_render_with_costumes(tmp_path):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x2060a0:s=640x360",
                    "-frames:v", "1", str(tmp_path / "nen.png")], check=True)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.fps = 320, 180, 10
    s.voice.enabled = False
    s.title.enabled = False
    s.subtitle.enabled = False
    s.scene.script, s.scene.image_dir = SCRIPT, str(tmp_path)
    s.scene.seconds_per_scene, s.scene.thumbnail = 1.5, False
    out = scenes.render_scenes(s, tmp_path / "ech.mp4")
    assert out.is_file() and out.stat().st_size > 1000
