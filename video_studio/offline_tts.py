"""Giọng đọc tiếng Việt chạy trên máy (không cần mạng) bằng mô hình Piper qua sherpa-onnx.

Mô hình Piper `vi_VN-vais1000-medium` (một giọng nữ, dữ liệu VAIS-1000, CC BY 4.0 theo model card)
được tải một lần từ bản phát hành của sherpa-onnx trên GitHub về `~/.video_studio/piper`, hoặc đặt sẵn
trong thư mục `piper` cạnh app để dùng hoàn toàn không mạng. Các giọng "trẻ con", "trầm" là giọng
gốc đổi cao độ bằng FFmpeg, nên chỉ có một chất giọng. Hai mô hình tiếng Việt khác của Piper
(vivos, 25hours_single) bị bỏ qua: chúng được huấn luyện không có dấu thanh nên đọc sai nhiều từ.

Piper không trả mốc thời gian từng từ, nên mỗi vế câu (ngắt ở dấu câu) được tạo riêng: biết chính
xác vế bắt đầu và kết thúc ở đâu, còn các từ trong vế chia theo độ dài chữ."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import urllib.request
import wave
from dataclasses import dataclass
from pathlib import Path

from .captions import Cue
from .media import NO_WINDOW, app_root, require_ffmpeg


@dataclass(frozen=True)
class PiperModel:
    folder: str  # tên thư mục sau khi giải nén
    onnx: str
    url: str
    sha256: str
    size_mb: int  # dung lượng tải về (để báo người dùng)
    base_hz: float  # cao độ trung bình của giọng gốc, để đổi "+20Hz" thành tỉ lệ


VAIS1000 = PiperModel(
    folder="vits-piper-vi_VN-vais1000-medium", onnx="vi_VN-vais1000-medium.onnx",
    url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-vi_VN-vais1000-medium.tar.bz2",
    sha256="fa1367710767d36ed5cf13b4a449e20c35ffd12791c2e47c2e64142bfa55551a", size_mb=67, base_hz=248.0)


@dataclass(frozen=True)
class OfflineVoice:
    label: str
    model: PiperModel
    pitch: float = 1.0  # tỉ lệ đổi cao độ (giữ nguyên tốc độ)
    speed: float = 1.0


# Tên giọng theo cùng dạng với Edge TTS (vi-VN-...) để nhanvat.json và preset cũ không phải đổi gì.
OFFLINE_VOICES = {
    "vi-VN-MaiOffline": OfflineVoice("Mai (nữ, offline)", VAIS1000),
    "vi-VN-MaiTreConOffline": OfflineVoice("Mai giọng trẻ con (offline)", VAIS1000, pitch=1.25, speed=1.05),
    "vi-VN-MaiTramOffline": OfflineVoice("Mai giọng trầm (offline)", VAIS1000, pitch=0.82, speed=0.95),
}


class OfflineTTSError(RuntimeError):
    """Lỗi giọng offline, kèm thông điệp dễ hiểu."""


def is_offline(voice: str) -> bool:
    return voice in OFFLINE_VOICES


def models_dir() -> Path:
    return Path(os.environ.get("VSTUDIO_PIPER_DIR") or Path.home() / ".video_studio" / "piper")


def _find_model(m: PiperModel) -> Path | None:
    for root in (models_dir(), app_root() / "piper"):
        d = root / m.folder
        if (d / m.onnx).is_file() and (d / "tokens.txt").is_file() and (d / "espeak-ng-data").is_dir():
            return d
    return None


_download_lock = threading.Lock()


def ensure_model(m: PiperModel) -> Path:
    """Trả về thư mục mô hình, tải về nếu chưa có (một lần, kiểm tra SHA-256)."""
    found = _find_model(m)
    if found:
        return found
    with _download_lock:  # nhiều câu thoại được tạo cùng lúc: chỉ một luồng tải
        found = _find_model(m)
        if found:
            return found
        root = models_dir()
        root.mkdir(parents=True, exist_ok=True)
        tmp = Path(tempfile.mkdtemp(prefix=".dl_", dir=root))
        try:
            archive = tmp / "model.tar.bz2"
            h = hashlib.sha256()
            try:
                with urllib.request.urlopen(m.url, timeout=60) as r, open(archive, "wb") as f:
                    while chunk := r.read(1 << 20):
                        h.update(chunk)
                        f.write(chunk)
            except OSError as e:
                raise OfflineTTSError(
                    f"Không tải được giọng offline (khoảng {m.size_mb} MB, chỉ cần tải một lần). Kiểm tra mạng, "
                    f"hoặc tải {m.url} rồi giải nén vào thư mục \"piper\" cạnh app. Chi tiết: {e}") from e
            if h.hexdigest() != m.sha256:
                raise OfflineTTSError("File giọng offline tải về bị hỏng (sai mã kiểm tra). Thử lại sau.")
            with tarfile.open(archive, "r:bz2") as t:
                t.extractall(tmp, filter="data")
            if (root / m.folder).exists():
                shutil.rmtree(root / m.folder)
            os.replace(tmp / m.folder, root / m.folder)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    found = _find_model(m)
    if not found:
        raise OfflineTTSError(f"Giải nén giọng offline xong nhưng thiếu file {m.onnx}.")
    return found


_engines: dict[str, tuple[object, threading.Lock]] = {}
_engines_lock = threading.Lock()


def _engine(m: PiperModel):
    with _engines_lock:
        if m.folder not in _engines:
            try:
                import sherpa_onnx  # import muộn để app vẫn chạy khi chưa cài
            except ImportError as e:
                raise OfflineTTSError("Chưa cài thư viện sherpa-onnx (pip install \"sherpa-onnx<2\").") from e
            d = ensure_model(m)
            cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=str(d / m.onnx), tokens=str(d / "tokens.txt"),
                                                           data_dir=str(d / "espeak-ng-data")),
                num_threads=max(1, min(4, os.cpu_count() or 1))))
            _engines[m.folder] = (sherpa_onnx.OfflineTts(cfg), threading.Lock())
        return _engines[m.folder]


_CLAUSE = re.compile(r"(?<=[.,!?;:…])\s+")
_STRONG_END = re.compile(r"[.!?…]$")
SILENCE = 0.02  # biên độ dưới mức này coi là im lặng khi cắt hai đầu mỗi vế


def _ratio(spec: str, pattern: str) -> float:
    m = re.fullmatch(pattern, spec.strip())
    return int(m.group(1)) if m else 0


def _trim(x, sr: int):
    """Cắt im lặng hai đầu, chừa 30 ms cho khỏi mất phụ âm đầu/cuối."""
    import numpy as np

    loud = np.flatnonzero(np.abs(x) > SILENCE)
    if not len(loud):
        return x[:0]
    pad = int(0.03 * sr)
    return x[max(0, loud[0] - pad): loud[-1] + pad]


def _word_cues(clause: str, start: float, end: float) -> list[Cue]:
    words = clause.split()
    weights = [len(re.sub(r"[^\w]", "", w)) + 1 for w in words]
    total, t, out = sum(weights), start, []
    for w, k in zip(words, weights):
        d = (end - start) * k / total
        out.append(Cue(round(t, 3), round(t + d, 3), w))
        t += d
    return out


def synthesize(text: str, voice: str, rate: str, out_path: str | Path, pitch: str = "+0Hz") -> list[Cue]:
    """Ghi giọng đọc ra out_path (định dạng theo đuôi file, thường là .mp3), trả về mốc từng từ.
    `rate` ("+10%") đổi tốc độ, `pitch` ("+20Hz") đổi cao độ như với Edge TTS."""
    import numpy as np

    v = OFFLINE_VOICES[voice]
    speed = max(0.5, min(2.0, v.speed * (1 + _ratio(rate, r"([+-]\d{1,3})%") / 100)))
    factor = max(0.5, min(2.0, v.pitch * (v.model.base_hz + _ratio(pitch, r"([+-]\d{1,4})Hz")) / v.model.base_hz))
    tts, lock = _engine(v.model)
    pieces, words, t, sr = [], [], 0.0, 22050
    for clause in (c for c in _CLAUSE.split(text.strip()) if c.strip()):
        if not re.search(r"\w", clause):
            continue
        with lock:  # một mô hình dùng chung cho mọi luồng
            audio = tts.generate(clause, sid=0, speed=speed)
        sr = audio.sample_rate
        x = _trim(np.asarray(audio.samples, dtype=np.float32), sr)
        if not len(x):
            continue
        words += _word_cues(clause, t, t + len(x) / sr)
        gap = np.zeros(int(sr * (0.28 if _STRONG_END.search(clause) else 0.12)), dtype=np.float32)
        pieces += [x, gap]
        t += (len(x) + len(gap)) / sr
    if not pieces:
        raise OfflineTTSError("Giọng offline không đọc được câu này (chỉ có ký hiệu, không có chữ?).")
    pcm = (np.clip(np.concatenate(pieces[:-1]), -1, 1) * 32767).astype("<i2")
    ffmpeg, _ = require_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="vstudio_piper_") as tmp:
        wav = Path(tmp) / "raw.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(pcm.tobytes())
        # Đổi cao độ mà giữ tốc độ: phát nhanh/chậm hơn (asetrate) rồi kéo lại độ dài (atempo).
        af = (f"asetrate={sr * factor:.0f},aresample=44100,atempo={1 / factor:.5f}"
              if abs(factor - 1) > 1e-3 else "aresample=44100")
        try:
            subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(wav), "-af", af, "-ac", "1",
                            "-b:a", "128k", str(out_path)], check=True, capture_output=True,
                           creationflags=NO_WINDOW)
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode("utf-8", "replace").strip()[-300:]
            raise OfflineTTSError(f"FFmpeg không ghi được giọng offline: {err}") from e
    return words
