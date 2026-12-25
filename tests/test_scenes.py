import subprocess
from pathlib import Path

import pytest

from video_studio import scenes, voice
from video_studio.captions import Cue
from video_studio.media import probe
from video_studio.settings import RenderSettings


def _image(path: Path, color: str) -> Path:
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=640x480,"
                    f"drawbox=c={color}:t=fill:w=200:h=200:x=220:y=140", "-frames:v", "1", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def image_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("Ảnh nhân vật")
    _image(d / "01 mèo ngủ.png", "red")
    _image(d / "02 mèo câu cá.jpg", "blue")
    _image(d / "03 100% vui.png", "green")
    return d


def _settings(image_dir, script: str) -> RenderSettings:
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 320, 180, "ultrafast", 25
    s.title.text, s.title.font_size = "Chú mèo lười", 16
    s.subtitle.font_size, s.subtitle.margin_v = 14, 10
    s.scene.script, s.scene.image_dir, s.scene.seconds_per_scene = script, str(image_dir), 1.5
    return s


def test_parse_script_tags_and_folder_order(image_dir):
    script = "[03 100% vui.png]\nCảnh một\nnhiều dòng.\n\nCảnh hai.\r\n\r\nCảnh ba.\n\n\nCảnh bốn."
    got = scenes.parse_script(script, image_dir)
    assert [s.text for s in got] == ["Cảnh một nhiều dòng.", "Cảnh hai.", "Cảnh ba.", "Cảnh bốn."]
    # Ảnh đã gắn thẻ không bị dùng lại theo thứ tự thư mục; hết ảnh thì giữ ảnh cảnh trước.
    assert [s.image.name for s in got] == ["03 100% vui.png", "01 mèo ngủ.png", "02 mèo câu cá.jpg",
                                          "02 mèo câu cá.jpg"]


def test_parse_script_errors(image_dir, tmp_path):
    with pytest.raises(ValueError, match="trống"):
        scenes.parse_script("  \n\n ", image_dir)
    with pytest.raises(ValueError, match="không tìm thấy ảnh"):
        scenes.parse_script("[khong_co.png]\nxin chào", image_dir)
    with pytest.raises(ValueError, match="chưa có ảnh"):
        scenes.parse_script("xin chào", tmp_path)


def test_render_scenes_without_voice(image_dir, tmp_path):
    s = _settings(image_dir, "Ngày xửa ngày xưa.\n\nCó một chú mèo.\n\n[03 100% vui.png]\nHết.")
    s.audio.keep_original = False
    out = scenes.render_scenes(s, tmp_path / "hoạt hình.mp4")
    info = probe(out)
    assert (info.width, info.height) == (320, 180) and info.has_audio
    assert info.duration == pytest.approx(4.5, abs=0.3)


def test_render_scenes_with_tts_timing(image_dir, tmp_path, monkeypatch):
    """Giả lập Edge TTS: mỗi cảnh dài theo lời đọc + pause, phụ đề lệch đúng theo cảnh."""
    def fake_tts(text, _voice, _rate, out_path, retries=2, **_kw):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                        "-c:a", "libmp3lame", str(out_path)], check=True)
        return [Cue(0.1 * i, 0.1 * i + 0.1, w) for i, w in enumerate(text.split())]

    seen = {}
    real_build = scenes.captions.build_ass

    def spy(*args, **kw):
        seen["cues"] = args[-1]
        return real_build(*args, **kw)

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    monkeypatch.setattr(scenes.captions, "build_ass", spy)
    s = _settings(image_dir, "Một hai.\n\nBa bốn.")
    s.voice.enabled, s.scene.pause = True, 0.5
    out = scenes.render_scenes(s, tmp_path / "tts.mp4")
    assert probe(out).duration == pytest.approx(3.0, abs=0.3)
    starts = [round(c.start, 2) for c in seen["cues"]]
    assert starts[0] == 0 and 1.4 < starts[-1] < 1.7  # cảnh 2 bắt đầu sau ~1.5 s


def test_tts_runs_lines_in_parallel_and_stops_on_error(image_dir, tmp_path, monkeypatch):
    import threading
    import time
    lock, state = threading.Lock(), {"now": 0, "max": 0}

    def fake_tts(text, _voice, _rate, out_path, retries=2, **_kw):
        with lock:
            state["now"] += 1
            state["max"] = max(state["max"], state["now"])
        time.sleep(0.2)
        with lock:
            state["now"] -= 1
        if text == "Hỏng.":
            raise voice.VoiceError("mất mạng")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.3",
                        "-c:a", "libmp3lame", str(out_path)], check=True)
        return [Cue(0, 0.3, text)]

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    s = _settings(image_dir, "\n\n".join(f"Câu {i}." for i in range(6)))
    s.voice.enabled = True
    assert scenes.render_scenes(s, tmp_path / "ok.mp4").is_file()
    assert state["max"] > 1
    s.scene.script = "Một.\n\nHỏng.\n\nBa."
    with pytest.raises(voice.VoiceError, match="mất mạng"):
        scenes.render_scenes(s, tmp_path / "loi.mp4")


