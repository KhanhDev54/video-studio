"""Nhân vật 2D nói khớp miệng theo giọng đọc.

Thư mục nhân vật gồm các PNG nền trong suốt, cùng kích thước khung, xếp chồng tại góc trên trái:
    body.png                 thân + mặt, không có miệng (bắt buộc)
    mouth_X.png, mouth_A.png ... mouth_H.png   các khẩu hình (ít nhất 2 hình)
    blink.png                mắt nhắm, phủ lên khi chớp mắt (không bắt buộc)
    look_l.png, look_r.png   mắt liếc trái/phải, phủ lên khi nghe người khác nói (không bắt buộc)

Biểu cảm (không bắt buộc), dùng khi kịch bản ghi "Tên (vui): lời":
    body_vui.png             thân + mặt của biểu cảm (thay body.png, có thể đổi cả tư thế tay)
    blink_vui.png            mắt nhắm của biểu cảm; không có thì nhân vật không chớp mắt lúc đó
    mouth_X_vui.png ...      khẩu hình riêng của biểu cảm (vd. miệng nghỉ đang cười); thiếu thì
                             dùng khẩu hình thường
Tên biểu cảm: xem EMOTIONS.

Tên khẩu hình theo chuẩn của Rhubarb Lip Sync (MIT): X nghỉ, A mím (m/b/p), B hé răng,
C mở vừa, D mở to, E tròn, F chu môi, G răng chạm môi (f/v), H lưỡi (l). Thiếu hình nào thì
dùng hình gần nhất theo bảng FALLBACK.

Khẩu hình lấy từ Rhubarb (nếu có, bộ nhận dạng phonetic dùng được cho tiếng Việt) hoặc
từ độ to của giọng đọc (không cần cài thêm gì)."""

from __future__ import annotations

import array
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from .media import NO_WINDOW, app_root

SHAPES = "XABCDEFGH"
FALLBACK = {
    "X": "XAB", "A": "AXB", "B": "BCA", "C": "CBD", "D": "DCB",
    "E": "ECB", "F": "FBC", "G": "GFB", "H": "HCB",
}
# Biểu cảm: khoá (dùng trong tên file) -> tên hiển thị. EMOTION_ALIASES: cách gõ trong kịch bản.
EMOTIONS = {"vui": "Vui", "buon": "Buồn", "gian": "Giận", "ngac": "Ngạc nhiên"}
EMOTION_ALIASES = {
    "vui": "vui", "vui ve": "vui", "cuoi": "vui", "hao hung": "vui", "thich": "vui",
    "buon": "buon", "khoc": "buon", "tiec": "buon", "that vong": "buon",
    "gian": "gian", "tuc": "gian", "tuc gian": "gian", "buc": "gian", "cau": "gian",
    "ngac": "ngac", "ngac nhien": "ngac", "bat ngo": "ngac", "so": "ngac", "hoang": "ngac",
}
MIN_HOLD = 2  # số khung tối thiểu giữ một khẩu hình, tránh miệng nháy liên tục


@dataclass(frozen=True)
class MouthCue:
    start: float
    end: float
    shape: str


# Đoán biểu cảm từ câu thoại khi kịch bản không ghi (bỏ dấu, viết thường). Chỉ dùng dấu hiệu rõ
# ràng: thán từ, tiếng cười/khóc, dấu câu mạnh. Thứ tự kiểm tra: ngạc nhiên, giận, buồn, vui.
_GUESS_WORDS = {
    "ngac": ("troi oi", "troi dat oi", "wow", "that a", "that sao", "sao co the", "khong the nao"),
    "gian": ("buc qua", "tuc qua", "buc minh", "tuc chet", "sao cau dam", "do xau"),
    "buon": ("huhu", "hu hu", "oa oa", "xin loi", "buon qua", "tiec qua", "chan qua", "toi nghiep"),
    "vui": ("haha", "ha ha", "hihi", "hi hi", "hehe", "he he", "yay", "yeah", "tuyet qua", "tuyet voi",
            "vui qua", "hay qua", "chuc mung", "hoan ho"),
}
# Thán từ ngắn: chỉ tính khi là chữ đầu câu và đúng dấu ("hả" khác "Hà Nội")
_GUESS_FIRST = {"hả": "ngac", "ơ": "ngac", "ủa": "ngac", "ối": "ngac", "oa": "ngac", "á": "ngac",
                "hừ": "gian", "hừm": "gian", "hứ": "gian", "xì": "gian"}


