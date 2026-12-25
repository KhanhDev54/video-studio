import wave
from pathlib import Path

import numpy as np
import pytest

from video_studio import backgrounds, scenes, sfx
from video_studio.media import probe
from video_studio.settings import RenderSettings


def _read(path: Path) -> np.ndarray:
    with wave.open(str(path)) as w:
        assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (2, sfx.SR, 2)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").reshape(-1, 2).T / 32768


def _rms(x: np.ndarray, a: float, b: float) -> float:
    return float(np.sqrt(np.mean(x[:, int(a * sfx.SR):int(b * sfx.SR)] ** 2)))


def test_parse_names_aliases_files_and_off():
    assert sfx.parse("rừng") == ("rung",)
    assert sfx.parse("Rung + mưa") == ("rung", "mua")
    assert sfx.parse("tiếng nước, dế") == ("ao", "dem")
    assert sfx.parse("đêm trăng và gió") == ("dem", "gio")
    assert sfx.parse("không") == () and sfx.parse("Tắt") == ()
    assert sfx.parse("tieng chuong.MP3") == Path("tieng chuong.MP3")
    with pytest.raises(ValueError, match="sấm sét.*rừng"):
        sfx.parse("sấm sét")
    assert sfx.tag_value("[âm thanh: biển]") == "biển"
    assert sfx.tag_value("  [Am thanh : bien ]") == "bien"
    assert sfx.tag_value("[nền: biển]") is None


def test_every_background_has_an_ambience():
    for key in backgrounds.SCENES:
        assert sfx.for_background(key), key
        assert all(k in sfx.AMBIENCES for k in sfx.for_background(key))
    assert sfx.for_background(None) == () and sfx.for_background("khong_co") == ()


@pytest.mark.parametrize("key", list(sfx.AMBIENCES))
def test_each_ambience_is_quiet_steady_and_reproducible(key, tmp_path):
    a = _read(sfx.build_track([sfx.SceneSound(0, 6, (key,))], [], 6, tmp_path / "a.wav", seed=3))
    b = _read(sfx.build_track([sfx.SceneSound(0, 6, (key,))], [], 6, tmp_path / "b.wav", seed=3))
    assert a.shape == (2, 6 * sfx.SR)
    assert np.array_equal(a, b)  # dựng lại ra đúng cùng một tiếng
    level = _rms(a, 1, 5)
    assert 0.006 < level < 0.06  # nhỏ hơn lời đọc nhiều nhưng vẫn nghe được
    assert np.max(np.abs(a)) < 0.6
    assert _rms(a, 0, 0.02) < level  # vào êm, không bụp ở đầu


def test_nothing_to_play_gives_no_track(tmp_path):
    assert sfx.build_track([sfx.SceneSound(0, 3, ())], [], 3, tmp_path / "x.wav") is None
    assert not (tmp_path / "x.wav").exists()


def test_ambience_ducks_under_speech_and_changes_between_scenes(tmp_path):
    track = [sfx.SceneSound(0, 4, ("suoi",), speech=[(1.5, 3.0)]), sfx.SceneSound(4, 4, ())]
    x = _read(sfx.build_track(track, [], 8, tmp_path / "t.wav"))
    quiet, talk = _rms(x, 0.6, 1.3), _rms(x, 2.0, 2.8)
    assert talk < quiet * 0.65  # hạ khoảng -6 dB khi có lời
    assert _rms(x, 5, 8) < 1e-4  # cảnh sau tắt tiếng nền
    # hai cảnh liền nhau cùng tiếng: nối liền, không có chỗ hụt ở chỗ chuyển cảnh
    same = [sfx.SceneSound(0, 3, ("suoi",)), sfx.SceneSound(3, 3, ("suoi",))]
    y = _read(sfx.build_track(same, [], 6, tmp_path / "s.wav"))
    assert _rms(y, 2.9, 3.1) > 0.6 * _rms(y, 1, 2)


def test_action_sounds_follow_mood_and_position(tmp_path):
    x = _read(sfx.build_track([], [sfx.Hit(1.0, "vui", -1.0), sfx.Hit(3.0, "gian", 1.0),
                                   sfx.Hit(5.0, "khong_co_bc", 0)], 6, tmp_path / "h.wav"))
    assert _rms(x, 0, 0.95) < 1e-4
    assert _rms(x, 1.0, 1.2) > 0.005 and _rms(x, 3.0, 3.5) > 0.005
    assert _rms(x, 4.8, 6) < 1e-4  # biểu cảm không có tiếng
    left, right = x[0, sfx.SR:int(1.9 * sfx.SR)], x[1, sfx.SR:int(1.9 * sfx.SR)]
    assert np.abs(left).sum() > 2 * np.abs(right).sum()  # nhân vật bên trái: tiếng lệch trái


