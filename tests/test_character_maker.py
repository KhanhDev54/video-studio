import json
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from video_studio import character_maker as cm  # noqa: E402
from video_studio.lipsync import EMOTIONS  # noqa: E402
from video_studio import scenes  # noqa: E402
from video_studio.lipsync import SHAPES, Character, load_cast  # noqa: E402
from video_studio.media import probe  # noqa: E402
from video_studio.settings import RenderSettings  # noqa: E402


def test_make_character_writes_full_set(tmp_path):
    s = cm.CharacterSpec("Mèo Mun", "meo", "#424242", "#FFFFFF", eyes="long_lanh", accessory="kinh",
                         voice="vi-VN-NamMinhNeural", pitch="-10Hz")
    folder = cm.make_character(s, tmp_path)
    assert folder.name == "Mèo Mun"
    ch = Character.load(folder)
    assert sorted(ch.mouths) == sorted(SHAPES) and ch.blink is not None
    cfg = json.loads((folder / "nhanvat.json").read_text(encoding="utf-8"))
    assert (cfg["voice"], cfg["pitch"]) == ("vi-VN-NamMinhNeural", "-10Hz")
    assert cm.load_spec(folder) == s
    with pytest.raises(FileExistsError):
        cm.make_character(s, tmp_path)
    cm.make_character(s, tmp_path, overwrite=True)


def _skin_at(s, x, y):
    """Màu thân (kể cả dải màu của nét "soft") tại điểm (x, y) của khung hình."""
    from PySide6.QtGui import QImage, QPainter

    cm._use(s)
    img = QImage(cm.W, cm.H, QImage.Format.Format_ARGB32)
    p = QPainter(img)
    p.fillRect(0, 0, cm.W, cm.H, cm._fill(s))
    p.end()
    return img.pixelColor(x, y)


def _close(a, b, tol=6):
    return all(abs(u - v) <= tol for u, v in zip(a.getRgb()[:3], b.getRgb()[:3]))


@pytest.mark.parametrize("kind", [k for k in cm.KINDS if k != cm.HAND_DRAWN])
@pytest.mark.parametrize("eyes", list(cm.EYES))
@pytest.mark.parametrize("style", list(cm.STYLES))
def test_blink_closes_eyes(kind, eyes, style):
    s = cm.CharacterSpec(kind=kind, eyes=eyes, color="#3366CC", style=style)
    open_ = cm.preview(s)
    closed = cm.preview(s, blink=True)
    # Tâm đồng tử: mắt mở màu tối, mắt nhắm là màu mặt.
    y = int(cm.EYE_Y + cm.face_offset(s) + 4)
    assert open_.pixelColor(cm.EYE_L, y).lightness() < 110  # tròng mắt nâu sẫm
    assert _close(closed.pixelColor(cm.EYE_L, y), _skin_at(s, cm.EYE_L, y))


@pytest.mark.parametrize("kind", [k for k in cm.KINDS if k != cm.HAND_DRAWN])
@pytest.mark.parametrize("mood", list(EMOTIONS))
def test_moods_change_face_and_blink_matches(kind, mood):
    s = cm.CharacterSpec(kind=kind, color="#3366CC")
    assert s.style == "soft"  # nét mặc định
    imgs = cm.layers(s)
    assert {f"body_{mood}", f"mouth_X_{mood}"} <= set(imgs)
    assert imgs[f"body_{mood}"] != imgs["body"]
    assert cm.compose(imgs, mood=mood) != cm.compose(imgs)
    y = int(cm.EYE_Y + cm.face_offset(s) + 4)
    if mood == "vui":  # mắt cười: không có lớp chớp mắt
        assert f"blink_{mood}" not in imgs
    else:  # chớp mắt phủ kín mắt biểu cảm (kể cả mắt mở to khi ngạc nhiên)
        assert _close(cm.compose(imgs, blink=True, mood=mood).pixelColor(cm.EYE_L, y), _skin_at(s, cm.EYE_L, y))


def test_mascots_are_slimes_with_moods(tmp_path):
    assert len(cm.MASCOTS) == 11
    for name in cm.MASCOTS:
        s = cm.mascot_spec(name)
        assert s.kind == "slime" and all(a in cm.ACCESSORIES for a in cm.accessory_items(s))
        assert cm.mascot_label(name).startswith(f"Slime {name} (")
    assert cm.mascot_label("Bút") == "Slime Bút (mũ lưỡi trai + khăn quàng đỏ)"
    folder = cm.make_character(cm.mascot_spec("Mầm"), tmp_path)
    from video_studio import lipsync
    char = lipsync.Character.load(folder)
    assert set(char.moods) == set(EMOTIONS)
    assert char.moods["vui"].blink is None and char.moods["gian"].blink is not None
    assert "X" in char.moods["buon"].mouths


