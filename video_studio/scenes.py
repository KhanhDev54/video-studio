"""Hoạt hình theo cảnh: kịch bản -> từng cảnh (ảnh + lời đọc) -> ảnh chuyển động -> ghép video.

Định dạng kịch bản: các cảnh cách nhau bởi một dòng trống. Dòng đầu của cảnh có thể là
[tên_ảnh.png] để chọn ảnh (đường dẫn tương đối tính theo thư mục ảnh). Cảnh không ghi ảnh
lấy ảnh tiếp theo chưa dùng trong thư mục, hết ảnh thì dùng lại ảnh của cảnh trước.

Hội thoại: dòng "Tên: lời thoại" do nhân vật cùng tên trong thư mục dàn nhân vật nói (giọng,
khẩu hình riêng). Dòng không có tên nối tiếp lời của dòng trước; "Kể:" là lời người dẫn chuyện.

    [bo_song.png]
    Ngày xửa ngày xưa, bên bờ sông có hai người bạn.
    Mèo: Hôm nay mình đi câu cá nhé!
    Chó: Được thôi,
    nhưng nhớ mang theo bánh mì.
"""

from __future__ import annotations

import re
import shutil
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from . import captions, lipsync, thumbnail, voice
from .media import probe, require_ffmpeg
from .pipeline import Progress, _check, _noop, _run, check_inputs, finish_video, write_srt
from .settings import RenderSettings

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
MOTIONS = ("zoom_in", "pan_right", "zoom_out", "pan_left")
NARRATOR_TAGS = {"kể", "dẫn truyện", "người kể", "người dẫn chuyện"}
LINE_GAP = 0.25  # nghỉ giữa hai câu thoại, giây
TTS_WORKERS = 4  # số câu tạo giọng cùng lúc (Edge TTS chạy trên mạng, chủ yếu là chờ)
_IMAGE_TAG = re.compile(r"^\s*\[(.+?)\]\s*$")
_CHAPTER = re.compile(r"^\s*#\s+(\S.*)$")
_SPEAKER = re.compile(r"^\s*([^:：]{1,30})\s*[:：]\s*(.*)$")


@dataclass(frozen=True)
class Line:
    speaker: str | None  # khoá nhân vật (viết thường) hoặc None = người dẫn chuyện
    text: str


@dataclass(frozen=True)
class Scene:
    lines: tuple[Line, ...]
    image: Path
    chapter: str | None = None  # dòng "# Tên chương" ở đầu cảnh: mở một chương YouTube

    @property
    def text(self) -> str:
        return " ".join(l.text for l in self.lines)

    @property
    def speakers(self) -> list[str]:
        return list(dict.fromkeys(l.speaker for l in self.lines if l.speaker))


def find_images(folder: str | Path) -> list[Path]:
    if not str(folder).strip() or not Path(folder).is_dir():
        return []
    return sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in IMAGE_EXTS and p.is_file())


def _plain(name: str) -> str:
    """Bỏ dấu tiếng Việt để nhận cả khi kịch bản gõ thiếu dấu ("Meo:" cho nhân vật "Mèo")."""
    s = unicodedata.normalize("NFD", name.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if not unicodedata.combining(c))


def _loose(name: str) -> str:
    """Chỉ giữ chữ, số, khoảng trắng, "-" và "_" như tên thư mục nhân vật app tạo ra: nhân vật tên
    "Mr. Bean" được lưu thành thư mục "Mr Bean" nhưng kịch bản vẫn gõ "Mr. Bean:"."""
    return " ".join("".join(c if c.isalnum() or c in "-_" else " " for c in name).split())


def _speaker_lookup(speakers: set[str]) -> dict[str, str | None]:
    """Tên trong kịch bản -> khoá nhân vật (None = người dẫn chuyện). Tên không dấu hoặc bỏ dấu câu
    chỉ được nhận khi nó trỏ tới đúng một nhân vật."""
    table: dict[str, str | None] = {t: None for t in NARRATOR_TAGS}
    variants: dict[str, set[str]] = {}
    for key in speakers:
        for form in {_loose(key), _plain(key), _plain(_loose(key))}:
            variants.setdefault(form, set()).add(key)
    for form, keys in variants.items():
        if len(keys) == 1 and form not in table:
            table[form] = next(iter(keys))
    table.update({k: k for k in speakers})
    return table


