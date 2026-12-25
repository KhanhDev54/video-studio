"""Nút "Nghe thử": đọc một câu mẫu bằng giọng đang chọn rồi mở bằng trình phát nhạc của máy."""

from __future__ import annotations

import tempfile
import threading
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QPushButton, QWidget

from .. import offline_tts, voice

SAMPLE = "Xin chào các bạn! Hôm nay chúng mình cùng nghe một câu chuyện thật hay nhé."
MAX_CHARS = 200  # nghe thử chỉ cần một đoạn ngắn của lời thoại


def sample_text(text: str) -> str:
    text = " ".join(text.split())
    if not text:
        return SAMPLE
    if len(text) <= MAX_CHARS:
        return text
    cut = text[:MAX_CHARS]
    end = max(cut.rfind(c) for c in ".!?")
    return cut[:end + 1] if end > 40 else cut.rsplit(" ", 1)[0]


class _Relay(QObject):
    done = Signal(str)
    failed = Signal(str)
    status = Signal(str)


class VoicePreviewButton(QPushButton):
    """`settings()` trả về (giọng, tốc độ "+0%", cao độ "+0Hz", lời thoại; trống = câu mẫu)."""

    def __init__(self, settings: Callable[[], tuple[str, str, str, str]], parent: QWidget | None = None,
                 open_file: Callable[[Path], None] | None = None):
        super().__init__("Nghe thử", parent)
        self._settings = settings
        self._open = open_file or (lambda p: QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))))
        self._relay = _Relay(self)
        self._relay.done.connect(self._on_done)
        self._relay.failed.connect(self._on_failed)
        self._relay.status.connect(self.setText)
        self._dir = Path(tempfile.mkdtemp(prefix="vstudio_nghe_thu_"))
        self._count = 0
        self.thread: threading.Thread | None = None
        self.setToolTip("Đọc thử một câu bằng giọng đang chọn (giọng offline lần đầu cần tải mô hình)")
        self.clicked.connect(self.play)

    def play(self) -> None:
        name, rate, pitch, text = self._settings()
        self._count += 1  # tên file mới mỗi lần: trình phát có thể còn giữ file cũ
        out = self._dir / f"nghe_thu_{self._count}.mp3"
        self.setEnabled(False)
        self.setText("Đang tạo…")

        def run() -> None:
            try:
                # lần đầu dùng giọng offline: hiện số MB đã tải trên nút thay cho "Đang tạo…" đứng im
                offline_tts.prepare([name], lambda f, m: self._relay.status.emit(f"Đang tải giọng {int(f * 100)}%"))
                self._relay.status.emit("Đang tạo…")
                voice.synthesize(sample_text(text), name, rate, out, pitch=pitch)
            except Exception as e:  # lỗi mạng, chưa cài thư viện...: báo trên giao diện
                self._relay.failed.emit(str(e))
            else:
                self._relay.done.emit(str(out))

        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def _reset(self) -> None:
        self.setEnabled(True)
        self.setText("Nghe thử")

    def _on_done(self, path: str) -> None:
        self._reset()
        self._open(Path(path))

    def _on_failed(self, msg: str) -> None:
        self._reset()
        QMessageBox.warning(self, "Không nghe thử được", msg)