def _plain_text(text: str) -> str:
    s = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return " " + " ".join(re.sub(r"[^\w]+", " ", s).split()) + " "


def guess_emotion(text: str) -> str | None:
    """Biểu cảm gợi ý từ câu thoại ("Hả?!" -> ngạc nhiên, "Hihi" -> vui...), None nếu không rõ."""
    stripped = text.strip()
    if stripped.endswith(("?!", "!?")):
        return "ngac"
    if "!!!" in stripped:
        return "gian"
    first = re.split(r"[^\w]+", unicodedata.normalize("NFC", stripped).lower(), maxsplit=1)[0]
    if first in _GUESS_FIRST:
        return _GUESS_FIRST[first]
    words = _plain_text(text)
    for mood, cues in _GUESS_WORDS.items():
        if any(f" {cue} " in words for cue in cues):
            return mood
    return None


def emotion_key(tag: str) -> str | None:
    """"Ngạc nhiên", "ngac nhien", "NGẠC" -> "ngac"; "bình thường"/"" -> None. Không nhận ra -> ValueError."""
    s = unicodedata.normalize("NFD", tag.replace("đ", "d").replace("Đ", "D"))
    plain = " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())
    if plain in ("", "binh thuong", "thuong", "binh tinh"):
        return None
    if plain not in EMOTION_ALIASES:
        raise ValueError(f"Biểu cảm “{tag}” không có; dùng: {', '.join(EMOTIONS.values())}")
    return EMOTION_ALIASES[plain]


@dataclass(frozen=True)
class Mood:
    """Lớp hình của một biểu cảm."""
    body: Path
    blink: Path | None
    mouths: dict[str, Path]


@dataclass(frozen=True)
class Character:
    body: Path
    mouths: dict[str, Path]
    blink: Path | None
    moods: dict[str, Mood] = field(default_factory=dict)
    looks: dict[str, Path] = field(default_factory=dict)  # "l"/"r" -> lớp mắt liếc

    @classmethod
    def load(cls, folder: str | Path) -> "Character":
        folder = Path(folder)
        body = folder / "body.png"
        if not body.is_file():
            raise ValueError(f"Thư mục nhân vật {folder} thiếu body.png")
        mouths = {s: folder / f"mouth_{s}.png" for s in SHAPES if (folder / f"mouth_{s}.png").is_file()}
        if len(mouths) < 2:
            raise ValueError(f"Nhân vật {folder.name} cần ít nhất 2 hình miệng (vd. mouth_X.png và mouth_D.png)")
        blink = folder / "blink.png"
        moods: dict[str, Mood] = {}
        for key in EMOTIONS:
            mbody = folder / f"body_{key}.png"
            if mbody.is_file():
                mblink = folder / f"blink_{key}.png"
                moods[key] = Mood(mbody, mblink if mblink.is_file() else None,
                                  {sh: folder / f"mouth_{sh}_{key}.png" for sh in SHAPES
                                   if (folder / f"mouth_{sh}_{key}.png").is_file()})
        looks = {d: folder / f"look_{d}.png" for d in "lr" if (folder / f"look_{d}.png").is_file()}
        return cls(body, mouths, blink if blink.is_file() else None, moods, looks)

    def mouth_for(self, shape: str) -> str:
        for s in FALLBACK.get(shape, shape):
            if s in self.mouths:
                return s
        return "X" if "X" in self.mouths else sorted(self.mouths)[0]


# ---------- khẩu hình từ âm thanh ----------

def find_rhubarb() -> str | None:
    """Tìm rhubarb: biến VSTUDIO_RHUBARB (file hoặc thư mục), thư mục rhubarb cạnh app, rồi PATH."""
    exe = "rhubarb.exe" if sys.platform == "win32" else "rhubarb"
    env = os.environ.get("VSTUDIO_RHUBARB", "").strip()
    candidates = []
    if env:
        p = Path(env)
        candidates += [p] if p.is_file() else [p / exe, *p.glob(f"*/{exe}")]
    root = app_root() / "rhubarb"
    candidates += [root / exe, *root.glob(f"*/{exe}")]
    for c in candidates:
        if c.is_file():
            return str(c)
    return shutil.which("rhubarb")