def test_tts_cache_is_written_atomically(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_CACHE_DIR", str(tmp_path / "cache"))
    audio = tmp_path / "a.mp3"
    audio.write_bytes(b"abc")
    voice._cache_put("k", audio, [Cue(0, 1, "a")])
    assert sorted(p.name for p in (tmp_path / "cache").iterdir()) == ["k.json", "k.mp3"]
    assert voice._cache_get("k", tmp_path / "b.mp3") == [Cue(0, 1, "a")]


def test_motion_filters_are_valid(image_dir, tmp_path):
    for motion in (*scenes.MOTIONS, "none"):
        vf = scenes._motion_filter(motion, 160, 90, 10, 10, 0.2)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(image_dir / "01 mèo ngủ.png"), "-vf", vf,
                        "-frames:v", "10", str(tmp_path / f"{motion}.mp4")], check=True)


@pytest.mark.skipif(not __import__("os").environ.get("VSTUDIO_TEST_TTS"), reason="cần mạng; đặt VSTUDIO_TEST_TTS=1")
def test_scenes_with_real_tts(image_dir, tmp_path):
    s = _settings(image_dir, "Ngày xửa ngày xưa.\n\nCó một chú mèo lười.")
    s.voice.enabled = True
    out = scenes.render_scenes(s, tmp_path / "real.mp4")
    assert probe(out).duration > 1.5


def test_chapters_from_headings(image_dir, tmp_path):
    script = ("Mở màn không tên chương.\n\n"
              "# Gặp bạn mới\n[02 mèo câu cá.jpg]\nMèo gặp chó.\n\n"
              "[01 mèo ngủ.png]\n# Đi ngủ\nMèo ngủ.\n\n"
              "# Hết")
    parsed = scenes.parse_script(script, image_dir)
    assert [s.chapter for s in parsed] == [None, "Gặp bạn mới", "Đi ngủ", "Hết"]
    assert parsed[1].image.name == "02 mèo câu cá.jpg" and parsed[1].text == "Mèo gặp chó."
    assert parsed[3].lines == ()  # cảnh chỉ có tên chương
    s = _settings(image_dir, script)
    s.scene.thumbnail = False
    out = scenes.render_scenes(s, tmp_path / "chuong.mp4")
    assert (tmp_path / "chuong_chuong.txt").read_text(encoding="utf-8") == (
        "00:00 Gặp bạn mới\n")  # video 6 giây: chương nào cũng dưới 10 giây nên gộp hết vào chương đầu
    assert probe(out).duration == pytest.approx(6.0, abs=0.3)


def test_chapter_timestamps_and_no_file_without_headings(image_dir, tmp_path):
    sc = [scenes.Scene((), image_dir, "A"), scenes.Scene((), image_dir, "B")]
    assert scenes.chapters_text(sc, [0.4, 3725.9]) == "00:00 A\n1:02:05 B\n"
    assert scenes.chapters_text(sc, [12.0, 30.0]) == "00:00 Mở đầu\n00:12 A\n00:30 B\n"  # phần đầu đủ 10 giây
    first = [scenes.Scene((), image_dir, "Mở đầu"), scenes.Scene((), image_dir, "B")]
    assert scenes.chapters_text(first, [2.5, 11.0]) == "00:00 Mở đầu\n00:11 B\n"  # không lặp "Mở đầu"
    assert scenes.write_chapters([scenes.Scene((), image_dir)], [0.0], tmp_path / "v.mp4") is None
    assert not list(tmp_path.glob("*_chuong.txt"))


def test_edited_srt_replaces_generated_subtitles(image_dir, tmp_path, monkeypatch):
    seen = {}
    real_build = scenes.captions.build_ass
    monkeypatch.setattr(scenes.captions, "build_ass", lambda *a, **k: seen.setdefault("cues", a[-1]) and real_build(*a, **k))
    srt = tmp_path / "đã sửa.srt"
    srt.write_text("1\n00:00:00,500 --> 00:00:01,200\nLời đã sửa\n", encoding="utf-8")
    s = _settings(image_dir, "Lời gốc sai chính tả.")
    s.subtitle.srt_file = str(srt)
    out = scenes.render_scenes(s, tmp_path / "v.mp4")
    assert [c.text for c in seen["cues"]] == ["Lời đã sửa"]
    assert "Lời đã sửa" in out.with_suffix(".srt").read_text(encoding="utf-8")
    s.subtitle.srt_file = str(tmp_path / "không có.srt")
    with pytest.raises(ValueError, match="Không tìm thấy file phụ đề"):
        scenes.render_scenes(s, tmp_path / "v2.mp4")


def test_missing_music_fails_before_rendering(image_dir, tmp_path, monkeypatch):
    monkeypatch.setattr(scenes, "_render_scene", lambda *a, **k: pytest.fail("không được dựng"))
    s = _settings(image_dir, "Một cảnh.")
    s.audio.music_path = str(tmp_path / "nhạc đã xoá.mp3")
    with pytest.raises(ValueError, match="Không tìm thấy file nhạc nền"):
        scenes.render_scenes(s, tmp_path / "v.mp4")


