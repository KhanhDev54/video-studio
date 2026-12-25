"""Nhận diện kênh: logo góc, màn mở đầu/kết thúc tự tạo hoặc từ file, nối vào hai đầu video."""

import json
import subprocess
from pathlib import Path

import pytest

from video_studio import branding, scenes, thumbnail
from video_studio.captions import Cue
from video_studio.media import probe, require_ffmpeg
from video_studio.pipeline import render_one
from video_studio.settings import PresetStore, RenderSettings


def _frame(video: Path, t: float, tmp: Path) -> list[tuple[int, int, int]]:
    """Khung hình ở giây `t`, trả về điểm ảnh RGB (đọc thô bằng ffmpeg, không cần Pillow)."""
    info = probe(video)
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t}", "-i", str(video), "-frames:v", "1",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], check=True, capture_output=True).stdout
    px = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
    assert len(px) == info.width * info.height
    return px


def _at(px, width, x, y):
    return px[y * width + x]


@pytest.fixture(scope="module")
def assets(tmp_path_factory):
    d = tmp_path_factory.mktemp("Kênh của tôi")
    # logo: hình vuông đỏ tươi (dễ nhận ra trong khung hình)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=200x200",
                    "-frames:v", "1", str(d / "logo kênh.png")], check=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=25:duration=6",
                    "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest", "-c:v", "libx264",
                    "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "clip.mp4")], check=True)
    # video mở đầu có sẵn của kênh: khác tỉ lệ khung, không có tiếng
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=400x400:r=24:d=1.5",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(d / "mở đầu.mp4")],
                   check=True)
    return d


def _settings(assets) -> RenderSettings:
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 320, 180, "ultrafast", 25
    s.title.text, s.title.font_size = "", 16
    s.subtitle.font_size = 14
    s.cut.target_duration = 4
    s.brand.logo = str(assets / "logo kênh.png")
    s.brand.channel_name = "Kênh Thử Nghiệm"
    return s


def test_preset_keeps_brand_and_rejects_bad_values(tmp_path, assets):
    s = _settings(assets)
    s.brand.intro, s.brand.outro, s.brand.logo_corner = "card", "file", "bottom-right"
    store = PresetStore(tmp_path)
    store.save("kênh", s)
    assert store.load("kênh").brand == s.brand
    for key, value in (("logo_corner", "middle"), ("card_color", "#FFF,x"), ("intro", "auto"),
                       ("logo_opacity", 2.0), ("outro_seconds", 0.0)):
        data = RenderSettings().to_dict()
        data["brand"][key] = value
        (tmp_path / "xau.json").write_text(json.dumps(data), encoding="utf-8")
        with pytest.raises(ValueError):
            store.load("xau")
    # preset cũ chưa có mục "brand" vẫn mở được
    assert RenderSettings.from_dict({"output": {"fps": 25}}).brand == RenderSettings().brand


def test_check_inputs_reports_missing_files(assets):
    s = _settings(assets)
    s.brand.logo = str(assets / "khong_co.png")
    with pytest.raises(ValueError, match="logo"):
        branding.check_inputs(s)
    s = RenderSettings()
    s.brand.intro = "card"
    with pytest.raises(ValueError, match="logo hoặc tên kênh"):
        branding.check_inputs(s)
    s.brand.intro, s.brand.outro = "none", "file"
    with pytest.raises(ValueError, match="file kết thúc"):
        branding.check_inputs(s)


def test_cards_and_files_match_the_video_format(assets, tmp_path):
    s = _settings(assets)
    s.brand.intro, s.brand.outro = "file", "card"
    s.brand.intro_file = str(assets / "mở đầu.mp4")
    s.brand.outro_seconds = 3.0
    ffmpeg, _ = require_ffmpeg()
    b = branding.make_bumpers(ffmpeg, s, tmp_path)
    assert b.intro_duration == pytest.approx(1.5, abs=0.05) and b.outro_duration == 3.0
    for path, length in ((b.intro, 1.5), (b.outro, 3.0)):
        info = probe(path)
        assert (info.width, info.height) == (320, 180) and info.has_audio
        assert info.duration == pytest.approx(length, abs=0.1)
    # ảnh làm màn mở đầu: hiện đúng số giây đã chọn
    s.brand.intro_file, s.brand.intro_seconds, s.brand.outro = s.brand.logo, 2.0, "none"
    b = branding.make_bumpers(ffmpeg, s, tmp_path)
    assert b.outro is None and probe(b.intro).duration == pytest.approx(2.0, abs=0.1)


