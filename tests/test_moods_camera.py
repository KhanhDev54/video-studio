"""Biểu cảm theo kịch bản, mắt liếc, động tác, máy quay cận người nói và bong bóng lời."""

import os
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from video_studio import captions, character_maker as cm, lipsync, scenes, voice  # noqa: E402
from video_studio.captions import Cue  # noqa: E402
from video_studio.media import probe  # noqa: E402
from video_studio.settings import RenderSettings  # noqa: E402


def _ffmpeg(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


@pytest.fixture(scope="module")
def cast_dir(tmp_path_factory):
    d = tmp_path_factory.mktemp("dàn")
    cm.make_character(cm.mascot_spec("Mầm"), d)
    cm.make_character(cm.CharacterSpec("Mèo", "meo", "#F4A340", "#FFFFFF"), d)
    return d


@pytest.fixture(scope="module")
def bg(tmp_path_factory):
    d = tmp_path_factory.mktemp("nền")
    _ffmpeg("-f", "lavfi", "-i", "color=c=0x2060a0:s=640x360", "-frames:v", "1", str(d / "nen.png"))
    return d


def test_emotion_key_aliases():
    assert lipsync.emotion_key("Ngạc nhiên") == "ngac"
    assert lipsync.emotion_key("ngac nhien") == "ngac"
    assert lipsync.emotion_key("VUI") == "vui"
    assert lipsync.emotion_key("tức giận") == "gian"
    assert lipsync.emotion_key("khóc") == "buon"
    assert lipsync.emotion_key("bình thường") is None
    with pytest.raises(ValueError):
        lipsync.emotion_key("hồi hộp")


def test_parse_mood_tags(tmp_path):
    (tmp_path / "a.png").write_bytes(b"")
    script = ("[a.png]\nMèo (vui): Chào!\ntiếp lời vẫn vui\nMầm（ngạc nhiên）: Hả?!\nMèo: Thường thôi.\n"
              "Kể (buồn): Trời mưa.\nMèo (hồi hộp): Ơ kìa.")
    (scene,) = scenes.parse_script(script, tmp_path, {"mèo", "mầm"})
    assert [(l.speaker, l.mood) for l in scene.lines] == [
        ("mèo", "vui"), ("mầm", "ngac"), ("mèo", None), (None, "buon"), ("mèo", None)]
    assert scene.lines[0].text == "Chào! tiếp lời vẫn vui"


def test_folder_name_with_brackets_wins_over_mood(tmp_path):
    (tmp_path / "a.png").write_bytes(b"")
    (scene,) = scenes.parse_script("[a.png]\nMèo (vui): Chào!", tmp_path, {"mèo (vui)", "mèo"})
    assert (scene.lines[0].speaker, scene.lines[0].mood) == ("mèo (vui)", None)


def test_script_warns_about_unknown_mood():
    warns = scenes.script_warnings("Mèo (hồi hộp): Ơ kìa.\nMèo (vui): Chào.", ["Mèo"])
    assert len(warns) == 1 and "hồi hộp" in warns[0]
    # một nhân vật đọc mọi lời: vẫn kiểm tra biểu cảm của "Kể (...)"
    assert len(scenes.script_warnings("Kể (lo lắng): Ơ.", [])) == 1


def test_mood_at_holds_until_next_line():
    moods = [(0.0, "vui"), (2.0, None), (3.0, "gian")]
    assert [lipsync.mood_at(moods, t) for t in (0.5, 1.9, 2.5, 3.5)] == ["vui", "vui", None, "gian"]
    assert lipsync.mood_at([(1.0, "vui")], 0.5) is None


def test_build_frames_switch_mood_and_gaze(cast_dir, tmp_path):
    char = lipsync.load_cast(cast_dir)["mầm"].character
    assert set(char.moods) == set(lipsync.EMOTIONS) and set(char.looks) == {"l", "r"}
    pattern = lipsync.build_frames(char, [], 2.0, 10, "ffmpeg", tmp_path, seed=1,
                                   moods=[(0.0, None), (1.0, "gian")], gazes=[(0.0, "l")])
    frames = sorted(Path(pattern).parent.glob("f_*.png"))
    assert len(frames) == 20
    data = [f.read_bytes() for f in frames]  # khung là hard link: so nội dung
    assert data[2] != data[15]  # mặt thường liếc trái khác mặt giận
    names = {p.name for p in tmp_path.glob("char_*.png")}
    assert any(n.endswith("_lookl.png") for n in names) and any(n.endswith("_gian.png") for n in names)


def test_content_top_and_cut(cast_dir):
    cast = lipsync.load_cast(cast_dir)
    slime, cat = cast["mầm"].character.body, cast["mèo"].character.body
    assert lipsync.content_top(slime) > lipsync.content_top(cat) + 0.15  # slime thấp hơn trong khung
    assert not lipsync.cut_at_bottom(slime) and not lipsync.cut_at_bottom(cat)


def test_move_expressions():
    actor = scenes.Actor(Path("f"), "0", moves=[(1.0, 3.0, "vui"), (3.0, 4.0, "gian"), (4.0, 6.0, "buon")])
    y = scenes._move_y(actor, 100)
    assert "between(t,1.000,1.800)" in y and "-6.0*" in y  # vui: nhảy lên 6% chiều cao
    assert "between(t,4.000,6.000)" in y  # buồn: chùng xuống đến câu sau
    assert "between(t,3.000,3.600)" in scenes._move_x(actor, 100)  # giận: rung nửa giây
    half = scenes.Actor(Path("f"), "0", moves=[(1.0, 3.0, "vui")], cut=True)
    assert "-6.0" not in scenes._move_y(half, 100)  # nửa người: nhún xuống, không lộ mép cắt


def _sp(speaker, start, dur=1.0, text="câu"):
    return scenes._SpokenLine(scenes.Line(speaker, text), start, duration=dur)


def test_plan_shots():
    spoken = [_sp(None, 0.0), _sp("a", 1.2), _sp("a", 2.4), _sp("b", 3.6), _sp("a", 4.8)]
    shots = scenes.plan_shots(spoken, ["a", "b"], 6.0)
    assert shots == [scenes.Shot(0.0, 1.2), scenes.Shot(1.2, 3.6, 0, 1), scenes.Shot(3.6, 4.8, 1, 0),
                     scenes.Shot(4.8, 6.0, 0, 1)]
    assert scenes.plan_shots(spoken, ["a"], 6.0) == [scenes.Shot(0.0, 6.0)]  # một nhân vật: toàn cảnh
    # người nói đầu tiên: ô nhỏ là người sắp nói
    assert scenes.plan_shots([_sp("b", 0.0), _sp("a", 1.0)], ["a", "b"], 2.0)[0] == scenes.Shot(0.0, 1.0, 1, 0)


def test_closeup_filter_graph(tmp_path, monkeypatch):
    seen = {}
    monkeypatch.setattr(scenes, "_run", lambda cmd, cancel: seen.setdefault("cmd", cmd))
    s = RenderSettings()
    s.output.width, s.output.height, s.output.fps = 360, 640, 25
    actors = [scenes.Actor(tmp_path / "f%05d.png", "0", top=0.3), scenes.Actor(tmp_path / "g%05d.png", "0")]
    scenes._render_scene("ffmpeg", scenes.Scene((), tmp_path / "a.png"), "none", 1.0, tmp_path / "v.wav", s,
                         tmp_path / "o.mp4", None, actors, offset=2.0, focus=0, inset=1, fade_in=False)
    cmd = seen["cmd"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert cmd[cmd.index("-ss") + 1] == "2.000"  # lời đọc bắt đầu từ giữa cảnh
    assert cmd.count("-start_number") == 2 and cmd[cmd.index("-start_number") + 1] == "50"
    assert "drawbox" in graph and "crop=" in graph  # ô người nghe
    assert "fade=t=in" not in graph and "fade=t=out" in graph


def test_bubbles_in_ass():
    s = RenderSettings()
    ass = captions.build_ass(1080, 1920, 5, s.title, s.subtitle, [Cue(0, 1, "a")],
                             bubbles=[captions.Bubble(1.0, 2.0, "Hả?!"), captions.Bubble(9, 10, "ngoài")])
    rows = [r for r in ass.splitlines() if ",Bubble," in r]
    assert len(rows) == 3 and rows[-1].endswith("Hả?!") and "\\p1" in rows[0]
    assert "Style: Bubble," in ass


def test_camera_setting_validated():
    s = RenderSettings()
    d = s.to_dict()
    d["scene"]["camera"] = "closeup"
    assert RenderSettings.from_dict(d).scene.camera == "closeup"
    d["scene"]["camera"] = "drone"
    with pytest.raises(ValueError):
        RenderSettings.from_dict(d)


def test_render_closeup_dialogue_with_moods(cast_dir, bg, tmp_path, monkeypatch):
    def fake_tts(text, name, rate, out_path, retries=2, pitch="+0Hz"):
        _ffmpeg("-f", "lavfi", "-i", "sine=f=300:d=1", "-c:a", "libmp3lame", str(out_path))
        return [Cue(0.2 * i, 0.2 * i + 0.2, w) for i, w in enumerate(text.split())]

    seen = {}
    real_build = captions.build_ass

    def spy(*a, **k):
        seen["cues"], seen["bubbles"] = a[-1], k.get("bubbles", [])
        return real_build(*a, **k)

    monkeypatch.setattr(voice, "synthesize", fake_tts)
    monkeypatch.setattr(scenes.captions, "build_ass", spy)
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 180, 320, "ultrafast", 20
    s.title.enabled, s.subtitle.font_size = False, 14
    s.scene.script = "Mầm (vui): Chào các bạn nhỏ nhé!\nMèo (ngạc nhiên): Hả?!\nMầm (buồn): Tớ xin lỗi mà, thật đấy."
    s.scene.image_dir, s.scene.character_dir, s.scene.fade = str(bg), str(cast_dir), 0
    s.scene.lipsync, s.scene.pause, s.scene.camera, s.scene.thumbnail = "loudness", 0.5, "closeup", False
    s.voice.enabled = True
    out = scenes.render_scenes(s, tmp_path / "cận.mp4")
    assert probe(out).duration == pytest.approx(3.5 + 0.5, abs=0.3)
    assert [b.text for b in seen["bubbles"]] == ["Hả?!"]  # câu ngắn của người được quay cận
    burned = " ".join(c.text for c in seen["cues"])
    assert "Hả?!" not in burned and "Chào" in burned
    assert "Hả?!" in (tmp_path / "cận.srt").read_text(encoding="utf-8")  # file .srt vẫn đủ lời
