"""Giọng đọc tiếng Việt chạy trên máy (không cần mạng) bằng mô hình Piper qua sherpa-onnx.

Hai mô hình, mỗi mô hình tải một lần về `~/.video_studio/piper` khi dùng lần đầu (hoặc đặt sẵn trong
thư mục `piper` cạnh app để dùng hoàn toàn không mạng):
- `vi_VN-vais1000-medium`: một giọng nữ (dữ liệu VAIS-1000, CC BY 4.0 theo model card), lấy từ bản
  phát hành của sherpa-onnx trên GitHub. Các giọng "trẻ con", "trầm" là giọng này đổi cao độ.
- `vi_VN-csa-voice-piper-v3-medium` của CakeByVPBank trên HuggingFace (MIT theo model card): 5 giọng,
  4 nữ (3 miền Bắc, 1 miền Nam) và 1 nam miền Bắc. Model card ghi dữ liệu huấn luyện là giọng tổng hợp
  từ các mô hình nhân bản giọng, không nói giọng gốc của ai. Mô hình này chỉ có file .onnx và .onnx.json
  nên app tự tạo tokens.txt, ghi thêm thông tin sherpa-onnx cần vào file .onnx, và tải riêng bộ dữ liệu
  phát âm espeak-ng.
Hai mô hình tiếng Việt khác của Piper (vivos, 25hours_single) bị bỏ qua: chúng được huấn luyện không có
dấu thanh nên đọc sai nhiều từ.

Piper không trả mốc thời gian từng từ, nên mỗi vế câu (ngắt ở dấu câu) được tạo riêng: biết chính
xác vế bắt đầu và kết thúc ở đâu, còn các từ trong vế chia theo độ dài chữ."""

from __future__ import annotations

import hashlib
import json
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
from typing import Callable

from .captions import Cue
from .media import NO_WINDOW, app_root, require_ffmpeg


@dataclass(frozen=True)
class PiperModel:
    folder: str  # thư mục của mô hình trong ~/.video_studio/piper
    onnx: str
    size_mb: int  # dung lượng tải về (để báo người dùng)
    url: str = ""  # gói .tar.bz2 dựng sẵn cho sherpa-onnx (có tokens.txt và espeak-ng-data)
    sha256: str = ""
    # Hoặc mô hình Piper thô: các file (tên, url, sha256), thường là .onnx và .onnx.json
    files: tuple[tuple[str, str, str], ...] = ()


ESPEAK = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/espeak-ng-data.tar.bz2",
          "4135ccf82e1f40613491c0874d4945ae9e9c7840933d8e25a6f9e003d9ebf533")

VAIS1000 = PiperModel(
    folder="vits-piper-vi_VN-vais1000-medium", onnx="vi_VN-vais1000-medium.onnx", size_mb=67,
    url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-vi_VN-vais1000-medium.tar.bz2",
    sha256="fa1367710767d36ed5cf13b4a449e20c35ffd12791c2e47c2e64142bfa55551a")

_CSA = ("https://huggingface.co/CakeByVPBank/piper-pgl-v4-vi_VN-version39_epoch39/resolve/"
        "8ea50134bea762f6a1faac671e1a33c41871289c/vi_VN-csa-voice-piper-v3-medium.onnx")
CSA5 = PiperModel(
    folder="vi_VN-csa-voice-piper-v3-medium", onnx="vi_VN-csa-voice-piper-v3-medium.onnx", size_mb=85,
    files=(("vi_VN-csa-voice-piper-v3-medium.onnx", _CSA,
            "99424831c88afec929eba3aef83a1b3d92f261b0bdc771bc2458f7f1ba63b6d2"),
           ("vi_VN-csa-voice-piper-v3-medium.onnx.json", _CSA + ".json",
            "919c6f45f16e6549e5f72ae4961bf191abbb661830574e7786ab13da496a408e")))


