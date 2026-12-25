import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")


@pytest.fixture
def window(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from video_studio.gui import main_window

    monkeypatch.setattr(main_window, "PRESET_DIR", tmp_path / "presets")
    monkeypatch.setattr(main_window, "QUEUE_FILE", tmp_path / "queue.json")
    # Các test giả render_scenes với kịch bản tối giản (không có ảnh): bỏ bước kiểm tra trước khi
    # dựng, trừ test nào cần thì đặt lại main_window.preflight = scenes.preflight.
    monkeypatch.setattr(main_window, "preflight", lambda s: None)
    app = QApplication.instance() or QApplication([])
    w = main_window.MainWindow()
    yield w
    w.close()


def test_settings_roundtrip_through_ui(window):
    from video_studio.settings import RenderSettings
    s = RenderSettings()
    s.cut.min_seg, s.cut.max_seg = 2.0, 4.5
    s.cut.remove_silence, s.cut.silence_db, s.cut.min_silence = True, -40.0, 0.8
    s.subtitle.srt_file = "D:/phụ đề/đã sửa.srt"
    s.output.width, s.output.height, s.output.fit = 1920, 1080, "pad"
    s.title.text, s.title.color = "Cây chà sàn", "#FF0000"
    s.voice.enabled, s.voice.voice, s.voice.rate = True, "vi-VN-NamMinhNeural", "+10%"
    s.voice.text = "Xin chào"
    s.audio.keep_original, s.audio.music_volume = False, 0.25
    window.apply_settings(s)
    assert window.collect_settings() == s


def test_preset_save_and_apply(window):
    window.title_text.setText("Gia dụng")
    window.preset_name.setText("gia dụng")
    window._save_preset()
    window.title_text.setText("")
    window.preset_combo.setCurrentText("gia dụng")
    window._load_preset()
    assert window.title_text.text() == "Gia dụng"


def test_voice_file_source_roundtrip(window):
    from video_studio.settings import RenderSettings
    s = RenderSettings()
    s.voice.enabled, s.voice.source, s.voice.file_path = True, "file", "C:/Thu âm/giới thiệu.m4a"
    s.voice.text = "Sạch bong không cần cúi"
    window.apply_settings(s)
    assert window.collect_settings() == s
    assert not window.voice_name.isEnabled() and window.voice_file.isEnabled()


def test_scene_settings_roundtrip(window):
    from video_studio.settings import RenderSettings
    s = RenderSettings()
    s.scene.script = "[a.png]\nCảnh một.\n\nCảnh hai."
    s.scene.image_dir, s.scene.seconds_per_scene, s.scene.motion = "D:/Ảnh", 2.5, False
    s.scene.zoom, s.scene.fade, s.scene.pause = 0.25, 0.5, 0.8
    s.scene.character_dir, s.scene.character_side = "D:/Nhân vật/mèo", "left"
    s.scene.character_height, s.scene.lipsync = 0.4, "loudness"
    s.scene.also_shorts, s.subtitle.export_srt, s.audio.duck_music = True, False, False
    s.voice.pitch = "-20Hz"
    s.scene.thumbnail, s.scene.thumbnail_text = False, "Mèo đi câu"
    window.apply_settings(s)
    assert window.collect_settings() == s


def test_scene_export_does_not_need_clips(window, tmp_path, monkeypatch):
    from video_studio.gui import main_window

    calls = []
    monkeypatch.setattr(main_window, "render_scenes", lambda s, out, **kw: calls.append(out) or out)
    window.out_dir.setText(str(tmp_path))
    (tmp_path / "video_hoathinh.mp4").write_bytes(b"")
    window._export_scenes()
    window.thread.quit()  # thoát vòng sự kiện của luồng ngay khi job xong
    assert window.thread.wait(5000)
    assert calls == [tmp_path / "video_hoathinh_2.mp4"]


def test_export_also_shorts(window, tmp_path, monkeypatch):
    from video_studio.gui import main_window

    calls = []
    monkeypatch.setattr(main_window, "render_scenes",
                        lambda s, out, **kw: calls.append((out.name, s.output.width, s.output.height)) or out)
    window.out_dir.setText(str(tmp_path))
    window.ratio.setCurrentIndex(window.ratio.findData("1920x1080"))
    window.also_shorts.setChecked(True)
    window._export_scenes()
    window.thread.quit()
    assert window.thread.wait(5000)
    assert calls == [("video_hoathinh.mp4", 1920, 1080), ("video_hoathinh_shorts.mp4", 1080, 1920)]


def test_char_info_lists_cast(window, tmp_path):
    for name in ("Mèo", "Chó"):
        (tmp_path / name).mkdir()
        for shape in ("body", "mouth_X", "mouth_D"):
            (tmp_path / name / f"{shape}.png").write_bytes(b"")
    window.char_dir.setText(str(tmp_path))
    assert "Chó, Mèo" in window.char_info.text()


def test_preset_keeps_fields_without_widgets(window):
    from video_studio.settings import RenderSettings
    s = RenderSettings()
    s.output.fps, s.output.crf, s.title.outline = 30, 18, 7
    window.apply_settings(s)
    got = window.collect_settings()
    assert (got.output.fps, got.output.crf, got.title.outline) == (30, 18, 7)


def test_character_dialog_creates_cast_member(window, tmp_path):
    from video_studio.gui.character_dialog import CharacterDialog
    from video_studio.lipsync import load_cast

    dlg = CharacterDialog(str(tmp_path / "cast"), window)
    dlg.randomize()
    dlg.name.setText("Bé Na")
    dlg.pitch.setValue(15)
    dlg._tick()
    assert not dlg.preview.pixmap().isNull()
    folder = dlg.save(overwrite=False)
    assert folder == tmp_path / "cast" / "Bé Na"
    member = load_cast(tmp_path / "cast")["bé na"]
    assert member.pitch == "+15Hz" and len(member.character.mouths) == 9
    again = CharacterDialog(str(tmp_path / "cast"), window)
    again.set_spec(dlg.spec())
    assert again.save(overwrite=False) is None  # trùng tên, không ghi đè


def test_character_dialog_hand_drawn_parts(window):
    from video_studio import character_maker as cm
    from video_studio.gui.character_dialog import CharacterDialog

    dlg = CharacterDialog("", window)
    assert dlg.kind.currentData() == cm.HAND_DRAWN
    assert dlg.parts["eyes"].text() == "1" and dlg.parts["glasses"].text() == "Không"
    dlg.parts["glasses"].setValue(2)
    assert dlg.spec().parts["glasses"] == "variant02"
    dlg.set_spec(cm.CharacterSpec("Mèo", "meo"))
    assert dlg.spec().parts == {}


def test_character_dialog_save_button_and_debounce(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox, QPushButton

    from video_studio.gui.character_dialog import CharacterDialog

    dlg = CharacterDialog(str(tmp_path / "cast"), window)
    dlg.parts["hair"].setValue(40)  # giá trị không được thành thời gian chờ vẽ lại
    assert dlg._debounce.interval() == 250
    save = next(b for b in dlg.findChildren(QPushButton) if b.text() == "Lưu nhân vật")
    save.click()
    assert dlg.saved is not None and (dlg.saved / "body.png").is_file()
    # Trùng tên: nút Lưu phải hỏi ghi đè (trước đây clicked gửi False nên lặng lẽ không lưu).
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.StandardButton.Yes)
    again = CharacterDialog(str(tmp_path / "cast"), window)
    next(b for b in again.findChildren(QPushButton) if b.text() == "Lưu nhân vật").click()
    assert asked and again.saved == dlg.saved


def test_audio_backend_without_pipewire_daemon(monkeypatch, tmp_path):
    import sys

    from video_studio.gui import main_window

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("QT_AUDIO_BACKEND", raising=False)
    monkeypatch.delenv("PIPEWIRE_REMOTE", raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    main_window._avoid_dead_pipewire()  # không có socket pipewire-0: dùng PulseAudio
    assert main_window.os.environ["QT_AUDIO_BACKEND"] == "pulseaudio"
    monkeypatch.delenv("QT_AUDIO_BACKEND")
    (tmp_path / "pipewire-0").touch()
    main_window._avoid_dead_pipewire()  # có PipeWire đang chạy: để Qt tự chọn
    assert "QT_AUDIO_BACKEND" not in main_window.os.environ


def test_scene_render_asks_about_unknown_speaker(window, monkeypatch):
    from pathlib import Path

    from PySide6.QtWidgets import QMessageBox

    cast = Path(__file__).resolve().parent.parent / "examples" / "dan_nhan_vat"
    window.char_dir.setText(str(cast))
    window.scene_script.setPlainText("[nền: làng quê]\nMèo: Chào.\nMeoo: Gõ sai.")
    asked, started = [], []
    monkeypatch.setattr(window, "_start", lambda *a, **k: started.append(a))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a[2]) or QMessageBox.StandardButton.No)
    window._export_scenes()
    assert len(asked) == 1 and "Meoo" in asked[0] and not started
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    window._preview_scenes()
    assert len(started) == 1
    window.scene_script.setPlainText("[nền: làng quê]\nMèo: Chào.\nChó: Gâu.")
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: pytest.fail("không cần hỏi"))
    window._export_scenes()
    assert len(started) == 2


