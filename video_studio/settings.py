"""Cài đặt dựng video. Mọi thứ ở đây serialize được sang JSON để lưu preset."""

from __future__ import annotations

import json
import math
import re
from dataclasses import asdict, dataclass, field, fields, is_dataclass
from pathlib import Path
from typing import Any


@dataclass
class CutSettings:
    min_seg: float = 3.0
    max_seg: float = 6.0
    target_duration: float = 30.0  # bị ghi đè bởi độ dài voice nếu có voice
    shuffle_clips: bool = True
    shuffle_segments: bool = True
    # Bỏ khoảng lặng (footage có người nói): giữ phần có tiếng theo đúng thứ tự, bỏ qua các ô trên
    remove_silence: bool = False
    silence_db: float = -35.0  # dưới mức này coi là im lặng
    min_silence: float = 0.5  # chỉ cắt khoảng lặng dài hơn, giây
    silence_padding: float = 0.15  # giữ lại trước/sau mỗi câu, giây
    export_timeline: bool = False  # ghi thêm <tên>_timeline.xml để dựng tiếp trong Premiere/DaVinci


@dataclass
class OutputSettings:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    fit: str = "crop"  # "crop" (lấp đầy khung) hoặc "pad" (giữ nguyên, thêm viền đen)
    crf: int = 20
    preset: str = "veryfast"


@dataclass
class TitleSettings:
    enabled: bool = True
    text: str = ""
    font: str = "Arial"
    font_size: int = 72
    color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline: int = 4
    margin_v: int = 220  # khoảng cách từ mép trên, px


@dataclass
class SubtitleSettings:
    enabled: bool = True
    font: str = "Arial"
    font_size: int = 64
    color: str = "#FFFF00"
    outline_color: str = "#000000"
    outline: int = 4
    margin_v: int = 300  # khoảng cách từ mép dưới, px
    max_words: int = 6  # số chữ tối đa mỗi dòng phụ đề
    # Tô màu từ đang đọc (kiểu phụ đề Shorts); cần mốc từng từ (giọng đọc AI hoặc Whisper)
    highlight_word: bool = False
    highlight_color: str = "#33FF66"
    # Nền mờ sau chữ: phụ đề đọc rõ cả khi đè lên nhân vật (khung dọc) hay cảnh nhiều màu
    box: bool = False
    box_opacity: int = 60  # độ đậm của nền, 0..100 (%)
    pop: bool = False  # mỗi dòng phụ đề mới bật ra (phóng nhanh từ nhỏ lên)
    export_srt: bool = True  # ghi thêm file .srt cạnh video (tải lên YouTube làm phụ đề)
    # Tự chép lời bằng Whisper (chạy trên máy) cho giọng tự thu hoặc tiếng nói trong footage
    transcribe: bool = False
    whisper_model: str = "small"  # tiny, base, small, medium
    srt_file: str = ""  # file .srt đã sửa: dùng thay cho phụ đề tự tạo (cùng cài đặt dựng thì mốc mới khớp)


@dataclass
class VoiceSettings:
    enabled: bool = False
    source: str = "tts"  # "tts" (Edge TTS) hoặc "file" (file thu âm của bạn)
    file_path: str = ""  # dùng khi source == "file"
    text: str = ""  # lời thoại; với "file" chỉ dùng để làm phụ đề (chia đều theo thời gian)
    voice: str = "vi-VN-HoaiMyNeural"
    rate: str = "+0%"
    pitch: str = "+0Hz"
    volume: float = 1.0


@dataclass
class AudioSettings:
    keep_original: bool = True
    original_volume: float = 0.3
    music_path: str = ""
    music_volume: float = 0.15
    duck_music: bool = True  # tự hạ nhạc nền khi có lời đọc
    loudness: bool = True  # chuẩn hoá độ to cả video (EBU R128, 2 lượt loudnorm)
    loudness_target: float = -14.0  # LUFS; mức hay dùng cho video đăng mạng
    # Âm thanh theo cảnh (video hoạt hình, xem sfx.py): app tự tạo, không cần giấy phép
    sfx_ambience: bool = True  # tiếng nền theo bối cảnh: chim hót, nước, sóng, dế...
    sfx_actions: bool = True  # tiếng động tác: nhảy, giật nảy, rung người, chùng xuống
    sfx_volume: float = 1.0  # âm lượng tiếng nền và tiếng động tác (1 = mức app chọn sẵn)


