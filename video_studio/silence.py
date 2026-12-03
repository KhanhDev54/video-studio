"""Bỏ khoảng lặng: tìm đoạn im lặng bằng bộ lọc silencedetect của FFmpeg, giữ lại phần có tiếng.

Ý tưởng giống auto-editor (public domain) nhưng chỉ dùng FFmpeg sẵn có, không cài thêm gì."""

from __future__ import annotations

import re
import threading
from pathlib import Path

MIN_KEEP = 0.2  # bỏ mẩu có tiếng ngắn hơn mức này (tiếng cạch, hơi thở)
_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_END = re.compile(r"silence_end:\s*(-?[\d.]+)")


def detect_silences(ffmpeg: str, path: str | Path, noise_db: float, min_silence: float,
                    cancel: threading.Event | None = None) -> list[tuple[float, float]]:
    """Các khoảng im lặng (giây) trong track âm thanh đầu tiên. Khoảng im lặng kéo tới hết file
    không có silence_end: kết thúc bằng vô cực, người gọi tự cắt theo độ dài clip."""
    from .pipeline import _run  # import muộn: pipeline import module này

    err = _run([ffmpeg, "-hide_banner", "-nostats", "-v", "info", "-i", str(path), "-map", "0:a:0", "-af",
                f"silencedetect=noise={noise_db}dB:d={min_silence}", "-f", "null", "-"], cancel)
    out: list[tuple[float, float]] = []
    start: float | None = None
    for line in err.splitlines():
        if (m := _START.search(line)) is not None:
            start = max(0.0, float(m.group(1)))
        elif (m := _END.search(line)) is not None and start is not None:
            out.append((start, float(m.group(1))))
            start = None
    if start is not None:
        out.append((start, float("inf")))
    return out


def speech_spans(duration: float, silences: list[tuple[float, float]], padding: float
                 ) -> list[tuple[float, float]]:
    """Phần có tiếng (bắt đầu, độ dài), nới ra `padding` giây mỗi bên để không cụt chữ.
    Các mẩu chạm nhau sau khi nới được gộp lại."""
    spans: list[list[float]] = []
    pos = 0.0
    for s, e in sorted(silences) + [(duration, duration)]:
        a, b = max(0.0, pos - padding), min(duration, s + padding)
        if b - a >= MIN_KEEP:
            if spans and a <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], b)
            else:
                spans.append([a, b])
        pos = min(duration, e)
    return [(round(a, 3), round(b - a, 3)) for a, b in spans]
