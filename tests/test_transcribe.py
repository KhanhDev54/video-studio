import os
import subprocess

import pytest

from video_studio import pipeline, transcribe, voice
from video_studio.captions import Cue
from video_studio.media import probe
from video_studio.settings import RenderSettings


def _settings():
    s = RenderSettings()
    s.output.width, s.output.height, s.output.preset = 160, 90, "ultrafast"
    s.title.enabled = False
    s.subtitle.transcribe, s.subtitle.whisper_model = True, "tiny"
    return s


def _clip(path, seconds=3, audio=True):
    args = ["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=gray:s=160x90:d={seconds}"]
    if audio:
        args += ["-f", "lavfi", "-i", f"sine=f=300:d={seconds}", "-c:a", "aac", "-shortest"]
    subprocess.run(args + ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(path)],
                   check=True)
    return path


def test_recorded_voice_uses_word_timings(tmp_path, monkeypatch):
    rec = tmp_path / "giọng thu.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "aac", str(rec)],
                   check=True)
    calls = []
    monkeypatch.setattr(transcribe, "transcribe",
                        lambda p, m="small", language="vi", **_k: calls.append((p, m)) or
                        [Cue(0.2, 0.5, "Xin"), Cue(0.5, 0.9, "chào."), Cue(1.2, 1.6, "Bạn")])
    s = _settings()
    s.voice.enabled, s.voice.source, s.voice.file_path, s.voice.text = True, "file", str(rec), "bỏ qua"
    track = pipeline.prepare_voice(s, tmp_path)
    assert calls == [(rec, "tiny")]
    assert [(c.start, c.text) for c in track.cues] == [(0.2, "Xin chào."), (1.2, "Bạn")]
    s.subtitle.transcribe = False  # tắt: chia đều lời đã nhập như trước
    assert pipeline.prepare_voice(s, tmp_path).cues[0].text == "bỏ qua"


def test_footage_speech_is_transcribed_after_cutting(tmp_path, monkeypatch):
    clip = _clip(tmp_path / "nói.mp4", 4)
    seen = {}

    def fake(path, model="small", language="vi", **_k):
        seen["seconds"] = probe(path).duration
        return [Cue(0.1, 0.6, "Chào"), Cue(0.6, 1.0, "cả nhà")]

    real_build = pipeline.captions.build_ass
    monkeypatch.setattr(transcribe, "transcribe", fake)
    monkeypatch.setattr(pipeline.captions, "build_ass", lambda *a, **k: seen.setdefault("cues", a[-1]) and real_build(*a, **k))
    s = _settings()
    s.cut.target_duration, s.cut.min_seg, s.cut.max_seg = 2, 1, 1
    out = pipeline.render_one([clip], s, tmp_path / "out.mp4", seed=1)
    assert seen["seconds"] == pytest.approx(2, abs=0.15)  # nghe bản đã cắt, không phải clip gốc
    assert [c.text for c in seen["cues"]] == ["Chào cả nhà"]
    assert "Chào cả nhà" in out.with_suffix(".srt").read_text(encoding="utf-8")


def test_no_transcription_without_original_audio(tmp_path, monkeypatch):
    clip = _clip(tmp_path / "c.mp4", 2)
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: pytest.fail("không cần chép lời"))
    s = _settings()
    s.audio.keep_original = False
    s.cut.target_duration = 1
    assert pipeline.render_one([clip], s, tmp_path / "o.mp4", seed=1).is_file()


def test_missing_library_message(monkeypatch, tmp_path):
    monkeypatch.setattr(transcribe, "available", lambda: False)
    with pytest.raises(transcribe.TranscribeError, match="pip install faster-whisper"):
        transcribe.transcribe(tmp_path / "x.wav")