def _find_speaker(lookup: dict[str, str | None], raw: str) -> tuple[bool, str | None]:
    """(có khớp không, khoá nhân vật) cho phần tên trước dấu ":" của một dòng kịch bản."""
    name = lipsync.speaker_key(raw)
    for form in (name, _loose(name)):
        if form and form in lookup:
            return True, lookup[form]
    return False, None


def _parse_lines(raw: list[str], speakers: set[str]) -> tuple[Line, ...]:
    lines: list[Line] = []
    lookup = _speaker_lookup(speakers)
    for row in (r.strip() for r in raw):
        if not row:
            continue
        m = _SPEAKER.match(row)
        found, key = _find_speaker(lookup, m.group(1)) if m else (False, None)
        if found:
            lines.append(Line(key, m.group(2).strip()))
        elif lines:  # dòng nối tiếp lời của người đang nói
            lines[-1] = Line(lines[-1].speaker, f"{lines[-1].text} {row}".strip())
        else:
            lines.append(Line(None, row))
    return tuple(l for l in lines if l.text)


def parse_script(script: str, image_dir: str | Path = "", speakers: set[str] | frozenset = frozenset()
                 ) -> list[Scene]:
    """`speakers`: tên nhân vật (viết thường) được nhận là người nói trong dòng "Tên: lời"."""
    script = unicodedata.normalize("NFC", script.replace("\r\n", "\n"))
    blocks = [b.strip() for b in re.split(r"\n\s*\n", script) if b.strip()]
    if not blocks:
        raise ValueError("Kịch bản trống. Mỗi cảnh là một đoạn, các cảnh cách nhau bởi một dòng trống.")
    folder = Path(image_dir) if str(image_dir).strip() else None
    pool = find_images(folder) if folder else []
    scenes: list[Scene] = []
    for n, block in enumerate(blocks, 1):
        lines = block.splitlines()
        chapter: str | None = None
        while lines and (_CHAPTER.match(lines[0]) or _IMAGE_TAG.match(lines[0]) and len(lines) > 1
                         and _CHAPTER.match(lines[1])):
            k = 0 if _CHAPTER.match(lines[0]) else 1  # "# chương" đứng trước hoặc sau dòng [ảnh]
            chapter = _CHAPTER.match(lines[k]).group(1).strip()
            del lines[k]
        lines = lines or [""]  # cảnh chỉ có tên chương: cảnh trống (dài seconds_per_scene)
        image: Path | None = None
        m = _IMAGE_TAG.match(lines[0])
        if m:
            lines = lines[1:]
            image = Path(m.group(1).strip())
            if not image.is_absolute() and folder is not None:
                image = folder / image
            if not image.is_file():
                raise ValueError(f"Cảnh {n}: không tìm thấy ảnh {image}")
            if image in pool:
                pool.remove(image)
        elif pool:
            image = pool.pop(0)
        elif scenes:
            image = scenes[-1].image
        else:
            raise ValueError(f"Cảnh {n} chưa có ảnh: ghi [tên_ảnh] ở dòng đầu hoặc chọn thư mục ảnh.")
        scenes.append(Scene(_parse_lines(lines, {lipsync.speaker_key(k) for k in speakers}), image, chapter))
    return scenes


def script_warnings(script: str, cast_names: list[str]) -> list[str]:
    """Dòng trông như "Tên: lời" nhưng tên không khớp nhân vật nào trong dàn (thường do gõ sai).
    Không chặn việc dựng: dòng đó vẫn được đọc nguyên văn như lời nối tiếp."""
    if not cast_names:
        return []
    lookup = _speaker_lookup({lipsync.speaker_key(n) for n in cast_names})
    script = unicodedata.normalize("NFC", script.replace("\r\n", "\n"))
    blocks = [b for b in re.split(r"\n\s*\n", script) if b.strip()]
    out: list[str] = []
    for n, block in enumerate(blocks, 1):
        for row in block.splitlines():
            m = _SPEAKER.match(row)
            if not m or not m.group(2).strip() or _IMAGE_TAG.match(row):
                continue
            raw = m.group(1).strip()
            words = raw.split()
            if (_find_speaker(lookup, raw)[0] or not 1 <= len(words) <= 3 or not raw[0].isupper()
                    or any(c.isdigit() for c in raw)):
                continue
            out.append(f"Cảnh {n}: “{raw}:” không khớp nhân vật nào ({', '.join(cast_names)}), "
                       "dòng này sẽ được đọc nguyên văn.")
    return out