def _alpha(img, x, y):
    return img.pixelColor(x, y).alpha()


@pytest.mark.parametrize("seed", range(6))
def test_hand_drawn_character(seed, tmp_path):
    from video_studio import notionists as nt

    s = cm.random_spec(None)
    s.kind, s.parts = cm.HAND_DRAWN, nt.random_parts(__import__("random").Random(seed))
    s.color, s.name = "#C68642", f"Người {seed}"
    imgs = cm.layers(s)
    base = {"body", "blink", *(f"mouth_{m}" for m in SHAPES)}
    assert base | {f"body_{m}" for m in EMOTIONS} <= set(imgs)
    assert set(imgs) - base - {f"body_{m}" for m in EMOTIONS} <= {f"blink_{m}" for m in EMOTIONS}
    assert all(imgs[f"body_{m}"] != imgs["body"] for m in EMOTIONS)
    body = imgs["body"]
    # Mặt được tô màu da (bộ gốc để trong suốt): ngay dưới hai mắt phải là màu da.
    boxes = nt._eye_boxes({**nt.default_parts(), **s.parts}, (s.color, s.hair, s.accent))
    assert len(boxes) == 2
    k = nt.SIZE / 1744
    y1 = boxes[0][3]
    assert body.pixelColor(int(boxes[0][2] * k) + 15, int(y1 * k) + 12).name() == "#c68642"
    # Chớp mắt: lớp blink chỉ phủ vùng mắt, và khác ảnh lúc mở mắt ở đó.
    eye_x, eye_y = int((boxes[0][0] + boxes[0][2]) / 2 * k), int((boxes[0][1] + boxes[0][3]) / 2 * k)
    assert _alpha(imgs["blink"], eye_x, eye_y) == 255
    assert _alpha(imgs["blink"], 10, 890) == 0
    assert cm.compose(imgs, blink=True) != cm.compose(imgs)
    assert all(imgs[f"mouth_{a}"] != imgs[f"mouth_{b}"] for a in SHAPES for b in SHAPES if a < b)
    if seed == 0:
        folder = cm.make_character(s, tmp_path)
        assert len(Character.load(folder).mouths) == 9
        assert cm.load_spec(folder) == s


def test_mouth_shapes_are_distinct():
    imgs = [cm.draw_mouth(m) for m in SHAPES]
    assert all(a != b for i, a in enumerate(imgs) for b in imgs[i + 1:])
    with pytest.raises(ValueError):
        cm.draw_mouth("Z")


def test_random_spec_is_valid_and_deterministic():
    assert cm.random_spec(7) == cm.random_spec(7)
    for seed in range(30):
        s = cm.random_spec(seed)
        assert s.kind in cm.KINDS and s.eyes in cm.EYES and s.accessory in cm.ACCESSORIES


def test_safe_folder_name():
    assert cm.safe_folder_name("Bé: Na?") == "Bé Na"
    assert cm.safe_folder_name("con") == "con_"
    with pytest.raises(ValueError):
        cm.safe_folder_name("???")


def _pixel(video: Path, t: float, x: int, y: int, width: int) -> tuple[int, int, int]:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    i = (y * width + x) * 3
    return raw[i], raw[i + 1], raw[i + 2]


def test_generated_cast_in_dialogue_video(tmp_path):
    cast = tmp_path / "dàn"
    cm.make_character(cm.CharacterSpec("Đỏ", "gau", "#D03030", "#D03030"), cast)
    cm.make_character(cm.CharacterSpec("Xanh", "tho", "#3040D0", "#3040D0"), cast)
    assert set(load_cast(cast)) == {"đỏ", "xanh"}
    bg = tmp_path / "nền"
    bg.mkdir()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=640x360",
                    "-frames:v", "1", str(bg / "nen.png")], check=True)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 320, 180, "ultrafast", 25
    s.title.enabled = s.subtitle.enabled = False
    s.voice.enabled = False
    s.scene.script = "Đỏ: Chào bạn!\nXanh: Chào!"
    s.scene.image_dir, s.scene.character_dir, s.scene.fade = str(bg), str(cast), 0
    s.scene.seconds_per_scene, s.scene.motion = 1.0, False
    out = scenes.render_scenes(s, tmp_path / "gau_tho.mp4")
    assert probe(out).duration == pytest.approx(1.0, abs=0.2)
    # Nhân vật cao 99 px, rộng 66 px; bụng ở khoảng 60% chiều cao. Trái là Đỏ, phải là Xanh.
    y = 180 - 99 + int(99 * 0.65)
    left, right = _pixel(out, 0.5, 12 + 33, y, 320), _pixel(out, 0.5, 320 - 12 - 33, y, 320)
    assert left[0] > 150 and left[2] < 100, left
    assert right[2] > 150 and right[0] < 100, right


