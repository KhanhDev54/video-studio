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


@pytest.mark.parametrize("text, mood", [
    ("Hả?!", "ngac"), ("Ơ, cá đâu rồi", "ngac"), ("Trời ơi, cá của tớ đâu?", "ngac"),
    ("Hihi vui ghê", "vui"), ("Tuyệt vời!", "vui"), ("Huhu tớ xin lỗi", "buon"),
    ("Hừ, bực quá!", "gian"), ("Đi đâu vậy!!!", "gian"),
    ("Cậu đi đâu đấy?", None), ("Hôm nay trời đẹp!", None), ("Hà Nội đẹp lắm", None), ("Ơn giời", None),
])
def test_guess_emotion(text, mood):
    assert lipsync.guess_emotion(text) == mood


def test_auto_mood_respects_tags(tmp_path):
    (tmp_path / "a.png").write_bytes(b"")
    script = "[a.png]\nMèo: Hả?!\nMầm (bình thường): Hả?!\nMầm (buồn): Hihi.\nKể: Hihi."
    (scene,) = scenes.parse_script(script, tmp_path, {"mèo", "mầm"}, auto_mood=True)
    assert [l.mood for l in scene.lines] == ["ngac", None, "buon", "vui"]
    (scene,) = scenes.parse_script(script, tmp_path, {"mèo", "mầm"})
    assert [l.mood for l in scene.lines] == [None, None, "buon", None]


def test_mascot_scenes(cast_dir, tmp_path):
    cast = lipsync.load_cast(cast_dir)
    base = [scenes.Scene((scenes.Line("mèo", "Xin chào"),), tmp_path / "a.png"),
            scenes.Scene((scenes.Line("mèo", "Tạm biệt"),), tmp_path / "b.png")]
    out = scenes.add_mascot_scenes(base, "mam", "Chào các bạn!", "Nhớ đăng ký nhé!", cast, False)
    assert len(out) == 4 and out[1:3] == base
    assert out[0].lines == (scenes.Line("mầm", "Chào các bạn!", "vui"),) and out[0].image == base[0].image
    assert out[-1].lines[0].text == "Nhớ đăng ký nhé!" and out[-1].image == base[-1].image
    assert scenes.add_mascot_scenes(base, "", "", "", cast, False) == base
    assert scenes.add_mascot_scenes(base, "", "Chào", "", cast, False)[0].lines[0].speaker == next(iter(cast))
    assert scenes.add_mascot_scenes(base, "", "Chào", "", {}, True)[0].lines[0].speaker is None
    with pytest.raises(ValueError, match="Bông"):
        scenes.add_mascot_scenes(base, "Bông", "Chào", "", cast, False)


def test_render_with_mascot_intro_outro(cast_dir, bg, tmp_path):
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 160, 90, "ultrafast", 10
    s.title.enabled, s.voice.enabled, s.scene.thumbnail = False, False, False
    s.scene.script = "Mèo: Đi câu cá nhé!"
    s.scene.image_dir, s.scene.character_dir, s.scene.seconds_per_scene = str(bg), str(cast_dir), 1.0
    s.scene.mascot, s.scene.intro, s.scene.outro = "Mầm", "Chào các bạn!", "Nhớ đăng ký kênh nhé!"
    out = scenes.render_scenes(s, tmp_path / "chào.mp4")
    assert probe(out).duration == pytest.approx(3.0, abs=0.3)  # chào + 1 cảnh + kết thúc
    srt = (tmp_path / "chào.srt").read_text(encoding="utf-8")
    assert srt.index("Chào các bạn!") < srt.index("Đi câu cá nhé!") < srt.index("Nhớ đăng ký kênh nhé!")


def test_greeting_scene_is_a_closeup(cast_dir, bg, tmp_path, monkeypatch):
    calls = []
    real = scenes._render_scene
    monkeypatch.setattr(scenes, "_render_scene", lambda *a, **k: (calls.append(k), real(*a, **k)))
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset, s.output.fps = 90, 160, "ultrafast", 10
    s.title.enabled, s.voice.enabled, s.scene.thumbnail = False, False, False
    s.scene.script = "Mèo: Đi câu cá nhé!"
    s.scene.image_dir, s.scene.character_dir, s.scene.seconds_per_scene = str(bg), str(cast_dir), 1.0
    s.scene.intro = "Chào các bạn!"
    scenes.render_scenes(s, tmp_path / "chào.mp4")
    assert [c["focus"] for c in calls] == [0, None]  # cảnh chào quay cận, cảnh thường toàn cảnh