def check_script(settings: RenderSettings) -> list[str]:
    """Cảnh báo về kịch bản trước khi dựng (xem script_warnings). Lỗi thật để render_scenes báo."""
    folder = Path(settings.scene.character_dir) if settings.scene.character_dir.strip() else None
    if folder is None or not folder.is_dir() or (folder / "body.png").is_file():
        return []
    try:
        names = [m.name for m in lipsync.load_cast(folder).values()]
    except (OSError, ValueError):
        return []
    return script_warnings(settings.scene.script, names)


def _motion_filter(motion: str, w: int, h: int, fps: int, frames: int, zoom: float) -> str:
    """Ảnh -> `frames` khung hình WxH. Phóng ảnh lên 2 lần trước khi zoompan cho chuyển động mượt."""
    W, H = w * 2, h * 2
    fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1"
    n = max(1, frames - 1)
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    if motion == "zoom_in":
        z, x, y = f"1+{zoom}*on/{n}", cx, cy
    elif motion == "zoom_out":
        z, x, y = f"{1 + zoom}-{zoom}*on/{n}", cx, cy
    elif motion == "pan_right":
        z, x, y = f"{1 + zoom}", f"(iw-iw/zoom)*on/{n}", cy
    elif motion == "pan_left":
        z, x, y = f"{1 + zoom}", f"(iw-iw/zoom)*(1-on/{n})", cy
    else:
        z, x, y = "1", "0", "0"
    return f"{fill},zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={w}x{h}:fps={fps}"


@dataclass
class Actor:
    """Một nhân vật xuất hiện trong cảnh: khung hình đã dựng, vị trí và có lật ngang không."""
    frames: Path
    x: str
    flip: bool = False
    talk: list[tuple[float, float]] = field(default_factory=list)  # các khoảng nhân vật đang nói
    phase: float = 0.0  # lệch nhịp thở giữa các nhân vật


def _actor_y(actor: Actor, height: int, motion: bool) -> str:
    """Vị trí dọc theo thời gian: đứng ở đáy khung, thở nhẹ, nhún đầu khi nói. Chỉ dịch xuống
    (phần dưới lấn ra ngoài khung) để nhân vật nửa người không lộ mép cắt ở đáy."""
    if not motion:
        return "H-h"
    breath = max(1.0, height * 0.012)
    y = f"H-h+{breath:.1f}*(1+sin(2*PI*t/2.6+{actor.phase:.2f}))/2"
    if actor.talk:
        speaking = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in actor.talk)
        y += f"+{max(1.0, height * 0.025):.1f}*abs(sin(2*PI*t*2.2))*min(1,{speaking})"
    return f"'{y}'"


def _positions(n: int, side: str, width: int) -> list[str]:
    margin = int(width * 0.04)
    if n == 1:
        return [{"left": str(margin), "center": "(W-w)/2"}.get(side, f"W-w-{margin}")]
    return [f"{margin}+{i}*(W-2*{margin}-w)/{n - 1}" for i in range(n)]


def _needs_flip(faces: str | None, index: int, count: int, side: str) -> bool:
    """Lật để nhân vật quay mặt vào giữa khung. `faces` là hướng nhìn trong hình vẽ gốc."""
    if faces not in ("left", "right"):
        return False
    pos = (index / (count - 1)) if count > 1 else {"left": 0.0, "center": 0.5}.get(side, 1.0)
    if pos == 0.5:
        return False
    want = "right" if pos < 0.5 else "left"
    return faces != want


