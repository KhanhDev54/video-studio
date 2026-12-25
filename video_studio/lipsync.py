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
    "ngac": ("troi oi", "troi dat oi", "wow", "that a", "that sao", "sao co the", "khong the nao",
             "khong tin noi", "bat ngo qua", "ghe vay", "kinh khung", "oi gioi oi",
             "me oi", "chet roi", "thoi xong"),
    "gian": ("buc qua", "tuc qua", "buc minh", "tuc chet", "sao cau dam", "do xau", "im di", "phien qua",
             "dang ghet", "chiu het noi", "qua dang", "ghet the", "toi rat gian", "minh rat gian",
             "to rat gian", "tuc dien"),
    "buon": ("huhu", "hu hu", "oa oa", "xin loi", "buon qua", "tiec qua", "chan qua", "toi nghiep",
             "that vong", "co don", "kho qua", "met qua", "that tiec", "buon that", "buon ghe",
             "khoc mat"),
    "vui": ("haha", "ha ha", "hihi", "hi hi", "hehe", "he he", "yay", "yeah", "tuyet qua", "tuyet voi",
            "vui qua", "hay qua", "chuc mung", "hoan ho", "thich qua", "dinh qua", "xin qua", "dep qua",
            "ngon qua", "cam on", "gioi qua", "thanh cong roi", "lam duoc roi", "hanh phuc"),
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
class Rig:
    """Lớp tách rời của nhân vật tạo bằng app, để khung động xoay tay dần sang tư thế mới thay vì
    đổi cả hình: rig_base.png (thân không tay), arm_l/arm_r.png (tay buông), rig_face[_<bc>].png
    (đầu và mặt), cùng vai và góc tay theo biểu cảm trong nhanvat.json ("rig")."""
    base: Path
    arms: tuple[tuple[Path, tuple[float, float]], ...]
    faces: dict  # biểu cảm (None = bình thường) -> Path
    poses: dict  # biểu cảm -> (góc tay trái, góc tay phải)
    top: tuple[Path, tuple[float, float]] | None = None  # món đội đầu (rig_top.png) và điểm tựa
    swing: tuple[tuple[Path, tuple[float, float], str], ...] = ()  # lớp đung đưa: (ảnh, điểm tựa, "skirt"/"lock")

    @classmethod
    def load(cls, folder: Path) -> "Rig | None":
        try:
            cfg = json.loads((folder / "nhanvat.json").read_text(encoding="utf-8-sig")).get("rig")
            arms = [(float(x), float(y)) for x, y in cfg["arms"]][:2]
            poses = {str(k): (float(v[0]), float(v[1])) for k, v in cfg.get("poses", {}).items()}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            return None
        files = [folder / "rig_base.png", folder / "arm_l.png", folder / "arm_r.png", folder / "rig_face.png"]
        if len(arms) != 2 or not all(f.is_file() for f in files):
            return None
        faces = {None: folder / "rig_face.png"}
        faces.update({k: folder / f"rig_face_{k}.png" for k in EMOTIONS if (folder / f"rig_face_{k}.png").is_file()})
        top = None
        try:
            if (folder / "rig_top.png").is_file() and cfg.get("top"):
                top = (folder / "rig_top.png", (float(cfg["top"][0]), float(cfg["top"][1])))
        except (TypeError, ValueError, IndexError):
            top = None
        swing = []
        for item in cfg.get("swing", []) if isinstance(cfg.get("swing"), list) else []:
            try:
                path = folder / Path(str(item["file"])).name  # chỉ nhận file trong thư mục nhân vật
                kind = str(item["kind"])
                if path.is_file() and kind in ("skirt", "lock"):
                    swing.append((path, (float(item["pivot"][0]), float(item["pivot"][1])), kind))
            except (TypeError, ValueError, KeyError, IndexError):
                continue
        return cls(files[0], ((files[1], arms[0]), (files[2], arms[1])), faces,
                   {k: v for k, v in poses.items() if k in EMOTIONS}, top, tuple(swing))