@pytest.mark.skipif(not os.environ.get("VSTUDIO_TEST_TTS"), reason="cần mạng; đặt VSTUDIO_TEST_TTS=1")
def test_whisper_on_real_tts_voice(tmp_path):
    """Đọc một câu bằng Edge TTS rồi chép lại bằng Whisper (mô hình tiny) chạy trên máy."""
    pytest.importorskip("faster_whisper")
    text = "Xin chào các bạn, hôm nay chúng ta học làm video hoạt hình."
    mp3 = tmp_path / "giọng.mp3"
    voice.synthesize(text, "vi-VN-HoaiMyNeural", "+0%", mp3)
    words = transcribe.transcribe(mp3, "tiny")
    heard = " ".join(w.text for w in words).lower()
    print("Whisper nghe được:", heard)
    assert len(words) >= 5
    assert all(0 <= w.start <= w.end <= probe(mp3).duration + 0.5 for w in words)
    assert sum(w in heard for w in ("xin", "chào", "bạn", "video")) >= 2


def test_audio_is_decoded_by_ffmpeg_to_16k_mono(tmp_path):
    pytest.importorskip("numpy")
    rec = tmp_path / "giọng thu.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-ac", "2", "-c:a", "aac",
                    str(rec)], check=True)
    audio = transcribe._load_audio(rec)
    assert str(audio.dtype) == "float32" and audio.ndim == 1
    assert len(audio) / transcribe.SAMPLE_RATE == pytest.approx(2, abs=0.1)


def test_transcription_reports_progress_and_can_be_cancelled(tmp_path, monkeypatch):
    import threading
    from types import SimpleNamespace as NS

    from video_studio.pipeline import Cancelled

    wav = tmp_path / "a.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=4", str(wav)], check=True)
    cancel, seen = threading.Event(), []

    class FakeModel:
        def transcribe(self, audio, **_k):
            def gen():
                for i in range(4):
                    yield NS(end=i + 1.0, words=[NS(start=i, end=i + 0.5, word=f" từ{i}")])
                    if i == 1:
                        cancel.set()  # người dùng bấm Dừng giữa chừng
            return gen(), None

    monkeypatch.setattr(transcribe, "available", lambda: True)
    monkeypatch.setattr(transcribe, "_model", lambda _n: FakeModel())
    words = transcribe.transcribe(wav, "tiny", progress=seen.append)
    assert [w.text for w in words] == ["từ0", "từ1", "từ2", "từ3"] and seen[-1] == 1.0
    cancel.clear()
    with pytest.raises(Cancelled):
        transcribe.transcribe(wav, "tiny", cancel=cancel)


def test_script_text_is_aligned_to_recorded_voice():
    from video_studio.captions import align_words

    heard = [Cue(0.0, 0.3, "xin"), Cue(0.3, 0.6, "chao"), Cue(1.0, 1.4, "các"), Cue(1.4, 1.8, "bạn"),
             Cue(2.0, 2.4, "hôm"), Cue(2.4, 2.8, "lay")]
    out = align_words("Xin chào các bạn, hôm nay", heard)
    assert [c.text for c in out] == ["Xin", "chào", "các", "bạn,", "hôm", "nay"]
    assert (out[0].start, out[2].start, out[3].end) == (0.0, 1.0, 1.8)
    assert out[1].start == 0.3 and out[1].end == 1.0  # "chào" nghe sai: lấp khoảng giữa hai từ khớp
    assert out[5].start == 2.4 and out[5].end == 2.8  # từ cuối sai: tới hết lời nghe được
    assert all(a.end <= b.start + 1e-9 for a, b in zip(out, out[1:]))


def test_unrelated_script_falls_back_to_heard_words():
    from video_studio.captions import align_words

    assert align_words("một hai ba bốn", [Cue(0, 1, "hello"), Cue(1, 2, "world")]) is None
    assert align_words("", [Cue(0, 1, "x")]) is None


def test_recorded_voice_keeps_script_spelling(tmp_path, monkeypatch):
    rec = tmp_path / "thu.m4a"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=d=2", "-c:a", "aac", str(rec)],
                   check=True)
    monkeypatch.setattr(transcribe, "transcribe", lambda *a, **k: [Cue(0.2, 0.5, "xin"), Cue(0.5, 0.9, "trào")])
    s = _settings()
    s.voice.enabled, s.voice.source, s.voice.file_path, s.voice.text = True, "file", str(rec), "Xin chào."
    assert [(c.start, c.end, c.text) for c in pipeline.prepare_voice(s, tmp_path).cues] == [(0.2, 0.9, "Xin chào.")]