def _render_scene(ffmpeg: str, scene: Scene, motion: str, duration: float, voice_path: Path | None,
                  settings: RenderSettings, out: Path, cancel: threading.Event | None,
                  actors: list[Actor] = ()) -> None:
    """`actors`: các nhân vật (chuỗi khung từ lipsync.build_frames) phủ lên cảnh theo thứ tự."""
    o, sc = settings.output, settings.scene
    frames = max(1, round(duration * o.fps))
    bg = _motion_filter(motion, o.width, o.height, o.fps, frames, sc.zoom if sc.motion else 0)
    ch = max(2, int(o.height * sc.character_height) // 2 * 2)
    # Nhiều nhân vật trong khung hẹp (9:16): thu nhỏ để mỗi người vừa phần ngang của mình, không
    # đứng chồng lên nhau. Cho lấn 25% vì hình nhân vật thường có viền trong suốt hai bên.
    fit = ""
    if len(actors) > 1:
        slot = max(2, int((o.width - 2 * int(o.width * 0.04)) / len(actors) * 1.25) // 2 * 2)
        fit = f",scale='min(iw,{slot})':-2"
    graph = [f"[0:v]{bg}[b0]"]
    for i, actor in enumerate(actors):
        flip = ",hflip" if actor.flip else ""
        graph.append(f"[{i + 2}:v]scale=-2:{ch}{fit}{flip},format=rgba[c{i}]")
        y = _actor_y(actor, ch, sc.character_motion)
        graph.append(f"[b{i}][c{i}]overlay=x={actor.x}:y={y}:format=auto[b{i + 1}]")
    tail = f"[b{len(actors)}]"
    fade = min(sc.fade, duration / 3)
    if fade > 0:
        tail += f"fade=t=in:d={fade:.3f},fade=t=out:st={duration - fade:.3f}:d={fade:.3f},"
    else:
        tail += "null,"
    graph.append(tail + "format=yuv420p[v]")
    # -pattern_type none: tên ảnh có ký tự % không bị hiểu nhầm là chuỗi ảnh.
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "image2", "-pattern_type", "none", "-i", str(scene.image)]
    if voice_path is not None:
        cmd += ["-i", str(voice_path)]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    for actor in actors:
        cmd += ["-framerate", str(o.fps), "-start_number", "0", "-i", str(actor.frames)]
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "1:a:0",
            "-af", f"aresample=44100,aformat=channel_layouts=stereo,apad,atrim=0:{duration:.3f}",
            "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
            "-r", str(o.fps), "-c:a", "aac", "-b:a", "128k", str(out)]
    _run(cmd, cancel)


@dataclass
class _SpokenLine:
    line: Line
    start: float
    path: Path | None = None
    duration: float = 0.0
    words: list[captions.Cue] = field(default_factory=list)


def _voice_for(line: Line, cast: dict[str, lipsync.CastMember], settings: RenderSettings
               ) -> tuple[str, str, str, float]:
    v = settings.voice
    m = cast.get(line.speaker) if line.speaker else None
    if m is None:
        return v.voice, v.rate, v.pitch, v.volume
    return m.voice or v.voice, m.rate or v.rate, m.pitch or v.pitch, m.volume * v.volume


def _mix_lines(ffmpeg: str, spoken: list[_SpokenLine], volumes: list[float], out: Path) -> None:
    """Đặt từng câu thoại vào đúng thời điểm (adelay) rồi trộn thành một track."""
    inputs, graph = [], []
    for i, (sp, vol) in enumerate(zip(spoken, volumes)):
        inputs += ["-i", str(sp.path)]
        ms = int(round(sp.start * 1000))
        graph.append(f"[{i}:a]aresample=44100,aformat=channel_layouts=stereo,volume={vol},"
                     f"adelay={ms}|{ms}[l{i}]")
    graph.append("".join(f"[l{i}]" for i in range(len(spoken)))
                 + f"amix=inputs={len(spoken)}:duration=longest:normalize=0[a]")
    _run([ffmpeg, "-y", "-v", "error", *inputs, "-filter_complex", ";".join(graph),
          "-map", "[a]", str(out)], None)


def _make_thumbnail(ffmpeg: str, first: Scene, narrator: lipsync.Character | None,
                    cast: dict[str, lipsync.CastMember], settings: RenderSettings, work: Path,
                    video: Path) -> Path | None:
    sc = settings.scene
    text = sc.thumbnail_text.strip() or settings.title.text.strip() or first.text[:60]
    if not text:
        return None
    char = narrator
    if char is None and first.speakers:
        char = cast[first.speakers[0]].character
    pose = lipsync._compose(char, char.mouth_for("D"), False, ffmpeg, work) if char is not None else None
    o = settings.output
    size = thumbnail.YOUTUBE_SIZE if o.width >= o.height else thumbnail.YOUTUBE_SIZE[::-1]
    return thumbnail.make_thumbnail(first.image, text, video.with_name(video.stem + "_thumbnail.jpg"),
                                    settings.title, pose, size)


