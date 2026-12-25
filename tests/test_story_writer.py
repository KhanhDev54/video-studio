import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from video_studio import backgrounds, costume, scenes  # noqa: E402
from video_studio import story_writer as sw  # noqa: E402
from video_studio.settings import RenderSettings  # noqa: E402

IDEAS = ["Hoàng tử ếch, 1 phút", "Hoàng tử ếch, 3 phút", "thỏ và rùa 30 giây", "Cô bé quàng khăn đỏ",
         "cậu bé chăn cừu", "Mèo và Chó đi câu cá, 2 phút", "chú mèo Miu và bạn Cún học bơi ở bãi biển",
         "Slime Mầm học bơi", "Gấu con đi lạc trong rừng", "kể chuyện vui", "Công chúa và Phù thuỷ"]


def _parse(script: str):
    cast, body = costume.split_script(script)
    return cast, scenes.parse_script(backgrounds.expand_script(body, 320, 180, dry=True),
                                     speakers={c.name for c in cast})


@pytest.mark.parametrize("idea", IDEAS)
@pytest.mark.parametrize("seed", [0, 1, 2])
def test_drafts_use_valid_app_syntax(idea, seed):
    d = sw.write_script(idea, seed=seed)
    s = RenderSettings()
    s.scene.script = d.script
    assert check(s) == []  # không nhân vật lạ, hoá trang/nền/biểu cảm đều hiểu được
    cast, parsed = _parse(d.script)
    speakers = {ln.speaker for sc in parsed for ln in sc.lines} - {None}
    assert speakers and speakers <= {c.name.lower() for c in cast}  # ai nói cũng có hoá trang
    assert all(sc.chapter for sc in parsed)


def check(s):
    return scenes.check_script(s)


def test_length_follows_target():
    one = sw.write_script("Hoàng tử ếch, 1 phút")
    longer = sw.write_script("Hoàng tử ếch", seconds=100)
    assert one.target == 60 and abs(one.seconds - 60) <= 10
    assert longer.seconds > one.seconds + 20
    assert sw.write_script("Mèo và Chó đi câu cá, 90 giây").target == 90
    assert sw.write_script("Mèo đi chợ, 1 phút 30").target == 90
    short = sw.write_script("Hoàng tử ếch, 5 phút")
    assert any("ngắn hơn" in n for n in short.notes)  # không đủ lời thì nói rõ


def test_estimate_matches_draft():
    d = sw.write_script("thỏ và rùa")
    assert sw.estimate_seconds(d.script) == d.seconds
    assert sw.estimate_seconds("Kể: một hai ba bốn") == pytest.approx(4 / sw.SYLLABLES_PER_SECOND + sw.SCENE_PAUSE,
                                                                     abs=0.1)


def test_seed_changes_wording_and_is_repeatable():
    a, b = sw.write_script("Hoàng tử ếch", seed=0), sw.write_script("Hoàng tử ếch", seed=0)
    assert a.script == b.script
    assert any(sw.write_script("Hoàng tử ếch", seed=k).script != a.script for k in range(1, 5))


def test_generic_story_picks_cast_place_and_activity():
    d = sw.write_script("chú mèo Miu và bạn Cún học bơi ở bãi biển")
    cast, parsed = _parse(d.script)
    assert [c.name for c in cast] == ["Miu", "Cún"]
    assert cast[0].description.startswith("mèo")
    assert "[nền: bờ biển]" in d.script
    assert "học bơi" in d.script and "học bơi ở bãi biển" not in d.script
    d = sw.write_script("Mèo và Chó đi câu cá")
    assert "Mèo = " in d.script and "Chó = " in d.script and "đi câu cá" in d.script
    assert "[nền: bên ao]" in d.script
    # không có nhân vật nào: lấy hai linh vật slime
    cast, _ = _parse(sw.write_script("đi cắm trại").script)
    assert len(cast) == 2 and all(c.description.startswith("slime") for c in cast)


def test_place_only_uses_backgrounds_that_exist(monkeypatch):
    monkeypatch.setitem(backgrounds.SCENES, "lop_hoc", "Lớp học")
    assert sw._place("Mầm đi học") == "lop_hoc"
    monkeypatch.delitem(backgrounds.SCENES, "lop_hoc")
    assert sw._place("Mầm đi học") == "lang"
    assert sw._bg("khong_co") == "làng quê"


def test_empty_idea():
    with pytest.raises(ValueError):
        sw.write_script("   ")


def test_dialog_fills_main_window_script(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

    from video_studio.gui import main_window, story_dialog

    QApplication.instance() or QApplication([])
    dlg = story_dialog.StoryDialog()
    dlg.idea.setText("Hoàng tử ếch, 1 phút")
    dlg.write_btn.click()
    first = dlg.script()
    assert first.startswith("Ếch = ") and "Dài khoảng" in dlg.info.text()
    for _ in range(4):
        dlg.again_btn.click()
        if dlg.script() != first:
            break
    assert dlg.script() != first

    monkeypatch.setattr(main_window, "PRESET_DIR", tmp_path / "presets")
    monkeypatch.setattr(main_window, "QUEUE_FILE", tmp_path / "queue.json")
    w = main_window.MainWindow()
    w.scene_script.setPlainText("kịch bản cũ")

    class Fake(story_dialog.StoryDialog):
        def exec(self):
            self.idea.setText("thỏ và rùa")
            self._write()
            return QDialog.Accepted

    monkeypatch.setattr(story_dialog, "StoryDialog", Fake)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    w._write_story()
    assert w.scene_script.toPlainText() == "kịch bản cũ"  # không đồng ý thay thì giữ nguyên
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    w._write_story()
    assert w.scene_script.toPlainText().startswith("Thỏ = ")
    w.close()


def test_offline_voices():
    from video_studio import offline_tts

    d = sw.write_script("Hoàng tử ếch", offline=True)
    cast, _ = _parse(d.script)
    specs = [costume.to_spec(c) for c in cast]
    assert all(offline_tts.is_offline(s.voice) for s in specs)
    assert costume.warnings(cast) == []
    assert sw.offline_voice("mèo cam") == "mèo cam, giọng nữ offline"
    assert sw.offline_voice("thỏ trắng, giọng cao") == "thỏ trắng, giọng trẻ con offline"


def test_more_animals_and_proper_names_become_characters():
    from video_studio import costume

    def cast(idea):
        names = [c.name for c in costume.split_script(sw.write_script(idea, 30).script)[0]]
        return names

    assert cast("một chú cá voi lạc mẹ ngoài biển")[0] == "Cá voi"
    assert cast("chú voi và con khỉ đi học") == ["Voi", "Khỉ"]
    assert cast("Lan và Minh làm bánh trong bếp") == ["Lan", "Minh"]
    assert cast("Lan đi chơi với bà ngoại") == ["Lan", "Bà"]
    assert cast("Mèo và Chó đi câu cá") == ["Mèo", "Chó"]  # "câu cá" không thành nhân vật Cá
    assert "Đi" not in cast("Đi câu cá với Tí")
    assert "[nền: bờ biển]" in sw.write_script("Bé Na học bơi với cá heo", 30).script
    assert "[nền: phòng khách]" in sw.write_script("Lan và Minh làm bánh trong bếp", 30).script


def test_estimate_counts_pause_lines():
    plain = sw.estimate_seconds("Kể: một hai ba bốn\nKể: năm sáu")
    assert sw.estimate_seconds("[ngừng: 3s]\nKể: một hai ba bốn\n[ngừng: 1.5s]\nKể: năm sáu") == pytest.approx(plain + 1.5)