@dataclass(frozen=True)
class Character:
    body: Path
    mouths: dict[str, Path]
    blink: Path | None
    moods: dict[str, Mood] = field(default_factory=dict)
    looks: dict[str, Path] = field(default_factory=dict)  # "l"/"r" -> lớp mắt liếc
    rig: Rig | None = None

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
        return cls(body, mouths, blink if blink.is_file() else None, moods, looks, Rig.load(folder))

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


@dataclass(frozen=True)
class Motion:
    """Chuyển động trong khung hình (co giãn, nghiêng) cho build_frames.

    phase: lệch nhịp giữa các nhân vật; moves: (từ, đến, biểu cảm) như scenes.Actor.moves;
    springy: độ "dẻo" (slime 1.6, con vật 1.0, nhân vật nửa người 0.35)."""
    phase: float = 0.0
    moves: tuple[tuple[float, float, str], ...] = ()
    springy: float = 1.0
    gestures: tuple[tuple[float, float, str], ...] = ()  # (từ, đến, loại) của acting.Gesture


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
    side = 1 if math.sin(m.phase * 2.3 + 0.5) >= 0 else -1  # mỗi nhân vật nghiêng về một phía quen
    for a, b, kind in m.gestures:
        if not a <= t < b + 0.3:
            continue
        dt, span = t - a, max(0.05, b - a)
        env = _smooth(dt / 0.15) * _smooth((b + 0.3 - t) / 0.3)  # vào và ra êm
        if kind == "nod" and dt < span:  # gật: hai nhịp cúi xuống
            sy -= 0.045 * k * math.sin(math.pi * min(1, dt / span) * 2) ** 2
        elif kind == "shake" and dt < span:  # lắc: qua lại ba lần, nhỏ dần
            angle += 6 * (1 - dt / span) * math.sin(2 * math.pi * 3.2 * dt)
        elif kind == "tilt":  # nghiêng đầu khi hỏi / nghe câu hỏi
            angle += 6 * side * env
            sy += 0.015 * k * env
        elif kind == "beat" and dt < span:  # nhấn: nén rồi bật
            sy += 0.05 * k * math.sin(math.pi * dt / span) - 0.03 * k * _gauss(dt, 0.04)
        elif kind == "think":  # suy nghĩ: lắc lư chậm, hơi chùng
            angle += 3.5 * env * math.sin(2 * math.pi * 0.45 * dt)
            sy -= 0.015 * k * env
        elif kind == "flinch" and dt < span:  # giật mình
            sy += 0.07 * k * math.sin(math.pi * dt / span)
            angle -= 2.5 * side * math.sin(math.pi * dt / span)
    sx += -(sy - 1) * 0.6  # giữ "thể tích": cao lên thì thon lại, bẹp xuống thì bè ra
    return sx, sy, angle


def arm_gesture(m: Motion, t: float) -> tuple[float, float]:
    """Góc tay thêm (trái, phải; dương = dang ra ngoài) theo cử chỉ: hỏi thì nhún vai dang tay,
    nhấn thì vung tay, suy nghĩ thì đưa tay phải lên cằm, giật mình thì tay bật lên."""
    left = right = 0.0
    for a, b, kind in m.gestures:
        if not a <= t < b + 0.3:
            continue
        dt, span = t - a, max(0.05, b - a)
        env = _smooth(dt / 0.15) * _smooth((b + 0.3 - t) / 0.3)
        if kind == "tilt":
            left += 28 * env
            right += 28 * env
        elif kind == "beat" and dt < span:
            bump = 18 * math.sin(math.pi * dt / span)
            left += bump
            right += bump
        elif kind == "think":
            right += 130 * env  # tay phải giơ lên gần mặt
        elif kind == "flinch" and dt < span:
            bump = 40 * math.sin(math.pi * dt / span)
            left += bump
            right += bump
    return left, right


def _smooth(x: float) -> float:
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def _blink_weight(blinks: list[tuple[float, float]], t: float) -> float:
    """Độ nhắm mắt 0..1: khép trong 0.05 s, nhắm, mở ra trong 0.08 s (thay vì bật/tắt một khung)."""
    w = 0.0
    for a, b in blinks:
        if a - 0.05 <= t < a:
            w = max(w, (t - (a - 0.05)) / 0.05)
        elif a <= t < b:
            w = 1.0
        elif b <= t < b + 0.08:
            w = max(w, 1 - (t - b) / 0.08)
    return _smooth(w)