def _synthesize_all(scenes: list[Scene], cast: dict[str, lipsync.CastMember], settings: RenderSettings,
                    work: Path, progress: Progress, cancel: threading.Event | None
                    ) -> dict[tuple[int, int], tuple[Path, list[captions.Cue], float]]:
    """Tạo giọng cho mọi câu thoại, vài câu cùng lúc. Trả về (cảnh, câu) -> (file, mốc từ, độ dài)."""
    jobs = [(n, k, line) for n, scene in enumerate(scenes) for k, line in enumerate(scene.lines)]

    def one(n: int, k: int, line: Line):
        _check(cancel)
        name, rate, pitch, _vol = _voice_for(line, cast, settings)
        path = work / f"line_{n:03d}_{k:02d}.mp3"
        words = voice.synthesize(line.text, name, rate, path, pitch=pitch)
        return path, words, probe(path).duration

    out: dict[tuple[int, int], tuple[Path, list[captions.Cue], float]] = {}
    if not jobs:
        return out
    pool = ThreadPoolExecutor(max_workers=min(TTS_WORKERS, len(jobs)))
    try:
        futures = {pool.submit(one, n, k, line): (n, k) for n, k, line in jobs}
        for done, fut in enumerate(as_completed(futures), 1):
            out[futures[fut]] = fut.result()  # lỗi của một câu (vd. mất mạng) dừng cả lượt dựng
            progress(0.25 * done / len(jobs), f"Tạo giọng đọc {done}/{len(jobs)}")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    return out


def _chapter_ts(seconds: float) -> str:
    s = int(seconds)
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"


def chapters_text(scenes: list[Scene], starts: list[float]) -> str:
    """Danh sách chương dán vào mô tả YouTube ("00:00 Mở đầu"...). Chương đầu luôn ở 00:00."""
    marks = [(t, sc.chapter) for sc, t in zip(scenes, starts) if sc.chapter]
    if not marks:
        return ""
    if int(marks[0][0]) > 0:
        marks.insert(0, (0.0, "Mở đầu"))
    marks[0] = (0.0, marks[0][1])
    return "".join(f"{_chapter_ts(t)} {title}\n" for t, title in marks)


def write_chapters(scenes: list[Scene], starts: list[float], video: Path) -> Path | None:
    text = chapters_text(scenes, starts)
    if not text:
        return None
    path = video.with_name(video.stem + "_chuong.txt")
    path.write_text(text, encoding="utf-8")
    return path


