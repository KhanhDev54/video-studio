"""Giọng đọc offline (Piper qua sherpa-onnx)."""

import hashlib
import io
import tarfile
from types import SimpleNamespace

import numpy as np
import pytest

from video_studio import costume, lipsync, offline_tts, voice
from video_studio.media import probe


class FakeTTS:
    """Thay mô hình thật: mỗi chữ cái 20 ms tiếng (sóng sin), kèm im lặng hai đầu như Piper."""

    def __init__(self):
        self.calls = []

    def generate(self, text, sid=0, speed=1.0):
        self.calls.append((text, speed))
        sr = 22050
        n = int(sr * 0.02 * len(text) / speed)
        tone = 0.5 * np.sin(np.arange(n) * 2 * np.pi * 220 / sr)
        pad = np.zeros(int(sr * 0.2))
        return SimpleNamespace(samples=np.concatenate([pad, tone, pad]).tolist(), sample_rate=sr)


@pytest.fixture
def fake(monkeypatch):
    import threading

    tts = FakeTTS()
    monkeypatch.setattr(offline_tts, "_engine", lambda m: (tts, threading.Lock()))
    return tts


def test_offline_voices_listed_and_valid_in_nhanvat_json():
    for key in offline_tts.OFFLINE_VOICES:
        assert key in voice.VIETNAMESE_VOICES
        assert lipsync._VOICE.fullmatch(key)  # nhanvat.json nhận tên giọng này
    assert "vi-VN-HoaiMyNeural" in voice.VIETNAMESE_VOICES and not offline_tts.is_offline("vi-VN-HoaiMyNeural")


def test_word_cues_split_clause_by_length():
    cues = offline_tts._word_cues("Xin chào bạn!", 1.0, 2.0)
    assert [c.text for c in cues] == ["Xin", "chào", "bạn!"]
    assert cues[0].start == 1.0 and abs(cues[-1].end - 2.0) < 1e-3
    assert cues[1].end - cues[1].start > cues[0].end - cues[0].start  # "chào" dài hơn "Xin"


def test_synthesize_offline_clauses_timing_and_cache(fake, tmp_path):
    out = tmp_path / "a.mp3"
    words = voice.synthesize("Ngày xửa ngày xưa, có một chú ếch. Hết!", "vi-VN-MaiOffline", "+0%", out)
    assert [t for t, _ in fake.calls] == ["Ngày xửa ngày xưa,", "có một chú ếch.", "Hết!"]
    assert [w.text for w in words][:2] == ["Ngày", "xửa"] and words[-1].text == "Hết!"
    assert all(b.start >= a.end - 1e-6 for a, b in zip(words, words[1:]))  # không chồng nhau
    dur = probe(out).duration
    assert words[0].start == 0 and words[-1].end <= dur + 0.05
    # câu không đổi lấy từ bộ đệm, không gọi mô hình lại
    voice.synthesize("Ngày xửa ngày xưa, có một chú ếch. Hết!", "vi-VN-MaiOffline", "+0%", tmp_path / "b.mp3")
    assert len(fake.calls) == 3


def test_offline_rate_and_pitch_keep_length(fake, tmp_path):
    base = tmp_path / "base.mp3"
    voice.synthesize("Một hai ba bốn năm sáu.", "vi-VN-MaiOffline", "+0%", base)
    fast = tmp_path / "fast.mp3"
    voice.synthesize("Một hai ba bốn năm sáu.", "vi-VN-MaiOffline", "+50%", fast)
    assert fake.calls[-1][1] == pytest.approx(1.5)
    assert probe(fast).duration < probe(base).duration
    high = tmp_path / "high.mp3"  # đổi cao độ không làm đổi độ dài
    voice.synthesize("Một hai ba bốn năm sáu.", "vi-VN-MaiTreConOffline", "+0%", high, pitch="+20Hz")
    assert abs(probe(high).duration - probe(base).duration) < 0.15


def test_offline_symbols_only_raises_voice_error(fake, tmp_path):
    with pytest.raises(voice.VoiceError, match="không đọc được"):
        voice.synthesize("...", "vi-VN-MaiOffline", "+0%", tmp_path / "x.mp3")


def _tar_model(tmp_path, m):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as t:
        for name in (m.onnx, "tokens.txt", "espeak-ng-data/vi_dict"):
            data = b"x"
            info = tarfile.TarInfo(f"{m.folder}/{name}")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    path = tmp_path / "model.tar.bz2"
    path.write_bytes(buf.getvalue())
    return path


def test_ensure_model_downloads_once_and_checks_hash(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_PIPER_DIR", str(tmp_path / "piper"))
    monkeypatch.setattr(offline_tts, "app_root", lambda: tmp_path / "app")
    m0 = offline_tts.VAIS1000
    archive = _tar_model(tmp_path, m0)
    bad = offline_tts.PiperModel(m0.folder, m0.onnx, archive.as_uri(), "0" * 64, 1, 248.0)
    with pytest.raises(offline_tts.OfflineTTSError, match="hỏng"):
        offline_tts.ensure_model(bad)
    good = offline_tts.PiperModel(m0.folder, m0.onnx, archive.as_uri(),
                                  hashlib.sha256(archive.read_bytes()).hexdigest(), 1, 248.0)
    d = offline_tts.ensure_model(good)
    assert (d / m0.onnx).is_file() and d.parent == tmp_path / "piper"
    archive.unlink()  # đã có trên máy: không tải lại
    assert offline_tts.ensure_model(good) == d
    assert not [p for p in (tmp_path / "piper").iterdir() if p.name.startswith(".dl_")]


def test_model_next_to_app_is_used_without_download(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_PIPER_DIR", str(tmp_path / "piper"))
    monkeypatch.setattr(offline_tts, "app_root", lambda: tmp_path / "app")
    m = offline_tts.VAIS1000
    d = tmp_path / "app" / "piper" / m.folder
    (d / "espeak-ng-data").mkdir(parents=True)
    (d / m.onnx).write_bytes(b"x")
    (d / "tokens.txt").write_text("x")
    monkeypatch.setattr(offline_tts.urllib.request, "urlopen", lambda *a, **k: pytest.fail("không được tải"))
    assert offline_tts.ensure_model(m) == d


def test_costume_offline_voice():
    spec = costume.to_spec(costume.Costume("Ếch", "slime xanh lá, giọng trẻ con offline"))
    assert spec.voice == "vi-VN-MaiTreConOffline"
    assert costume.to_spec(costume.Costume("Vua", "giọng trầm offline")).voice == "vi-VN-MaiTramOffline"


real_model = pytest.mark.skipif(offline_tts._find_model(offline_tts.VAIS1000) is None,
                                reason="chưa có mô hình Piper trên máy (~67 MB)")


@real_model
def test_real_model_reads_vietnamese(tmp_path):
    out = tmp_path / "v.mp3"
    words = voice.synthesize("Xin chào các bạn, hôm nay trời đẹp quá!", "vi-VN-MaiOffline", "+0%", out)
    assert len(words) == 9 and 1.5 < probe(out).duration < 6