def test_preview_files_get_new_names_and_old_ones_are_removed(window):
    a = window._next_preview("scenes")
    a.write_bytes(b"x")
    b = window._next_preview("scenes")
    assert a != b and not a.exists()
    window.close()
    assert not window.preview_dir.exists()


def test_broken_preset_shows_warning(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    (window.presets.folder / "hỏng.json").write_text("{không phải json", encoding="utf-8")
    window._refresh_presets()
    window.preset_combo.setCurrentText("hỏng")
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warned.append(a[2]))
    window._load_preset()
    assert warned and "hỏng" in warned[0]


def test_close_while_job_cannot_stop_yet_waits_for_it(window):
    import threading
    import time

    from PySide6.QtWidgets import QApplication

    release = threading.Event()

    def job(_progress, _cancel):  # việc không kiểm tra cờ dừng (vd. đang chờ mạng)
        release.wait(10)
        return []

    window.show()
    window.close_wait_ms = 100
    window._start(job, lambda _r: None, need_clips=False)
    assert window.close() is False  # chưa đóng: luồng còn chạy
    assert not window.isVisible() and window.preview_dir.exists()
    release.set()
    deadline = time.time() + 10
    while window.preview_dir.exists() and time.time() < deadline:
        QApplication.processEvents()
        time.sleep(0.02)
    assert not window.preview_dir.exists()  # đã đóng hẳn khi luồng xong