def _run_text(cmd: list[str], cwd: Path | None = None) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          cwd=cwd, creationflags=NO_WINDOW)
    if proc.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} lỗi: {proc.stderr.strip()[-400:]}")
    return proc.stdout


def cues_from_rhubarb(audio: Path, ffmpeg: str, rhubarb: str, workdir: Path) -> list[MouthCue]:
    # Rhubarb chỉ đọc WAV/OGG. Dùng tên file ASCII tương đối trong workdir vì bản Windows
    # không mở được đường dẫn có dấu, và ghi kết quả ra file thay vì stdout.
    _run_text([ffmpeg, "-y", "-v", "error", "-i", str(audio), "-ac", "1", "-ar", "16000", "lipsync.wav"],
              cwd=workdir)
    _run_text([rhubarb, "-q", "-f", "json", "-r", "phonetic", "-o", "lipsync.json", "lipsync.wav"], cwd=workdir)
    data = json.loads((workdir / "lipsync.json").read_text(encoding="utf-8"))
    return [MouthCue(float(c["start"]), float(c["end"]), c["value"]) for c in data["mouthCues"]]


def cues_from_loudness(audio: Path, ffmpeg: str, fps: int) -> list[MouthCue]:
    """Ước lượng khẩu hình theo độ to từng khung: im lặng -> X, nhỏ -> B, vừa -> C, to -> D."""
    rate = 16000
    raw = subprocess.run([ffmpeg, "-v", "error", "-i", str(audio), "-ac", "1", "-ar", str(rate),
                          "-f", "s16le", "-"], capture_output=True, check=True, creationflags=NO_WINDOW).stdout
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    step = rate / fps
    levels = []
    for i in range(int(len(samples) / step)):
        chunk = samples[int(i * step): int((i + 1) * step)]
        levels.append((sum(s * s for s in chunk) / max(1, len(chunk))) ** 0.5)
    peak = max(levels, default=0) or 1
    shapes = []
    for lv in levels:
        r = lv / peak
        shapes.append("X" if r < 0.08 else "B" if r < 0.25 else "C" if r < 0.5 else "D")
    return _frames_to_cues(_hold(shapes), fps)


def _hold(shapes: list[str]) -> list[str]:
    out = list(shapes)
    i = 0
    while i < len(out):
        j = i
        while j < len(out) and out[j] == out[i]:
            j += 1
        if j - i < MIN_HOLD and i > 0:
            out[i:j] = [out[i - 1]] * (j - i)  # đoạn quá ngắn: giữ khẩu hình trước đó
        i = j
    return out


def _frames_to_cues(shapes: list[str], fps: int) -> list[MouthCue]:
    cues: list[MouthCue] = []
    for n, s in enumerate(shapes):
        t = n / fps
        if cues and cues[-1].shape == s:
            cues[-1] = MouthCue(cues[-1].start, t + 1 / fps, s)
        else:
            cues.append(MouthCue(t, t + 1 / fps, s))
    return cues


def mouth_cues(audio: Path, ffmpeg: str, fps: int, workdir: Path, mode: str = "auto") -> list[MouthCue]:
    """mode: "auto" (Rhubarb nếu có, không thì theo độ to), "rhubarb" hoặc "loudness"."""
    rhubarb = find_rhubarb() if mode in ("auto", "rhubarb") else None
    if mode == "rhubarb" and rhubarb is None:
        raise ValueError("Chưa tìm thấy Rhubarb Lip Sync. Tải tại github.com/DanielSWolf/rhubarb-lip-sync, "
                         "giải nén vào thư mục rhubarb cạnh app hoặc đặt biến VSTUDIO_RHUBARB.")
    if rhubarb:
        try:
            return cues_from_rhubarb(audio, ffmpeg, rhubarb, workdir)
        except (OSError, RuntimeError, ValueError, KeyError):
            if mode == "rhubarb":
                raise
            # "auto": Rhubarb hỏng (bản không chạy được trên máy, file lạ...) thì dùng độ to giọng đọc
    return cues_from_loudness(audio, ffmpeg, fps)