MOOD_SWAP = 0.07  # đổi biểu cảm: chớp mắt, đổi mặt lúc mắt nhắm hẳn (sau chừng ấy giây) rồi mở ra
MOOD_FADE = 0.12  # nhân vật không có Rig (tay vẽ liền thân): hoà hình cũ sang mới trong chừng ấy giây


def _render_motion_frames(char: Character, frames: list[dict], motion: Motion, folder: Path) -> None:
    """Vẽ từng khung bằng QPainter trong khung có lề, co giãn và nghiêng quanh giữa đáy.

    Đổi biểu cảm kiểu hoạt hình: nhân vật chớp mắt, mặt đổi lúc mắt nhắm (không thấy hai mặt chồng
    lên nhau), người nảy nhẹ. Nhân vật có Rig thì tay xoay theo lò xo (vượt nhẹ rồi về) sang góc của
    biểu cảm mới; vui thì vẫy tay, đang nói thì tay đưa nhẹ theo lời. Không có Rig thì hình cũ hoà
    sang hình mới trong MOOD_FADE. Mắt khép/mở và liếc đều chuyển dần qua vài khung."""
    from concurrent.futures import ThreadPoolExecutor

    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QImage, QPainter

    cache: dict[Path, QImage] = {}

    def img(path: Path) -> QImage:
        if path not in cache:
            cache[path] = QImage(str(path))
        return cache[path]

    rig = char.rig
    first = img(char.body)
    w0, h0 = first.width(), first.height()
    W, H = int(w0 * (1 + 2 * PAD_X)) // 2 * 2, int(h0 * (1 + PAD_TOP)) // 2 * 2
    pivot = QPointF(W / 2, H)

    def body_of(mood):
        if rig is not None:
            return rig.faces.get(mood, rig.faces[None])
        return char.moods[mood].body if mood in char.moods else char.body

    def mouth_of(mood, shape):
        m = char.moods.get(mood) if mood else None
        return m.mouths.get(shape, char.mouths[shape]) if m else char.mouths[shape]

    def blink_of(mood):
        return char.moods[mood].blink if mood in char.moods else char.blink

    # 1. Tính trước từng khung (tuần tự: các giá trị được làm mượt theo khung trước).
    dt = frames[1]["t"] - frames[0]["t"] if len(frames) > 1 else 0.04
    lean, opened = 0.0, 0.0
    look_w = {"l": 0.0, "r": 0.0}
    arm = [0.0, 0.0]
    arm_v = [0.0, 0.0]
    hat, hat_v = 0.0, 0.0  # góc lệch của món đội đầu so với đầu (lò xo có quán tính)
    sway, sway_v = 0.0, 0.0  # váy và lọn tóc: lò xo mềm hơn, đung đưa lâu hơn
    flare, flare_v = 0.0, 0.0  # váy xoè ra khi người bẹp xuống, khép lại khi vươn lên
    prev_xf: list[tuple[float, float, float]] = []
    mood_prev, mood_from, mood_t = frames[0]["mood"], None, -10.0
    plan = []
    for n, f in enumerate(frames):
        t, mood, shape = f["t"], f["mood"], f["shape"]
        if mood != mood_prev:
            mood_from, mood_t, mood_prev = mood_prev, t, mood
        since = t - mood_t
        # chớp mắt che lúc đổi mặt: khép trong MOOD_SWAP, mở trong 0.1 s
        swap_blink = _smooth(since / MOOD_SWAP) if since < MOOD_SWAP else _smooth(1 - (since - MOOD_SWAP) / 0.1)
        shown = mood_from if since < MOOD_SWAP else mood  # mặt cũ đến khi mắt nhắm hẳn
        target = {"l": -2.4, "r": 2.4}.get(f["look"], 0.0) * (1 if mood is None else 0.5)
        lean += (target - lean) * min(1.0, dt * 6)
        opened += (f["open"] - opened) * min(1.0, dt * 18)
        for d in "lr":
            want = 1.0 if f["look"] == d and mood is None else 0.0
            look_w[d] += (want - look_w[d]) * min(1.0, dt * 10)
        angles = None
        gesture_arms = arm_gesture(motion, t)
        if rig is not None:
            goal = list(rig.poses.get(mood, (0.0, 0.0))) if mood else [0.0, 0.0]
            angles = []
            for k in range(2):
                # lò xo tắt dần vừa phải: tới góc mới trong ~0.3 s, vượt một chút rồi về
                acc = 260 * (goal[k] - arm[k]) - 24 * arm_v[k]
                arm_v[k] += acc * dt
                arm[k] += arm_v[k] * dt
                out = 1 if k == 0 else -1  # chiều xoay dang tay ra ngoài (tay trái +, tay phải -)
                extra = out * gesture_arms[k]
                if mood == "vui" and abs(goal[k]) > 90:  # tay đang giơ: vẫy
                    extra += 16 * math.sin(2 * math.pi * 2.2 * t)
                elif mood is None:  # đang nói: tay đưa nhẹ theo lời, lúc nghỉ đung đưa rất ít
                    extra += out * (10 * opened + 2 * math.sin(2 * math.pi * t / 3.1 + motion.phase + k))
                angles.append(arm[k] + extra)
        if rig is None:  # tay vẽ liền thân: hoà hình
            fade = _smooth(since / MOOD_FADE)
            plan.append(dict(n=n, mood=mood, mood_from=mood_from if fade < 1 else None, fade=fade))
        else:
            plan.append(dict(n=n, mood=shown, mood_from=None, fade=1.0))
        blink = max(f["blink"], swap_blink if 0 <= since < MOOD_SWAP + 0.1 else 0.0)
        sx, sy, angle = motion_at(motion, t, opened, lean)
        if 0 <= since < 0.3:  # nảy nhẹ khi đổi biểu cảm
            sy -= 0.04 * motion.springy * math.sin(math.pi * since / 0.3)
            sx += 0.025 * motion.springy * math.sin(math.pi * since / 0.3)
        # Món đội đầu trễ nhịp so với người: người nghiêng/xoay thì mũ lệch ngược rồi đung đưa về,
        # người bẹp xuống (chạm đất) thì mũ nghiêng nhẹ một bên.
        if len(prev_xf) >= 2 and dt > 0:
            ang_acc = (angle - 2 * prev_xf[-1][2] + prev_xf[-2][2]) / (dt * dt)
            sy_acc = (sy - 2 * prev_xf[-1][1] + prev_xf[-2][1]) / (dt * dt)
        else:
            ang_acc = sy_acc = 0.0
        side = 1 if math.sin(motion.phase * 2.3 + 0.5) >= 0 else -1
        hat_v += (-140 * hat - 9 * hat_v - 0.85 * ang_acc + side * 30 * sy_acc * motion.springy) * dt
        hat = max(-14.0, min(14.0, hat + hat_v * dt))
        sway_v += (-70 * sway - 4.5 * sway_v - 1.0 * ang_acc + side * 24 * sy_acc * motion.springy) * dt
        sway = max(-18.0, min(18.0, sway + sway_v * dt))
        flare_v += (-160 * flare - 10 * flare_v - 1.6 * sy_acc * motion.springy) * dt
        flare = max(-0.12, min(0.18, flare + flare_v * dt))
        prev_xf.append((sx, sy, angle))
        plan[-1].update(shape=shape, blink=blink, looks=dict(look_w), arms=angles, xf=(sx, sy, angle), hat=hat, sway=sway, flare=flare)
    paths = set()
    for pl in plan:  # nạp ảnh trước khi vẽ song song (QImage dùng chung chỉ để đọc)
        for m in (pl["mood"], pl["mood_from"]):
            paths |= {body_of(m), mouth_of(m, pl["shape"])}
            if blink_of(m):
                paths.add(blink_of(m))
    paths |= set(char.looks.values())
    if rig is not None:
        paths |= {rig.base, *(a for a, _p in rig.arms)}
        if rig.top is not None:
            paths.add(rig.top[0])
        paths |= {path for path, _p, _k in rig.swing}
    for path in paths:
        img(path)

    # 2. Vẽ và ghi khung song song (mỗi luồng vẽ lên ảnh riêng).
    def draw(pl) -> None:
        sx, sy, angle = pl["xf"]
        frame = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
        frame.fill(Qt.GlobalColor.transparent)
        p = QPainter(frame)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.translate(pivot)
        p.rotate(angle)
        p.scale(sx, sy)
        p.translate(-w0 / 2, -h0)

        def layer(path, opacity=1.0):
            if path is not None and opacity > 0.01:
                p.setOpacity(min(1.0, opacity))
                p.drawImage(0, 0, cache[path])

        def eyes(path, weight):  # mí mắt, mắt liếc: bật hẳn hay tắt hẳn, tránh mắt mờ chồng hai lớp
            layer(path if weight >= 0.5 else None)

        mood, old, fade = pl["mood"], pl["mood_from"], pl["fade"]
        def swinging(kind):  # váy: nghiêng hem theo đà và xoè; lọn tóc: xoay quanh gốc
            for path, (px, py), k in rig.swing:
                if k != kind:
                    continue
                p.save()
                p.translate(px, py)
                if k == "skirt":
                    p.shear(-pl["sway"] * 0.012, 0)
                    p.scale(1 + pl["flare"], 1 - pl["flare"] * 0.35)
                else:
                    p.rotate(pl["sway"] * 1.3)
                p.translate(-px, -py)
                layer(path)
                p.restore()

        if rig is not None:
            layer(rig.base)
            swinging("skirt")
            for (path, (ax, ay)), a in zip(rig.arms, pl["arms"]):
                p.save()
                p.translate(ax, ay)
                p.rotate(a)
                p.translate(-ax, -ay)
                layer(path)
                p.restore()
        layer(body_of(old) if old is not None else None)  # mặt/hình cũ mờ dần dưới hình mới
        layer(body_of(mood), fade if old is not None else 1.0)
        layer(mouth_of(mood, pl["shape"]))  # khẩu hình đổi ngay như hoạt hình thường làm
        if mood is None and pl["blink"] < 0.5:
            d = max(pl["looks"], key=pl["looks"].get)
            eyes(char.looks.get(d), pl["looks"][d])
        eyes(blink_of(mood), pl["blink"])
        if rig is not None:
            swinging("lock")
        if rig is not None and rig.top is not None:  # món đội đầu đung đưa quanh điểm tựa
            (path, (tx, ty)) = rig.top
            p.setOpacity(1.0)
            p.translate(tx, ty)
            p.rotate(pl["hat"])
            p.translate(-tx, -ty)
            p.drawImage(0, 0, cache[path])
        p.end()
        if not frame.save(str(folder / f"f_{pl['n']:05d}.png"), "PNG", 70):  # nén vừa: nhanh, ~0.1 MB
            raise OSError(f"Không ghi được khung hình vào {folder}")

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

    def blink_ok(mood) -> bool:
        return bool(char.moods[mood].blink if mood in char.moods else char.blink)
    workdir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix=f"char_{seed:03d}_", dir=workdir))  # không đè khung của lần gọi khác
    composed: dict[tuple[str, bool, str | None], Path] = {}
    motion_frames: list[dict] = []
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
            motion_frames.append(dict(t=t, shape=char.mouth_for(shape), mood=mood, open=_OPEN.get(shape, 0.3),
                                      blink=_blink_weight(blinks, t) if blink_ok(mood) else 0.0,
                                      look=mood_at(gazes, t) if mood is None else None))
            continue
        if st not in composed:
            composed[st] = _compose(char, st[0], st[1], ffmpeg, workdir, st[2], st[3])
        frame = folder / f"f_{n:05d}.png"
        try:
            os.link(composed[st], frame)
        except OSError:  # ổ đĩa không hỗ trợ hard link
            shutil.copyfile(composed[st], frame)
    if motion is not None:
        _render_motion_frames(char, motion_frames, motion, folder)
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