def test_color_button_text_readable_on_yellow():
    from video_studio.gui.main_window import ColorButton
    assert "color:#000" in ColorButton("#FFFF00").styleSheet()
    assert "color:#fff" in ColorButton("#0000FF").styleSheet()


def test_preset_overwrite_asks_first(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: asked.append(a) or QMessageBox.StandardButton.No)
    window.preset_name.setText("Mèo con #1")
    window.title_text.setText("Bản đầu")
    window._save_preset()
    assert not asked and window.presets.names() == ["Mèo con 1"]
    assert window.preset_combo.currentText() == "Mèo con 1"
    window.title_text.setText("Bản sau")
    window._save_preset()  # trả lời "Không": giữ bản đầu
    assert asked and window.presets.load("Mèo con 1").title.text == "Bản đầu"


def test_character_dialog_mascot_and_mood_preview(window):
    from video_studio import character_maker as cm
    from video_studio.gui.character_dialog import CharacterDialog

    dlg = CharacterDialog("", window)
    dlg.mascot.setCurrentIndex(dlg.mascot.findData("Bíp"))
    s = dlg.spec()
    assert (s.name, s.kind, s.accessory, s.color.upper()) == ("Bíp", "slime", "tai_nghe", cm.MASCOTS["Bíp"]["color"])
    dlg.mood.setCurrentIndex(dlg.mood.findData("ngac"))
    dlg._tick()
    assert not dlg.preview.pixmap().isNull()


def test_camera_setting_round_trip(window):
    window.camera.setCurrentIndex(window.camera.findData("closeup"))
    s = window.collect_settings()
    assert s.scene.camera == "closeup"
    s.scene.camera = "fixed"
    window.apply_settings(s)
    assert window.camera.currentData() == "fixed"