# ---------- dựng khung hình nhân vật ----------

def blink_times(duration: float, seed: int) -> list[tuple[float, float]]:
    rng = random.Random(seed)
    t, out = rng.uniform(1.0, 2.5), []
    while t < duration - 0.2:
        out.append((t, t + 0.12))
        t += rng.uniform(2.5, 5.0)
    return out


def content_top(png: Path) -> float:
    """Tỉ lệ (0..1) từ mép trên ảnh tới điểm có hình đầu tiên (bỏ phần trong suốt phía trên), để
    quay cận và ô người nghe canh theo đầu nhân vật dù hình vẽ cao hay thấp trong khung."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    img = QImage(str(png))
    if img.isNull() or img.height() == 0:
        return 0.0
    small = img.scaled(48, 96, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    for y in range(small.height()):
        if any(small.pixelColor(x, y).alpha() > 40 for x in range(small.width())):
            return y / small.height()
    return 0.0


def cut_at_bottom(png: Path) -> bool:
    """Hình bị cắt ở đáy (nhân vật nửa người): hàng dưới cùng có hình trên một đoạn đáng kể.
    Nhân vật kiểu này không nhảy lên được vì sẽ lộ mép cắt."""
    from PySide6.QtGui import QImage

    img = QImage(str(png))
    if img.isNull() or img.height() == 0:
        return False
    y = img.height() - 1
    step = max(1, img.width() // 60)
    solid = sum(img.pixelColor(x, y).alpha() > 128 for x in range(0, img.width(), step))
    return solid >= 6


def mood_at(moods: list[tuple[float, str | None]], t: float) -> str | None:
    """Biểu cảm tại thời điểm t: biểu cảm của câu gần nhất đã bắt đầu (giữ đến câu sau của
    cùng nhân vật, kể cả lúc đang nghe người khác nói)."""
    current = None
    for start, mood in moods:
        if start - 1e-6 <= t:
            current = mood
        else:
            break
    return current


# Khung hình động (build_frames với `motion`) rộng và cao hơn hình gốc để có chỗ co giãn, nghiêng:
# thêm PAD_X bề ngang mỗi bên và PAD_TOP phía trên (tính theo kích thước hình gốc). Đáy giữ nguyên.
PAD_X, PAD_TOP = 0.15, 0.15
_OPEN = {"X": 0.0, "A": 0.0, "B": 0.3, "G": 0.3, "F": 0.3, "C": 0.6, "E": 0.6, "H": 0.6, "D": 1.0}
CROSSFADE = 0.14  # giây hoà giữa hai biểu cảm/tư thế, tránh tay "nhảy" sang tư thế mới


@dataclass(frozen=True)
class Motion:
    """Chuyển động trong khung hình (co giãn, nghiêng) cho build_frames.

    phase: lệch nhịp giữa các nhân vật; moves: (từ, đến, biểu cảm) như scenes.Actor.moves;
    springy: độ "dẻo" (slime 1.6, con vật 1.0, nhân vật nửa người 0.35)."""
    phase: float = 0.0
    moves: tuple[tuple[float, float, str], ...] = ()
    springy: float = 1.0


def springiness(folder: Path) -> float:
    """Độ dẻo mặc định của nhân vật: slime tạo bằng app nảy, bẹp nhiều hơn con vật thường."""
    try:
        cfg = json.loads((Path(folder) / "nhanvat.json").read_text(encoding="utf-8-sig"))
        kind = cfg.get("tao_boi_app", {}).get("kind") if isinstance(cfg, dict) else None
    except (OSError, ValueError, AttributeError):
        kind = None
    return 1.6 if kind == "slime" else 1.0


def _gauss(x: float, width: float) -> float:
    return math.exp(-(x / width) ** 2)


def motion_at(m: Motion, t: float, mouth_open: float, lean: float) -> tuple[float, float, float]:
    """(co giãn ngang, co giãn dọc, góc nghiêng độ) tại thời điểm t, quanh điểm giữa đáy hình.

    Thở: phồng xẹp chậm; nói: vươn lên theo độ mở miệng; nghiêng nhẹ qua lại kèm `lean` (nghiêng về
    phía người đang nói). Biểu cảm: vui nhảy (bẹp khi chạm đất, vươn dài khi bay), ngạc nhiên vươn cao
    vụt lên, giận phồng người và run, buồn xẹp xuống."""
    k = m.springy
    sy = 1 + 0.014 * k * math.sin(2 * math.pi * t / 2.6 + m.phase) + 0.03 * k * mouth_open
    sx = 1.0
    angle = 1.1 * math.sin(2 * math.pi * t / 3.7 + m.phase * 1.3) + lean
    for a, b, mood in m.moves:
        if not a <= t < b:
            continue
        dt = t - a
        if mood == "vui" and dt < 0.8:  # nhịp nhảy 0.4 s khớp _move_y của scenes (|sin(2π·1.25·t)|)
            contact = min(dt % 0.4, 0.4 - dt % 0.4)
            sy += -0.13 * k * _gauss(contact, 0.045) + 0.06 * k * abs(math.sin(2 * math.pi * 1.25 * dt))
        elif mood == "ngac" and dt < 0.55:
            sy += (-0.08 * k * _gauss(dt, 0.04)) + 0.11 * k * math.sin(math.pi * min(dt, 0.4) / 0.4) * (dt < 0.4)
            sy += -0.04 * k * _gauss(dt - 0.47, 0.05)  # tiếp đất
        elif mood == "gian":
            env = max(0.0, 1 - dt / 0.6)
            sx += 0.05 * k * min(1, dt / 0.08) * (0.4 + 0.6 * env)
            sy -= 0.02 * k * min(1, dt / 0.08)
            angle += 2.2 * env * math.sin(2 * math.pi * 9 * dt)
        elif mood == "buon":
            sy -= 0.045 * k * min(1, dt / 0.6)
            angle *= 0.4  # buồn: ít lắc lư
    sx += -(sy - 1) * 0.6  # giữ "thể tích": cao lên thì thon lại, bẹp xuống thì bè ra
    return sx, sy, angle


def _render_motion_frames(char: Character, states: list[tuple], times: list[float], motion: Motion,
                          gazes: list[tuple[float, str | None]], ffmpeg: str, workdir: Path,
                          folder: Path, cues_open: list[float]) -> None:
    """Vẽ từng khung bằng QPainter: hình ghép của trạng thái (miệng, mắt, biểu cảm) đặt trong khung
    có lề, co giãn và nghiêng quanh giữa đáy; đổi biểu cảm thì hoà hai hình trong CROSSFADE giây."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QImage, QPainter

    images: dict[tuple, QImage] = {}

    def image(st) -> QImage:
        if st not in images:
            images[st] = QImage(str(_compose(char, st[0], st[1], ffmpeg, workdir, st[2], st[3])))
        return images[st]

    first = image(states[0])
    w0, h0 = first.width(), first.height()
    W, H = int(w0 * (1 + 2 * PAD_X)) // 2 * 2, int(h0 * (1 + PAD_TOP)) // 2 * 2
    pivot = QPointF(W / 2, H)
    # 1. Tính trước biến đổi của từng khung (tuần tự vì nghiêng, độ mở miệng được làm mượt dần).
    lean, opened = 0.0, 0.0
    prev, fade_from, fade_start = states[0], None, -1.0
    fps_dt = times[1] - times[0] if len(times) > 1 else 0.04
    plan = []
    for n, (t, st) in enumerate(zip(times, states)):
        if st[2] != prev[2]:  # đổi biểu cảm/tư thế (không tính miệng, chớp mắt): hoà từ hình cũ
            fade_from, fade_start = prev, t
        prev = st
        target = {"l": -2.4, "r": 2.4}.get(mood_at(gazes, t), 0.0) * (1 if st[2] is None else 0.5)
        lean += (target - lean) * min(1.0, fps_dt * 6)  # nghiêng dần về phía người đang nói
        opened += (cues_open[n] - opened) * min(1.0, fps_dt * 18)
        mix = (t - fade_start) / CROSSFADE if fade_from is not None else 1.0
        plan.append((n, st, fade_from if mix < 1 else None, mix, motion_at(motion, t, opened, lean)))
    for _n, st, old, _m, _t in plan:  # nạp ảnh trước khi vẽ song song
        image(st)
        if old is not None:
            image(old)

    # 2. Vẽ và ghi khung song song (QPainter trên ảnh riêng của mỗi luồng là an toàn).
    def draw(item) -> None:
        n, st, old, mix, (sx, sy, angle) = item
        frame = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        frame.fill(Qt.GlobalColor.transparent)
        p = QPainter(frame)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(pivot)
        p.rotate(angle)
        p.scale(sx, sy)
        p.translate(-w0 / 2, -h0)
        if old is not None:
            p.drawImage(0, 0, images[old])
            p.setOpacity(mix)
        p.drawImage(0, 0, images[st])
        p.end()
        if not frame.save(str(folder / f"f_{n:05d}.png"), "PNG", 70):  # nén vừa: nhanh và nhỏ (~0.1 MB)
            raise OSError(f"Không ghi được khung hình vào {folder}")

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        list(pool.map(draw, plan))