def test_motion_squash_and_stretch():
    m = lipsync.Motion(0.0, ((1.0, 3.0, "vui"), (4.0, 5.0, "ngac"), (6.0, 8.0, "buon")), 1.0)
    sx, sy, _a = lipsync.motion_at(m, 1.0, 0.0, 0.0)  # chạm đất lúc bắt đầu nhảy: bẹp và bè ra
    assert sy < 0.92 and sx > 1.04
    _sx, sy, _a = lipsync.motion_at(m, 1.2, 0.0, 0.0)  # giữa cú nhảy: vươn dài
    assert sy > 1.03
    assert lipsync.motion_at(m, 4.2, 0.0, 0.0)[1] > 1.08  # ngạc nhiên: vươn cao
    assert lipsync.motion_at(m, 7.5, 0.0, 0.0)[1] < 0.97  # buồn: xẹp xuống
    talk = lipsync.motion_at(lipsync.Motion(), 0.0, 1.0, 0.0)[1] - lipsync.motion_at(lipsync.Motion(), 0.0, 0.0, 0.0)[1]
    assert talk > 0.02  # mở miệng to thì người vươn lên
    stiff = lipsync.Motion(0.0, ((1.0, 3.0, "vui"),), 0.35)
    assert lipsync.motion_at(stiff, 1.0, 0.0, 0.0)[1] > 0.95  # nhân vật nửa người co giãn rất ít
    assert lipsync.motion_at(lipsync.Motion(), 0.0, 0.0, 2.4)[2] > 2  # nghiêng về phía người đang nói


def test_motion_frames_are_padded_and_crossfade(cast_dir, tmp_path):
    char = lipsync.load_cast(cast_dir)["mầm"].character
    from PySide6.QtGui import QImage

    body = QImage(str(char.body))
    pattern = lipsync.build_frames(char, [], 1.0, 20, "ffmpeg", tmp_path, seed=3,
                                   moods=[(0.5, "gian")], motion=lipsync.Motion(0.0, ((0.5, 1.0, "gian"),), 1.6))
    frames = sorted(Path(pattern).parent.glob("f_*.png"))
    assert len(frames) == 20
    first = QImage(str(frames[0]))
    assert first.width() == int(body.width() * (1 + 2 * lipsync.PAD_X)) // 2 * 2
    assert first.height() == int(body.height() * (1 + lipsync.PAD_TOP)) // 2 * 2
    assert len({f.read_bytes() for f in frames}) == 20  # khung nào cũng chuyển động
    assert sum(f.stat().st_size for f in frames) / 20 < 400_000  # PNG được nén, không làm đầy ổ đĩa
    assert lipsync.springiness(char.body.parent) == 1.6
    assert lipsync.springiness(lipsync.load_cast(cast_dir)["mèo"].character.body.parent) == 1.0


def test_character_has_rig_with_arm_layers(cast_dir):
    char = lipsync.load_cast(cast_dir)["mầm"].character
    rig = char.rig
    assert rig is not None and rig.base.exists() and len(rig.arms) == 2
    assert all(path.exists() for path, _pivot in rig.arms)
    assert None in rig.faces and "vui" in rig.faces
    assert rig.poses["vui"][1] < -90  # vui: tay phải giơ cao để vẫy


def test_speaker_gestures_follow_the_words():
    from video_studio import acting

    kinds = lambda text: [g.kind for g in acting.speaker_gestures(text, [], 2.0)]  # noqa: E731
    assert kinds("Ừ, các bạn ấy đến xem tụi mình.") == ["nod"]
    assert kinds("Đúng rồi, hay lắm.") == ["nod"]
    assert "shake" in kinds("Không, tớ không ăn đâu.")
    assert kinds("Cậu đi không?") == ["tilt"]  # "không" cuối câu hỏi không phải lắc đầu
    assert kinds("Hmm... để xem nào.") == ["think"]
    assert kinds("Tớ đã nói rồi mà") == []
    assert kinds("Hôm nay TUYỆT LẮM!").count("beat") == 2
    assert "nod" not in kinds("Đã xong chưa?")  # "đã" không nhầm với "dạ"
    # Có mốc từng từ của giọng đọc thì cử chỉ rơi đúng vào từ đó
    words = [Cue(0.0, 0.3, "Tớ"), Cue(0.3, 0.6, "nói"), Cue(1.2, 1.5, "không!")]
    shake = [g for g in acting.speaker_gestures("Tớ nói không!", words, 1.6) if g.kind == "shake"][0]
    assert shake.start == pytest.approx(1.2)


def test_listener_reacts():
    from video_studio import acting

    assert [g.kind for g in acting.listener_gestures("Cậu lại quên rồi!!", [], 2.0, "gian", 0)] == ["flinch"]
    assert [g.kind for g in acting.listener_gestures("Hôm nay trời đẹp quá các bạn ạ", [], 2.0, None, 0)] == ["nod"]
    assert [g.kind for g in acting.listener_gestures("Cậu đi đâu?", [], 1.0, None, 1)] == ["tilt"]


