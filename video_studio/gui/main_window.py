"""Cửa sổ chính: nhập file bên trái, preview ở giữa, các tab cài đặt bên phải."""

from __future__ import annotations

import copy
import os
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMainWindow, QMessageBox, QPlainTextEdit,
    QProgressBar, QPushButton, QSpinBox, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from .. import __version__
from ..media import VIDEO_EXTS, find_videos
from ..pipeline import Cancelled, render_batch, render_one
from .. import render_queue
from .. import transcribe
from ..scenes import check_script, preflight, render_scenes
from ..settings import RATIO_MARGINS, PresetStore, RenderSettings, fix_portrait_margins
from .. import offline_tts, sfx
from ..voice import VIETNAMESE_VOICES
from .voice_preview import VoicePreviewButton

PRESET_DIR = Path.home() / ".video_studio" / "presets"
QUEUE_FILE = render_queue.QUEUE_FILE

STYLE = """
QWidget { background: #1e1f24; color: #e6e6e6; font-size: 13px; }
QGroupBox { border: 1px solid #34363d; border-radius: 6px; margin-top: 14px; padding-top: 6px; font-weight: bold; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #8fb8ff; }
QPushButton { background: #2f6fde; border: none; border-radius: 4px; padding: 6px 10px; }
QPushButton:hover { background: #3d7ff0; }
QPushButton:disabled { background: #3a3c44; color: #888; }
QPushButton#export { background: #23a55a; font-size: 15px; font-weight: bold; padding: 10px; }
QPushButton#stop { background: #c93636; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit, QListWidget {
  background: #26282e; border: 1px solid #3a3c44; border-radius: 4px; padding: 3px; }
QTabBar::tab { background: #26282e; padding: 6px 12px; }
QTabBar::tab:selected { background: #2f6fde; }
QProgressBar { border: 1px solid #3a3c44; border-radius: 4px; text-align: center; }
QProgressBar::chunk { background: #23a55a; }
"""


class Worker(QObject):
    progress = Signal(float, str)
    finished = Signal(list)
    failed = Signal(str)

    def __init__(self, fn, cancel: threading.Event):
        super().__init__()
        self.fn, self.cancel = fn, cancel

    def run(self):
        try:
            self.finished.emit(self.fn(lambda f, m: self.progress.emit(f, m), self.cancel))
        except Cancelled:
            self.failed.emit("Đã dừng.")
        except Exception as e:  # hiện mọi lỗi ra giao diện thay vì làm sập app
            self.failed.emit(str(e))


def _avoid_dead_pipewire() -> None:
    """Qt 6.10+ trên Linux chọn PipeWire khi có thư viện, và QAudioOutput bị sập (segfault) nếu
    không có dịch vụ PipeWire đang chạy (máy không có phiên âm thanh, CI). Khi đó dùng PulseAudio."""
    if not sys.platform.startswith("linux") or os.environ.get("QT_AUDIO_BACKEND"):
        return
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    sock = os.environ.get("PIPEWIRE_REMOTE") or "pipewire-0"
    if not (runtime and (Path(runtime) / sock).exists()):
        os.environ["QT_AUDIO_BACKEND"] = "pulseaudio"


def _luma(c: QColor) -> float:
    """Độ sáng cảm nhận (Rec. 601): vàng #FFFF00 sáng hơn nhiều so với xanh dương dù cùng HSL lightness."""
    return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()


class ColorButton(QPushButton):
    def __init__(self, color: str):
        super().__init__()
        self.clicked.connect(self._pick)
        self.set_color(color)

    def set_color(self, color: str):
        self.color = color
        self.setText(color)
        self.setStyleSheet(f"background:{color}; color:{'#000' if _luma(QColor(color)) > 140 else '#fff'};")

    def _pick(self):
        c = QColorDialog.getColor(QColor(self.color), self)
        if c.isValid():
            self.set_color(c.name().upper())


def _spin(lo, hi, value, step=1.0, decimals=1):
    w = QDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setValue(value)
    return w