def build_frames(char: Character, cues: list[MouthCue], duration: float, fps: int, ffmpeg: str,
                 workdir: Path, seed: int = 0, moods: list[tuple[float, str | None]] = (),
                 gazes: list[tuple[float, str | None]] = (), motion: Motion | None = None) -> Path:
    """Ghép sẵn body + miệng (+ mắt nhắm) thành PNG rồi tạo chuỗi khung f_00000.png... (hard link,
    không tốn dung lượng) đúng `fps`. Trả về mẫu đường dẫn dùng với `-framerate fps -i`.
    Dùng chuỗi khung thay cho concat demuxer vì cách concat xử lý thời lượng ảnh khác nhau
    giữa các bản FFmpeg.

    `motion`: vẽ từng khung có co giãn, nghiêng, hoà biểu cảm (khung rộng hơn hình gốc, xem PAD_X,
    PAD_TOP). Không có `motion`: khung giữ nguyên kích thước hình gốc, chỉ đổi miệng và mắt."""
    blinks = blink_times(duration, seed) if char.blink or any(m.blink for m in char.moods.values()) else []
    moods = sorted(moods, key=lambda m: m[0])
    gazes = sorted(gazes, key=lambda g: g[0])
    workdir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"char_{seed:03d}_", dir=workdir))  # không đè khung của lần gọi khác
    composed: dict[tuple[str, bool, str | None], Path] = {}
    states: list[tuple] = []
    times: list[float] = []
    opens: list[float] = []
    i = 0
    for n in range(max(1, round(duration * fps))):
        t = (n + 0.5) / fps
        while i < len(cues) - 1 and cues[i].end <= t:
            i += 1
        shape = cues[i].shape if cues and cues[i].start <= t < cues[i].end else "X"
        mood = mood_at(moods, t)
        mood = mood if mood in char.moods else None  # nhân vật không vẽ biểu cảm này: dùng hình thường
        closed = any(a <= t < b for a, b in blinks)
        if closed and not (char.moods[mood].blink if mood else char.blink):
            closed = False
        look = mood_at(gazes, t) if mood is None and not closed else None  # mặt biểu cảm: không liếc
        st = (char.mouth_for(shape), closed, mood, look if look in char.looks else None)
        if motion is not None:
            states.append(st)
            times.append(t)
            opens.append(_OPEN.get(shape, 0.3))
            continue
        if st not in composed:
            composed[st] = _compose(char, st[0], st[1], ffmpeg, workdir, st[2], st[3])
        frame = folder / f"f_{n:05d}.png"
        try:
            os.link(composed[st], frame)
        except OSError:  # ổ đĩa không hỗ trợ hard link
            shutil.copyfile(composed[st], frame)
    if motion is not None:
        _render_motion_frames(char, states, times, motion, gazes, ffmpeg, workdir, folder, opens)
    return folder / "f_%05d.png"


