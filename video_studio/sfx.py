"""Âm thanh theo cảnh cho video hoạt hình: tiếng nền hợp với bối cảnh (chim hót trong rừng, nước
và ếch bên ao, sóng biển, dế kêu ban đêm...) và tiếng động khớp với động tác của nhân vật (nhảy
khi vui, giật nảy khi ngạc nhiên, rung người khi giận, chùng xuống khi buồn).

Mọi âm thanh đều do code này tự tổng hợp (numpy), không dùng file thu âm của ai, nên không vướng
giấy phép hay bản quyền khi đăng video lên kênh. Cùng một kịch bản thì ra đúng cùng một tiếng
(hạt giống ngẫu nhiên cố định theo vị trí cảnh).

Kịch bản chọn tiếng nền bằng dòng `[âm thanh: rừng]` trong cảnh (gộp nhiều tiếng: `rừng + mưa`,
tắt: `[âm thanh: không]`, file riêng: `[âm thanh: tieng_chuong.mp3]`). Cảnh không ghi gì dùng tiếng
hợp với nền vẽ sẵn (BACKGROUND_AMBIENCE); ảnh tự chọn thì không có tiếng nền.
"""

from __future__ import annotations

import math
import re
import subprocess
import unicodedata
import wave
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from .media import NO_WINDOW

SR = 44100
AUDIO_EXTS = {".wav", ".mp3", ".m4a", ".aac", ".ogg", ".flac", ".opus"}

# khoá -> tên hiển thị
AMBIENCES = {
    "rung": "Rừng (chim hót, gió lùa lá)",
    "ao": "Bên ao (nước róc rách, ếch kêu, chim)",
    "suoi": "Suối (nước chảy)",
    "bien": "Biển (sóng vỗ, hải âu)",
    "dem": "Đêm (dế kêu, cú gáy)",
    "lang": "Làng quê (chim sẻ, gió nhẹ)",
    "cong_vien": "Công viên (chim hót, đài phun nước)",
    "lau_dai": "Ngoài lâu đài (gió, cờ bay, chim)",
    "cung_dien": "Trong cung điện (phòng rộng, đài phun nước)",
    "trong_nha": "Trong nhà (phòng yên tĩnh, đồng hồ tích tắc)",
    "thanh_pho": "Thành phố (xe chạy qua)",
    "mua": "Mưa",
    "gio": "Gió",
}
_ALIASES = {
    "rung": "rung", "khu rung": "rung", "rung cay": "rung", "chim": "rung", "chim hot": "rung", "forest": "rung",
    "ao": "ao", "ben ao": "ao", "ho": "ao", "gieng": "ao", "ben gieng": "ao", "nuoc": "ao", "tieng nuoc": "ao",
    "ech": "ao", "ech keu": "ao", "pond": "ao",
    "suoi": "suoi", "con suoi": "suoi", "dong song": "suoi", "nuoc chay": "suoi", "stream": "suoi",
    "bien": "bien", "bo bien": "bien", "bai bien": "bien", "song bien": "bien", "song vo": "bien", "beach": "bien",
    "dem": "dem", "dem trang": "dem", "ban dem": "dem", "de": "dem", "de keu": "dem", "night": "dem",
    "lang": "lang", "lang que": "lang", "ngoi lang": "lang", "village": "lang",
    "cong vien": "cong_vien", "vuon": "cong_vien", "khu vuon": "cong_vien", "dai phun nuoc": "cong_vien",
    "park": "cong_vien",
    "lau dai": "lau_dai", "ngoai lau dai": "lau_dai", "castle": "lau_dai",
    "cung dien": "cung_dien", "trong cung dien": "cung_dien", "trong lau dai": "cung_dien", "palace": "cung_dien",
    "trong nha": "trong_nha", "nha": "trong_nha", "phong": "trong_nha", "lop hoc": "trong_nha",
    "dong ho": "trong_nha", "indoor": "trong_nha",
    "thanh pho": "thanh_pho", "pho": "thanh_pho", "duong pho": "thanh_pho", "xe co": "thanh_pho", "city": "thanh_pho",
    "mua": "mua", "troi mua": "mua", "rain": "mua",
    "gio": "gio", "gio thoi": "gio", "wind": "gio",
}
_OFF = {"khong", "tat", "im lang", "khong co", "none", "off"}

# nền vẽ sẵn (backgrounds.SCENES) -> tiếng nền. Nền mới: thêm một dòng ở đây (khoá trong AMBIENCES,
# hoặc vài khoá nối bằng "+"); nền không có trong bảng thì không có tiếng nền trừ khi kịch bản ghi.
BACKGROUND_AMBIENCE = {
    "lau_dai": "lau_dai",
    "rung": "rung",
    "ao": "ao",
    "lang": "lang",
    "cung_dien": "cung_dien",
    "bien": "bien",
    "dem": "dem",
    # các nền mới (lớp học, thành phố, công viên, phòng ngủ, phòng khách)
    "lop_hoc": "trong_nha",
    "thanh_pho": "thanh_pho",
    "cong_vien": "cong_vien",
    "phong_ngu": "trong_nha",
    "phong_khach": "trong_nha",
}