@dataclass(frozen=True)
class OfflineVoice:
    label: str
    model: PiperModel
    base_hz: float  # cao độ trung bình đo được của giọng, để đổi "+20Hz" thành tỉ lệ
    sid: int = 0  # số thứ tự người đọc trong mô hình nhiều giọng
    pitch: float = 1.0  # tỉ lệ đổi cao độ (giữ nguyên tốc độ)
    speed: float = 1.0


# Tên giọng theo cùng dạng với Edge TTS (vi-VN-...) để nhanvat.json và preset cũ không phải đổi gì.
OFFLINE_VOICES = {
    "vi-VN-NgocLanOffline": OfflineVoice("Ngọc Lan (nữ miền Bắc, offline)", CSA5, 232, sid=0),
    "vi-VN-MinhAnhOffline": OfflineVoice("Minh Anh (nữ miền Bắc, giọng chắc, offline)", CSA5, 235, sid=1),
    "vi-VN-QuangHuyOffline": OfflineVoice("Quang Huy (nam miền Bắc, offline)", CSA5, 167, sid=2),
    "vi-VN-ThuHaOffline": OfflineVoice("Thu Hà (nữ miền Bắc, offline)", CSA5, 240, sid=3),
    "vi-VN-YenNhiOffline": OfflineVoice("Yến Nhi (nữ miền Nam, offline)", CSA5, 251, sid=4),
    "vi-VN-QuangHuyTramOffline": OfflineVoice("Quang Huy giọng trầm (offline)", CSA5, 167, sid=2, pitch=0.85,
                                              speed=0.95),
    "vi-VN-MaiOffline": OfflineVoice("Mai (nữ, offline)", VAIS1000, 248),
    "vi-VN-MaiTreConOffline": OfflineVoice("Mai giọng trẻ con (offline)", VAIS1000, 248, pitch=1.25, speed=1.05),
    "vi-VN-MaiTramOffline": OfflineVoice("Mai giọng trầm (offline)", VAIS1000, 248, pitch=0.82, speed=0.95),
}


class OfflineTTSError(RuntimeError):
    """Lỗi giọng offline, kèm thông điệp dễ hiểu."""


def is_offline(voice: str) -> bool:
    return voice in OFFLINE_VOICES


def models_dir() -> Path:
    return Path(os.environ.get("VSTUDIO_PIPER_DIR") or Path.home() / ".video_studio" / "piper")


def _roots() -> tuple[Path, Path]:
    return models_dir(), app_root() / "piper"


def _find_model(m: PiperModel) -> Path | None:
    for root in _roots():
        d = root / m.folder
        if (d / m.onnx).is_file() and (d / "tokens.txt").is_file():
            return d
    return None


def _find_espeak(model_dir: Path) -> Path | None:
    """Bộ phát âm espeak-ng: trong thư mục mô hình (gói dựng sẵn) hoặc dùng chung cho mọi mô hình."""
    for d in (model_dir, *_roots()):
        if (d / "espeak-ng-data" / "phontab").is_file():
            return d / "espeak-ng-data"
    return None


_download_lock = threading.Lock()


Report = Callable[[int, int], None]  # (đã tải, tổng số byte) của lượt tải giọng offline


def _download(url: str, sha256: str, dest: Path, size_mb: int, report: Report | None = None,
              cancel: threading.Event | None = None) -> None:
    h = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=60) as r, open(dest, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0) or size_mb << 20
            done = 0
            while chunk := r.read(1 << 20):
                if cancel is not None and cancel.is_set():
                    from .pipeline import Cancelled  # import muộn: pipeline import module này
                    raise Cancelled()
                h.update(chunk)
                f.write(chunk)
                done += len(chunk)
                if report is not None:
                    report(done, max(total, done))
    except OSError as e:
        raise OfflineTTSError(
            f"Không tải được giọng offline (khoảng {size_mb} MB, chỉ cần tải một lần). Kiểm tra mạng, "
            f"hoặc tải {url} về máy và đặt vào thư mục \"piper\" cạnh app (xem README). Chi tiết: {e}") from e
    if h.hexdigest() != sha256:
        raise OfflineTTSError("File giọng offline tải về bị hỏng (sai mã kiểm tra). Thử lại sau.")


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        out.append((n & 0x7F) | (0x80 if n > 0x7F else 0))
        n >>= 7
        if not n:
            return bytes(out)