def _compose(char: Character, mouth: str, closed: bool, ffmpeg: str, workdir: Path,
             mood: str | None = None, look: str | None = None) -> Path:
    # Mỗi nhân vật một tên riêng: trong hội thoại nhiều nhân vật dùng chung workdir.
    tag = hashlib.sha1(str(char.body.resolve()).encode()).hexdigest()[:10]
    m = char.moods.get(mood) if mood else None
    eyes = char.looks.get(look) if look and not m and not closed else None
    out = workdir / (f"char_{tag}_{mouth}{'_blink' if closed else ''}{f'_{mood}' if m else ''}"
                     f"{f'_look{look}' if eyes else ''}.png")
    if out.is_file():
        return out
    body, blink = (m.body, m.blink) if m else (char.body, char.blink)
    mouth_png = m.mouths.get(mouth, char.mouths[mouth]) if m else char.mouths[mouth]
    layers = [body, mouth_png] + ([blink] if closed and blink else []) + ([eyes] if eyes else [])
    inputs = [x for p in layers for x in ("-i", str(p))]
    graph = "[0][1]overlay=format=auto" + "".join(f"[t{k}];[t{k}][{k + 2}]overlay=format=auto"
                                                  for k in range(len(layers) - 2))
    _run_text([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", graph + ",format=rgba",
               "-frames:v", "1", str(out)])
    return out