def render_scenes(settings: RenderSettings, out_path: str | Path, *, progress: Progress = _noop,
                  cancel: threading.Event | None = None) -> Path:
    """Dựng video hoạt hình từ settings.scene. Voice (nếu bật) đọc riêng từng câu với giọng của
    người nói và quyết định độ dài cảnh; phụ đề lấy mốc từng từ, không có voice thì chia đều.

    Thư mục nhân vật có body.png: một nhân vật đọc mọi lời. Thư mục chứa nhiều thư mục con có
    body.png: dàn nhân vật cho hội thoại, ai được gọi tên trong cảnh thì xuất hiện trong cảnh đó."""
    sc, v = settings.scene, settings.voice
    narrator: lipsync.Character | None = None
    cast: dict[str, lipsync.CastMember] = {}
    if sc.character_dir.strip():
        folder = Path(sc.character_dir)
        if (folder / "body.png").is_file():
            narrator = lipsync.Character.load(folder)
        else:
            cast = lipsync.load_cast(folder)
            if not cast:
                raise ValueError(f"Thư mục {folder} không có body.png hoặc thư mục nhân vật con nào")
    scenes = parse_script(sc.script, sc.image_dir, set(cast))
    check_inputs(settings)
    fixed_cues = captions.load_srt(settings.subtitle.srt_file) if settings.subtitle.srt_file.strip() else None
    use_tts = v.enabled and v.source == "tts"
    if v.enabled and not use_tts:
        raise ValueError("Chế độ hoạt hình hiện chỉ hỗ trợ giọng AI (Edge TTS) hoặc tắt voice.")
    ffmpeg, _ = require_ffmpeg()
    fps = settings.output.fps
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="vstudio_scenes_"))
    try:
        parts: list[Path] = []
        cues: list[captions.Cue] = []
        t = 0.0
        starts: list[float] = []
        voiced = _synthesize_all(scenes, cast, settings, work, progress, cancel) if use_tts else {}
        for n, scene in enumerate(scenes):
            _check(cancel)
            progress((0.25 if use_tts else 0) + (0.6 if use_tts else 0.85) * n / len(scenes),
                     f"Cảnh {n + 1}/{len(scenes)}")
            # 1. Lời thoại: mỗi câu một file, đặt nối tiếp nhau với khoảng nghỉ LINE_GAP.
            spoken: list[_SpokenLine] = []
            pos = 0.0
            per_line = max(0.5, sc.seconds_per_scene) / max(1, len(scene.lines))
            for k, line in enumerate(scene.lines):
                sp = _SpokenLine(line, pos)
                if use_tts:
                    sp.path, sp.words, sp.duration = voiced[n, k]
                    line_cues = captions.group_words(sp.words, settings.subtitle.max_words)
                else:
                    sp.duration = per_line
                    line_cues = captions.even_cues(line.text, per_line, settings.subtitle.max_words)
                cues += [captions.Cue(c.start + t + pos, c.end + t + pos, c.text) for c in line_cues]
                spoken.append(sp)
                pos += sp.duration + (LINE_GAP if use_tts else 0)
            duration = max(0.5, (pos - (LINE_GAP if use_tts and spoken else 0)) + (sc.pause if use_tts else 0))
            if not scene.lines:
                duration = max(0.5, sc.seconds_per_scene)

            voice_path: Path | None = None
            if use_tts and spoken:
                voice_path = work / f"voice_{n:03d}.wav"
                _mix_lines(ffmpeg, spoken, [_voice_for(sp.line, cast, settings)[3] for sp in spoken], voice_path)

            # 2. Nhân vật: ai nói thì miệng cử động trong câu của mình, còn lại đứng nghỉ.
            def mouths(owner) -> list[lipsync.MouthCue]:
                out: list[lipsync.MouthCue] = []
                for sp in spoken:
                    if sp.path is None or not owner(sp.line):
                        continue
                    out += [lipsync.MouthCue(c.start + sp.start, c.end + sp.start, c.shape)
                            for c in lipsync.mouth_cues(sp.path, ffmpeg, fps, work, sc.lipsync)]
                return out

            def talks(owner) -> list[tuple[float, float]]:
                return [(sp.start, sp.start + sp.duration) for sp in spoken
                        if sp.path is not None and owner(sp.line)]

            actors: list[Actor] = []
            if narrator is not None:
                frames = lipsync.build_frames(narrator, mouths(lambda _l: True), duration, fps, ffmpeg,
                                              work, seed=n * 10)
                actors.append(Actor(frames, _positions(1, sc.character_side, settings.output.width)[0],
                                    talk=talks(lambda _l: True)))
            elif cast:
                names = scene.speakers
                xs = _positions(len(names), sc.character_side, settings.output.width)
                for i, key in enumerate(names):
                    member = cast[key]
                    frames = lipsync.build_frames(member.character, mouths(lambda l, k=key: l.speaker == k),
                                                  duration, fps, ffmpeg, work, seed=n * 10 + i)
                    actors.append(Actor(frames, xs[i], _needs_flip(member.faces, i, len(names), sc.character_side),
                                        talk=talks(lambda l, k=key: l.speaker == k), phase=1.7 * i))

            starts.append(t)
            part = work / f"scene_{n:03d}.mp4"
            motion = MOTIONS[n % len(MOTIONS)] if sc.motion else "none"
            _render_scene(ffmpeg, scene, motion, duration, voice_path, settings, part, cancel, actors)
            parts.append(part)
            t += duration

        if fixed_cues is not None:
            cues = fixed_cues
        progress(0.9, "Ghép cảnh, chèn chữ và nhạc nền")
        tmp_out = finish_video(ffmpeg, work, parts, t, cues, settings, 1.0 if use_tts else 0, [], cancel,
                               voice_index=0 if use_tts else None)
        shutil.move(str(tmp_out), out_path)
        write_srt(settings, cues, out_path)
        write_chapters(scenes, starts, out_path)
        if sc.thumbnail:
            progress(0.98, "Tạo ảnh bìa")
            try:
                _make_thumbnail(ffmpeg, scenes[0], narrator, cast, settings, work, out_path)
            except (OSError, RuntimeError, ValueError) as e:  # video đã xong: thiếu ảnh bìa không làm hỏng
                progress(0.99, f"Không tạo được ảnh bìa: {e}")
        progress(1.0, "Xong")
        return out_path
    finally:
        shutil.rmtree(work, ignore_errors=True)
