"""Nhận diện kênh: logo ở góc khung hình, đoạn mở đầu và kết thúc cố định cho mọi video.

Đoạn mở đầu/kết thúc ("bumper") được dựng riêng thành file cùng khung hình, fps và âm thanh với
các đoạn của video, rồi pipeline.finish_video nối chúng vào hai đầu phần nội dung chính. Tiêu đề,
phụ đề, logo góc và nhạc nền chỉ nằm trong phần chính; độ to được cân bằng trên cả video.

Màn tự tạo ("card") vẽ bằng FFmpeg: nền một màu có vignette, logo hiện dần và trượt nhẹ lên, tên
kênh bật ra (chữ vẽ bằng libass), kèm tiếng "ting" tổng hợp. Màn kết có thêm lời nhắc và nút
"ĐĂNG KÝ" nhún nhẹ, chừa chỗ trống cho phần tử màn hình kết thúc của YouTube.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from . import captions
from .media import probe
from .settings import RenderSettings

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
SAMPLE_RATE = 44100  # cùng tần số mẫu với các đoạn của video (pipeline, scenes)


@dataclass
class Bumpers:
    intro: Path | None = None
    intro_duration: float = 0.0
    outro: Path | None = None
    outro_duration: float = 0.0

    @property
    def any(self) -> bool:
        return self.intro is not None or self.outro is not None


def _file(path: str, what: str) -> Path:
    p = Path(path.strip())
    if not path.strip() or not p.is_file():
        raise ValueError(f"Chưa chọn {what} hoặc không tìm thấy file {path.strip()}")
    return p


def check_inputs(settings: RenderSettings) -> None:
    """Báo lỗi thiếu file ngay khi bấm dựng, không phải chờ tới bước ghép."""
    b = settings.brand
    if b.logo.strip():
        _file(b.logo, "file logo")
    for mode, path, what in ((b.intro, b.intro_file, "file mở đầu"), (b.outro, b.outro_file, "file kết thúc")):
        if mode == "file":
            _file(path, what)
    if b.intro == "card" and not (b.logo.strip() or b.channel_name.strip()):
        raise ValueError("Màn mở đầu tự tạo cần logo hoặc tên kênh (tab Kênh)")
    if b.outro == "card" and not (b.logo.strip() or b.channel_name.strip() or b.outro_text.strip()
                                  or b.button_text.strip()):
        raise ValueError("Màn kết thúc tự tạo cần logo, tên kênh hoặc lời nhắc (tab Kênh)")


LOGO_FADE = 0.6  # giây, logo góc hiện dần / mờ dần


def watermark_input(settings: RenderSettings, duration: float) -> list[str]:
    """Đầu vào FFmpeg của logo góc. Hiện dần cần logo thành chuỗi khung dài bằng phần chính."""
    src = ["-f", "image2", "-pattern_type", "none", "-i", str(Path(settings.brand.logo).resolve())]
    if settings.brand.logo_fade:
        return ["-loop", "1", "-framerate", str(settings.output.fps), "-t", f"{duration:.3f}", *src]
    return src


def watermark_filter(settings: RenderSettings, logo_input: int, duration: float = 0.0) -> str:
    """Phần đồ thị lọc đặt logo nhỏ ở góc: nhận [main] (khung đã chuẩn hoá), trả về [wm].
    `duration`: độ dài phần chính, để logo mờ dần trước khi hết (khi bật logo_fade)."""
    o, b = settings.output, settings.brand
    short = min(o.width, o.height)
    size = max(8, int(short * b.logo_size))
    m = int(short * 0.04)
    x = f"{m}" if b.logo_corner.endswith("left") else f"W-w-{m}"
    y = f"{m}" if b.logo_corner.startswith("top") else f"H-h-{m}"
    fade = ""
    if b.logo_fade and duration > 4 * LOGO_FADE:
        fade = (f",fade=in:st=0.3:d={LOGO_FADE}:alpha=1"
                f",fade=out:st={duration - LOGO_FADE - 0.1:.3f}:d={LOGO_FADE}:alpha=1")
    return (f"[{logo_input}:v]scale={size}:{size}:force_original_aspect_ratio=decrease,format=rgba,"
            f"colorchannelmixer=aa={b.logo_opacity:.3f}{fade}[lg];"
            f"[main][lg]overlay=x={x}:y={y}:format=auto:eof_action=repeat[wm]")


def _hex(color: str) -> str:
    return "0x" + color.lstrip("#")


def _chime(duration: float) -> str:
    """Tiếng "ting-ting" nhẹ (Đô6 rồi Son6, tắt dần) lúc logo hiện ra."""
    notes = [(1046.5, 0.25, 0.16), (1568.0, 0.42, 0.13), (523.25, 0.25, 0.06)]
    expr = "+".join(f"{amp}*sin(2*PI*{f}*(t-{t0}))*exp(-5*(t-{t0}))*gte(t,{t0})" for f, t0, amp in notes)
    return f"aevalsrc='{expr}|{expr}':s={SAMPLE_RATE}:d={duration:.3f}"


def _card_ass(settings: RenderSettings, outro: bool, duration: float, text_top: int) -> str:
    o, b = settings.output, settings.brand
    w, h = o.width, o.height
    short = min(w, h)
    font = settings.title.font
    name_size = int(short * 0.085)
    note_size = int(short * 0.05)
    btn_size = int(short * 0.055)
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Name,{font},{name_size},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,-1,0,0,0,100,100,2,0,1,"
        f"{max(2, name_size // 18)},{max(1, name_size // 24)},5,40,40,0,1",
        f"Style: Note,{font},{note_size},&H00E6E6E6,&H000000FF,&H00000000,&H64000000,0,0,0,0,100,100,0,0,1,"
        f"{max(1, note_size // 20)},0,5,60,60,0,1",
        # Nút đăng ký: hộp đỏ (BorderStyle 3 tô nền theo màu viền) chữ trắng đậm
        f"Style: Btn,{font},{btn_size},&H00FFFFFF,&H000000FF,&H000000E0,&H00000000,-1,0,0,0,100,100,3,0,3,"
        f"{int(btn_size * 0.45)},0,5,0,0,0,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    end = captions._ts(duration)
    cx = w // 2
    y = text_top
    name = b.channel_name.strip()
    if name:
        # bật ra từ 70% lên 100%, sau khi logo bắt đầu hiện
        lines.append(f"Dialogue: 1,{captions._ts(0.45)},{end},Name,,0,0,0,,"
                     rf"{{\an5\pos({cx},{y + name_size // 2})\fad(250,0)\fscx70\fscy70\t(0,280,\fscx100\fscy100)}}"
                     f"{captions._escape(name)}")
        y += int(name_size * 1.5)
    if outro:
        note = b.outro_text.strip()
        if note:
            lines.append(f"Dialogue: 1,{captions._ts(0.8)},{end},Note,,0,0,0,,"
                         rf"{{\an5\pos({cx},{y + note_size // 2})\fad(300,0)}}{captions._escape(note)}")
            y += int(note_size * 2.2)
        pulse = "".join(rf"\t({a},{a + 300},\fscx108\fscy108)\t({a + 300},{a + 600},\fscx100\fscy100)"
                        for a in range(1600, int(duration * 1000) - 600, 1500))
        button = b.button_text.strip()
        if button:
            lines.append(f"Dialogue: 2,{captions._ts(1.1)},{end},Btn,,0,0,0,,"
                         rf"{{\an5\pos({cx},{y + btn_size})\fad(250,0){pulse}}}{captions._escape(button)}")
    return "\n".join(lines) + "\n"


def _encode_args(settings: RenderSettings) -> list[str]:
    o = settings.output
    return ["-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf), "-r", str(o.fps),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-ar", str(SAMPLE_RATE), "-ac", "2"]


def _make_card(ffmpeg: str, settings: RenderSettings, outro: bool, out: Path, work: Path,
               cancel: threading.Event | None) -> float:
    from .pipeline import _run

    o, b = settings.output, settings.brand
    w, h, fps = o.width, o.height, o.fps
    d = b.outro_seconds if outro else b.intro_seconds
    short = min(w, h)
    has_logo = bool(b.logo.strip())
    box = int(short * (0.32 if outro else 0.42)) if has_logo else 0
    has_text = bool(b.channel_name.strip()) or outro
    gap = int(short * 0.05)
    # Khối logo + chữ canh giữa theo chiều dọc (màn kết đặt cao hơn để chừa chỗ cho YouTube)
    text_h = int(short * 0.085 * 1.5)
    if outro:
        text_h += (int(short * 0.05 * 2.2) if b.outro_text.strip() else 0) + \
                  (int(short * 0.11) if b.button_text.strip() else 0)
    block = box + (gap + text_h if has_text else 0)
    top = max(0, int((h - block) * (0.32 if outro else 0.5)))
    ass = work / f"card_{'outro' if outro else 'intro'}.ass"
    ass.write_text(_card_ass(settings, outro, d, top + box + (gap if box else 0)), encoding="utf-8")

    cmd = [ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c={_hex(b.card_color)}:s={w}x{h}:r={fps}:d={d:.3f}",
           "-f", "lavfi", "-i", _chime(d) if b.chime else f"anullsrc=r={SAMPLE_RATE}:cl=stereo:d={d:.3f}"]
    graph = ["[0:v]vignette=PI/4.5,format=yuv420p[bg]"]
    last = "[bg]"
    if has_logo:
        cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{d:.3f}", "-f", "image2", "-pattern_type", "none",
                "-i", str(Path(b.logo).resolve())]
        lift = int(short * 0.04)
        graph.append(f"[2:v]scale={box}:{box}:force_original_aspect_ratio=decrease,format=rgba,"
                     f"fade=in:st=0.1:d=0.5:alpha=1[lg]")
        # trượt lên `lift` px trong 0.7 giây đầu, chậm dần (ease-out)
        graph.append(f"[bg][lg]overlay=x=(W-w)/2:y={top}+({box}-h)/2+{lift}*pow(max(0\\,1-t/0.7)\\,2)"
                     f":eval=frame:shortest=1[bl]")
        last = "[bl]"
    graph.append(f"{last}subtitles={ass.name},fade=in:d=0.2,fade=out:st={max(0.0, d - 0.35):.3f}:d=0.35[v]")
    graph.append(f"[1:a]aformat=channel_layouts=stereo,afade=t=out:st={max(0.0, d - 0.35):.3f}:d=0.35[a]")
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "[a]", "-t", f"{d:.3f}",
            *_encode_args(settings), out.name]
    _run(cmd, cancel, cwd=work)
    return d


def _normalize_file(ffmpeg: str, settings: RenderSettings, path: Path, seconds: float, out: Path,
                    work: Path, cancel: threading.Event | None) -> float:
    """Đưa video (hoặc ảnh) mở đầu/kết thúc của bạn về đúng khung hình, fps và âm thanh của video."""
    from .pipeline import _run, _video_filter

    src = Path(path).resolve()
    if src.suffix.lower() in IMAGE_EXTS:
        d, has_audio = seconds, False
        cmd = [ffmpeg, "-y", "-v", "error", "-loop", "1", "-framerate", str(settings.output.fps), "-t", f"{d:.3f}",
               "-f", "image2", "-pattern_type", "none", "-i", str(src)]
        vf = f"{_video_filter(settings)},fade=in:d=0.2,fade=out:st={max(0.0, d - 0.3):.3f}:d=0.3"
    else:
        info = probe(src)
        if info.duration <= 0:
            raise ValueError(f"File {src.name} không đọc được độ dài video")
        d, has_audio = info.duration, info.has_audio
        cmd = [ffmpeg, "-y", "-v", "error", "-i", str(src)]
        vf = _video_filter(settings)
    if not has_audio:
        cmd += ["-f", "lavfi", "-i", f"anullsrc=r={SAMPLE_RATE}:cl=stereo"]
    cmd += ["-map", "0:v:0", "-map", "0:a:0" if has_audio else "1:a:0", "-vf", vf,
            "-af", f"aresample={SAMPLE_RATE},aformat=channel_layouts=stereo,apad", "-t", f"{d:.3f}",
            *_encode_args(settings), out.name]
    _run(cmd, cancel, cwd=work)
    return d


def make_bumpers(ffmpeg: str, settings: RenderSettings, work: Path,
                 cancel: threading.Event | None = None) -> Bumpers:
    """Dựng đoạn mở đầu và kết thúc theo settings.brand vào `work` (không có thì để trống)."""
    b = settings.brand
    out = Bumpers()
    for outro, mode, path, seconds in ((False, b.intro, b.intro_file, b.intro_seconds),
                                       (True, b.outro, b.outro_file, b.outro_seconds)):
        if mode == "none":
            continue
        file = Path(work) / f"bumper_{'outro' if outro else 'intro'}.mp4"
        if mode == "card":
            d = _make_card(ffmpeg, settings, outro, file, Path(work), cancel)
        else:
            d = _normalize_file(ffmpeg, settings, _file(path, "file kết thúc" if outro else "file mở đầu"),
                                seconds, file, Path(work), cancel)
        if outro:
            out.outro, out.outro_duration = file, d
        else:
            out.intro, out.intro_duration = file, d
    return out


def shift_cues(cues: list[captions.Cue], offset: float) -> list[captions.Cue]:
    """Mốc phụ đề của phần chính tính lại theo video đã có đoạn mở đầu (cho file .srt)."""
    if not offset:
        return cues
    return [captions.Cue(c.start + offset, c.end + offset, c.text) for c in cues]