# ---------- dàn nhân vật cho hội thoại ----------

@dataclass(frozen=True)
class CastMember:
    """Một nhân vật trong thư mục dàn nhân vật. Giọng đọc cấu hình bằng nhanvat.json (không bắt buộc):
    {"voice": "vi-VN-NamMinhNeural", "rate": "+5%", "pitch": "+20Hz", "volume": 1.0, "faces": "right"}
    `faces`: hướng nhân vật đang nhìn trong hình vẽ; app tự lật để nhân vật quay vào giữa khung."""
    name: str
    character: Character
    voice: str | None = None
    rate: str | None = None
    pitch: str | None = None
    volume: float = 1.0
    faces: str | None = None


def speaker_key(name: str) -> str:
    """Khoá so tên nhân vật: chuẩn Unicode NFC (bộ gõ "Unicode tổ hợp" và tên file trên macOS
    dùng dạng tách dấu), bỏ khoảng trắng thừa, viết thường."""
    return unicodedata.normalize("NFC", " ".join(name.split())).lower()


def load_cast(folder: str | Path) -> dict[str, CastMember]:
    """Thư mục con có body.png -> một nhân vật, tên = tên thư mục. Khoá trả về viết thường."""
    cast: dict[str, CastMember] = {}
    folder = Path(folder)
    for sub in sorted(p for p in folder.iterdir() if p.is_dir() and (p / "body.png").is_file()):
        cfg: dict = {}
        cfg_path = sub / "nhanvat.json"
        if cfg_path.is_file():
            try:
                cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
            except json.JSONDecodeError as e:
                raise ValueError(f"File {cfg_path} sai định dạng JSON: {e}") from e
        cast[speaker_key(sub.name)] = CastMember(name=sub.name, character=Character.load(sub),
                                                 **_member_config(cfg, cfg_path))
    return cast


_VOICE = re.compile(r"[a-z]{2,3}-[A-Z]{2,4}-\w{1,40}")
_RATE = re.compile(r"[+-]\d{1,3}%")
_PITCH = re.compile(r"[+-]\d{1,4}Hz")


def _member_config(cfg: object, path: Path) -> dict:
    """Kiểm tra nhanvat.json. Dàn nhân vật hay được tải về từ nơi khác, và `volume` được ghép thẳng
    vào bộ lọc FFmpeg, nên chỉ nhận giá trị đúng dạng."""
    if not isinstance(cfg, dict):
        raise ValueError(f"File {path} phải là một đối tượng JSON {{...}}")

    def text(key: str, pattern: re.Pattern | None, allowed: tuple[str, ...] = ()) -> str | None:
        value = cfg.get(key)
        if value is None:
            return None
        if not isinstance(value, str) or (pattern is not None and not pattern.fullmatch(value)) \
                or (allowed and value not in allowed):
            raise ValueError(f"File {path}: giá trị \"{key}\" không hợp lệ: {value!r}")
        return value

    volume = cfg.get("volume", 1.0)
    if isinstance(volume, bool) or not isinstance(volume, (int, float)) or not 0 <= volume <= 10:
        raise ValueError(f"File {path}: \"volume\" phải là số từ 0 đến 10: {volume!r}")
    return dict(voice=text("voice", _VOICE), rate=text("rate", _RATE), pitch=text("pitch", _PITCH),
                volume=float(volume), faces=text("faces", None, ("left", "right")))