def test_gestures_move_body_and_arms():
    still = lipsync.Motion(0.0, (), 1.0)
    nod = lipsync.Motion(0.0, (), 1.0, ((1.0, 1.7, "nod"),))
    assert lipsync.motion_at(nod, 1.17, 0, 0)[1] < lipsync.motion_at(still, 1.17, 0, 0)[1] - 0.03
    shake = lipsync.Motion(0.0, (), 1.0, ((1.0, 1.65, "shake"),))
    assert abs(lipsync.motion_at(shake, 1.08, 0, 0)[2] - lipsync.motion_at(still, 1.08, 0, 0)[2]) > 3
    tilt = lipsync.Motion(0.0, (), 1.0, ((1.0, 3.0, "tilt"),))
    assert abs(lipsync.motion_at(tilt, 2.0, 0, 0)[2] - lipsync.motion_at(still, 2.0, 0, 0)[2]) > 4
    assert lipsync.arm_gesture(tilt, 2.0)[0] > 20  # nhún vai, dang tay
    think = lipsync.Motion(0.0, (), 1.0, ((0.0, 3.0, "think"),))
    assert lipsync.arm_gesture(think, 1.5)[1] > 100  # tay lên cằm
    assert lipsync.arm_gesture(still, 1.5) == (0.0, 0.0)


def test_guess_emotion_wider_vocabulary():
    assert lipsync.guess_emotion("Ồ, đẹp quá!") == "vui"
    assert lipsync.guess_emotion("Tớ mệt quá") == "buon"
    assert lipsync.guess_emotion("Im đi!") == "gian"
    assert lipsync.guess_emotion("Chết rồi, quên mất!") == "ngac"
    assert lipsync.guess_emotion("Lá vàng rơi") is None


def test_hat_sways_on_its_own_layer(tmp_path):
    spec = cm.CharacterSpec("Vua", "slime", "#B388FF", accessory="vuong_mien+rau")
    folder = cm.make_character(spec, tmp_path)
    char = lipsync.Character.load(folder)
    assert char.rig.top is not None and char.rig.top[1] == (300.0, 150.0 + cm.face_offset(spec))
    plain = lipsync.Character.load(cm.make_character(cm.CharacterSpec("Trơn", "slime", "#B388FF"), tmp_path))
    assert plain.rig.top is None
    # mặt trong khung động không vẽ vương miện (vương miện ở lớp riêng)
    assert cm.draw_body(spec, None, "face_only") != cm.draw_body(spec, None, "face")
    m = lipsync.Motion(0.0, (), 1.0, ((0.2, 0.85, "shake"),))
    pattern = lipsync.build_frames(char, [], 1.2, 20, "ffmpeg", tmp_path, seed=1, motion=m)
    assert len(list(Path(pattern).parent.glob("f_*.png"))) == 24


def test_dress_and_locks_swing_on_their_own_layers(tmp_path):
    spec = cm.CharacterSpec("Công chúa", "slime", "#FFB3CF", hair="#FFCA28", accent="#CE93D8",
                            accessory="toc_xoan+vay+vuong_mien")
    char = lipsync.Character.load(cm.make_character(spec, tmp_path))
    kinds = sorted(k for _p, _pivot, k in char.rig.swing)
    assert kinds == ["lock", "lock", "skirt"]
    # thân và mặt trong khung động không còn váy, lọn tóc (đã tách ra lớp riêng)
    from PySide6.QtGui import QImage

    base = QImage(str(char.rig.base))
    assert base != cm.draw_body(spec, None, "base")
    assert cm.draw_body(spec, None, "base") == cm.draw_body(spec, None, "base")  # vẽ thường vẫn đủ váy
    m = lipsync.Motion(0.3, ((0.2, 1.0, "vui"),), 1.6, ((1.0, 1.6, "shake"),))
    pattern = lipsync.build_frames(char, [], 1.6, 20, "ffmpeg", tmp_path, seed=2,
                                   moods=[(0.2, "vui"), (1.0, None)], motion=m)
    assert len(list(Path(pattern).parent.glob("f_*.png"))) == 32


def test_swing_config_only_accepts_files_in_the_folder(tmp_path):
    spec = cm.CharacterSpec("Bé", "slime", "#FFB3CF", accessory="vay")
    folder = cm.make_character(spec, tmp_path)
    import json

    cfg = json.loads((folder / "nhanvat.json").read_text(encoding="utf-8"))
    cfg["rig"]["swing"].append({"file": "../../etc/passwd", "pivot": [0, 0], "kind": "lock"})
    cfg["rig"]["swing"].append({"file": "rig_skirt.png", "pivot": [0, 0], "kind": "bay"})
    (folder / "nhanvat.json").write_text(json.dumps(cfg), encoding="utf-8")
    rig = lipsync.Rig.load(folder)
    assert [k for _p, _pv, k in rig.swing] == ["skirt"]
