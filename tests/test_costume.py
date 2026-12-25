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
Phù thuỷ = mũ phù thuỷ, giọng bà già, đũa thần lấp lánh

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
    assert found[2].unknown == ["đũa thần lấp lánh"]
    hat = costume.to_spec(costume.Costume("Bé", "mèo cam, mũ đỏ"))
    assert hat.kind == "meo" and hat.color == costume.COLORS["cam"]  # "đỏ" là màu mũ, không đổi màu mèo
    assert costume.to_spec(costume.Costume("Lá", "slime xanh lá")).accessory == "none"


def test_costume_warnings_and_check_script():
    s = RenderSettings()
    s.scene.script = SCRIPT
    warns = scenes.check_script(s)
    assert any("Phù thuỷ" in w and "đũa thần lấp lánh" in w for w in warns)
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


def test_princess_outfit_words():
    c = costume.Costume("Công chúa", "slime hồng, tóc vàng gợn sóng, váy tím, vương miện, mi cong")
    spec = costume.to_spec(c)
    assert cm.accessory_items(spec) == ["toc_xoan", "vay", "vuong_mien", "mi_cong"]
    assert spec.hair == costume.COLORS["vàng"] and spec.accent == costume.COLORS["tím"]
    assert spec.color == costume.COLORS["hồng"] and not c.unknown
    buns = costume.to_spec(costume.Costume("Bé", "slime hồng, tóc nâu búi"))
    assert cm.accessory_items(buns) == ["toc_bui"]  # kiểu tóc riêng thay cho tóc dài mặc định


def test_new_princess_items_change_the_picture():
    base = cm.CharacterSpec("C", "slime", "#FFB3CF", hair="#FFCA28", eyes="long_lanh")
    plain = cm.draw_body(base)
    for item in ("toc_xoan", "toc_bui", "vay", "mi_cong"):
        dressed = cm.CharacterSpec("C", "slime", "#FFB3CF", hair="#FFCA28", eyes="long_lanh", accessory=item)
        assert cm.draw_body(dressed) != plain, item
    # váy nằm ở lớp thân (dưới tay) để tay không bị váy che khi khung động xoay tay
    with_dress = cm.CharacterSpec("C", "slime", "#FFB3CF", hair="#FFCA28", eyes="long_lanh", accessory="vay")
    assert cm.draw_body(with_dress, part="base") != cm.draw_body(base, part="base")
    assert cm.draw_body(with_dress, part="face") == cm.draw_body(base, part="face")


def test_school_and_city_costumes():
    pupil = costume.to_spec(costume.Costume("Bút", "slime xanh dương, mũ lưỡi trai, khăn quàng đỏ, giọng trẻ con"))
    assert pupil.color == costume.COLORS["xanh dương"] and pupil.accessory == "mu_luoi_trai+khan_quang_do"
    teacher = costume.to_spec(costume.Costume("Thầy", "gấu nâu, kính, cà vạt"))
    assert teacher.kind == "gau" and teacher.accessory == "kinh+ca_vat"
    cool = costume.to_spec(costume.Costume("Ngầu", "slime tím, kính đen"))
    assert cool.accessory == "kinh_ram" and cool.color == costume.COLORS["tím"]  # "đen" là màu kính
    chef = costume.Costume("Bếp", "mèo cam, mũ đầu bếp, tạp dề")
    assert costume.to_spec(chef).accessory == "mu_dau_bep+tap_de" and chef.unknown == []
    grad = costume.to_spec(costume.Costume("Tú", "thỏ trắng, mũ tốt nghiệp"))
    assert grad.accessory == "mu_tot_nghiep"