@dataclass
class SceneSettings:
    """Chế độ hoạt hình theo cảnh: mỗi đoạn kịch bản là một cảnh với một ảnh."""
    script: str = ""
    image_dir: str = ""  # thư mục ảnh; đoạn không ghi [ảnh] sẽ lấy ảnh tiếp theo trong thư mục
    seconds_per_scene: float = 4.0  # độ dài mỗi cảnh khi không bật voice
    pause: float = 0.4  # nghỉ sau lời đọc của mỗi cảnh, giây
    motion: bool = True  # zoom/lia ảnh (hiệu ứng Ken Burns)
    zoom: float = 0.15  # mức zoom/lia, 0.15 = 15%
    fade: float = 0.3  # mờ dần đầu/cuối mỗi cảnh, giây
    character_dir: str = ""  # thư mục nhân vật nói khớp miệng (xem lipsync.py); trống = không dùng
    character_side: str = "right"  # "left", "center" hoặc "right"
    character_height: float = 0.55  # chiều cao nhân vật so với khung hình
    character_motion: bool = True  # nhân vật thở nhẹ và nhún khi nói
    lipsync: str = "auto"  # "auto" (Rhubarb nếu có), "rhubarb" hoặc "loudness"
    camera: str = "fixed"  # "fixed": toàn cảnh; "closeup": hội thoại quay cận người nói + ô người nghe
    auto_mood: bool = True  # câu không ghi (biểu cảm) thì đoán từ lời ("Hả?!" -> ngạc nhiên)
    mascot: str = ""  # nhân vật chào mở đầu/kết thúc; trống = nhân vật đầu tiên trong dàn
    intro: str = ""  # câu linh vật chào ở đầu video; trống = không có cảnh chào
    outro: str = ""  # câu linh vật nói ở cuối video (vd. nhắc đăng ký kênh); trống = không có
    thumbnail: bool = True  # tạo ảnh bìa YouTube <tên>_thumbnail.jpg từ cảnh đầu
    thumbnail_text: str = ""  # chữ trên ảnh bìa; trống = dùng tiêu đề
    also_shorts: bool = False  # xuất thêm bản 9:16 cho YouTube Shorts khi khung chính không phải 9:16


@dataclass
class BrandSettings:
    """Nhận diện kênh: logo ở góc khung hình, đoạn mở đầu và kết thúc giống nhau ở mọi video.
    Áp dụng cho cả video cắt ghép lẫn video hoạt hình; lưu vào preset để video nào cũng như nhau."""
    channel_name: str = ""  # tên kênh hiện trên màn mở đầu/kết thúc tự tạo
    logo: str = ""  # file logo (PNG nền trong suốt là đẹp nhất; JPG cũng được)
    watermark: bool = True  # logo nhỏ ở góc suốt phần nội dung chính
    logo_corner: str = "top-left"  # top-left, top-right, bottom-left, bottom-right
    logo_size: float = 0.14  # chiều rộng logo góc so với cạnh ngắn của khung hình
    logo_opacity: float = 0.85
    logo_fade: bool = True  # logo góc hiện dần đầu phần nội dung và mờ dần ở cuối
    intro: str = "none"  # "none", "card" (tự tạo: logo + tên kênh) hoặc "file" (video/ảnh của bạn)
    intro_file: str = ""
    intro_seconds: float = 2.5  # độ dài màn mở đầu tự tạo (hoặc ảnh), giây
    outro: str = "none"  # "none", "card" (màn kết: logo + tên kênh + lời nhắc) hoặc "file"
    outro_file: str = ""
    outro_seconds: float = 5.0
    outro_text: str = "Đăng ký kênh để xem tập mới nhé!"
    button_text: str = "ĐĂNG KÝ"  # chữ trên nút ở màn kết tự tạo; trống = không có nút
    card_color: str = "#1B1B2F"  # màu nền màn mở đầu/kết thúc tự tạo
    chime: bool = True  # tiếng "ting" nhẹ khi logo hiện ra trên màn tự tạo
    logo_on_thumbnail: bool = True  # thêm logo vào góc ảnh bìa