def test_mascot_greeting_settings_round_trip(window):
    window.intro.setText("Chào các bạn!")
    window.mascot.setText("Mầm")
    window.auto_mood.setChecked(False)
    s = window.collect_settings()
    assert (s.scene.intro, s.scene.mascot, s.scene.auto_mood) == ("Chào các bạn!", "Mầm", False)
    s.scene.outro, s.scene.auto_mood = "Tạm biệt!", True
    window.apply_settings(s)
    assert window.outro.text() == "Tạm biệt!" and window.auto_mood.isChecked()


def test_character_dialog_multiple_accessories(window):
    from video_studio import character_maker as cm
    from video_studio.gui.character_dialog import CharacterDialog

    dlg = CharacterDialog("", window)
    spec = cm.CharacterSpec("Ếch", "slime", "#8BC34A", accessory="mat_ech+vuong_mien+ao_choang")
    dlg.set_spec(spec)
    assert dlg.spec().accessory == "mat_ech+vuong_mien+ao_choang"
    dlg.accessories[1].setCurrentIndex(dlg.accessories[1].findData("mat_ech"))  # trùng món: chỉ tính một lần
    assert dlg.spec().accessory == "mat_ech+ao_choang"


def test_brand_settings_roundtrip(window):
    from video_studio.settings import RenderSettings
    s = RenderSettings()
    b = s.brand
    b.channel_name, b.logo, b.watermark = "Truyện Slime", "D:/Kênh/logo.png", False
    b.logo_corner, b.logo_size, b.logo_opacity, b.logo_on_thumbnail = "bottom-left", 0.2, 0.5, False
    b.intro, b.intro_file, b.intro_seconds = "file", "D:/Kênh/mở đầu.mp4", 3.0
    b.outro, b.outro_seconds, b.outro_text = "card", 8.0, "Hẹn gặp lại!"
    b.card_color, b.chime = "#223344", False
    b.logo_fade, b.button_text = False, "SUBSCRIBE"
    window.apply_settings(s)
    assert window.collect_settings() == s
    assert window.intro_file.isEnabled() and not window.outro_file.isEnabled()
    assert window.outro_text.isEnabled() and not window.logo_corner.isEnabled()


def test_queue_tab_add_run_and_reopen(window, tmp_path, monkeypatch):
    from video_studio import render_queue
    from video_studio.gui import main_window

    calls = []
    monkeypatch.setattr(render_queue, "render_scenes", lambda s, out, **kw: calls.append(out) or out)
    window.out_dir.setText(str(tmp_path))
    for name, text in (("ech", "[nền: bên ao]\nNgày xửa ngày xưa."), ("tho", "[nền: khu rừng]\nThỏ và rùa.")):
        window.base_name.setText(name)
        window.scene_script.setPlainText(text)
        window._queue_add("scenes")
    assert window.queue_list.count() == 2 and "Thỏ và rùa." in window.queue_list.item(1).text()
    window.queue_list.setCurrentRow(1)
    window._queue_move(-1)  # thỏ dựng trước
    window._queue_run()
    window.thread.quit()
    assert window.thread.wait(5000)
    from PySide6.QtWidgets import QApplication
    QApplication.processEvents()
    assert calls == [tmp_path / "tho_hoathinh.mp4", tmp_path / "ech_hoathinh.mp4"]
    assert all(j.status == "done" for j in window.queue.jobs)
    # mở lại cài đặt của một việc lên các tab
    window.scene_script.setPlainText("")
    window.queue_list.setCurrentRow(1)
    window._queue_load()
    assert window.scene_script.toPlainText() == "[nền: bên ao]\nNgày xửa ngày xưa." and window.base_name.text() == "ech"
    # hàng đợi đã lưu file, cửa sổ mới đọc lại được
    assert len(render_queue.RenderQueue(main_window.QUEUE_FILE).jobs) == 2


def test_queue_add_cut_needs_clips_and_scene_needs_script(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(a[1]))
    window.scene_script.setPlainText("")
    window._queue_add("scenes")
    window._queue_add("cut")
    assert told == ["Thiếu kịch bản", "Thiếu video"] and window.queue_list.count() == 0


