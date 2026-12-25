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
    assert probe(fast).duration < probe(base).duration * 0.75  # tốc độ đổi bằng atempo, đúng tỉ lệ
    high = tmp_path / "high.mp3"  # đổi cao độ không làm đổi độ dài
    voice.synthesize("Một hai ba bốn năm sáu.", "vi-VN-MaiTreConOffline", "+0%", high, pitch="+20Hz")
    assert abs(probe(high).duration - probe(base).duration) < 0.15


def test_offline_symbols_only_raises_voice_error(fake, tmp_path):
    with pytest.raises(voice.VoiceError, match="không đọc được"):
        voice.synthesize("...", "vi-VN-MaiOffline", "+0%", tmp_path / "x.mp3")


def _tar_model(tmp_path, m):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as t:
        for name in (m.onnx, "tokens.txt", "espeak-ng-data/phontab"):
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
    bad = offline_tts.PiperModel(m0.folder, m0.onnx, 1, archive.as_uri(), "0" * 64)
    with pytest.raises(offline_tts.OfflineTTSError, match="hỏng"):
        offline_tts.ensure_model(bad)
    good = offline_tts.PiperModel(m0.folder, m0.onnx, 1, archive.as_uri(),
                                  hashlib.sha256(archive.read_bytes()).hexdigest())
    d, espeak = offline_tts.ensure_model(good)
    assert espeak == d / "espeak-ng-data"
    assert (d / m0.onnx).is_file() and d.parent == tmp_path / "piper"
    archive.unlink()  # đã có trên máy: không tải lại
    assert offline_tts.ensure_model(good)[0] == d
    assert not [p for p in (tmp_path / "piper").iterdir() if p.name.startswith(".dl_")]


def test_model_next_to_app_is_used_without_download(tmp_path, monkeypatch):
    monkeypatch.setenv("VSTUDIO_PIPER_DIR", str(tmp_path / "piper"))
    monkeypatch.setattr(offline_tts, "app_root", lambda: tmp_path / "app")
    m = offline_tts.VAIS1000
    d = tmp_path / "app" / "piper" / m.folder
    (d / "espeak-ng-data").mkdir(parents=True)
    (d / "espeak-ng-data" / "phontab").write_bytes(b"x")
    (d / m.onnx).write_bytes(b"x")
    (d / "tokens.txt").write_text("x")
    monkeypatch.setattr(offline_tts.urllib.request, "urlopen", lambda *a, **k: pytest.fail("không được tải"))
    assert offline_tts.ensure_model(m) == (d, d / "espeak-ng-data")


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def test_raw_piper_model_prepared_for_sherpa(tmp_path, monkeypatch):
    """Mô hình Piper thô (.onnx + .onnx.json): tải về, tạo tokens.txt, ghi thêm metadata, tải espeak dùng chung."""
    onnx = pytest.importorskip("onnx")
    import json

    from onnx import TensorProto, helper

    monkeypatch.setenv("VSTUDIO_PIPER_DIR", str(tmp_path / "piper"))
    monkeypatch.setattr(offline_tts, "app_root", lambda: tmp_path / "app")
    src = tmp_path / "src"
    src.mkdir()
    graph = helper.make_graph([helper.make_node("Identity", ["x"], ["y"])], "g",
                              [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1])],
                              [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1])])
    onnx.save(helper.make_model(graph), src / "v.onnx")
    (src / "v.onnx.json").write_text(json.dumps({"audio": {"sample_rate": 22050}, "num_speakers": 5,
                                                 "espeak": {"voice": "vi"},
                                                 "phoneme_id_map": {"_": [0], " ": [3], "a": [14]}}))
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as t:
        info = tarfile.TarInfo("espeak-ng-data/phontab")
        info.size = 1
        t.addfile(info, io.BytesIO(b"x"))
    (src / "espeak.tar.bz2").write_bytes(buf.getvalue())
    monkeypatch.setattr(offline_tts, "ESPEAK", ((src / "espeak.tar.bz2").as_uri(), _sha(src / "espeak.tar.bz2")))
    m = offline_tts.PiperModel("vi_test", "v.onnx", 1, files=(
        ("v.onnx", (src / "v.onnx").as_uri(), _sha(src / "v.onnx")),
        ("v.onnx.json", (src / "v.onnx.json").as_uri(), _sha(src / "v.onnx.json"))))
    d, espeak = offline_tts.ensure_model(m)
    assert espeak == tmp_path / "piper" / "espeak-ng-data"
    assert (d / "tokens.txt").read_text(encoding="utf-8") == "_ 0\n  3\na 14\n"
    meta = {p.key: p.value for p in onnx.load(d / "v.onnx").metadata_props}
    assert meta["n_speakers"] == "5" and meta["sample_rate"] == "22050" and meta["has_espeak"] == "1"


def test_costume_offline_voice():
    assert costume.to_spec(costume.Costume("Vua", "giọng nam offline")).voice == "vi-VN-QuangHuyOffline"
    spec = costume.to_spec(costume.Costume("Ếch", "slime xanh lá, giọng trẻ con offline"))
    assert spec.voice == "vi-VN-MaiTreConOffline"
    assert costume.to_spec(costume.Costume("Vua", "giọng trầm offline")).voice == "vi-VN-MaiTramOffline"


real_model = pytest.mark.skipif(offline_tts._find_model(offline_tts.VAIS1000) is None,
                                reason="chưa có mô hình Piper trên máy (~67 MB)")


@pytest.mark.skipif(offline_tts._find_model(offline_tts.CSA5) is None, reason="chưa có mô hình CSA (~85 MB)")
def test_real_five_voice_model(tmp_path):
    for key in ("vi-VN-QuangHuyOffline", "vi-VN-YenNhiOffline"):
        out = tmp_path / f"{key}.mp3"
        words = voice.synthesize("Xin chào các bạn, hôm nay trời đẹp quá!", key, "+0%", out)
        assert len(words) == 9 and 1.0 < probe(out).duration < 6


@real_model
def test_real_model_reads_vietnamese(tmp_path):
    out = tmp_path / "v.mp3"
    words = voice.synthesize("Xin chào các bạn, hôm nay trời đẹp quá!", "vi-VN-MaiOffline", "+0%", out)
    assert len(words) == 9 and 1.5 < probe(out).duration < 6


def test_prepare_downloads_missing_models_once_with_progress(monkeypatch):
    from video_studio import offline_tts

    fetched, said = [], []
    monkeypatch.setattr(offline_tts, "is_ready", lambda m: m is offline_tts.VAIS1000)  # Mai đã có
    def fake_ensure(m, report=None, cancel=None):
        fetched.append(m)
        report(40 << 20, 85 << 20)
    monkeypatch.setattr(offline_tts, "ensure_model", fake_ensure)
    offline_tts.prepare(["vi-VN-NgocLanOffline", "vi-VN-QuangHuyOffline", "vi-VN-MaiOffline",
                         "vi-VN-HoaiMyNeural"], lambda f, m: said.append((round(f, 2), m)))
    assert fetched == [offline_tts.CSA5]  # hai giọng chung một bộ: tải một lần; Edge TTS bỏ qua
    assert said == [(0.47, "Tải giọng offline lần đầu (chỉ một lần): 40/85 MB")]