def _onnx_metadata(entries: dict[str, str]) -> bytes:
    """Mã protobuf của các mục ModelProto.metadata_props (trường 14). Protobuf cho phép nối thêm trường
    vào cuối message, nên ghi nối vào file .onnx là thêm được thông tin mà không cần thư viện onnx."""
    out = bytearray()
    for k, v in entries.items():
        kb, vb = k.encode(), v.encode()
        entry = b"\x0a" + _varint(len(kb)) + kb + b"\x12" + _varint(len(vb)) + vb
        out += b"\x72" + _varint(len(entry)) + entry
    return bytes(out)


def _prepare_raw_piper(m: PiperModel, folder: Path) -> None:
    """Biến mô hình Piper thô (.onnx + .onnx.json) thành dạng sherpa-onnx đọc được."""
    cfg = json.loads((folder / (m.onnx + ".json")).read_text(encoding="utf-8"))
    with open(folder / "tokens.txt", "w", encoding="utf-8", newline="\n") as f:
        for sym, ids in cfg["phoneme_id_map"].items():
            for i in ids:
                f.write(f"{sym} {i}\n")
    meta = {"model_type": "vits", "comment": "piper", "language": "Vietnamese",
            "voice": cfg.get("espeak", {}).get("voice", "vi"), "has_espeak": "1",
            "n_speakers": str(cfg.get("num_speakers", 1)), "sample_rate": str(cfg["audio"]["sample_rate"])}
    with open(folder / m.onnx, "ab") as f:
        f.write(_onnx_metadata(meta))


def _fetch_into_place(root: Path, folder: str, fill) -> None:
    """Tải và chuẩn bị trong thư mục tạm rồi mới đổi tên: tải dở không để lại mô hình hỏng."""
    root.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".dl_", dir=root))
    try:
        fill(tmp)
        if (root / folder).exists():
            shutil.rmtree(root / folder)
        os.replace(tmp / folder, root / folder)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _untar(url: str, sha256: str, size_mb: int, report: Report | None = None,
           cancel: threading.Event | None = None):
    def fill(tmp: Path) -> None:
        archive = tmp / "download.tar.bz2"
        _download(url, sha256, archive, size_mb, report, cancel)
        with tarfile.open(archive, "r:bz2") as t:
            t.extractall(tmp, filter="data")
    return fill


def ensure_model(m: PiperModel, report: Report | None = None,
                 cancel: threading.Event | None = None) -> tuple[Path, Path]:
    """Trả về (thư mục mô hình, thư mục espeak-ng-data), tải về nếu chưa có (một lần, kiểm tra SHA-256).
    `report(đã tải, tổng)`: tiến độ tải, để giao diện không đứng im vài phút ở lần đầu."""
    with _download_lock:  # nhiều câu thoại được tạo cùng lúc: chỉ một luồng tải
        if not _find_model(m):
            if m.files:
                def fill(tmp: Path) -> None:
                    (tmp / m.folder).mkdir()
                    for name, url, sha in m.files:
                        _download(url, sha, tmp / m.folder / name, m.size_mb, report, cancel)
                    _prepare_raw_piper(m, tmp / m.folder)
                _fetch_into_place(models_dir(), m.folder, fill)
            else:
                _fetch_into_place(models_dir(), m.folder, _untar(m.url, m.sha256, m.size_mb, report, cancel))
        found = _find_model(m)
        if not found:
            raise OfflineTTSError(f"Tải giọng offline xong nhưng thiếu file {m.onnx}.")
        if not _find_espeak(found):
            _fetch_into_place(models_dir(), "espeak-ng-data", _untar(*ESPEAK, 8, report, cancel))
        espeak = _find_espeak(found)
        if not espeak:
            raise OfflineTTSError("Thiếu bộ phát âm espeak-ng-data của giọng offline.")
        return found, espeak