def test_actor_y_expression():
    a = scenes.Actor(Path("f_%05d.png"), "0", talk=[(0.5, 1.5)])
    assert scenes._actor_y(a, 400, False) == "H-h"
    y = scenes._actor_y(a, 400, True)
    assert "sin(" in y and "between(t,0.500,1.500)" in y and y.startswith("'")


def _top_row(video: Path, t: float, x: int, width: int, height: int) -> int:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
    return next(y for y in range(height) if raw[y * width + x] < 200)


@pytest.mark.parametrize("motion", [True, False])
def test_character_moves_while_talking(tmp_path, monkeypatch, motion):
    from video_studio import voice
    from video_studio.captions import Cue

    def fake_tts(text, name, rate, out_path, retries=2, pitch="+0Hz"):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=300:d=2",
                        "-c:a", "libmp3lame", str(out_path)], check=True)
        return [Cue(0, 2, text)]

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    cast = tmp_path / "dàn"
    cm.make_character(cm.CharacterSpec("Gấu", "gau", "#8D6E63"), cast)
    bg = tmp_path / "nền"
    bg.mkdir()
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=640x360",
                    "-frames:v", "1", str(bg / "nen.png")], check=True)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 640, 360, "ultrafast", 25
    s.title.enabled = s.subtitle.enabled = False
    s.voice.enabled = True
    s.scene.script, s.scene.image_dir, s.scene.character_dir = "Gấu: Xin chào các bạn.", str(bg), str(cast)
    s.scene.fade, s.scene.motion, s.scene.lipsync, s.scene.pause = 0, False, "loudness", 0
    s.scene.character_side, s.scene.character_motion = "center", motion
    out = scenes.render_scenes(s, tmp_path / "nhun.mp4")
    tops = {_top_row(out, t, 320, 640, 360) for t in (0.1, 0.3, 0.55, 0.8, 1.05, 1.3)}
    assert (len(tops) > 1) == motion, tops


def test_hand_drawn_face_is_skin_for_every_hair():
    # Mặt phải có màu da với mọi kiểu tóc (tóc mái không được che chỗ bên dưới mắt).
    from video_studio import notionists as nt

    colors = ("#C68642", "#3B2A20", "#90CAF9")
    k = nt.SIZE / 1744
    eye = nt._eye_boxes(nt.default_parts(), colors)[0]
    x, y = int((eye[0] + eye[2]) / 2 * k), int((eye[3] + 40) * k)
    bad = [h for h in nt.variants("hair")
           if nt.render(nt.svg({**nt.default_parts(), "hair": h}, colors, skip={"lips"}), nt.SIZE)
           .pixelColor(x, y).name() != "#c68642"]
    assert not bad


@pytest.mark.parametrize("kind", ["slime", "meo", "nguoi"])
@pytest.mark.parametrize("item, xy, layer", [
    ("mu_luoi_trai", (300, 180), "rig_top"), ("mu_tot_nghiep", (200, 88), "rig_top"),
    ("mu_dau_bep", (300, 60), "rig_top"), ("khan_quang_do", (270, 560), "rig_face"),
    ("ca_vat", (300, 600), "rig_face"), ("kinh_ram", (cm.EYE_L, cm.EYE_Y), "rig_face"),
    ("tap_de", None, "rig_base"),
])
def test_school_and_city_items_are_drawn(kind, item, xy, layer):
    """Món hoá trang đời thường vẽ đúng chỗ, nằm đúng lớp của khung động."""
    plain = cm.CharacterSpec(kind=kind, color="#8BC34A", accent="#FFFFFF")
    dressed = cm.CharacterSpec(kind=kind, color="#8BC34A", accent="#FFFFFF", accessory=item)
    if xy is None:  # tạp dề: túi trước ở giữa thân
        xy = (300, 735 if kind == "slime" else 670)
        dy = 0
    else:
        dy = cm.face_offset(dressed)
    a, b = cm.preview(plain), cm.preview(dressed)
    x, y = xy[0], int(xy[1] + dy)
    assert a.pixelColor(x, y) != b.pixelColor(x, y)
    rig = cm.rig_layers(dressed)
    assert rig[layer].pixelColor(x, y).alpha() > 0
    if item == "kinh_ram":  # chớp mắt không xoá kính râm
        assert cm.draw_blink(dressed).pixelColor(x, y).alpha() > 0