def test_render_adds_intro_outro_and_corner_logo(assets, tmp_path):
    s = _settings(assets)
    s.brand.intro, s.brand.outro = "card", "card"
    s.brand.intro_seconds, s.brand.outro_seconds = 1.5, 2.0
    s.brand.logo_corner, s.brand.logo_size, s.brand.logo_opacity = "top-right", 0.3, 1.0
    s.subtitle.export_srt = True
    s.voice.enabled = False
    out = render_one([assets / "clip.mp4"], s, tmp_path / "video kênh.mp4", seed=1)
    info = probe(out)
    assert info.duration == pytest.approx(1.5 + 4 + 2.0, abs=0.2)
    px = _frame(out, 3.0, tmp_path)  # giữa phần chính: logo đỏ ở góc phải trên, góc trái thì không
    r, g, bl = _at(px, 320, 320 - 7 - 20, 7 + 20)
    assert r > 200 and g < 60 and bl < 60
    assert _at(px, 320, 27, 27) != _at(px, 320, 293, 27)
    px = _frame(out, 1.55, tmp_path)  # vừa vào phần chính: logo góc chưa hiện (hiện dần)
    r, g, bl = _at(px, 320, 320 - 7 - 20, 7 + 20)
    assert not (r > 200 and g < 60)
    px = _frame(out, 1.0, tmp_path)  # màn mở đầu: logo to ở giữa, không có logo góc
    r, g, bl = _at(px, 320, 160, 70)
    assert r > 200 and g < 60
    r, g, bl = _at(px, 320, 293, 27)
    assert not (r > 200 and g < 60)


def test_srt_and_chapters_shift_by_intro(assets, tmp_path):
    s = _settings(assets)
    s.brand.intro, s.brand.intro_seconds, s.brand.chime = "card", 2.0, False
    s.scene.script = "# Chương một\nXin chào.\n\n# Chương hai\nTạm biệt."
    s.scene.image_dir = str(assets)
    s.scene.seconds_per_scene, s.scene.thumbnail = 1.5, False
    s.subtitle.export_srt = True
    out = scenes.render_scenes(s, tmp_path / "ke chuyen.mp4")
    assert probe(out).duration == pytest.approx(2.0 + 3.0, abs=0.2)
    srt = (tmp_path / "ke chuyen.srt").read_text(encoding="utf-8")
    assert "00:00:02,000 -->" in srt
    assert (tmp_path / "ke chuyen_chuong.txt").read_text(encoding="utf-8") == (
        "00:00 Mở đầu\n00:02 Chương một\n00:03 Chương hai\n")  # màn mở đầu thành chương "Mở đầu"


def test_shift_cues():
    cues = [Cue(0.5, 1.0, "a")]
    assert branding.shift_cues(cues, 0) is cues
    assert branding.shift_cues(cues, 2.0) == [Cue(2.5, 3.0, "a")]


def test_thumbnail_with_logo(assets, tmp_path):
    out = thumbnail.make_thumbnail(assets / "logo kênh.png", "Thử", tmp_path / "bia.jpg",
                                   logo=assets / "logo kênh.png", size=(320, 180))
    assert probe(out).width == 320


def test_button_text_is_configurable(assets):
    s = _settings(assets)
    s.brand.button_text = "SUBSCRIBE {ngay}"
    ass = branding._card_ass(s, True, 5.0, 100)
    assert "SUBSCRIBE" in ass and "ĐĂNG KÝ" not in ass and "{ngay}" not in ass  # ngoặc nhọn bị thoát
    s.brand.button_text = ""
    assert "Btn,,0" not in branding._card_ass(s, True, 5.0, 100)


def test_logo_fade_filter(assets):
    s = _settings(assets)
    assert "fade=in" in branding.watermark_filter(s, 3, 10.0)
    assert "-loop" in branding.watermark_input(s, 10.0)
    s.brand.logo_fade = False
    assert "fade" not in branding.watermark_filter(s, 3, 10.0)
    assert "-loop" not in branding.watermark_input(s, 10.0)
