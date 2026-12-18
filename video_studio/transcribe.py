"""Chép lời tiếng nói thành phụ đề có mốc từng từ, chạy ngay trên máy bằng faster-whisper (MIT,
mô hình Whisper của OpenAI, MIT). Lần đầu dùng sẽ tải mô hình (vài chục MB tới hơn 1 GB tuỳ cỡ)
về ~/.video_studio/whisper; sau đó chạy không cần mạng, không cần API key."""

from __future__ import annotations

import importlib.util
import os
import threading
from functools import lru_cache
from pathlib import Path

from .captions import Cue

MODELS = {
    "tiny": "Rất nhanh, kém chính xác",
    "base": "Nhanh",
    "small": "Cân bằng (khuyên dùng)",
    "medium": "Chính xác hơn, chậm, tải ~1.5 GB",
}
_lock = threading.Lock()


class TranscribeError(RuntimeError):
    """Lỗi chép lời, kèm thông điệp dễ hiểu."""


def model_dir() -> Path:
    return Path(os.environ.get("VSTUDIO_WHISPER_DIR") or Path.home() / ".video_studio" / "whisper")


@lru_cache(maxsize=1)
def _model(name: str):
    from faster_whisper import WhisperModel

    model_dir().mkdir(parents=True, exist_ok=True)
    return WhisperModel(name, device="cpu", compute_type="int8", download_root=str(model_dir()))


def available() -> bool:
    """Đã cài faster-whisper chưa (chỉ dò, không nạp thư viện để app mở nhanh)."""
    return importlib.util.find_spec("faster_whisper") is not None


SAMPLE_RATE = 16000  # Whisper nhận âm thanh mono 16 kHz


def _load_audio(path: str | Path):
    """Giải mã bằng FFmpeg của app (thay cho PyAV của faster-whisper: bản PyAV mới không còn khớp
    với faster-whisper 1.2, và tên file tiếng Việt cũng đi qua đúng một đường như các bước khác)."""
    import subprocess

    import numpy as np

    from .media import NO_WINDOW, require_ffmpeg

    ffmpeg, _ = require_ffmpeg()
    proc = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                           "-ar", str(SAMPLE_RATE), "-f", "f32le", "-"], capture_output=True,
                          creationflags=NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip()[-300:])
    return np.frombuffer(proc.stdout, dtype=np.float32)


def transcribe(path: str | Path, model: str = "small", language: str = "vi",
               cancel: threading.Event | None = None, progress=None) -> list[Cue]:
    """Mốc thời gian từng từ trong file âm thanh/video. Bỏ qua đoạn không có tiếng nói (VAD).
    `cancel`: dừng giữa chừng (kiểm tra sau mỗi câu). `progress(phần_đã_xong 0..1)`."""
    from .pipeline import Cancelled  # import muộn: pipeline import module này

    if not available():
        raise TranscribeError("Chưa cài faster-whisper để tự chép lời (pip install faster-whisper).")
    if model not in MODELS:
        raise ValueError(f"Mô hình Whisper không hợp lệ: {model}")
    try:
        with _lock:  # một mô hình dùng chung, tránh tải song song
            m = _model(model)
        audio = _load_audio(path)
        total = max(1e-6, len(audio) / SAMPLE_RATE)
        segments, _info = m.transcribe(audio, language=language, word_timestamps=True, vad_filter=True)
        words: list[Cue] = []
        for seg in segments:  # faster-whisper chép dần từng câu khi duyệt
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            words += [Cue(float(w.start), float(w.end), w.word.strip()) for w in (seg.words or []) if w.word.strip()]
            if progress is not None:
                progress(min(1.0, float(seg.end) / total))
    except Cancelled:
        raise
    except Exception as e:  # tải mô hình lỗi mạng, file hỏng...
        raise TranscribeError(
            f"Không chép lời được {Path(path).name}. Lần đầu cần mạng để tải mô hình Whisper "
            f"\"{model}\". Chi tiết: {type(e).__name__}: {e}") from e
    return words
