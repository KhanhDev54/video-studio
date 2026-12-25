import json
import threading

import pytest

from video_studio import render_queue
from video_studio.pipeline import Cancelled
from video_studio.render_queue import DONE, FAILED, PENDING, RenderQueue
from video_studio.settings import RenderSettings


def _scene(text: str) -> RenderSettings:
    s = RenderSettings()
    s.scene.script = text
    return s


def test_jobs_run_in_order_and_failure_does_not_stop_queue(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    q.add("scenes", _scene("Một."), tmp_path, "mot")
    q.add("scenes", _scene("Hai."), tmp_path, "hai")
    q.add("scenes", _scene("Ba."), tmp_path, "ba")
    ran = []

    def runner(job, progress, cancel):
        ran.append(job.base_name)
        progress(0.5, "nửa")
        if job.base_name == "hai":
            raise RuntimeError("Edge TTS mất mạng")
        return [tmp_path / f"{job.base_name}.mp4"]

    messages = []
    assert q.run(lambda f, m: messages.append(m), runner=runner) == (2, 1)
    assert ran == ["mot", "hai", "ba"]
    assert [j.status for j in q.jobs] == [DONE, FAILED, DONE]
    assert "Edge TTS mất mạng" in q.jobs[1].message
    assert q.jobs[0].outputs == [str(tmp_path / "mot.mp4")]
    assert any(m.startswith("Việc 1/3 · Một.: nửa") for m in messages)
    # mở lại từ file: còn nguyên trạng thái
    again = RenderQueue(tmp_path / "q.json")
    assert [j.status for j in again.jobs] == [DONE, FAILED, DONE]
    assert again.jobs[1].render_settings().scene.script == "Hai."


def test_stop_puts_current_job_back_and_crash_resumes(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    q.add("scenes", _scene("Một."), tmp_path)
    q.add("scenes", _scene("Hai."), tmp_path)
    cancel = threading.Event()

    def runner(job, progress, c):
        cancel.set()
        raise Cancelled()

    with pytest.raises(Cancelled):
        q.run(cancel=cancel, runner=runner)
    assert [j.status for j in q.jobs] == [PENDING, PENDING]
    assert "dừng" in q.jobs[0].message

    # app tắt khi đang dựng: file còn "running", mở lại thì về hàng chờ
    data = json.loads((tmp_path / "q.json").read_text(encoding="utf-8"))
    data["jobs"][0]["status"] = "running"
    (tmp_path / "q.json").write_text(json.dumps(data), encoding="utf-8")
    assert RenderQueue(tmp_path / "q.json").jobs[0].status == PENDING


def test_jobs_added_while_running_are_picked_up(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    q.add("scenes", _scene("Một."), tmp_path, "mot")
    ran = []

    def runner(job, progress, cancel):
        ran.append(job.base_name)
        if job.base_name == "mot":
            q.add("scenes", _scene("Hai."), tmp_path, "hai")  # người dùng thêm lúc đang chạy
        return []

    assert q.run(runner=runner) == (2, 0)
    assert ran == ["mot", "hai"]


def test_move_remove_retry_clear(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    a = q.add("scenes", _scene("A."), tmp_path, "a")
    b = q.add("scenes", _scene("B."), tmp_path, "b")
    assert q.move(b.id, -1) and [j.base_name for j in q.jobs] == ["b", "a"]
    assert not q.move(b.id, -1)  # đã ở đầu
    q.jobs[0].status = "running"
    assert not q.remove(b.id)  # đang dựng thì không xoá
    q.jobs[0].status = FAILED
    assert q.retry(b.id) and q.jobs[0].status == PENDING
    q.jobs[1].status = DONE
    assert q.clear_finished() == 1 and [j.id for j in q.jobs] == [b.id]
    assert q.remove(b.id) and q.jobs == []
    assert a.id not in [j.id for j in RenderQueue(tmp_path / "q.json").jobs]


def test_broken_entries_in_queue_file_are_skipped(tmp_path):
    good = RenderQueue(tmp_path / "q.json")
    good.add("scenes", _scene("Tốt."), tmp_path)
    data = json.loads((tmp_path / "q.json").read_text(encoding="utf-8"))
    bad_settings = json.loads(json.dumps(data["jobs"][0]))
    bad_settings["settings"]["output"]["fps"] = "30,metadata=x"  # chuỗi lạ ở ô số
    bad_count = dict(data["jobs"][0], count=True)
    data["jobs"] += [bad_settings, bad_count, {"kind": "xoá ổ cứng"}, "rác"]
    (tmp_path / "q.json").write_text(json.dumps(data), encoding="utf-8")
    q = RenderQueue(tmp_path / "q.json")
    assert len(q.jobs) == 1 and q.skipped == 4
    (tmp_path / "q.json").write_text("{không phải json", encoding="utf-8")
    q = RenderQueue(tmp_path / "q.json")
    assert q.jobs == [] and q.skipped == 1


def test_cut_job_needs_clips(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    with pytest.raises(ValueError):
        q.add("cut", RenderSettings(), tmp_path)
    job = q.add("cut", RenderSettings(), tmp_path, clips=[str(tmp_path / "mất.mp4")], count=3)
    with pytest.raises(ValueError, match="Không tìm thấy"):
        render_queue.run_job(job)


def test_run_job_scenes_names_files_at_start_and_adds_shorts(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(render_queue, "render_scenes",
                        lambda s, out, **kw: calls.append((out.name, s.output.width)) or out)
    s = _scene("Một.")
    s.output.width, s.output.height, s.scene.also_shorts = 1920, 1080, True
    job = RenderQueue(tmp_path / "q.json").add("scenes", s, tmp_path, "truyen")
    (tmp_path / "truyen_hoathinh.mp4").write_bytes(b"")  # file xuất ra trong lúc việc đang chờ
    render_queue.run_job(job)
    assert calls == [("truyen_hoathinh_2.mp4", 1920), ("truyen_hoathinh_2_shorts.mp4", 1080)]


def test_label_prefers_title_then_first_line():
    s = _scene("Ếch = slime xanh lá\n[nền: lâu đài]\n# Mở đầu\nNgày xửa ngày xưa.")
    assert render_queue.job_label(s, "scenes", "video") == "Ngày xửa ngày xưa."
    s.title.text = "Hoàng tử ếch"
    assert render_queue.job_label(s, "scenes", "video") == "Hoàng tử ếch"
    assert render_queue.job_label(RenderSettings(), "cut", "gia_dung") == "gia_dung"


def test_shorts_copy_gets_portrait_caption_margins(tmp_path):
    from video_studio.render_queue import scene_outputs
    s = RenderSettings()
    s.output.width, s.output.height = 1920, 1080
    s.title.margin_v, s.subtitle.margin_v = 60, 70  # mặc định của khung ngang
    s.scene.also_shorts = True
    (main, _), (shorts, _) = scene_outputs(s, tmp_path, "v")
    assert (main.title.margin_v, main.subtitle.margin_v) == (60, 70)
    assert (shorts.title.margin_v, shorts.subtitle.margin_v) == (220, 300)


def test_job_line_names_the_file_and_hides_count_when_silence_cut(tmp_path):
    q = RenderQueue(tmp_path / "q.json")
    s = RenderSettings()
    s.title.text = "Cây chà sàn"
    a = q.add("cut", s, tmp_path, "chasan", clips=["a.mp4"], count=3)
    s.cut.remove_silence = True  # bỏ khoảng lặng chỉ có một cách cắt
    b = q.add("cut", s, tmp_path, "noi", clips=["a.mp4"], count=3)
    assert a.describe().endswith("Cây chà sàn (chasan) ×3")
    assert b.describe().endswith("Cây chà sàn (noi)")


def test_scene_job_label_drops_speaker_name(tmp_path):
    from video_studio.render_queue import job_label
    s = RenderSettings()
    s.scene.script = "Mèo = mèo cam\n\n# Mở đầu\n[nền: lớp học]\nKể: Ở lớp học nọ, có Mèo và Chó."
    assert job_label(s, "scenes", "v") == "Ở lớp học nọ, có Mèo và Chó."