def _ispin(lo, hi, value):
    w = QSpinBox()
    w.setRange(lo, hi)
    w.setValue(value)
    return w


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        # Giữ các giá trị preset không có ô chỉnh trên giao diện (fps, crf, viền chữ...).
        self._base = RenderSettings()
        self.setWindowTitle(f"Video Studio v{__version__}")
        self.resize(1400, 860)
        self.presets = PresetStore(PRESET_DIR)
        self.queue = render_queue.RenderQueue(QUEUE_FILE)
        self.thread: QThread | None = None
        self.cancel = threading.Event()
        self.close_wait_ms = 5000  # chờ luồng dựng dừng khi đóng cửa sổ
        self.preview_dir = Path(tempfile.mkdtemp(prefix="vstudio_preview_"))

        splitter = QSplitter()
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_preview())
        splitter.addWidget(self._build_tabs())
        splitter.setSizes([320, 480, 600])
        self.setCentralWidget(splitter)
        self.apply_settings(RenderSettings())
        self._refresh_presets()
        self._refresh_queue()
        if self.queue.skipped:
            self.status.setText(f"Bỏ qua {self.queue.skipped} việc hỏng trong file hàng đợi {QUEUE_FILE}")
        elif self.queue.pending_count():
            self.status.setText(f"Hàng đợi còn {self.queue.pending_count()} video chờ dựng (tab Hàng đợi)")

    # ---------- bố cục ----------
    def _build_left(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)

        box = QGroupBox("1. Video nguồn (của bạn)")
        b = QVBoxLayout(box)
        row = QHBoxLayout()
        add_files = QPushButton("Chọn video")
        add_files.clicked.connect(self._add_files)
        add_dir = QPushButton("Chọn thư mục")
        add_dir.clicked.connect(self._add_folder)
        row.addWidget(add_files)
        row.addWidget(add_dir)
        b.addLayout(row)
        self.clip_list = QListWidget()
        b.addWidget(self.clip_list)
        clear = QPushButton("Xoá danh sách")
        clear.setObjectName("stop")
        clear.clicked.connect(self.clip_list.clear)
        b.addWidget(clear)
        lay.addWidget(box)

        box = QGroupBox("2. Đầu ra")
        f = QFormLayout(box)
        out_row = QHBoxLayout()
        self.out_dir = QLineEdit(str(Path.home() / "Videos" / "video_studio"))
        pick = QPushButton("…")
        pick.setFixedWidth(32)
        pick.clicked.connect(self._pick_out_dir)
        out_row.addWidget(self.out_dir)
        out_row.addWidget(pick)
        f.addRow("Thư mục", out_row)
        self.base_name = QLineEdit("video")
        f.addRow("Tên file", self.base_name)
        self.count = _ispin(1, 100, 3)
        f.addRow("Số video", self.count)
        lay.addWidget(box)

        self.export_btn = QPushButton("▶  Xuất hàng loạt")
        self.export_btn.setObjectName("export")
        self.export_btn.clicked.connect(self._export)
        self.stop_btn = QPushButton("■  Dừng")
        self.stop_btn.setObjectName("stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.cancel.set)
        open_out = QPushButton("Mở thư mục xuất")
        open_out.clicked.connect(self._open_out_dir)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1000)
        self.status = QLabel("Sẵn sàng")
        self.status.setWordWrap(True)
        for x in (self.export_btn, self.stop_btn, open_out, self.progress, self.status):
            lay.addWidget(x)
        lay.addStretch()
        return w

    def _build_preview(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        title = QLabel("XEM TRƯỚC")
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        _avoid_dead_pipewire()
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtMultimediaWidgets import QVideoWidget

            self.video = QVideoWidget()
            self.player = QMediaPlayer(self)
            self.audio_out = QAudioOutput(self)
            self.player.setAudioOutput(self.audio_out)
            self.player.setVideoOutput(self.video)
            lay.addWidget(self.video, 1)
        except Exception:  # máy thiếu codec/backend multimedia: vẫn dùng app được
            self.player = None
            lay.addWidget(QLabel("Không mở được trình phát. Video preview sẽ được lưu ra file."), 1)
        row = QHBoxLayout()
        self.preview_btn = QPushButton("Dựng preview nhanh")
        self.preview_btn.clicked.connect(self._preview)
        play = QPushButton("Phát / Dừng")
        play.clicked.connect(self._toggle_play)
        row.addWidget(self.preview_btn)
        row.addWidget(play)
        lay.addLayout(row)
        return w

    def _build_tabs(self) -> QWidget:
        tabs = QTabWidget()

        # Cắt ghép
        t = QWidget()
        f = QFormLayout(t)
        self.min_seg = _spin(0.5, 60, 3)
        self.max_seg = _spin(0.5, 60, 6)
        self.target = _spin(3, 600, 30)
        self.shuffle_clips = QCheckBox("Xáo trộn thứ tự video")
        self.shuffle_segments = QCheckBox("Xáo trộn đoạn")
        self.fit = QComboBox()
        self.fit.addItem("Cắt lấp đầy khung", "crop")
        self.fit.addItem("Giữ nguyên, thêm viền", "pad")
        self.ratio = QComboBox()
        self.ratio.addItem("9:16 (1080x1920)", "1080x1920")
        self.ratio.addItem("16:9 (1920x1080)", "1920x1080")
        self.ratio.addItem("1:1 (1080x1080)", "1080x1080")
        f.addRow("Đoạn ngắn nhất (s)", self.min_seg)
        f.addRow("Đoạn dài nhất (s)", self.max_seg)
        f.addRow("Độ dài video (s)", self.target)
        f.addRow(QLabel("Khi bật voice, độ dài video theo độ dài lời đọc."))
        f.addRow(self.shuffle_clips)
        f.addRow(self.shuffle_segments)
        self.remove_silence = QCheckBox("Bỏ khoảng lặng (video người nói: giữ thứ tự, cắt chỗ im lặng)")
        self.silence_db = _spin(-70, -10, -35, 1, 0)
        self.silence_db.setSuffix(" dB")
        self.silence_db.setToolTip("Âm thanh nhỏ hơn mức này coi là im lặng. Phòng ồn thì tăng lên (vd. -30).")
        self.min_silence = _spin(0.1, 5, 0.5, 0.1, 1)
        self.silence_padding = _spin(0, 1, 0.15, 0.05, 2)
        f.addRow(self.remove_silence)
        f.addRow("Ngưỡng im lặng", self.silence_db)
        f.addRow("Cắt khoảng lặng dài hơn (s)", self.min_silence)
        f.addRow("Giữ thêm quanh mỗi câu (s)", self.silence_padding)
        self.remove_silence.toggled.connect(self._update_cut_mode)
        self.export_timeline = QCheckBox("Xuất thêm timeline cho Premiere/DaVinci (_timeline.xml)")
        self.export_timeline.setToolTip("Các đoạn đã cắt, trỏ về file gốc, để dựng tiếp trong Premiere Pro "
                                        "(File > Import) hoặc DaVinci Resolve (File > Import > Timeline). "
                                        "Không gồm chữ, giọng đọc, nhạc nền.")
        f.addRow(self.export_timeline)
        f.addRow("Khung hình", self.ratio)
        f.addRow("Cách khớp khung", self.fit)
        self._ratio_key = self.ratio.currentData()
        self.ratio.currentIndexChanged.connect(self._update_ratio)
        tabs.addTab(t, "Cắt ghép")

        # Chữ & phụ đề
        t = QWidget()
        lay = QVBoxLayout(t)
        g = QGroupBox("Tiêu đề sản phẩm")
        f = QFormLayout(g)
        self.title_on = QCheckBox("Hiện tiêu đề trên video")
        self.title_text = QLineEdit()
        self.title_text.setPlaceholderText("VD: CÂY CHÀ SÀN 3 IN 1")
        self.title_font = QLineEdit()
        self.title_size = _ispin(10, 200, 72)
        self.title_color = ColorButton("#FFFFFF")
        self.title_margin = _ispin(0, 1500, 220)
        f.addRow(self.title_on)
        f.addRow("Nội dung", self.title_text)
        f.addRow("Font", self.title_font)
        f.addRow("Cỡ chữ", self.title_size)
        f.addRow("Màu", self.title_color)
        f.addRow("Cách mép trên (px)", self.title_margin)
        lay.addWidget(g)
        g = QGroupBox("Phụ đề (từ lời đọc)")
        f = QFormLayout(g)
        self.sub_on = QCheckBox("Hiện phụ đề")
        self.sub_font = QLineEdit()
        self.sub_size = _ispin(10, 200, 64)
        self.sub_color = ColorButton("#FFFF00")
        self.sub_margin = _ispin(0, 1500, 300)
        self.sub_words = _ispin(1, 20, 6)
        f.addRow(self.sub_on)
        f.addRow("Font", self.sub_font)
        f.addRow("Cỡ chữ", self.sub_size)
        f.addRow("Màu", self.sub_color)
        f.addRow("Cách mép dưới (px)", self.sub_margin)
        f.addRow("Số chữ mỗi dòng", self.sub_words)
        self.sub_highlight = QCheckBox("Tô màu từ đang đọc (kiểu phụ đề Shorts)")
        self.sub_highlight.setToolTip("Từ đang được đọc đổi màu và to lên một chút. Cần mốc thời gian từng từ: "
                                      "giọng đọc AI, giọng offline hoặc Whisper. Phụ đề từ file .srt đã sửa thì "
                                      "hiện bình thường.")
        self.sub_highlight_color = ColorButton("#33FF66")
        self.sub_highlight.toggled.connect(self.sub_highlight_color.setEnabled)
        f.addRow(self.sub_highlight)
        f.addRow("Màu từ đang đọc", self.sub_highlight_color)
        self.sub_box = QCheckBox("Nền mờ sau chữ")
        self.sub_box.setToolTip("Hộp tối mờ sau mỗi dòng phụ đề, đọc rõ cả khi chữ nằm đè lên nhân vật "
                                "(khung dọc) hoặc cảnh nhiều màu. Viền chữ được thay bằng hộp này.")
        self.sub_box_opacity = _ispin(0, 100, 60)
        self.sub_box_opacity.setSuffix(" %")
        self.sub_box.toggled.connect(self.sub_box_opacity.setEnabled)
        f.addRow(self.sub_box)
        f.addRow("Độ đậm của nền", self.sub_box_opacity)
        self.sub_pop = QCheckBox("Dòng mới bật ra")
        self.sub_pop.setToolTip("Mỗi dòng phụ đề mới phóng nhanh từ nhỏ lên khi xuất hiện. Khi bật tô màu từ "
                                "đang đọc thì dòng mới hiện dần thay vì phóng to.")
        f.addRow(self.sub_pop)
        self.export_srt = QCheckBox("Xuất thêm file phụ đề .srt (tải lên YouTube)")
        f.addRow(self.export_srt)
        self.transcribe = QCheckBox("Tự chép lời bằng Whisper (giọng tự thu hoặc tiếng nói trong video)")
        self.transcribe.setToolTip("Chạy trên máy, không cần API key. Lần đầu tải mô hình về "
                                   "~/.video_studio/whisper. Giọng tự thu có nhập lời thoại: phụ đề giữ chữ của lời thoại, "
                                   "Whisper chỉ lấy thời gian. Nên xem lại file .srt.")
        self.whisper_model = QComboBox()
        for key, label in transcribe.MODELS.items():
            self.whisper_model.addItem(f"{key}: {label}", key)
        f.addRow(self.transcribe)
        f.addRow("Mô hình Whisper", self.whisper_model)
        if not transcribe.available():
            self.transcribe.setEnabled(False)
            self.transcribe.setToolTip("Cần cài thêm: pip install faster-whisper")
        self.transcribe.toggled.connect(lambda on: self.whisper_model.setEnabled(on))
        self.srt_file = QLineEdit()
        self.srt_file.setPlaceholderText("Trống = phụ đề tự tạo")
        self.srt_file.setToolTip("Sửa file .srt app đã xuất rồi chọn ở đây để dựng lại với phụ đề đã sửa. "
                                 "Giữ nguyên cài đặt dựng (cùng kịch bản/giọng, hoặc chế độ bỏ khoảng lặng) "
                                 "để mốc thời gian khớp. Chế độ cắt ngẫu nhiên mỗi lần cắt một khác.")
        pick = QPushButton("…")
        pick.setFixedWidth(32)
        pick.clicked.connect(self._pick_srt)
        clear = QPushButton("Bỏ")
        clear.clicked.connect(self.srt_file.clear)
        srt_row = QHBoxLayout()
        srt_row.addWidget(self.srt_file)
        srt_row.addWidget(pick)
        srt_row.addWidget(clear)
        f.addRow("Dùng file .srt đã sửa", srt_row)
        lay.addWidget(g)
        lay.addStretch()
        tabs.addTab(t, "Chữ && Phụ đề")

        # Voice
        t = QWidget()
        f = QFormLayout(t)
        self.voice_on = QCheckBox("Dùng giọng đọc")
        self.voice_source = QComboBox()
        self.voice_source.addItem("Giọng AI (Edge TTS cần mạng, hoặc giọng offline)", "tts")
        self.voice_source.addItem("File thu âm của bạn", "file")
        voice_file_row = QHBoxLayout()
        self.voice_file = QLineEdit()
        self.voice_file.setPlaceholderText("File giọng tự thu (mp3, m4a, wav)")
        pick_voice = QPushButton("…")
        pick_voice.setFixedWidth(32)
        pick_voice.clicked.connect(self._pick_voice_file)
        voice_file_row.addWidget(self.voice_file)
        voice_file_row.addWidget(pick_voice)
        self.voice_name = QComboBox()
        for key, label in VIETNAMESE_VOICES.items():
            self.voice_name.addItem(label, key)
        self.voice_rate = _ispin(-50, 100, 0)
        self.voice_rate.setSuffix(" %")
        self.voice_volume = _spin(0, 3, 1, 0.1)
        self.voice_pitch = _ispin(-100, 100, 0)
        self.voice_pitch.setSuffix(" Hz")
        self.voice_text = QPlainTextEdit()
        self.voice_text.setPlaceholderText("Lời thoại giới thiệu sản phẩm…")
        f.addRow(self.voice_on)
        f.addRow("Nguồn giọng", self.voice_source)
        f.addRow("File thu âm", voice_file_row)
        self.voice_preview = VoicePreviewButton(lambda: (
            self.voice_name.currentData(), f"{self.voice_rate.value():+d}%", f"{self.voice_pitch.value():+d}Hz",
            self.voice_text.toPlainText()))
        voice_row = QHBoxLayout()
        voice_row.addWidget(self.voice_name, 1)
        voice_row.addWidget(self.voice_preview)
        f.addRow("Giọng", voice_row)
        f.addRow("Tốc độ", self.voice_rate)
        f.addRow("Cao độ", self.voice_pitch)
        f.addRow("Âm lượng", self.voice_volume)
        f.addRow("Lời thoại", self.voice_text)
        f.addRow(QLabel("Với file thu âm, lời thoại chỉ dùng làm phụ đề (chia đều theo độ dài file)."))
        f.addRow(QLabel("Giọng \"offline\" chạy trên máy, không cần mạng. Lần đầu dùng, app tải mô hình về "
                        f"(Mai: {offline_tts.VAIS1000.size_mb} MB; Ngọc Lan, Minh Anh, Quang Huy, Thu Hà, Yến Nhi "
                        f"dùng chung một bộ {offline_tts.CSA5.size_mb} MB)."))
        self.voice_source.currentIndexChanged.connect(self._update_voice_source)
        tabs.addTab(t, "Voice")

        # Âm thanh
        t = QWidget()
        f = QFormLayout(t)
        self.keep_orig = QCheckBox("Giữ âm thanh gốc của video")
        self.orig_volume = _spin(0, 3, 0.3, 0.1)
        music_row = QHBoxLayout()
        self.music_path = QLineEdit()
        self.music_path.setPlaceholderText("Nhạc nền bạn có quyền sử dụng (mp3, m4a, wav)")
        pick = QPushButton("…")
        pick.setFixedWidth(32)
        pick.clicked.connect(self._pick_music)
        music_row.addWidget(self.music_path)
        music_row.addWidget(pick)
        self.music_volume = _spin(0, 3, 0.15, 0.05, 2)
        f.addRow(self.keep_orig)
        f.addRow("Âm lượng gốc", self.orig_volume)
        f.addRow("Nhạc nền", music_row)
        f.addRow("Âm lượng nhạc", self.music_volume)
        self.duck_music = QCheckBox("Tự hạ nhạc nền khi có lời đọc")
        f.addRow(self.duck_music)
        self.loudness = QCheckBox("Cân bằng âm lượng cả video")
        self.loudness.setToolTip("Chuẩn hoá độ to theo EBU R128 (2 lượt loudnorm của FFmpeg)")
        self.loudness_target = _spin(-30, -8, -14, 1, 0)
        self.loudness_target.setSuffix(" LUFS")
        f.addRow(self.loudness)
        f.addRow("Độ to mục tiêu", self.loudness_target)
        self.loudness.toggled.connect(self.loudness_target.setEnabled)
        self.sfx_ambience = QCheckBox("Tiếng nền theo cảnh (video hoạt hình)")
        self.sfx_ambience.setToolTip(
            "Nền vẽ sẵn tự có tiếng hợp cảnh: rừng có chim hót, bên ao có nước và ếch, biển có sóng, đêm có dế.\n"
            "Ghi [âm thanh: mưa] (hoặc rừng + mưa, không, tên file) trong cảnh để chọn tiếng khác.\n"
            "Âm thanh do app tự tạo bằng code, không lấy file của ai.")
        self.sfx_actions = QCheckBox("Tiếng động tác của nhân vật (nhảy, giật nảy, giận, buồn)")
        self.sfx_actions.setToolTip("Cần bật chuyển động nhân vật ở tab Hoạt hình")
        self.sfx_volume = _spin(0, 3, 1.0, 0.1, 1)
        self.sfx_volume.setToolTip("1 = mức app chọn sẵn (nhỏ hơn lời đọc nhiều); 0 = tắt")
        sfx_row = QHBoxLayout()
        sfx_row.addWidget(self.sfx_volume)
        self.sfx_pick = QComboBox()
        for key, label in sfx.AMBIENCES.items():
            self.sfx_pick.addItem(label, key)
        self.sfx_pick.addItem("Tiếng động tác", "hanh_dong")
        self.sfx_pick.setToolTip("Chọn một tiếng rồi bấm Nghe thử")
        sfx_row.addWidget(self.sfx_pick, 1)
        self.sfx_play = QPushButton("Nghe thử")
        self.sfx_play.clicked.connect(self._preview_sfx)
        sfx_row.addWidget(self.sfx_play)
        f.addRow(self.sfx_ambience)
        f.addRow(self.sfx_actions)
        f.addRow("Âm lượng tiếng cảnh", sfx_row)
        tabs.addTab(t, "Âm thanh")

        # Hoạt hình theo cảnh
        t = QWidget()
        f = QFormLayout(t)
        self.scene_script = QPlainTextEdit()
        self.scene_script.setPlaceholderText(
            "Mỗi cảnh một đoạn, cách nhau bởi một dòng trống.\n"
            "Dòng đầu có thể là [tên_ảnh.png] để chọn ảnh cho cảnh.\n\n"
            "[meo_ngu.png]\nNgày xửa ngày xưa, có một chú mèo lười.\n\n"
            "Một hôm, chú quyết định đi câu cá.")
        image_row = QHBoxLayout()
        self.scene_dir = QLineEdit()
        self.scene_dir.setPlaceholderText("Thư mục ảnh nhân vật/bối cảnh của bạn")
        pick = QPushButton("…")
        pick.setFixedWidth(32)
        pick.clicked.connect(self._pick_scene_dir)
        image_row.addWidget(self.scene_dir)
        image_row.addWidget(pick)
        self.scene_seconds = _spin(0.5, 60, 4)
        self.scene_pause = _spin(0, 5, 0.4, 0.1)
        self.scene_motion = QCheckBox("Ảnh chuyển động (zoom, lia)")
        self.scene_zoom = _spin(0, 0.5, 0.15, 0.05, 2)
        self.scene_fade = _spin(0, 2, 0.3, 0.1)
        char_row = QHBoxLayout()
        self.char_dir = QLineEdit()
        self.char_dir.setPlaceholderText("Một nhân vật (có body.png) hoặc thư mục chứa nhiều nhân vật để hội thoại")
        self.char_info = QLabel("")
        self.char_info.setWordWrap(True)
        self.char_dir.textChanged.connect(self._update_char_info)
        pick_char = QPushButton("…")
        pick_char.setFixedWidth(32)
        pick_char.clicked.connect(self._pick_char_dir)
        char_row.addWidget(self.char_dir)
        char_row.addWidget(pick_char)
        make_char = QPushButton("Tạo nhân vật…")
        make_char.clicked.connect(self._make_character)
        char_row.addWidget(make_char)
        self.char_side = QComboBox()
        for label, key in (("Bên phải", "right"), ("Giữa", "center"), ("Bên trái", "left")):
            self.char_side.addItem(label, key)
        self.char_height = _spin(0.1, 1, 0.55, 0.05, 2)
        self.char_motion = QCheckBox("Nhân vật thở nhẹ, nhún đầu khi nói")
        self.lipsync_mode = QComboBox()
        self.lipsync_mode.addItem("Tự động (Rhubarb nếu có)", "auto")
        self.lipsync_mode.addItem("Rhubarb Lip Sync", "rhubarb")
        self.lipsync_mode.addItem("Theo độ to giọng đọc", "loudness")
        self.camera = QComboBox()
        self.camera.addItem("Cố định (toàn cảnh)", "fixed")
        self.camera.addItem("Cận người nói + ô người nghe (hội thoại)", "closeup")
        scene_btns = QHBoxLayout()
        self.scene_preview_btn = QPushButton("Preview hoạt hình")
        self.scene_preview_btn.clicked.connect(self._preview_scenes)
        self.scene_export_btn = QPushButton("Xuất video hoạt hình")
        self.scene_export_btn.setObjectName("export")
        self.scene_export_btn.clicked.connect(self._export_scenes)
        scene_btns.addWidget(self.scene_preview_btn)
        scene_btns.addWidget(self.scene_export_btn)
        f.addRow("Kịch bản", self.scene_script)
        write_story = QPushButton("Viết kịch bản từ ý tưởng…")
        write_story.setToolTip("Gõ ý tưởng như “Hoàng tử ếch, 1 phút”, app viết sẵn lời thoại, hoá trang và nền")
        write_story.clicked.connect(self._write_story)
        f.addRow("", write_story)
        f.addRow("Thư mục ảnh", image_row)
        f.addRow("Giây/cảnh (khi tắt voice)", self.scene_seconds)
        f.addRow("Nghỉ sau lời đọc (s)", self.scene_pause)
        f.addRow(self.scene_motion)
        f.addRow("Mức zoom/lia", self.scene_zoom)
        f.addRow("Mờ chuyển cảnh (s)", self.scene_fade)
        f.addRow("Nhân vật nói", char_row)
        f.addRow(self.char_info)
        f.addRow("Vị trí nhân vật", self.char_side)
        f.addRow("Chiều cao nhân vật", self.char_height)
        f.addRow(self.char_motion)
        f.addRow("Khớp miệng", self.lipsync_mode)
        f.addRow("Máy quay", self.camera)
        self.auto_mood = QCheckBox("Tự đoán biểu cảm từ câu thoại (“Hả?!” → ngạc nhiên, “Hihi” → vui)")
        f.addRow(self.auto_mood)
        self.mascot = QLineEdit()
        self.mascot.setPlaceholderText("Tên nhân vật trong dàn (trống = nhân vật đầu tiên)")
        self.intro = QLineEdit()
        self.intro.setPlaceholderText("vd. Chào các bạn, mình là Mầm đây! (trống = không có)")
        self.outro = QLineEdit()
        self.outro.setPlaceholderText("vd. Nhớ bấm đăng ký kênh nhé! (trống = không có)")
        # Cùng ô "Khung hình" của tab Cắt ghép, đặt cả ở đây để làm hoạt hình không phải đi tìm
        self.scene_ratio = QComboBox()
        for i in range(self.ratio.count()):
            self.scene_ratio.addItem(self.ratio.itemText(i), self.ratio.itemData(i))
        self.scene_ratio.currentIndexChanged.connect(self.ratio.setCurrentIndex)
        self.ratio.currentIndexChanged.connect(self.scene_ratio.setCurrentIndex)
        f.addRow("Khung hình", self.scene_ratio)
        f.addRow("Linh vật chào", self.mascot)
        f.addRow("Câu chào mở đầu", self.intro)
        f.addRow("Câu chào kết thúc", self.outro)
        self.also_shorts = QCheckBox("Xuất thêm bản Shorts 9:16")
        f.addRow(self.also_shorts)
        self.thumb_on = QCheckBox("Tạo ảnh bìa YouTube (thumbnail)")
        self.thumb_text = QLineEdit()
        self.thumb_text.setPlaceholderText("Chữ trên ảnh bìa (trống = dùng tiêu đề)")
        f.addRow(self.thumb_on)
        f.addRow("Chữ ảnh bìa", self.thumb_text)
        f.addRow(QLabel("Giọng đọc, phụ đề, tiêu đề và nhạc nền lấy từ các tab khác.\n"
                        "Chỉ dùng ảnh bạn tự vẽ, tự tạo hoặc có quyền sử dụng."))
        f.addRow(scene_btns)
        tabs.addTab(t, "Hoạt hình")

        # Kênh: logo, đoạn mở đầu và kết thúc giống nhau ở mọi video
        t = QWidget()
        f = QFormLayout(t)

        def file_row(edit: QLineEdit, slot) -> QHBoxLayout:
            row = QHBoxLayout()
            pick = QPushButton("…")
            pick.setFixedWidth(32)
            pick.clicked.connect(slot)
            row.addWidget(edit)
            row.addWidget(pick)
            return row

        self.channel_name = QLineEdit()
        self.channel_name.setPlaceholderText("vd. Truyện Cổ Tích Slime")
        self.logo_path = QLineEdit()
        self.logo_path.setPlaceholderText("Logo kênh (PNG nền trong suốt là đẹp nhất)")
        self.watermark = QCheckBox("Logo nhỏ ở góc suốt video")
        self.logo_corner = QComboBox()
        for label, key in (("Trên trái", "top-left"), ("Trên phải", "top-right"),
                           ("Dưới trái", "bottom-left"), ("Dưới phải", "bottom-right")):
            self.logo_corner.addItem(label, key)
        self.logo_size = _spin(0.03, 0.6, 0.14, 0.01, 2)
        self.logo_size.setToolTip("Chiều rộng logo so với cạnh ngắn của khung hình")
        self.logo_opacity = _spin(0, 1, 0.85, 0.05, 2)
        self.logo_fade = QCheckBox("Logo góc hiện dần lúc đầu, mờ dần lúc cuối")
        self.logo_thumb = QCheckBox("Thêm logo vào ảnh bìa")
        self.intro_mode = QComboBox()
        self.outro_mode = QComboBox()
        for box, card in ((self.intro_mode, "Tự tạo: logo + tên kênh"),
                          (self.outro_mode, "Tự tạo: logo + tên kênh + nút đăng ký")):
            box.addItem("Không có", "none")
            box.addItem(card, "card")
            box.addItem("File video/ảnh của bạn", "file")
        self.intro_file = QLineEdit()
        self.intro_file.setPlaceholderText("Video hoặc ảnh mở đầu (khi chọn “File”)")
        self.outro_file = QLineEdit()
        self.outro_file.setPlaceholderText("Video hoặc ảnh kết thúc (khi chọn “File”)")
        self.intro_seconds = _spin(0.5, 30, 2.5, 0.5)
        self.outro_seconds = _spin(0.5, 30, 5, 0.5)
        self.outro_text = QLineEdit()
        self.button_text = QLineEdit()
        self.button_text.setPlaceholderText("vd. ĐĂNG KÝ, SUBSCRIBE (trống = không có nút)")
        self.card_color = ColorButton("#1B1B2F")
        self.chime = QCheckBox("Tiếng “ting” khi logo hiện ra")
        f.addRow("Tên kênh", self.channel_name)
        f.addRow("Logo", file_row(self.logo_path, self._pick_logo))
        f.addRow(self.watermark)
        f.addRow("Góc đặt logo", self.logo_corner)
        f.addRow("Cỡ logo", self.logo_size)
        f.addRow("Độ rõ logo", self.logo_opacity)
        f.addRow(self.logo_fade)
        f.addRow(self.logo_thumb)
        f.addRow("Mở đầu", self.intro_mode)
        f.addRow("File mở đầu", file_row(self.intro_file, lambda: self._pick_bumper(self.intro_file)))
        f.addRow("Giây mở đầu (tự tạo/ảnh)", self.intro_seconds)
        f.addRow("Kết thúc", self.outro_mode)
        f.addRow("File kết thúc", file_row(self.outro_file, lambda: self._pick_bumper(self.outro_file)))
        f.addRow("Giây kết thúc (tự tạo/ảnh)", self.outro_seconds)
        f.addRow("Lời nhắc màn kết", self.outro_text)
        f.addRow("Chữ trên nút", self.button_text)
        f.addRow("Màu nền màn tự tạo", self.card_color)
        f.addRow(self.chime)
        note = QLabel("Áp dụng cho cả video cắt ghép và hoạt hình. Lưu thành preset để mọi video\n"
                      "trên kênh giống nhau. Màn kết nên dài từ 5 giây nếu muốn gắn màn hình kết thúc YouTube.")
        note.setWordWrap(True)
        f.addRow(note)
        self.intro_mode.currentIndexChanged.connect(self._update_brand)
        self.outro_mode.currentIndexChanged.connect(self._update_brand)
        self.watermark.toggled.connect(self._update_brand)
        tabs.addTab(t, "Kênh")

        tabs.addTab(self._build_queue_tab(), "Hàng đợi")

        # Preset
        t = QWidget()
        f = QFormLayout(t)
        self.preset_name = QLineEdit()
        self.preset_name.setPlaceholderText("Tên preset…")
        save = QPushButton("Lưu cài đặt hiện tại")
        save.clicked.connect(self._save_preset)
        self.preset_combo = QComboBox()
        apply = QPushButton("Áp dụng")
        apply.clicked.connect(self._load_preset)
        delete = QPushButton("Xoá")
        delete.setObjectName("stop")
        delete.clicked.connect(self._delete_preset)
        row = QHBoxLayout()
        row.addWidget(self.preset_combo, 1)
        row.addWidget(apply)
        row.addWidget(delete)
        f.addRow("Tên", self.preset_name)
        f.addRow(save)
        f.addRow("Preset", row)
        f.addRow(QLabel(f"Lưu tại: {PRESET_DIR}"))
        tabs.addTab(t, "Preset")
        return tabs

    # ---------- đồng bộ cài đặt <-> giao diện ----------
    def collect_settings(self) -> RenderSettings:
        s = copy.deepcopy(self._base)
        s.cut.min_seg, s.cut.max_seg = self.min_seg.value(), self.max_seg.value()
        s.cut.target_duration = self.target.value()
        s.cut.shuffle_clips = self.shuffle_clips.isChecked()
        s.cut.shuffle_segments = self.shuffle_segments.isChecked()
        s.cut.remove_silence = self.remove_silence.isChecked()
        s.cut.silence_db = self.silence_db.value()
        s.cut.min_silence = self.min_silence.value()
        s.cut.silence_padding = self.silence_padding.value()
        s.cut.export_timeline = self.export_timeline.isChecked()
        s.output.width, s.output.height = map(int, self.ratio.currentData().split("x"))
        s.output.fit = self.fit.currentData()
        s.title.enabled = self.title_on.isChecked()
        s.title.text = self.title_text.text()
        s.title.font = self.title_font.text() or "Arial"
        s.title.font_size = self.title_size.value()
        s.title.color = self.title_color.color
        s.title.margin_v = self.title_margin.value()
        s.subtitle.enabled = self.sub_on.isChecked()
        s.subtitle.font = self.sub_font.text() or "Arial"
        s.subtitle.font_size = self.sub_size.value()
        s.subtitle.color = self.sub_color.color
        s.subtitle.margin_v = self.sub_margin.value()
        s.subtitle.max_words = self.sub_words.value()
        s.subtitle.highlight_word = self.sub_highlight.isChecked()
        s.subtitle.highlight_color = self.sub_highlight_color.color
        s.subtitle.box = self.sub_box.isChecked()
        s.subtitle.box_opacity = self.sub_box_opacity.value()
        s.subtitle.pop = self.sub_pop.isChecked()
        s.subtitle.export_srt = self.export_srt.isChecked()
        s.subtitle.transcribe = self.transcribe.isChecked()
        s.subtitle.whisper_model = self.whisper_model.currentData()
        s.subtitle.srt_file = self.srt_file.text().strip()
        s.voice.enabled = self.voice_on.isChecked()
        s.voice.source = self.voice_source.currentData()
        s.voice.file_path = self.voice_file.text().strip()
        s.voice.voice = self.voice_name.currentData()
        s.voice.rate = f"{self.voice_rate.value():+d}%"
        s.voice.pitch = f"{self.voice_pitch.value():+d}Hz"
        s.voice.volume = self.voice_volume.value()
        s.voice.text = self.voice_text.toPlainText()
        s.audio.keep_original = self.keep_orig.isChecked()
        s.audio.original_volume = self.orig_volume.value()
        s.audio.music_path = self.music_path.text().strip()
        s.audio.music_volume = self.music_volume.value()
        s.audio.duck_music = self.duck_music.isChecked()
        s.audio.loudness = self.loudness.isChecked()
        s.audio.loudness_target = self.loudness_target.value()
        s.audio.sfx_ambience = self.sfx_ambience.isChecked()
        s.audio.sfx_actions = self.sfx_actions.isChecked()
        s.audio.sfx_volume = self.sfx_volume.value()
        s.scene.script = self.scene_script.toPlainText()
        s.scene.image_dir = self.scene_dir.text().strip()
        s.scene.seconds_per_scene = self.scene_seconds.value()
        s.scene.pause = self.scene_pause.value()
        s.scene.motion = self.scene_motion.isChecked()
        s.scene.zoom = self.scene_zoom.value()
        s.scene.fade = self.scene_fade.value()
        s.scene.character_dir = self.char_dir.text().strip()
        s.scene.character_side = self.char_side.currentData()
        s.scene.character_height = self.char_height.value()
        s.scene.character_motion = self.char_motion.isChecked()
        s.scene.lipsync = self.lipsync_mode.currentData()
        s.scene.camera = self.camera.currentData()
        s.scene.auto_mood = self.auto_mood.isChecked()
        s.scene.mascot = self.mascot.text().strip()
        s.scene.intro = self.intro.text().strip()
        s.scene.outro = self.outro.text().strip()
        s.scene.also_shorts = self.also_shorts.isChecked()
        s.scene.thumbnail = self.thumb_on.isChecked()
        s.scene.thumbnail_text = self.thumb_text.text()
        b = s.brand
        b.channel_name = self.channel_name.text().strip()
        b.logo = self.logo_path.text().strip()
        b.watermark = self.watermark.isChecked()
        b.logo_corner = self.logo_corner.currentData()
        b.logo_size = self.logo_size.value()
        b.logo_opacity = self.logo_opacity.value()
        b.logo_fade = self.logo_fade.isChecked()
        b.logo_on_thumbnail = self.logo_thumb.isChecked()
        b.intro = self.intro_mode.currentData()
        b.intro_file = self.intro_file.text().strip()
        b.intro_seconds = self.intro_seconds.value()
        b.outro = self.outro_mode.currentData()
        b.outro_file = self.outro_file.text().strip()
        b.outro_seconds = self.outro_seconds.value()
        b.outro_text = self.outro_text.text().strip()
        b.button_text = self.button_text.text().strip()
        b.card_color = self.card_color.color
        b.chime = self.chime.isChecked()
        return s

    def apply_settings(self, s: RenderSettings) -> None:
        self._base = copy.deepcopy(s)
        self.min_seg.setValue(s.cut.min_seg)
        self.max_seg.setValue(s.cut.max_seg)
        self.target.setValue(s.cut.target_duration)
        self.shuffle_clips.setChecked(s.cut.shuffle_clips)
        self.shuffle_segments.setChecked(s.cut.shuffle_segments)
        self.remove_silence.setChecked(s.cut.remove_silence)
        self.silence_db.setValue(s.cut.silence_db)
        self.min_silence.setValue(s.cut.min_silence)
        self.silence_padding.setValue(s.cut.silence_padding)
        self.export_timeline.setChecked(s.cut.export_timeline)
        self._update_cut_mode()
        i = self.ratio.findData(f"{s.output.width}x{s.output.height}")
        self.ratio.setCurrentIndex(max(i, 0))
        self.fit.setCurrentIndex(max(self.fit.findData(s.output.fit), 0))
        self.title_on.setChecked(s.title.enabled)
        self.title_text.setText(s.title.text)
        self.title_font.setText(s.title.font)
        self.title_size.setValue(s.title.font_size)
        self.title_color.set_color(s.title.color)
        self.title_margin.setValue(s.title.margin_v)
        self.sub_on.setChecked(s.subtitle.enabled)
        self.sub_font.setText(s.subtitle.font)
        self.sub_size.setValue(s.subtitle.font_size)
        self.sub_color.set_color(s.subtitle.color)
        self.sub_margin.setValue(s.subtitle.margin_v)
        self.sub_words.setValue(s.subtitle.max_words)
        self.sub_highlight.setChecked(s.subtitle.highlight_word)
        self.sub_highlight_color.set_color(s.subtitle.highlight_color)
        self.sub_highlight_color.setEnabled(s.subtitle.highlight_word)
        self.sub_box.setChecked(s.subtitle.box)
        self.sub_box_opacity.setValue(s.subtitle.box_opacity)
        self.sub_box_opacity.setEnabled(s.subtitle.box)
        self.sub_pop.setChecked(s.subtitle.pop)
        self.export_srt.setChecked(s.subtitle.export_srt)
        self.transcribe.setChecked(s.subtitle.transcribe)
        self.whisper_model.setCurrentIndex(max(self.whisper_model.findData(s.subtitle.whisper_model), 0))
        self.whisper_model.setEnabled(s.subtitle.transcribe)
        self.srt_file.setText(s.subtitle.srt_file)
        self.voice_on.setChecked(s.voice.enabled)
        self.voice_source.setCurrentIndex(max(self.voice_source.findData(s.voice.source), 0))
        self.voice_file.setText(s.voice.file_path)
        self._update_voice_source()
        self.voice_name.setCurrentIndex(max(self.voice_name.findData(s.voice.voice), 0))
        try:
            self.voice_rate.setValue(int(s.voice.rate.rstrip("%")))
        except ValueError:
            self.voice_rate.setValue(0)
        self.voice_volume.setValue(s.voice.volume)
        try:
            self.voice_pitch.setValue(int(s.voice.pitch.removesuffix("Hz")))
        except ValueError:
            self.voice_pitch.setValue(0)
        self.voice_text.setPlainText(s.voice.text)
        self.keep_orig.setChecked(s.audio.keep_original)
        self.orig_volume.setValue(s.audio.original_volume)
        self.music_path.setText(s.audio.music_path)
        self.music_volume.setValue(s.audio.music_volume)
        self.duck_music.setChecked(s.audio.duck_music)
        self.loudness.setChecked(s.audio.loudness)
        self.loudness_target.setValue(s.audio.loudness_target)
        self.loudness_target.setEnabled(s.audio.loudness)
        self.sfx_ambience.setChecked(s.audio.sfx_ambience)
        self.sfx_actions.setChecked(s.audio.sfx_actions)
        self.sfx_volume.setValue(s.audio.sfx_volume)
        self.scene_script.setPlainText(s.scene.script)
        self.scene_dir.setText(s.scene.image_dir)
        self.scene_seconds.setValue(s.scene.seconds_per_scene)
        self.scene_pause.setValue(s.scene.pause)
        self.scene_motion.setChecked(s.scene.motion)
        self.scene_zoom.setValue(s.scene.zoom)
        self.scene_fade.setValue(s.scene.fade)
        self.char_dir.setText(s.scene.character_dir)
        self.char_side.setCurrentIndex(max(self.char_side.findData(s.scene.character_side), 0))
        self.char_height.setValue(s.scene.character_height)
        self.char_motion.setChecked(s.scene.character_motion)
        self.lipsync_mode.setCurrentIndex(max(self.lipsync_mode.findData(s.scene.lipsync), 0))
        self.camera.setCurrentIndex(max(self.camera.findData(s.scene.camera), 0))
        self.auto_mood.setChecked(s.scene.auto_mood)
        self.mascot.setText(s.scene.mascot)
        self.intro.setText(s.scene.intro)
        self.outro.setText(s.scene.outro)
        self.also_shorts.setChecked(s.scene.also_shorts)
        self.thumb_on.setChecked(s.scene.thumbnail)
        self.thumb_text.setText(s.scene.thumbnail_text)
        b = s.brand
        self.channel_name.setText(b.channel_name)
        self.logo_path.setText(b.logo)
        self.watermark.setChecked(b.watermark)
        self.logo_corner.setCurrentIndex(max(self.logo_corner.findData(b.logo_corner), 0))
        self.logo_size.setValue(b.logo_size)
        self.logo_opacity.setValue(b.logo_opacity)
        self.logo_fade.setChecked(b.logo_fade)
        self.logo_thumb.setChecked(b.logo_on_thumbnail)
        self.intro_mode.setCurrentIndex(max(self.intro_mode.findData(b.intro), 0))
        self.intro_file.setText(b.intro_file)
        self.intro_seconds.setValue(b.intro_seconds)
        self.outro_mode.setCurrentIndex(max(self.outro_mode.findData(b.outro), 0))
        self.outro_file.setText(b.outro_file)
        self.outro_seconds.setValue(b.outro_seconds)
        self.outro_text.setText(b.outro_text)
        self.button_text.setText(b.button_text)
        self.card_color.set_color(b.card_color)
        self.chime.setChecked(b.chime)
        self._update_brand()

    # ---------- hành động ----------
    def clips(self) -> list[str]:
        return [self.clip_list.item(i).text() for i in range(self.clip_list.count())]

    def _add_paths(self, paths):
        existing = set(self.clips())
        for p in paths:
            if str(p) not in existing:
                self.clip_list.addItem(str(p))

    def _add_files(self):
        exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXTS))
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn video", "", f"Video ({exts})")
        self._add_paths(files)

    def _add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục video")
        if d:
            self._add_paths(find_videos(d))

    def _update_ratio(self, *_):
        """Đổi khung hình: lề tiêu đề và phụ đề mặc định (tính cho khung dọc 1920 px) đổi theo, để
        ở khung ngang phụ đề nằm sát đáy thay vì lơ lửng giữa hình, đè lên mặt nhân vật. Lề người
        dùng đã tự chỉnh thì giữ nguyên."""
        old, new = self._ratio_key, self.ratio.currentData()
        self._ratio_key = new
        if old == new or old not in RATIO_MARGINS or new not in RATIO_MARGINS:
            return
        if (self.title_margin.value(), self.sub_margin.value()) == RATIO_MARGINS[old]:
            title, sub = RATIO_MARGINS[new]
            self.title_margin.setValue(title)
            self.sub_margin.setValue(sub)

    def _update_cut_mode(self, *_):
        """Bỏ khoảng lặng thay cho cắt ngẫu nhiên: ẩn bớt ô không còn tác dụng."""
        on = self.remove_silence.isChecked()
        for w in (self.min_seg, self.max_seg, self.target, self.shuffle_clips, self.shuffle_segments):
            w.setEnabled(not on)
        for w in (self.silence_db, self.min_silence, self.silence_padding):
            w.setEnabled(on)

    def _pick_out_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn nơi lưu", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    def _pick_srt(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn file phụ đề đã sửa", self.out_dir.text(), "Phụ đề (*.srt)")
        if f:
            self.srt_file.setText(f)

    def _pick_logo(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn logo kênh", "", "Ảnh (*.png *.jpg *.jpeg *.webp)")
        if f:
            self.logo_path.setText(f)

    def _pick_bumper(self, edit: QLineEdit):
        exts = " ".join(f"*{e}" for e in sorted(VIDEO_EXTS | {".png", ".jpg", ".jpeg", ".webp"}))
        f, _ = QFileDialog.getOpenFileName(self, "Chọn video hoặc ảnh", "", f"Video/ảnh ({exts})")
        if f:
            edit.setText(f)

    def _update_brand(self, *_):
        """Chỉ bật các ô có tác dụng với lựa chọn mở đầu/kết thúc hiện tại."""
        intro, outro = self.intro_mode.currentData(), self.outro_mode.currentData()
        self.intro_file.setEnabled(intro == "file")
        self.outro_file.setEnabled(outro == "file")
        self.intro_seconds.setEnabled(intro != "none")
        self.outro_seconds.setEnabled(outro != "none")
        self.outro_text.setEnabled(outro == "card")
        self.button_text.setEnabled(outro == "card")
        self.card_color.setEnabled("card" in (intro, outro))
        self.chime.setEnabled("card" in (intro, outro))
        for w in (self.logo_corner, self.logo_size, self.logo_opacity, self.logo_fade):
            w.setEnabled(self.watermark.isChecked())

    def _preview_sfx(self):
        """Nghe thử tiếng đang chọn: tạo vài giây (dưới một giây là xong) rồi mở bằng trình phát của máy."""
        key = self.sfx_pick.currentData()
        folder = Path(tempfile.gettempdir()) / "vstudio_nghe_thu_am_thanh"
        folder.mkdir(parents=True, exist_ok=True)
        self._sfx_count = getattr(self, "_sfx_count", 0) + 1  # tên mới mỗi lần: trình phát có thể giữ file cũ
        out = folder / f"{key}_{self._sfx_count}.wav"
        try:
            sfx.preview(key, out, volume=self.sfx_volume.value())
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "Không nghe thử được", str(e))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

    def _pick_music(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn nhạc nền", "", "Audio (*.mp3 *.m4a *.wav *.aac *.ogg)")
        if f:
            self.music_path.setText(f)

    def _update_char_info(self):
        from ..lipsync import load_cast

        d = Path(self.char_dir.text().strip())
        if not self.char_dir.text().strip() or not d.is_dir():
            self.char_info.setText("")
        elif (d / "body.png").is_file():
            self.char_info.setText("Một nhân vật đọc toàn bộ lời.")
        else:
            try:
                names = [m.name for m in load_cast(d).values()]
            except (OSError, ValueError) as e:
                names, err = [], str(e)
            else:
                err = ""
            self.char_info.setText(
                f"Dàn nhân vật: {', '.join(names)}. Viết \"{names[0]}: lời thoại\" trong kịch bản." if names
                else err or "Không thấy nhân vật nào (mỗi nhân vật là một thư mục con có body.png).")

    def _write_story(self):
        from .story_dialog import StoryDialog

        dlg = StoryDialog(self, offline=offline_tts.is_offline(self.collect_settings().voice.voice))
        if not dlg.exec() or not dlg.script().strip():
            return
        if self.scene_script.toPlainText().strip() and QMessageBox.question(
                self, "Thay kịch bản", "Thay kịch bản đang có bằng kịch bản vừa viết?") != QMessageBox.Yes:
            return
        self.scene_script.setPlainText(dlg.script())
        if dlg.title() and not self.thumb_text.text().strip() and not self.title_text.text().strip():
            # không có thì ảnh bìa lấy câu đầu kịch bản ("Ngày xửa ngày xưa, ở bên ao...") làm chữ
            self.thumb_text.setText(dlg.title())

    def _make_character(self):
        from .character_dialog import CharacterDialog

        d = Path(self.char_dir.text().strip())
        cast = str(d) if self.char_dir.text().strip() and d.is_dir() and not (d / "body.png").is_file() else ""
        dlg = CharacterDialog(cast, self)
        if dlg.exec() and dlg.saved is not None:
            self.char_dir.setText(str(dlg.saved.parent))
            self._update_char_info()

    def _pick_char_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục nhân vật", self.char_dir.text())
        if d:
            self.char_dir.setText(d)

    def _pick_scene_dir(self):
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục ảnh", self.scene_dir.text())
        if d:
            self.scene_dir.setText(d)

    def _pick_voice_file(self):
        f, _ = QFileDialog.getOpenFileName(self, "Chọn file thu âm", "", "Audio (*.mp3 *.m4a *.wav *.aac *.ogg)")
        if f:
            self.voice_file.setText(f)

    def _update_voice_source(self):
        tts = self.voice_source.currentData() == "tts"
        self.voice_name.setEnabled(tts)
        self.voice_rate.setEnabled(tts)
        self.voice_preview.setEnabled(tts)
        self.voice_file.setEnabled(not tts)

    def _open_out_dir(self):
        from PySide6.QtGui import QDesktopServices

        Path(self.out_dir.text()).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.out_dir.text()))

    def _refresh_presets(self):
        self.preset_combo.clear()
        self.preset_combo.addItems(self.presets.names())

    def _save_preset(self):
        name = self.preset_name.text().strip()
        try:
            stored = self.presets.stored_name(name)
            if self.presets.exists(name) and QMessageBox.question(
                    self, "Preset", f"Đã có preset “{stored}”. Ghi đè?") != QMessageBox.StandardButton.Yes:
                return
            self.presets.save(name, self.collect_settings())
        except ValueError as e:
            QMessageBox.warning(self, "Preset", str(e))
            return
        self._refresh_presets()
        self.preset_combo.setCurrentText(stored)
        self.status.setText(f"Đã lưu preset “{stored}”")

    def _load_preset(self):
        name = self.preset_combo.currentText()
        if name:
            try:
                settings = self.presets.load(name)
            except (OSError, ValueError, TypeError) as e:  # file preset hỏng / sửa tay sai
                QMessageBox.warning(self, "Preset", f"Không mở được preset “{name}”: {e}")
                return
            moved = fix_portrait_margins(settings)
            self.apply_settings(settings)
            self.status.setText(f"Đã áp dụng preset “{name}”" + (
                " (lề tiêu đề/phụ đề đổi sang mặc định của khung hình này, bấm Lưu preset để giữ)" if moved else ""))

    def _delete_preset(self):
        name = self.preset_combo.currentText()
        if name and QMessageBox.question(self, "Xoá preset", f"Xoá preset “{name}”?") == QMessageBox.Yes:
            self.presets.delete(name)
            self._refresh_presets()

    def _toggle_play(self):
        if self.player is None:
            return
        from PySide6.QtMultimedia import QMediaPlayer

        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def _start(self, fn, on_done, need_clips: bool = True):
        if need_clips and not self.clips():
            QMessageBox.information(self, "Thiếu video", "Hãy chọn ít nhất một video nguồn.")
            return
        self.cancel.clear()
        self.thread = QThread()
        self.worker = Worker(fn, self.cancel)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(lambda f, m: (self.progress.setValue(int(f * 1000)), self.status.setText(m)))
        self.worker.finished.connect(on_done)
        self.worker.failed.connect(lambda m: self.status.setText(f"Lỗi: {m}" if m != "Đã dừng." else m))
        for sig in (self.worker.finished, self.worker.failed):
            sig.connect(self.thread.quit)
            sig.connect(lambda *_: self._busy(False))
        self.thread.finished.connect(self.thread.deleteLater)
        self._busy(True)
        self.thread.start()

    def _busy(self, busy: bool):
        for b in (self.export_btn, self.preview_btn, self.scene_export_btn, self.scene_preview_btn,
                  self.queue_run_btn):
            b.setEnabled(not busy)
        self.stop_btn.setEnabled(busy)

    def _export(self):
        clips, s = self.clips(), self.collect_settings()
        out_dir, count = self.out_dir.text(), self.count.value()
        base = self.base_name.text().strip() or "video"

        def job(progress, cancel):
            return render_batch(clips, s, out_dir, count, base, progress=progress, cancel=cancel)

        self._start(job, lambda paths: self.status.setText(f"Đã xuất {len(paths)} video vào {out_dir}"))

    def _preview_settings(self) -> RenderSettings:
        """Cài đặt hiện tại thu nhỏ còn cạnh dài ~720 px để dựng preview nhanh."""
        s = self.collect_settings()
        scale = 360 / max(s.output.width, s.output.height) * 2
        s.output.width = int(s.output.width * scale) // 2 * 2
        s.output.height = int(s.output.height * scale) // 2 * 2
        s.output.preset = "ultrafast"
        for st in (s.title, s.subtitle):
            st.font_size = max(8, int(st.font_size * scale))
            st.margin_v = int(st.margin_v * scale)
            st.outline = max(1, int(st.outline * scale))
        return s

    def _play_preview(self, paths):
        self.status.setText(f"Preview: {paths[0]}")
        if self.player is not None:
            self.player.setSource(QUrl.fromLocalFile(str(paths[0])))
            self.player.play()

    def _preview(self):
        clips, s = self.clips(), self._preview_settings()
        out = self._next_preview("preview")

        def job(progress, cancel):
            return [render_one(clips, s, out, seed=1, progress=progress, cancel=cancel)]

        self._start(job, self._play_preview)

    def _script_ok(self, s: RenderSettings) -> bool:
        """Báo ngay lỗi chắc chắn làm hỏng lần dựng (thiếu ảnh, linh vật không có trong dàn...), rồi
        hỏi lại khi kịch bản có dòng "Tên: lời" mà tên không khớp nhân vật nào."""
        try:
            preflight(s)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "Chưa dựng được", str(e))
            return False
        warnings = check_script(s)
        if not warnings:
            return True
        more = f"\n… và {len(warnings) - 8} dòng khác." if len(warnings) > 8 else ""
        answer = QMessageBox.question(
            self, "Kiểm tra kịch bản",
            "Kiểm tra lại kịch bản:\n\n" + "\n".join(warnings[:8]) + more + "\n\nVẫn tiếp tục dựng?")
        return answer == QMessageBox.StandardButton.Yes

    def _next_preview(self, kind: str) -> Path:
        """Tên file preview mới mỗi lần: file cũ có thể vẫn đang mở trong trình phát (Windows không
        cho ghi đè file đang mở). id(settings) từng dùng ở đây có thể lặp lại sau khi bị thu hồi."""
        self._preview_n = getattr(self, "_preview_n", 0) + 1
        for old in self.preview_dir.glob("*.mp4"):  # dọn bản cũ không còn mở
            if self.player is None or old != Path(self.player.source().toLocalFile()):
                try:
                    old.unlink()
                except OSError:
                    pass
        return self.preview_dir / f"{kind}_{self._preview_n:04d}.mp4"

    def _preview_scenes(self):
        s = self._preview_settings()
        if not self._script_ok(s):
            return
        out = self._next_preview("scenes")

        def job(progress, cancel):
            return [render_scenes(s, out, progress=progress, cancel=cancel)]

        self._start(job, self._play_preview, need_clips=False)

    def _export_scenes(self):
        s = self.collect_settings()
        if not self._script_ok(s):
            return
        base = self.base_name.text().strip() or "video"
        jobs = render_queue.scene_outputs(s, self.out_dir.text(), base)  # không ghi đè file đã có

        def job(progress, cancel):
            done = []
            for k, (settings, path) in enumerate(jobs):
                def sub(f, m, k=k):
                    progress((k + f) / len(jobs), f"[{k + 1}/{len(jobs)}] {m}")
                done.append(render_scenes(settings, path, progress=sub, cancel=cancel))
            return done

        self._start(job, lambda paths: self.status.setText("Đã xuất " + ", ".join(str(p) for p in paths)),
                    need_clips=False)

    # ---------- hàng đợi dựng ----------
    def _build_queue_tab(self) -> QWidget:
        t = QWidget()
        lay = QVBoxLayout(t)
        info = QLabel("Xếp nhiều video rồi dựng lần lượt, ví dụ để chạy qua đêm. Mỗi việc giữ nguyên cài đặt "
                      "lúc thêm (kịch bản, giọng, kênh, thư mục và tên file). Việc lỗi được ghi lại và hàng "
                      "đợi chạy tiếp việc sau. Hàng đợi tự lưu, tắt app mở lại vẫn còn.")
        info.setWordWrap(True)
        lay.addWidget(info)
        row = QHBoxLayout()
        add_scene = QPushButton("+ Thêm video hoạt hình")
        add_scene.setToolTip("Thêm kịch bản và cài đặt đang có trên các tab vào cuối hàng đợi")
        add_scene.clicked.connect(lambda: self._queue_add("scenes"))
        add_cut = QPushButton("+ Thêm video cắt ghép")
        add_cut.setToolTip("Thêm danh sách video nguồn, số video và cài đặt hiện tại vào cuối hàng đợi")
        add_cut.clicked.connect(lambda: self._queue_add("cut"))
        row.addWidget(add_scene)
        row.addWidget(add_cut)
        lay.addLayout(row)
        self.queue_list = QListWidget()
        self.queue_list.setWordWrap(True)
        self.queue_list.itemDoubleClicked.connect(lambda *_: self._queue_load())
        lay.addWidget(self.queue_list, 1)
        row = QHBoxLayout()
        buttons = (("Lên", lambda: self._queue_move(-1), "Dựng sớm hơn"),
                   ("Xuống", lambda: self._queue_move(1), "Dựng muộn hơn"),
                   ("Dựng lại", self._queue_retry, "Đưa việc lỗi hoặc đã xong về hàng chờ"),
                   ("Mở cài đặt", self._queue_load,
                    "Đưa cài đặt của việc này lên các tab để xem hoặc sửa (rồi thêm lại thành việc mới)"))
        for text, slot, tip in buttons:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            row.addWidget(b)
        remove = QPushButton("Xoá")
        remove.setObjectName("stop")
        remove.clicked.connect(self._queue_remove)
        row.addWidget(remove)
        lay.addLayout(row)
        row = QHBoxLayout()
        self.queue_run_btn = QPushButton("▶  Chạy hàng đợi")
        self.queue_run_btn.setObjectName("export")
        self.queue_run_btn.clicked.connect(self._queue_run)
        clear = QPushButton("Xoá việc đã xong/lỗi")
        clear.clicked.connect(self._queue_clear)
        row.addWidget(self.queue_run_btn, 1)
        row.addWidget(clear)
        lay.addLayout(row)
        self.queue_info = QLabel()
        self.queue_info.setWordWrap(True)
        lay.addWidget(self.queue_info)
        return t

    def _refresh_queue(self, *_):
        jobs = self.queue.snapshot()
        current = self._queue_selected()
        ids = [self.queue_list.item(i).data(Qt.UserRole) for i in range(self.queue_list.count())]
        if ids != [j.id for j in jobs]:  # đổi số việc hoặc thứ tự: vẽ lại, giữ việc đang chọn
            self.queue_list.clear()
            for job in jobs:
                self.queue_list.addItem("")
                self.queue_list.item(self.queue_list.count() - 1).setData(Qt.UserRole, job.id)
            for i, job in enumerate(jobs):
                if job.id == current:
                    self.queue_list.setCurrentRow(i)
        for i, job in enumerate(jobs):  # chỉ đổi trạng thái thì sửa chữ tại chỗ, không mất việc đang chọn
            item = self.queue_list.item(i)
            item.setText(job.describe())
            item.setToolTip("\n".join(job.outputs) or job.message)
        counts = {st: sum(j.status == st for j in jobs) for st in render_queue.STATUSES}
        self.queue_info.setText(f"{len(jobs)} việc: {counts['pending']} chờ, {counts['running']} đang dựng, "
                                f"{counts['done']} xong, {counts['failed']} lỗi. Lưu tại: {QUEUE_FILE}")

    def _queue_selected(self) -> str | None:
        item = self.queue_list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _queue_add(self, kind: str):
        s = self.collect_settings()
        clips: list[str] = []
        if kind == "cut":
            clips = self.clips()
            if not clips:
                QMessageBox.information(self, "Thiếu video", "Hãy chọn ít nhất một video nguồn.")
                return
        else:
            if not s.scene.script.strip():
                QMessageBox.information(self, "Thiếu kịch bản", "Hãy viết kịch bản ở tab Hoạt hình trước.")
                return
            if not self._script_ok(s):
                return
        job = self.queue.add(kind, s, self.out_dir.text(), self.base_name.text(), clips=clips,
                             count=self.count.value())
        self._refresh_queue()
        self.status.setText(f"Đã thêm “{job.label}” vào hàng đợi ({self.queue.pending_count()} video chờ)")

    def _queue_move(self, step: int):
        job_id = self._queue_selected()
        if job_id and self.queue.move(job_id, step):
            self._refresh_queue()

    def _queue_retry(self):
        job_id = self._queue_selected()
        if job_id and self.queue.retry(job_id):
            self._refresh_queue()

    def _queue_remove(self):
        job_id = self._queue_selected()
        if not job_id:
            return
        if not self.queue.remove(job_id):
            QMessageBox.information(self, "Hàng đợi", "Việc này đang dựng. Bấm Dừng trước rồi xoá.")
            return
        self._refresh_queue()

    def _queue_clear(self):
        self.queue.clear_finished()
        self._refresh_queue()

    def _queue_load(self):
        job_id = self._queue_selected()
        job = next((j for j in self.queue.snapshot() if j.id == job_id), None)
        if job is None:
            return
        try:
            self.apply_settings(job.render_settings())
        except (ValueError, TypeError) as e:
            QMessageBox.warning(self, "Hàng đợi", f"Không mở được cài đặt của việc này: {e}")
            return
        self.out_dir.setText(job.out_dir)
        self.base_name.setText(job.base_name)
        if job.kind == "cut":
            self.clip_list.clear()
            self.clip_list.addItems(job.clips)
            self.count.setValue(job.count)
        self.status.setText(f"Đã mở cài đặt của “{job.label}”")

    def _queue_run(self):
        if not self.queue.pending_count():
            QMessageBox.information(self, "Hàng đợi", "Không có video nào đang chờ dựng.")
            return
        queue = self.queue

        def job(progress, cancel):
            return list(queue.run(progress, cancel))

        def done(result):
            ok, failed = result
            self._refresh_queue()
            self.status.setText(f"Hàng đợi xong: {ok} video dựng xong, {failed} lỗi"
                                + (" (xem lỗi trong tab Hàng đợi)" if failed else ""))

        self._start(job, done, need_clips=False)
        self.worker.progress.connect(self._refresh_queue)
        self.worker.failed.connect(self._refresh_queue)

    def closeEvent(self, event):
        self.cancel.set()
        # Chờ luồng dựng dừng hẳn (ffmpeg bị kill) để tránh lỗi "QThread destroyed while running".
        busy = False
        try:
            if self.thread is not None and self.thread.isRunning():
                # quit() gọi thẳng: tín hiệu finished->quit xếp hàng ở luồng chính đang bị chặn.
                self.thread.quit()
                busy = not self.thread.wait(self.close_wait_ms)
        except RuntimeError:  # QThread đã bị deleteLater
            pass
        if busy:
            # Việc đang chạy chưa dừng ngay được (đang gọi Edge TTS, tải mô hình Whisper...). Huỷ QThread
            # khi nó còn chạy làm app sập, nên ẩn cửa sổ và đóng hẳn khi luồng kết thúc.
            self.hide()
            self.thread.finished.connect(self.close)
            event.ignore()
            return
        if self.player is not None:
            self.player.stop()
            self.player.setSource(QUrl())
        shutil.rmtree(self.preview_dir, ignore_errors=True)
        super().closeEvent(event)


def main():
    import sys

    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())