# độ to (RMS) của tiếng nền trước khi nhân với âm lượng người dùng chọn: nhỏ hơn lời đọc chừng 25 dB
AMBIENCE_RMS = 0.022
DUCK = 0.5  # hạ tiếng nền còn một nửa (-6 dB) lúc có lời
FADE = 0.6  # giây, hoà tiếng nền giữa hai cảnh khác tiếng


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("_", " ")
    return " ".join(re.sub(r"[^\w\s]", " ", s).split())


TAG = re.compile(r"^\s*\[\s*(?:âm thanh|am thanh|tiếng nền|tieng nen|sound)\s*:\s*(.*?)\s*\]\s*$", re.IGNORECASE)


def tag_value(row: str) -> str | None:
    """Chữ sau dấu hai chấm nếu `row` là dòng `[âm thanh: ...]`, không thì None."""
    m = TAG.match(unicodedata.normalize("NFC", row))
    return m.group(1) if m else None


def parse(value: str) -> tuple[str, ...] | Path:
    """"rừng + mưa" -> ("rung", "mua"); "không" -> (); "chuong.mp3" -> Path. Sai tên -> ValueError."""
    value = value.strip()
    if Path(value).suffix.lower() in AUDIO_EXTS:
        return Path(value)
    if _plain(value) in _OFF or not value:
        return ()
    keys = []
    for part in re.split(r"\s*[+,&]\s*|\s+và\s+|\s+va\s+", value):
        if not part.strip():
            continue
        key = _ALIASES.get(_plain(part)) or (_plain(part).replace(" ", "_") if _plain(part).replace(" ", "_")
                                               in AMBIENCES else None)
        if key is None:
            raise ValueError(f"Không có tiếng nền “{part.strip()}”. Các tiếng có sẵn: {names()}; "
                             "hoặc ghi tên file âm thanh của bạn, hoặc “không” để tắt.")
        if key not in keys:
            keys.append(key)
    return tuple(keys)


def names() -> str:
    return ", ".join(v.split(" (")[0].lower() for v in AMBIENCES.values())


def for_background(key: str | None) -> tuple[str, ...]:
    if not key or key not in BACKGROUND_AMBIENCE:
        return ()
    return tuple(k for k in BACKGROUND_AMBIENCE[key].split("+") if k in AMBIENCES)


# ---------- tiện ích tổng hợp ----------

def _t(n: int) -> np.ndarray:
    return np.arange(n) / SR