def test_user_file_is_looped_and_levelled(tmp_path):
    import subprocess
    src = tmp_path / "chuông.mp3"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=f=660:d=1", "-ac", "2", str(src)],
                   check=True)
    x = _read(sfx.build_track([sfx.SceneSound(0, 4, src)], [], 4, tmp_path / "f.wav"))
    assert _rms(x, 2.5, 3.5) > 0.01  # file 1 giây được lặp cho đủ 4 giây
    with pytest.raises(ValueError, match="Không đọc được"):
        bad = tmp_path / "hong.mp3"
        bad.write_bytes(b"khong phai mp3")
        sfx.build_track([sfx.SceneSound(0, 2, bad)], [], 2, tmp_path / "g.wav")


def test_preview_files(tmp_path):
    for key in ("rung", "hanh_dong"):
        out = sfx.preview(key, tmp_path / f"{key}.wav", seconds=3)
        x = _read(out)
        assert np.max(np.abs(x)) > 0.1  # nghe thử: to ngang lời đọc


def _image(path: Path) -> Path:
    import subprocess
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=green:s=320x180", "-frames:v", "1",
                    str(path)], check=True)
    return path


def test_script_sound_tags(tmp_path):
    img = _image(tmp_path / "a.png")
    (tmp_path / "chuong.wav").write_bytes(b"")
    script = (f"[âm thanh: rừng + mưa]\n[{img.name}]\nXin chào.\n\n"
              f"[{img.name}]\n# Chương hai\n[am thanh: khong]\nTạm biệt.\n\n"
              "Hết.\n[âm thanh: chuong.wav]\n\nCảnh cuối.")
    got = scenes.parse_script(script, tmp_path)
    assert [s.sound for s in got] == [("rung", "mua"), (), tmp_path / "chuong.wav", None]
    assert got[1].chapter == "Chương hai" and got[1].text == "Tạm biệt."
    assert got[2].text == "Hết."  # dòng âm thanh không bị đọc thành lời
    with pytest.raises(ValueError, match="Cảnh 1.*sấm"):
        scenes.parse_script(f"[{img.name}]\n[âm thanh: sấm]\nA", tmp_path)
    with pytest.raises(ValueError, match="Cảnh 1.*không tìm thấy file âm thanh"):
        scenes.parse_script(f"[{img.name}]\n[âm thanh: thieu.mp3]\nA", tmp_path)
    # cảnh không ghi gì: theo nền vẽ sẵn; ảnh tự chọn thì không có tiếng nền
    bg = backgrounds.save("bien", 64, 36, tmp_path)
    assert scenes.scene_sound(scenes.Scene((), bg)) == ("bien",)
    assert scenes.scene_sound(scenes.Scene((), img)) == ()
    assert scenes.scene_sound(scenes.Scene((), bg, sound=())) == ()
    # cảnh linh vật chào dùng tiếng của cảnh đầu/cuối truyện
    story = [scenes.Scene((scenes.Line(None, "x"),), img, sound=("dem",))]
    cast = {"mam": object()}
    out = scenes.add_mascot_scenes(story, "", "Chào", "Bye", cast, False)
    assert [s.sound for s in out] == [("dem",)] * 3


def test_render_mixes_scene_sounds_without_rerendering_scenes(tmp_path, monkeypatch):
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 320, 180, "ultrafast", 25
    s.voice.enabled = False
    s.audio.keep_original = False
    s.audio.loudness = False
    s.scene.seconds_per_scene = 2.0
    s.scene.script = "[nền: khu rừng]\nChim hót.\n\n[nền: bờ biển]\n[âm thanh: không]\nIm lặng."
    out = scenes.render_scenes(s, tmp_path / "co_tieng.mp4")
    assert probe(out).has_audio

    def level(path: Path, a: float, b: float) -> float:
        import subprocess
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(a), "-t", str(b - a), "-i", str(path),
                              "-ac", "1", "-f", "s16le", "-"], capture_output=True, check=True).stdout
        x = np.frombuffer(raw, "<i2") / 32768
        return float(np.sqrt(np.mean(x ** 2))) if len(x) else 0.0

    assert level(out, 0.5, 1.5) > 0.003  # cảnh rừng có tiếng nền
    assert level(out, 2.8, 3.8) < 0.001  # cảnh ghi [âm thanh: không]
    s.audio.sfx_ambience = False
    calls = []
    real = scenes._render_scene
    monkeypatch.setattr(scenes, "_render_scene", lambda *a, **k: (calls.append(1), real(*a, **k)))
    out2 = scenes.render_scenes(s, tmp_path / "khong_tieng.mp4")
    assert level(out2, 0.5, 1.5) < 0.001
    assert not calls  # tắt tiếng nền không phải dựng lại cảnh nào


def test_long_scene_is_made_in_chunks_without_dips(tmp_path):
    x = _read(sfx.build_track([sfx.SceneSound(0, 70, ("suoi",))], [], 70, tmp_path / "dai.wav"))
    assert x.shape[1] == 70 * sfx.SR
    steady = _rms(x, 10, 20)
    for seam in (sfx.CHUNK, 2 * sfx.CHUNK):  # chỗ nối hai khúc không hụt, không vọt tiếng
        assert 0.75 * steady < _rms(x, seam, seam + sfx.CHUNK_FADE) < 1.3 * steady
    assert not np.array_equal(x[:, int(5 * sfx.SR):int(10 * sfx.SR)], x[:, int(35 * sfx.SR):int(40 * sfx.SR)])