@dataclass
class RenderSettings:
    cut: CutSettings = field(default_factory=CutSettings)
    output: OutputSettings = field(default_factory=OutputSettings)
    title: TitleSettings = field(default_factory=TitleSettings)
    subtitle: SubtitleSettings = field(default_factory=SubtitleSettings)
    voice: VoiceSettings = field(default_factory=VoiceSettings)
    audio: AudioSettings = field(default_factory=AudioSettings)
    scene: SceneSettings = field(default_factory=SceneSettings)
    brand: BrandSettings = field(default_factory=BrandSettings)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RenderSettings":
        settings = _build(cls, data)
        validate(settings)
        return settings


def _coerce(name: str, value: Any, default: Any) -> Any:
    """Ép giá trị đọc từ JSON về đúng kiểu của giá trị mặc định. Preset là file có thể được chia sẻ
    hoặc sửa tay; nhiều giá trị được ghép thẳng vào bộ lọc của FFmpeg, nên chuỗi lạ ở ô số (vd.
    "30,metadata=...:file=...") có thể khiến FFmpeg ghi đè file bất kỳ. Chỉ nhận đúng kiểu."""
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
    elif isinstance(default, int):
        if isinstance(value, bool):
            pass
        elif isinstance(value, int):
            return value
        elif isinstance(value, float) and value.is_integer():
            return int(value)
    elif isinstance(default, float):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
    elif isinstance(default, str):
        if isinstance(value, str):
            return value
    raise ValueError(f"Giá trị không hợp lệ cho \"{name}\": {value!r}")


def _build(cls, data: dict[str, Any], prefix: str = ""):
    """Dựng dataclass lồng nhau, bỏ qua khoá lạ để preset cũ vẫn mở được. Sai kiểu -> ValueError."""
    if not isinstance(data, dict):
        raise ValueError(f"Preset sai định dạng ở \"{prefix or 'gốc'}\"")
    kwargs = {}
    for f in fields(cls):
        if f.name not in data:
            continue
        value = data[f.name]
        if callable(f.default_factory):  # type: ignore[misc]
            default = f.default_factory()  # type: ignore[misc]
        else:
            default = f.default
        if is_dataclass(default):
            value = _build(type(default), value, f"{prefix}{f.name}.")
        else:
            value = _coerce(prefix + f.name, value, default)
        kwargs[f.name] = value
    return cls(**kwargs)


_COLOR = re.compile(r"#[0-9A-Fa-f]{6}")
_RATE = re.compile(r"[+-]\d{1,3}%")
_PITCH = re.compile(r"[+-]\d{1,4}Hz")
# Lề tiêu đề (cách mép trên) và phụ đề (cách mép dưới) mặc định theo khung hình, px. Khung dọc
# chừa nhiều vì Shorts/TikTok phủ nút và chữ lên phần dưới; khung ngang để phụ đề sát đáy.
RATIO_MARGINS = {"1080x1920": (220, 300), "1920x1080": (60, 70), "1080x1080": (110, 140)}


def margins_for(settings: "RenderSettings", width: int, height: int) -> None:
    """Đổi khung hình: lề tiêu đề/phụ đề đang là mặc định của khung cũ thì đổi sang mặc định của
    khung mới. Lề người dùng đã tự chỉnh thì giữ nguyên."""
    old = RATIO_MARGINS.get(f"{settings.output.width}x{settings.output.height}")
    new = RATIO_MARGINS.get(f"{width}x{height}")
    if old and new and (settings.title.margin_v, settings.subtitle.margin_v) == old:
        settings.title.margin_v, settings.subtitle.margin_v = new


def fix_portrait_margins(settings: "RenderSettings") -> bool:
    """Preset khung ngang/vuông lưu từ bản cũ (trước khi lề tự đổi theo khung) còn nguyên lề mặc định
    của khung dọc, làm phụ đề lơ lửng giữa hình: đổi sang lề mặc định của khung đó. Trả True nếu đổi."""
    key = f"{settings.output.width}x{settings.output.height}"
    if key == "1080x1920" or key not in RATIO_MARGINS:
        return False
    if (settings.title.margin_v, settings.subtitle.margin_v) != RATIO_MARGINS["1080x1920"]:
        return False
    settings.title.margin_v, settings.subtitle.margin_v = RATIO_MARGINS[key]
    return True


LOGO_CORNERS = ("top-left", "top-right", "bottom-left", "bottom-right")
BUMPER_MODES = ("none", "card", "file")
X264_PRESETS = {"ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow"}