def is_ready(m: PiperModel) -> bool:
    found = _find_model(m)
    return bool(found and _find_espeak(found))


def prepare(voices, progress: Callable[[float, str], None] | None = None,
            cancel: threading.Event | None = None) -> None:
    """Tải trước mô hình của các giọng offline sắp dùng mà máy chưa có, báo tiến độ theo MB.
    Không gọi thì lần đọc đầu tiên vẫn tự tải, nhưng không ai biết app đang tải hay bị treo."""
    models = {OFFLINE_VOICES[v].model for v in voices if v in OFFLINE_VOICES}
    for m in sorted((m for m in models if not is_ready(m)), key=lambda m: m.folder):
        def report(done: int, total: int, m=m) -> None:
            if progress is not None:
                progress(done / total, f"Tải giọng offline lần đầu (chỉ một lần): {done >> 20}/{total >> 20} MB")
        ensure_model(m, report, cancel)


_engines: dict[str, tuple[object, threading.Lock]] = {}
_engines_lock = threading.Lock()


def _engine(m: PiperModel):
    with _engines_lock:
        if m.folder not in _engines:
            try:
                import sherpa_onnx  # import muộn để app vẫn chạy khi chưa cài
            except ImportError as e:
                raise OfflineTTSError("Chưa cài thư viện sherpa-onnx (pip install \"sherpa-onnx<2\").") from e
            d, espeak = ensure_model(m)
            cfg = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
                vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=str(d / m.onnx), tokens=str(d / "tokens.txt"),
                                                           data_dir=str(espeak)),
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


def _atempo(x: float) -> str:
    """Chuỗi bộ lọc atempo, mỗi khâu trong khoảng 0.5–2 (FFmpeg cũ chỉ nhận khoảng này)."""
    parts = []
    while x > 2.0:
        parts.append(2.0)
        x /= 2.0
    while x < 0.5:
        parts.append(0.5)
        x /= 0.5
    parts.append(x)
    return ",".join(f"atempo={p:.5f}" for p in parts)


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
    # Tốc độ đổi bằng FFmpeg (atempo) thay vì tham số của mô hình: mô hình CSA gần như không theo
    # tham số tốc độ (model card cũng ghi vậy), còn atempo cho mọi giọng cùng một kết quả.
    tempo = max(0.5, min(2.0, v.speed * (1 + _ratio(rate, r"([+-]\d{1,3})%") / 100)))
    factor = max(0.5, min(2.0, v.pitch * (v.base_hz + _ratio(pitch, r"([+-]\d{1,4})Hz")) / v.base_hz))
    tts, lock = _engine(v.model)
    pieces, words, t, sr = [], [], 0.0, 22050
    for clause in (c for c in _CLAUSE.split(text.strip()) if c.strip()):
        if not re.search(r"\w", clause):
            continue
        with lock:  # một mô hình dùng chung cho mọi luồng
            audio = tts.generate(clause, sid=v.sid, speed=1.0)
        sr = audio.sample_rate
        x = _trim(np.asarray(audio.samples, dtype=np.float32), sr)
        if not len(x):
            continue
        words += _word_cues(clause, t / tempo, (t + len(x) / sr) / tempo)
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
        af = (f"asetrate={sr * factor:.0f},aresample=44100,{_atempo(tempo / factor)}"
              if abs(factor - 1) > 1e-3 else f"aresample=44100,{_atempo(tempo)}")
        try:
            subprocess.run([ffmpeg, "-y", "-v", "error", "-i", str(wav), "-af", af, "-ac", "1",
                            "-b:a", "128k", str(out_path)], check=True, capture_output=True,
                           creationflags=NO_WINDOW)
        except subprocess.CalledProcessError as e:
            err = e.stderr.decode("utf-8", "replace").strip()[-300:]
            raise OfflineTTSError(f"FFmpeg không ghi được giọng offline: {err}") from e
    return words