def test_thumbnail_failure_keeps_video(image_dir, tmp_path, monkeypatch):
    def broken(*_a, **_k):
        raise RuntimeError("ffmpeg lỗi ảnh bìa")

    monkeypatch.setattr(scenes, "_make_thumbnail", broken)
    msgs = []
    s = _settings(image_dir, "Một cảnh.")
    out = scenes.render_scenes(s, tmp_path / "v.mp4", progress=lambda f, m: msgs.append(m))
    assert out.is_file() and any("Không tạo được ảnh bìa" in m for m in msgs)


def test_preflight_errors_explain_common_beginner_mistakes():
    from video_studio.scenes import check_script, preflight
    from video_studio.settings import RenderSettings

    def error(script, **scene):
        s = RenderSettings()
        s.scene.script = script
        for k, v in scene.items():
            setattr(s.scene, k, v)
        with pytest.raises(ValueError) as e:
            preflight(s)
        return str(e.value)

    assert "[nền: lâu đài]" in error("Ngày xửa ngày xưa.")
    assert "dấu hai chấm: [nền: khu rừng]" in error("[nền khu rừng]\nNgày xưa.")
    assert "Ếch = slime xanh lá" in error("Ếch: slime xanh lá, vương miện\n\n[nền: bên ao]\nẾch: Chào!")
    assert "Không có nền" in error("[nền: sa mạc]\nNgày xưa.")
    assert "hoá trang" in error("[nền: bên ao]\nNgày xưa.", intro="Chào các bạn!")
    assert "Không tìm thấy thư mục nhân vật" in error("[nền: bên ao]\nNgày xưa.", character_dir="/khong/co/thu/muc")
    ok = RenderSettings()
    ok.scene.script, ok.scene.intro = "Ếch = slime xanh lá\n\n[nền: bên ao]\nẾch: Chào!", "Chào các bạn!"
    preflight(ok)  # hoá trang làm linh vật được, không cần vẽ nhân vật để kiểm tra
    talk = RenderSettings()
    talk.scene.script = "[nền: bên ao]\nMèo: Chào bạn!\nChó: Chào cậu!"
    assert any("chưa có nhân vật nào" in w for w in check_script(talk))


def test_chapters_shorter_than_ten_seconds_are_merged(image_dir):
    sc = [scenes.Scene((), image_dir, c) for c in ("Mở đầu", "Gặp khó", "Suýt bỏ cuộc", "Thành công", "Bài học")]
    # 0-12 mở đầu, 12-28 gặp khó, 28-34 suýt bỏ cuộc (6 giây), 34-49 thành công, 49-55 bài học (6 giây)
    text = scenes.chapters_text(sc, [2.5, 12.0, 28.0, 34.0, 49.0], total=55.0)
    assert text == "00:00 Mở đầu\n00:12 Gặp khó\n00:34 Thành công\n"
    assert scenes.chapters_text(sc[:2], [0.0, 5.0], total=30.0) == "00:00 Mở đầu\n"  # chương đầu ngắn


def test_pause_line_adds_silence_after_the_line_above(image_dir, tmp_path, monkeypatch):
    got = scenes.parse_script("[ngừng: 2s]\nMột.\n[ngừng: 1,5 giây]\n[Nghỉ 9]\nHai.\n[pause:30]", image_dir)
    (scene,) = got
    assert [(l.text, l.pause) for l in scene.lines] == [("Một.", 10.5), ("Hai.", scenes.MAX_PAUSE)]
    assert scene.image.name == "01 mèo ngủ.png"  # dòng ngừng đứng đầu không bị coi là tên ảnh
    assert scenes.pause_value("[nền: lâu đài]") is None and scenes.pause_value("ngừng: 1s") is None

    def fake_tts(text, _voice, _rate, out_path, retries=2, **_kw):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=duration=1",
                        "-c:a", "libmp3lame", str(out_path)], check=True)
        return [Cue(0.1 * i, 0.1 * i + 0.1, w) for i, w in enumerate(text.split())]

    seen = {}
    real_build = scenes.captions.build_ass

    def spy(*args, **kw):
        seen["cues"] = args[-1]
        return real_build(*args, **kw)

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    monkeypatch.setattr(scenes.captions, "build_ass", spy)
    s = _settings(image_dir, "Một.\n[ngừng: 1s]\nHai.")
    s.voice.enabled, s.scene.pause = True, 0.5
    out = scenes.render_scenes(s, tmp_path / "ngung.mp4")
    # 1 s lời + 0,25 nghỉ giữa câu + 1 s ngừng + 1 s lời + 0,5 nghỉ cuối cảnh
    assert probe(out).duration == pytest.approx(3.75, abs=0.3)
    starts = [c.start for c in seen["cues"]]
    assert starts[0] == 0 and starts[1] == pytest.approx(2.25, abs=0.1)  # mp3 dài hơn 1 s một chút