def validate(s: "RenderSettings") -> None:
    """Kiểm tra các giá trị đi vào lệnh FFmpeg/ASS/Edge TTS mà giao diện không tự giới hạn."""
    def need(ok: bool, what: str, value: Any) -> None:
        if not ok:
            raise ValueError(f"Giá trị không hợp lệ cho \"{what}\": {value!r}")

    o = s.output
    need(16 <= o.width <= 8192 and 16 <= o.height <= 8192, "output.width/height", (o.width, o.height))
    need(1 <= o.fps <= 120, "output.fps", o.fps)
    need(0 <= o.crf <= 51, "output.crf", o.crf)
    need(o.fit in ("crop", "pad"), "output.fit", o.fit)
    need(o.preset in X264_PRESETS, "output.preset", o.preset)
    for name, t in (("title", s.title), ("subtitle", s.subtitle)):
        need(bool(_COLOR.fullmatch(t.color)), f"{name}.color", t.color)
        need(bool(_COLOR.fullmatch(t.outline_color)), f"{name}.outline_color", t.outline_color)
        need(not any(c in t.font for c in ",\r\n{}\\"), f"{name}.font", t.font)  # ký tự phá dòng Style của ASS
        need(1 <= t.font_size <= 1000 and 0 <= t.outline <= 100, f"{name}.font_size/outline",
             (t.font_size, t.outline))
    need(bool(_COLOR.fullmatch(s.subtitle.highlight_color)), "subtitle.highlight_color", s.subtitle.highlight_color)
    need(0 <= s.subtitle.box_opacity <= 100, "subtitle.box_opacity", s.subtitle.box_opacity)
    need(s.subtitle.max_words >= 1, "subtitle.max_words", s.subtitle.max_words)
    v = s.voice
    need(v.source in ("tts", "file"), "voice.source", v.source)
    need(bool(_RATE.fullmatch(v.rate)), "voice.rate", v.rate)
    need(bool(_PITCH.fullmatch(v.pitch)), "voice.pitch", v.pitch)
    sc = s.scene
    need(sc.character_side in ("left", "center", "right"), "scene.character_side", sc.character_side)
    need(sc.lipsync in ("auto", "rhubarb", "loudness"), "scene.lipsync", sc.lipsync)
    need(sc.camera in ("fixed", "closeup"), "scene.camera", sc.camera)
    b = s.brand
    need(b.logo_corner in LOGO_CORNERS, "brand.logo_corner", b.logo_corner)
    need(0.03 <= b.logo_size <= 0.6, "brand.logo_size", b.logo_size)
    need(0 <= b.logo_opacity <= 1, "brand.logo_opacity", b.logo_opacity)
    need(b.intro in BUMPER_MODES, "brand.intro", b.intro)
    need(b.outro in BUMPER_MODES, "brand.outro", b.outro)
    need(0.5 <= b.intro_seconds <= 30, "brand.intro_seconds", b.intro_seconds)
    need(0.5 <= b.outro_seconds <= 30, "brand.outro_seconds", b.outro_seconds)
    need(bool(_COLOR.fullmatch(b.card_color)), "brand.card_color", b.card_color)


_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)),
                     *(f"LPT{i}" for i in range(1, 10))}


class PresetStore:
    """Lưu preset dạng file JSON trong một thư mục."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        safe = "".join(c for c in name if c.isalnum() or c in " -_").strip()
        if not safe:
            raise ValueError("Tên preset không hợp lệ")
        if safe.upper() in _WINDOWS_RESERVED:
            safe += "_"  # Windows không cho tạo file tên CON, NUL, COM1...
        return self.folder / f"{safe}.json"

    def stored_name(self, name: str) -> str:
        """Tên preset như sẽ hiện trong danh sách (đã bỏ ký tự không dùng được trong tên file)."""
        return self._path(name).stem

    def exists(self, name: str) -> bool:
        return self._path(name).is_file()

    def names(self) -> list[str]:
        return sorted(p.stem for p in self.folder.glob("*.json"))

    def save(self, name: str, settings: RenderSettings) -> Path:
        path = self._path(name)
        data = settings.to_dict()
        data["subtitle"]["srt_file"] = ""  # phụ đề đã sửa chỉ hợp với một video, không lưu vào preset
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def load(self, name: str) -> RenderSettings:
        data = json.loads(self._path(name).read_text(encoding="utf-8"))
        return RenderSettings.from_dict(data)

    def delete(self, name: str) -> None:
        self._path(name).unlink(missing_ok=True)