def test_voice_preview_button_plays_selected_voice(window, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from video_studio import voice

    seen, opened = {}, []

    def fake(text, name, rate, out, pitch="+0Hz", **kw):
        seen.update(text=text, name=name, rate=rate, pitch=pitch)
        open(out, "wb").write(b"mp3")
        return []

    monkeypatch.setattr(voice, "synthesize", fake)
    btn = window.voice_preview
    btn._open = opened.append
    window.voice_name.setCurrentIndex(window.voice_name.findData("vi-VN-QuangHuyOffline"))
    window.voice_rate.setValue(10)
    window.voice_text.setPlainText("")
    btn.click()
    btn.thread.join(5)
    for _ in range(50):
        QApplication.processEvents()
        if opened:
            break
    assert seen == dict(text=voice_preview_sample(), name="vi-VN-QuangHuyOffline", rate="+10%", pitch="+0Hz")
    assert opened and opened[0].is_file() and btn.isEnabled()


def voice_preview_sample():
    from video_studio.gui.voice_preview import SAMPLE
    return SAMPLE


def test_preview_sample_text_is_short():
    from video_studio.gui.voice_preview import sample_text
    long = "Câu một rất dài về sản phẩm này. " * 20
    out = sample_text(long)
    assert out.endswith(".") and len(out) <= 200
    assert sample_text("  Xin   chào ") == "Xin chào"


def test_switching_to_landscape_moves_default_caption_margins(window):
    window.scene_ratio.setCurrentIndex(window.scene_ratio.findData("1920x1080"))  # chọn ở tab Hoạt hình
    s = window.collect_settings()
    assert (s.output.width, s.output.height) == (1920, 1080)
    assert (s.title.margin_v, s.subtitle.margin_v) == (60, 70)
    window.sub_margin.setValue(150)  # lề tự chỉnh thì giữ nguyên khi đổi khung
    window.ratio.setCurrentIndex(window.ratio.findData("1080x1920"))
    assert window.scene_ratio.currentData() == "1080x1920"
    assert (window.title_margin.value(), window.sub_margin.value()) == (60, 150)


def test_queue_add_refuses_script_that_would_fail_overnight(window, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from video_studio import scenes
    from video_studio.gui import main_window

    monkeypatch.setattr(main_window, "preflight", scenes.preflight)
    told = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: told.append(a[2]))
    window.scene_script.setPlainText("[nền lâu đài]\nNgày xửa ngày xưa.")  # quên dấu hai chấm
    window._queue_add("scenes")
    window.scene_script.setPlainText("[nền: lâu đài]\nNgày xửa ngày xưa.")
    window.intro.setText("Chào các bạn!")  # câu chào nhưng chưa có nhân vật nào làm linh vật
    window._queue_add("scenes")
    assert window.queue_list.count() == 0 and len(told) == 2
    assert "[nền: lâu đài]" in told[0] and "linh vật" in told[1]


def test_old_landscape_preset_gets_landscape_caption_margins(window):
    from video_studio.settings import RenderSettings
    old = RenderSettings()  # preset 16:9 lưu từ bản cũ: còn lề mặc định của khung dọc
    old.output.width, old.output.height = 1920, 1080
    window.presets.save("cũ", old)
    window._refresh_presets()
    window.preset_combo.setCurrentText(window.presets.stored_name("cũ"))
    window._load_preset()
    assert (window.title_margin.value(), window.sub_margin.value()) == (60, 70)
    assert "khung hình này" in window.status.text()


def test_written_story_title_goes_to_thumbnail_text(window, monkeypatch):
    from PySide6.QtWidgets import QDialog

    from video_studio.gui import story_dialog

    def fake_exec(dlg):
        dlg.idea.setText("Lan và Minh làm bánh trong bếp")
        dlg._write()
        return QDialog.Accepted

    monkeypatch.setattr(story_dialog.StoryDialog, "exec", fake_exec)
    window.scene_script.setPlainText("")
    window._write_story()
    assert "Lan:" in window.scene_script.toPlainText() or "Lan (" in window.scene_script.toPlainText()
    assert window.thumb_text.text() and window.thumb_text.text() == window.collect_settings().scene.thumbnail_text