def _band(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Lọc thông dải bằng FFT (mép dốc mềm để không vang chuông). lo=0: thông thấp; hi=None: thông cao."""
    n = len(x)
    if n == 0:
        return x
    spec = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / SR)
    gain = np.ones_like(f)
    if lo > 0:
        gain *= 1 / (1 + (lo / np.maximum(f, 1e-3)) ** 4)
    if hi:
        gain *= 1 / (1 + (f / hi) ** 4)
    return np.fft.irfft(spec * gain, n)


def _pink(n: int, rng: np.random.Generator) -> np.ndarray:
    """Tiếng ồn hồng (êm hơn ồn trắng, giống tiếng gió, nước ở xa)."""
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec /= np.sqrt(np.maximum(f, 20))
    x = np.fft.irfft(spec, n)
    return x / (np.std(x) + 1e-9)


def _wander(n: int, rate: float, rng: np.random.Generator, lo: float = 0.0, hi: float = 1.0) -> np.ndarray:
    """Đường cong chậm ngẫu nhiên trong [lo, hi], đổi hướng chừng `rate` lần mỗi giây (gió giật...)."""
    ctrl = 200  # tính ở 200 điểm/giây rồi nội suy, nhanh hơn làm mượt trên từng mẫu
    m = max(2, int(n / SR * ctrl) + 2)
    k = max(2, int(n / SR * rate) + 3)
    y = np.interp(np.arange(m), np.linspace(0, m, k), rng.uniform(lo, hi, k))
    w = max(1, int(ctrl / rate / 2)) // 2 * 2 + 1
    kernel = np.hanning(w + 2)[1:-1]
    y = np.convolve(np.pad(y, w // 2, mode="edge"), kernel / kernel.sum(), mode="valid")[:m]
    return np.interp(np.arange(n), np.arange(m) * SR / ctrl, y)


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = _t(n)
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-np.maximum(0, t - attack) / max(decay, 1e-4))


def _bell(n: int) -> np.ndarray:
    return np.sin(np.pi * np.arange(n) / max(1, n - 1)) ** 2


def _tone(freq: np.ndarray, harmonics: tuple[float, ...] = (1.0,), phase: float = 0.0) -> np.ndarray:
    """Âm có tần số thay đổi theo thời gian (mảng Hz), cộng các hoạ âm với biên độ cho trước."""
    ph = 2 * np.pi * np.cumsum(freq) / SR + phase
    out = np.zeros_like(ph)
    for k, a in enumerate(harmonics, 1):
        if a:
            out += a * np.sin(k * ph)
    return out


def _reverb(x: np.ndarray, seconds: float, wet: float, rng: np.random.Generator, bright: float = 4000) -> np.ndarray:
    """Vang phòng/không gian đơn giản: chập với đuôi ồn tắt dần."""
    n = int(seconds * SR)
    ir = rng.standard_normal(n) * np.exp(-_t(n) * 6.9 / seconds)
    ir = _band(ir, 150, bright)
    ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
    size = 1 << int(math.ceil(math.log2(len(x) + n)))
    y = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[:len(x)]
    return (1 - wet) * x + wet * y


class _Stereo:
    def __init__(self, n: int):
        self.buf = np.zeros((2, n))

    def add(self, sig: np.ndarray, at: float, gain: float = 1.0, pan: float = 0.0) -> None:
        """Đặt âm mono `sig` tại giây `at`, `pan` từ -1 (trái) tới 1 (phải), giữ độ to khi lia."""
        i = int(round(at * SR))
        if i >= self.buf.shape[1] or i + len(sig) <= 0:
            return
        a, b = max(0, -i), min(len(sig), self.buf.shape[1] - i)
        ang = (max(-1.0, min(1.0, pan)) + 1) * math.pi / 4
        self.buf[0, i + a:i + b] += sig[a:b] * gain * math.cos(ang)
        self.buf[1, i + a:i + b] += sig[a:b] * gain * math.sin(ang)

    def bed(self, left: np.ndarray, right: np.ndarray, gain: float = 1.0) -> None:
        self.buf[0] += left[:self.buf.shape[1]] * gain
        self.buf[1] += right[:self.buf.shape[1]] * gain


def _events(seconds: float, per_sec: float, rng: np.random.Generator, start: float = 0.0) -> list[float]:
    """Thời điểm các sự kiện ngẫu nhiên (trung bình `per_sec` lần mỗi giây)."""
    out, t = [], start + rng.exponential(1 / per_sec) * 0.5
    while t < seconds:
        out.append(t)
        t += rng.exponential(1 / per_sec)
    return out


# ---------- các tiếng lẻ ----------

def _bird(rng: np.random.Generator, species: dict) -> np.ndarray:
    """Một câu hót: vài nốt líu lo, mỗi nốt lướt cao độ và rung nhanh."""
    parts = []
    notes = int(rng.integers(species["notes"][0], species["notes"][1] + 1))
    base = species["f"] * rng.uniform(0.94, 1.06)
    for k in range(notes):
        d = rng.uniform(*species["dur"])
        n = int(d * SR)
        x = np.linspace(0, 1, n)
        shape = species["shape"]
        if shape == "up":
            curve = 0.75 + 0.5 * x
        elif shape == "down":
            curve = 1.25 - 0.5 * x
        elif shape == "trill":
            curve = 1 + 0.08 * np.sin(2 * np.pi * 6 * x)
        else:  # lên rồi xuống
            curve = 0.8 + 0.45 * np.sin(np.pi * x)
        drift = 1 + species.get("step", 0) * k
        freq = base * drift * curve * (1 + 0.05 * np.sin(2 * np.pi * species["vib"] * _t(n)))
        parts.append(_tone(freq, (1.0, 0.12, 0.03)) * np.sin(np.pi * x) ** 1.5)
        gap = int(rng.uniform(*species["gap"]) * SR)
        parts.append(np.zeros(gap))
    return np.concatenate(parts) if parts else np.zeros(1)


_BIRDS = [
    dict(f=3200, notes=(3, 6), dur=(0.05, 0.09), gap=(0.03, 0.07), shape="arch", vib=30),
    dict(f=4300, notes=(2, 4), dur=(0.04, 0.07), gap=(0.02, 0.05), shape="up", vib=45),
    dict(f=2400, notes=(2, 3), dur=(0.12, 0.2), gap=(0.06, 0.1), shape="down", vib=18, step=-0.06),
    dict(f=5200, notes=(6, 10), dur=(0.02, 0.035), gap=(0.012, 0.025), shape="trill", vib=60),
]


def _frog(rng: np.random.Generator, pitch: float) -> np.ndarray:
    """Tiếng ếch "ộp ộp": hai tiếng ngắn, mỗi tiếng là chuỗi xung trầm."""
    parts = []
    for k in range(int(rng.integers(2, 4))):
        d = rng.uniform(0.11, 0.16)
        n = int(d * SR)
        t = _t(n)
        f = pitch * (1 + 0.15 * np.sin(np.pi * t / d)) * (1 - 0.06 * k)
        body = _tone(f, (1, 0.6, 0.45, 0.3, 0.18, 0.1))
        pulses = (0.5 + 0.5 * np.sin(2 * np.pi * rng.uniform(32, 42) * t)) ** 3
        parts += [body * pulses * np.sin(np.pi * t / d) ** 0.7, np.zeros(int(rng.uniform(0.08, 0.14) * SR))]
    x = np.concatenate(parts)
    return _band(x, 120, 2200) / (np.max(np.abs(x)) + 1e-9)


def _gull(rng: np.random.Generator) -> np.ndarray:
    parts = []
    for _ in range(int(rng.integers(2, 4))):
        d = rng.uniform(0.25, 0.38)
        n = int(d * SR)
        x = np.linspace(0, 1, n)
        f = rng.uniform(1300, 1600) * (1 - 0.38 * x ** 1.5)
        sig = _tone(f, (1, 0.5, 0.35, 0.2)) * np.sin(np.pi * np.minimum(1, x * 1.15)) ** 0.8
        parts += [sig, np.zeros(int(rng.uniform(0.05, 0.12) * SR))]
    x = np.concatenate(parts)
    return x / (np.max(np.abs(x)) + 1e-9)


def _owl(rng: np.random.Generator) -> np.ndarray:
    parts = []
    for d, gap in ((0.42, 0.35), (0.22, 0.1), (0.5, 0.0)):
        n = int(d * SR)
        x = np.linspace(0, 1, n)
        f = 360 * rng.uniform(0.97, 1.03) * (1.03 - 0.06 * x)
        parts += [_tone(f, (1, 0.08)) * np.sin(np.pi * x) ** 1.2, np.zeros(int(gap * SR))]
    return np.concatenate(parts)


def _bubble(rng: np.random.Generator, f0: float) -> np.ndarray:
    """Tiếng bọt nước: âm ngắn tần số tăng dần, tắt nhanh (mô hình bọt khí Minnaert)."""
    d = rng.uniform(0.02, 0.07)
    n = int(d * SR)
    t = _t(n)
    f = f0 * (1 + rng.uniform(1.5, 4.0) * t / d * 0.5)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / (d / 3.5)) * np.clip(t / 0.002, 0, 1)


def _tick(rng: np.random.Generator, f: float) -> np.ndarray:
    n = int(0.03 * SR)
    x = _band(rng.standard_normal(n), f * 0.7, f * 1.4) * _env(n, 0.0005, 0.004)
    return x / (np.max(np.abs(x)) + 1e-9)


# ---------- tiếng nền ----------

def _wind_bed(n: int, rng: np.random.Generator, strength: float = 1.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    gust = _wander(n, 0.12, rng, 0.25, 1.0) ** 1.5
    left = _band(_pink(n, rng), 60, 650) * gust
    right = _band(_pink(n, rng), 60, 650) * np.roll(gust, int(0.4 * SR))
    whistle = _band(rng.standard_normal(n), 500, 1100) * gust ** 2 * 0.25
    return (left + whistle) * strength, (right + whistle) * strength, gust


def _leaves(n: int, rng: np.random.Generator, gust: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    def side():
        flutter = 0.6 + 0.4 * _wander(n, 7, rng)
        return _band(rng.standard_normal(n), 2500, 9000) * gust ** 2.5 * flutter
    return side(), side()


def _birds(st: _Stereo, seconds: float, rng: np.random.Generator, rate: float, species: list[int],
           gain: float = 1.0) -> None:
    layer = _Stereo(st.buf.shape[1])
    for at in _events(seconds, rate, rng):
        sp = _BIRDS[species[int(rng.integers(len(species)))]]
        layer.add(_bird(rng, sp), at, gain * rng.uniform(0.25, 1.0), rng.uniform(-0.85, 0.85))
    for ch in (0, 1):
        layer.buf[ch] = _reverb(layer.buf[ch], 0.9, 0.3, rng, bright=6000)
    st.buf += layer.buf


def _water(n: int, seconds: float, rng: np.random.Generator, rate: float, lo: float, hi: float,
           wash: float) -> _Stereo:
    st = _Stereo(n)
    for at in _events(seconds, rate, rng):
        f0 = math.exp(rng.uniform(math.log(lo), math.log(hi)))
        st.add(_bubble(rng, f0), at, rng.uniform(0.15, 1.0) ** 2, rng.uniform(-0.7, 0.7))
    flow = lambda: _band(_pink(n, rng), 250, 1800) * (0.6 + 0.4 * _wander(n, 3, rng))
    st.bed(flow(), flow(), wash)
    return st


def _ambience(key: str, seconds: float, rng: np.random.Generator) -> np.ndarray:
    """Một lớp tiếng nền dài `seconds` giây, mảng (2, n), độ to RMS khoảng AMBIENCE_RMS."""
    n = max(1, int(seconds * SR))
    st = _Stereo(n)
    if key in ("rung", "lang", "lau_dai", "gio"):
        strength = {"rung": 0.5, "lang": 0.35, "lau_dai": 0.8, "gio": 1.0}[key]
        left, right, gust = _wind_bed(n, rng, strength)
        st.bed(left, right)
        if key in ("rung", "lang"):
            ll, lr = _leaves(n, rng, gust)
            st.bed(ll, lr, 0.35 if key == "rung" else 0.2)
        if key == "lau_dai":  # cờ bay phần phật trên tháp
            flap = _band(rng.standard_normal(n), 300, 1600) * (0.5 + 0.5 * np.sin(2 * np.pi * 9 * _t(n))) ** 2
            st.add(flap * gust ** 2, 0, 0.18, 0.35)
        if key != "gio":
            rate, species, gain = {"rung": (0.9, [0, 1, 2, 3], 1.6), "lang": (1.1, [1, 3, 0], 1.3),
                                   "lau_dai": (0.3, [0, 2], 1.0)}[key]
            _birds(st, seconds, rng, rate, species, gain)
    elif key == "ao":
        water = _water(n, seconds, rng, 9, 500, 1800, 0.35)
        st.buf += water.buf * 1.2
        for k, at in enumerate(_events(seconds, 0.22, rng, start=0.8)):
            st.add(_frog(rng, 330 if k % 2 else 470), at, rng.uniform(0.5, 0.9), -0.5 if k % 2 else 0.4)
        _birds(st, seconds, rng, 0.25, [0, 2], 0.9)
    elif key == "cong_vien":
        left, right, gust = _wind_bed(n, rng, 0.25)
        st.bed(left, right)
        fountain = _water(n, seconds, rng, 45, 700, 2600, 0.7)
        for ch in (0, 1):
            st.buf[ch] += _reverb(fountain.buf[ch], 0.6, 0.25, rng) * 0.6
        _birds(st, seconds, rng, 0.8, [0, 1, 3], 1.5)
    elif key == "suoi":
        st.buf += _water(n, seconds, rng, 70, 600, 3000, 1.0).buf
    elif key == "bien":
        period = rng.uniform(6.5, 8.5)
        t = _t(n)
        swell = np.zeros(n)
        crash = np.zeros(n)
        start = -rng.uniform(0, period)
        while start < seconds:
            p = period * rng.uniform(0.85, 1.15)
            x = (t - start) / p
            inside = (x >= 0) & (x < 1)
            # sóng dâng lên rồi rút, về 0 ở cuối để nối êm với con sóng sau
            rise = np.where(x < 0.55, (x / 0.55) ** 2, np.exp(-(x - 0.55) * 4) * (1 - x) / 0.45)
            swell += np.where(inside, rise, 0)
            after = np.maximum(0, (x - 0.5) * p)  # giây kể từ lúc sóng vỡ
            crash += np.where(inside & (x >= 0.5), np.minimum(1, after / 0.25) * np.exp(-after * 1.4) * (1 - x) * 2, 0)
            start += p
        for ch in (0, 1):
            roar = _band(_pink(n, rng), 50, 900) * (0.25 + swell)
            hiss = _band(rng.standard_normal(n), 1200, 7000) * (0.05 + crash) * 0.55
            st.buf[ch] += roar + hiss
        for at in _events(seconds, 0.07, rng, start=2):
            st.add(_gull(rng), at, rng.uniform(0.12, 0.25), rng.uniform(-0.8, 0.8))
    elif key == "dem":
        left, right, _ = _wind_bed(n, rng, 0.15)
        st.bed(left, right)
        for k in range(3):  # ba chú dế ở ba chỗ, mỗi chú một nhịp
            f = rng.uniform(4200, 5200)
            rate = rng.uniform(1.6, 2.4)
            pulse = rng.uniform(26, 34)
            t = _t(n)
            ph = rng.uniform(0, 1)
            g = (t * rate + ph) % 1
            span = 3.5 / pulse * rate  # mỗi lần kêu 3-4 nhịp, vào ra êm cho khỏi lách tách
            group = np.where(g < span, np.sin(np.pi * np.minimum(g / span, 1)) ** 2, 0)
            pulses = (0.5 + 0.5 * np.sin(2 * np.pi * pulse * t)) ** 4
            chirp = np.sin(2 * np.pi * f * t) * pulses * group * (0.6 + 0.4 * _wander(n, 0.3, rng))
            st.add(_band(chirp, 2000, 9000), 0, [0.35, 0.22, 0.14][k], [-0.6, 0.5, 0.05][k])
        for at in _events(seconds, 0.08, rng, start=3):
            st.add(_owl(rng), at, rng.uniform(0.25, 0.45), rng.uniform(-0.6, 0.6))
    elif key in ("cung_dien", "trong_nha"):
        for ch in (0, 1):
            st.buf[ch] += _band(_pink(n, rng), 40, 280) * 0.5 + _band(rng.standard_normal(n), 3000, 9000) * 0.02
        if key == "cung_dien":
            fountain = _water(n, seconds, rng, 40, 700, 2500, 0.5)
            for ch in (0, 1):
                st.buf[ch] += _reverb(_band(fountain.buf[ch], 0, 2500), 2.0, 0.6, rng) * 0.35
        else:
            for k in range(int(seconds) + 1):
                st.add(_tick(rng, 3000 if k % 2 else 2300), k + 0.2, 0.06, 0.45)
    elif key == "thanh_pho":
        for ch in (0, 1):
            st.buf[ch] += _band(_pink(n, rng), 30, 220) * (0.6 + 0.4 * _wander(n, 0.2, rng))
        for at in _events(seconds, 0.3, rng):
            d = rng.uniform(2.5, 4.0)
            m = int(d * SR)
            car = _band(_pink(m, rng), 120, rng.uniform(1200, 2500)) * _bell(m) ** 1.5
            way = 1 if rng.random() < 0.5 else -1
            for ch, sign in ((0, -1), (1, 1)):  # xe chạy từ bên này sang bên kia
                pan = np.linspace(-way, way, m) * sign
                st.add(car * (0.55 + 0.45 * pan), at, rng.uniform(0.6, 1.4), -1 if ch == 0 else 1)
    elif key == "mua":
        for ch in (0, 1):
            st.buf[ch] += _band(_pink(n, rng), 400, 9000) * (0.85 + 0.15 * _wander(n, 0.3, rng))
            st.buf[ch] += _band(_pink(n, rng), 40, 300) * 0.4
        drops = _Stereo(n)
        for at in _events(seconds, 25, rng):
            drops.add(_tick(rng, rng.uniform(1500, 4500)), at, rng.uniform(0.2, 1.0) ** 2, rng.uniform(-0.9, 0.9))
        st.buf += drops.buf * 0.6
    rms = float(np.sqrt(np.mean(st.buf ** 2))) + 1e-9
    return st.buf * (AMBIENCE_RMS / rms)


# ---------- tiếng động tác ----------

def _hop(rng: np.random.Generator) -> np.ndarray:
    """Nhảy lên: tiếng "búp" vút lên cao, kiểu phim hoạt hình."""
    d = 0.16
    n = int(d * SR)
    x = np.linspace(0, 1, n)
    f = 260 * rng.uniform(0.95, 1.08) * (1 + 2.0 * x ** 1.4)
    return _tone(f, (1, 0.25, 0.08)) * np.sin(np.pi * x) ** 0.6 * (1 - 0.4 * x)


def _land(rng: np.random.Generator) -> np.ndarray:
    """Chạm đất: tiếng "bịch" mềm."""
    n = int(0.12 * SR)
    t = _t(n)
    thump = np.sin(2 * np.pi * np.cumsum(140 * np.exp(-t * 18) + 55) / SR) * _env(n, 0.002, 0.04)
    puff = _band(rng.standard_normal(n), 100, 900) * _env(n, 0.001, 0.02) * 0.5
    return thump + puff


def _boing(rng: np.random.Generator) -> np.ndarray:
    """Giật nảy (ngạc nhiên): tiếng "boing" lò xo rung rồi tắt."""
    d = 0.5
    n = int(d * SR)
    t = _t(n)
    f = 300 * rng.uniform(0.95, 1.05) * (1 + 0.6 * np.minimum(1, t / 0.05)) \
        * (1 + 0.22 * np.sin(2 * np.pi * 13 * t) * np.exp(-t * 5))
    return _tone(f, (1, 0.35, 0.12)) * _env(n, 0.004, 0.16)


def _grr(rng: np.random.Generator) -> np.ndarray:
    """Giận rung người: tiếng "rrr" trầm, rung đúng nhịp 9 lần/giây như hình, tắt dần trong 0.6 s."""
    d = 0.62
    n = int(d * SR)
    t = _t(n)
    body = _tone(np.full(n, 82.0 * rng.uniform(0.95, 1.05)), (1, 0.8, 0.6, 0.45, 0.3, 0.2, 0.12))
    body = body * (0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * 9 * t)) ** 2)
    return _band(body, 60, 1200) * np.clip(t / 0.03, 0, 1) * np.clip(1 - t / d, 0, 1)


def _sad(rng: np.random.Generator) -> np.ndarray:
    """Buồn chùng xuống: hai nốt "ưm ưm" trượt xuống, nhẹ nhàng."""
    parts = []
    for f0, f1, d in ((392, 370, 0.32), (349, 300, 0.62)):
        n = int(d * SR)
        x = np.linspace(0, 1, n)
        f = (f0 + (f1 - f0) * x ** 1.5) * (1 + 0.012 * np.sin(2 * np.pi * 5.5 * _t(n)))
        parts.append(_tone(f, (1, 0.3, 0.15, 0.06)) * np.sin(np.pi * x) ** 0.8)
    return _band(np.concatenate(parts), 0, 2000)


# Động tác theo biểu cảm khớp với hình (scenes._move_y / lipsync.motion_at): vui nhảy hai nhịp
# 0.4 s (bật lên ở 0 và 0.4 s, chạm đất ở 0.4 và 0.8 s), ngạc nhiên vụt lên và tiếp đất ở 0.47 s,
# giận rung trong 0.6 s đầu câu, buồn chùng xuống trong 0.6 s.
_ACTIONS = {
    "vui": ((0.0, _hop, 0.55), (0.4, _land, 0.5), (0.4, _hop, 0.45), (0.8, _land, 0.55)),
    "ngac": ((0.0, _boing, 0.6), (0.47, _land, 0.45)),
    "gian": ((0.0, _grr, 0.55),),
    "buon": ((0.05, _sad, 0.32),),
}
ACTION_PEAK = 0.22  # đỉnh tiếng động tác so với lời đọc (khoảng 0.9)


@dataclass
class SceneSound:
    """Tiếng của một cảnh trong phần nội dung (giây tính từ đầu phần nội dung)."""
    start: float
    duration: float
    ambience: tuple[str, ...] | Path = ()  # khoá AMBIENCES hoặc file âm thanh của người dùng
    speech: list[tuple[float, float]] = field(default_factory=list)  # lúc có lời, để hạ tiếng nền


@dataclass(frozen=True)
class Hit:
    at: float  # giây bắt đầu động tác, tính từ đầu phần nội dung
    mood: str  # khoá biểu cảm: vui, ngac, gian, buon
    pan: float = 0.0  # vị trí nhân vật trong khung, -1 trái .. 1 phải


def _load_file(path: Path, seconds: float, ffmpeg: str) -> np.ndarray:
    """Đọc file âm thanh của người dùng (lặp lại cho đủ dài), đưa về độ to của tiếng nền."""
    n = max(1, int(seconds * SR))
    raw = subprocess.run([ffmpeg, "-v", "error", "-stream_loop", "-1", "-i", str(path), "-t", f"{seconds:.3f}",
                          "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"], capture_output=True, check=False,
                         creationflags=NO_WINDOW)
    if raw.returncode != 0 or not raw.stdout:
        raise ValueError(f"Không đọc được file âm thanh {path}: {raw.stderr.decode('utf-8', 'replace').strip()}")
    x = np.frombuffer(raw.stdout, dtype="<i2").astype(np.float64).reshape(-1, 2).T / 32768
    out = np.zeros((2, n))
    out[:, :min(n, x.shape[1])] = x[:, :n]
    rms = float(np.sqrt(np.mean(out ** 2)))
    return out * (AMBIENCE_RMS * 1.4 / rms) if rms > 1e-5 else out


CHUNK = 30.0  # giây: tiếng nền dài được tạo từng khúc (đỡ tốn bộ nhớ), khúc sau hoà vào khúc trước
CHUNK_FADE = 1.5


def _ambience_span(keys: tuple[str, ...], seconds: float, seed: list[int]) -> np.ndarray:
    """Tiếng nền (gộp các khoá) dài `seconds`: video dài được tạo từng khúc CHUNK giây, mỗi khúc một
    hạt giống khác nên không nghe lặp lại, nối bằng hoà tiếng giữ nguyên độ to."""
    def make(length: float, part: int) -> np.ndarray:
        return sum(_ambience(key, length, np.random.default_rng([*seed, part, i, sum(map(ord, key))]))
                   for i, key in enumerate(keys)) / math.sqrt(len(keys))
    if seconds <= CHUNK + CHUNK_FADE:
        return make(seconds, 0)
    n = max(1, int(seconds * SR))
    out = np.zeros((2, n), dtype=np.float32)
    xf = int(CHUNK_FADE * SR)
    part, pos = 0, 0.0
    while pos < seconds - 1e-6:
        length = min(CHUNK + CHUNK_FADE, seconds - pos)
        layer = make(length, part)
        m = layer.shape[1]
        w = np.ones(m)
        if part > 0:
            w[:min(xf, m)] = np.sin(np.linspace(0, np.pi / 2, xf))[:min(xf, m)]
        if pos + length < seconds - 1e-6:
            w[m - xf:] = np.cos(np.linspace(0, np.pi / 2, xf))
        i = int(pos * SR)
        out[:, i:i + m] += (layer * w)[:, :n - i]
        pos += CHUNK
        part += 1
    return out


def _fade_window(n: int, fade_in: int, fade_out: int) -> np.ndarray:
    w = np.ones(n)
    if fade_in:
        w[:fade_in] = np.sin(np.linspace(0, np.pi / 2, fade_in)) ** 2
    if fade_out:
        w[n - fade_out:] = np.cos(np.linspace(0, np.pi / 2, fade_out)) ** 2
    return w


def _duck_curve(n: int, speech: list[tuple[float, float]]) -> np.ndarray:
    mask = np.zeros(n, dtype=np.float32)
    for a, b in speech:
        mask[max(0, int(a * SR)):max(0, int(b * SR))] = 1
    # vào nhanh (0.15 s) ra chậm (0.4 s): làm mượt bằng trung bình trượt hai lần
    step = 200
    small = mask[::step]
    for width in (int(0.15 * SR / step), int(0.4 * SR / step)):
        k = np.ones(max(1, width)) / max(1, width)
        small = np.convolve(np.pad(small, (len(k) // 2, len(k) - 1 - len(k) // 2), mode="edge"), k, mode="valid")
    small = np.clip(small * 1.6, 0, 1)
    curve = np.interp(np.arange(n), np.arange(len(small)) * step, small)
    return 1 - (1 - DUCK) * curve


def build_track(scenes: list[SceneSound], hits: list[Hit], total: float, out: Path, ffmpeg: str = "ffmpeg",
                *, seed: int = 0, gain: float = 1.0) -> Path | None:
    """Ghi track tiếng nền + tiếng động tác dài `total` giây ra WAV (stereo 44.1 kHz). Không có gì để
    nghe thì trả về None. Các cảnh liền nhau cùng tiếng nền được nối liền một mạch, khác tiếng thì
    hoà sang nhau trong FADE giây; tiếng nền nhỏ đi khi có lời."""
    n = max(1, int(total * SR))
    mix = np.zeros((2, n), dtype=np.float32)
    any_sound = False
    runs: list[list[SceneSound]] = []
    for s in scenes:
        if runs and runs[-1][-1].ambience == s.ambience:
            runs[-1].append(s)
        else:
            runs.append([s])
    for k, run in enumerate(runs):
        amb = run[0].ambience
        if not amb:
            continue
        any_sound = True
        a = max(0.0, run[0].start - FADE / 2)
        b = min(total, run[-1].start + run[-1].duration + FADE / 2)
        seconds = b - a
        layer = _load_file(amb, seconds, ffmpeg) if isinstance(amb, Path) else _ambience_span(amb, seconds, [seed, k])
        m = layer.shape[1]
        fi = int(FADE * SR) if a > 0 else int(0.3 * SR)
        fo = int(FADE * SR) if b < total else int(0.5 * SR)
        layer = layer * _fade_window(m, min(fi, m // 2), min(fo, m // 2))
        i = int(a * SR)
        mix[:, i:i + m] += layer[:, :n - i]
    speech = [sp for s in scenes for sp in s.speech]
    if any_sound:
        mix *= _duck_curve(n, speech)
    acts = _Stereo(0)
    acts.buf = mix  # tiếng động tác cộng thẳng vào bản trộn (sau khi hạ tiếng nền), không tốn thêm bộ nhớ
    for j, hit in enumerate(sorted(hits, key=lambda h: h.at)):
        rng = np.random.default_rng([seed, 7919, j])
        for dt, make, level in _ACTIONS.get(hit.mood, ()):
            sig = make(rng)
            sig = sig / (np.max(np.abs(sig)) + 1e-9)
            acts.add(sig, hit.at + dt, level * ACTION_PEAK, hit.pan * 0.6)
            any_sound = True
    if not any_sound:
        return None
    mix *= gain
    peak = float(np.max(np.abs(mix)))
    if peak > 0.98:
        mix *= 0.98 / peak
    pcm = (np.clip(mix.T, -1, 1) * 32767).astype("<i2")
    out = Path(out)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return out


def preview(key: str, out: Path, seconds: float = 8.0, volume: float = 1.0) -> Path:
    """File nghe thử một tiếng nền (hoặc "hanh_dong": lần lượt các tiếng động tác). Tiếng nền được
    nâng lên ngang mức lời đọc cho dễ nghe; trong video nó nhỏ hơn nhiều."""
    if key == "hanh_dong":
        hits = [Hit(0.3 + 1.4 * k, mood, (-0.5, 0.5)[k % 2]) for k, mood in enumerate(("vui", "ngac", "gian", "buon"))]
        return build_track([], hits, 6.2, out, gain=3.0 * volume) or out
    return build_track([SceneSound(0, seconds, (key,))], [], seconds, out, gain=6.0 * volume) or out
