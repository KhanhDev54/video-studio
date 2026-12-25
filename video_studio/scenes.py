"""Hoạt hình theo cảnh: kịch bản -> từng cảnh (ảnh + lời đọc) -> ảnh chuyển động -> ghép video.

Định dạng kịch bản: các cảnh cách nhau bởi một dòng trống. Dòng đầu của cảnh có thể là
[tên_ảnh.png] để chọn ảnh (đường dẫn tương đối tính theo thư mục ảnh). Cảnh không ghi ảnh
lấy ảnh tiếp theo chưa dùng trong thư mục, hết ảnh thì dùng lại ảnh của cảnh trước.

Hội thoại: dòng "Tên: lời thoại" do nhân vật cùng tên trong thư mục dàn nhân vật nói (giọng,
khẩu hình riêng). Dòng không có tên nối tiếp lời của dòng trước; "Kể:" là lời người dẫn chuyện.
"Tên (biểu cảm): lời" đổi mặt và tư thế nhân vật từ câu đó (vui, buồn, giận, ngạc nhiên; xem
lipsync.EMOTIONS), giữ đến câu sau của chính nhân vật đó.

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
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from . import (acting, backgrounds, branding, captions, costume, lipsync, offline_tts, scene_cache, sfx,
               thumbnail, voice)
from .media import probe, require_ffmpeg
from .pipeline import Progress, _check, _noop, _run, check_inputs, finish_video, write_srt
from .settings import RenderSettings

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
MOTIONS = ("zoom_in", "pan_right", "zoom_out", "pan_left")
NARRATOR_TAGS = {"kể", "dẫn truyện", "người kể", "người dẫn chuyện"}
LINE_GAP = 0.25  # nghỉ giữa hai câu thoại, giây
TTS_WORKERS = 4  # số câu tạo giọng cùng lúc (Edge TTS chạy trên mạng, chủ yếu là chờ; giọng offline tự xếp hàng)
_IMAGE_TAG = re.compile(r"^\s*\[(.+?)\]\s*$")
_CHAPTER = re.compile(r"^\s*#\s+(\S.*)$")
_SPEAKER = re.compile(r"^\s*([^:：]{1,40})\s*[:：]\s*(.*)$")
# "[ngừng: 1.5s]", "[nghỉ 2 giây]", "[pause: 1s]": ngừng thêm sau câu phía trên (tối đa 10 giây)
_PAUSE = re.compile(r"(?i)^\s*\[\s*(?:ngừng|nghỉ|dừng|pause)\s*[:：]?\s*(\d+(?:[.,]\d+)?)\s*(?:s|giây|giay)?\s*\]\s*$")
MAX_PAUSE = 10.0


def pause_value(row: str) -> float | None:
    """Số giây của dòng ngừng "[ngừng: 1s]", None nếu không phải dòng ngừng."""
    m = _PAUSE.match(unicodedata.normalize("NFC", row))
    return min(MAX_PAUSE, float(m.group(1).replace(",", "."))) if m else None
_MOOD_TAG = re.compile(r"^(.*?)\s*[(（]([^()（）]{1,20})[)）]\s*$")
CAMERAS = ("fixed", "closeup")  # máy quay: cố định / cận người đang nói
BUBBLE_MAX_WORDS = 4  # câu ngắn (≤ số từ này) trong cảnh quay cận hiện thành bong bóng lời


@dataclass(frozen=True)
class Line:
    speaker: str | None  # khoá nhân vật (viết thường) hoặc None = người dẫn chuyện
    text: str
    mood: str | None = None  # biểu cảm (khoá trong lipsync.EMOTIONS), None = bình thường
    pause: float = 0.0  # ngừng thêm sau câu này, giây (dòng "[ngừng: 1s]" trong kịch bản)


@dataclass(frozen=True)
class Scene:
    lines: tuple[Line, ...]
    image: Path
    chapter: str | None = None  # dòng "# Tên chương" ở đầu cảnh: mở một chương YouTube
    greeting: bool = False  # cảnh linh vật chào (add_mascot_scenes): quay cận linh vật giữa khung
    # dòng "[âm thanh: rừng]": khoá tiếng nền (sfx.AMBIENCES), () = tắt, Path = file riêng;
    # None = theo nền vẽ sẵn của cảnh (sfx.BACKGROUND_AMBIENCE)
    sound: tuple[str, ...] | Path | None = None

    @property
    def text(self) -> str:
        return " ".join(l.text for l in self.lines)

    @property
    def speakers(self) -> list[str]:
        return list(dict.fromkeys(l.speaker for l in self.lines if l.speaker))


def add_mascot_scenes(scenes: list[Scene], mascot: str, intro: str, outro: str,
                      cast: dict, has_narrator: bool) -> list[Scene]:
    """Thêm cảnh linh vật chào ở đầu (`intro`) và cuối video (`outro`): linh vật vui vẻ vẫy tay
    nói câu đó, trên ảnh của cảnh đầu/cuối. `mascot`: tên nhân vật trong dàn (trống = nhân vật đầu
    tiên trong thư mục, hoặc nhân vật duy nhất)."""
    intro, outro = " ".join(intro.split()), " ".join(outro.split())
    if not (intro or outro) or not scenes:
        return scenes
    if has_narrator:
        key = None
    elif cast:
        lookup = _speaker_lookup(set(cast))
        found, key = _find_speaker(lookup, mascot) if mascot.strip() else (True, next(iter(cast)))
        if not found or key is None:
            raise ValueError(f"Không có nhân vật “{mascot}” trong dàn nhân vật để làm linh vật chào "
                             f"({', '.join(m.name for m in cast.values())})")
    else:
        raise ValueError("Câu chào mở đầu/kết thúc cần một nhân vật làm linh vật: chọn thư mục ở ô "
                         "“Nhân vật nói”, bấm “Tạo nhân vật…”, hoặc thêm dòng hoá trang ở đầu kịch bản "
                         "(vd. “Mầm = slime xanh lá, mầm lá”). Không cần linh vật thì xoá hai câu chào.")
    out = list(scenes)
    if intro:
        out.insert(0, Scene((Line(key, intro, "vui"),), scenes[0].image, greeting=True, sound=scenes[0].sound))
    if outro:
        out.append(Scene((Line(key, outro, "vui"),), scenes[-1].image, greeting=True, sound=scenes[-1].sound))
    return out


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


def _split_mood(raw: str) -> tuple[str, str | None]:
    """"Mèo (ngạc nhiên)" -> ("Mèo", "ngạc nhiên"); không có ngoặc -> (raw, None)."""
    m = _MOOD_TAG.match(raw)
    return (m.group(1).strip(), m.group(2).strip()) if m and m.group(1).strip() else (raw, None)


def _match_speaker(lookup: dict[str, str | None], raw: str) -> tuple[bool, str | None, str | None, str | None]:
    """(khớp, khoá nhân vật, biểu cảm, chữ trong ngoặc nếu không phải biểu cảm hợp lệ).
    Tên có ngoặc mà khớp nguyên văn một nhân vật (vd. thư mục "Mèo (con)") thì ưu tiên tên đó."""
    found, key = _find_speaker(lookup, raw)
    if found:
        return True, key, None, None
    name, tag = _split_mood(raw)
    if tag is None:
        return False, None, None, None
    found, key = _find_speaker(lookup, name)
    if not found:
        return False, None, None, None
    try:
        return True, key, lipsync.emotion_key(tag), None
    except ValueError:
        return True, key, None, tag


def _parse_lines(raw: list[str], speakers: set[str], auto_mood: bool = False) -> tuple[Line, ...]:
    """`auto_mood`: câu không ghi biểu cảm thì đoán từ lời (lipsync.guess_emotion); ghi
    "(bình thường)" để giữ mặt thường cho câu đó."""
    lines: list[Line] = []
    tagged: list[bool] = []
    lookup = _speaker_lookup(speakers)
    paused = False
    for row in (r.strip() for r in raw):
        if not row:
            continue
        wait = pause_value(row)
        if wait is not None:
            if lines:  # ngừng ở đầu cảnh thì bỏ qua: cảnh trước đã có khoảng nghỉ cuối cảnh
                lines[-1] = replace(lines[-1], pause=lines[-1].pause + wait)
                paused = True
            continue
        m = _SPEAKER.match(row)
        was_paused, paused = paused, False
        found, key, mood, _bad = _match_speaker(lookup, m.group(1)) if m else (False, None, None, None)
        if found:
            lines.append(Line(key, m.group(2).strip(), mood))
            tagged.append(_split_mood(m.group(1))[1] is not None and _bad is None)
        elif lines and was_paused:  # sau dòng ngừng: câu mới của người đang nói
            lines.append(Line(lines[-1].speaker, row, lines[-1].mood))
            tagged.append(tagged[-1])
        elif lines:  # dòng nối tiếp lời của người đang nói
            lines[-1] = replace(lines[-1], text=f"{lines[-1].text} {row}".strip())
        else:
            lines.append(Line(None, row))
            tagged.append(False)
    if auto_mood:
        lines = [l if tag or l.mood else replace(l, mood=lipsync.guess_emotion(l.text))
                 for l, tag in zip(lines, tagged)]
    return tuple(l for l in lines if l.text)


def parse_script(script: str, image_dir: str | Path = "", speakers: set[str] | frozenset = frozenset(),
                 auto_mood: bool = False) -> list[Scene]:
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
        sound: tuple[str, ...] | Path | None = None
        for row in [r for r in lines if sfx.tag_value(r) is not None]:  # "[âm thanh: ...]" ở dòng nào cũng được
            lines.remove(row)
            try:
                sound = sfx.parse(sfx.tag_value(row))
            except ValueError as e:
                raise ValueError(f"Cảnh {n}: {e}") from None
            if isinstance(sound, Path):
                if not sound.is_absolute() and folder is not None:
                    sound = folder / sound
                if not sound.is_file():
                    hint = "" if folder is not None or sound.is_absolute() else " Chưa chọn thư mục ảnh ở tab Hoạt hình."
                    raise ValueError(f"Cảnh {n}: không tìm thấy file âm thanh {sound} (file để cùng thư mục ảnh "
                                     f"hoặc ghi đường dẫn đầy đủ).{hint}")
        chapter: str | None = None
        while lines and (_CHAPTER.match(lines[0]) or _IMAGE_TAG.match(lines[0]) and len(lines) > 1
                         and _CHAPTER.match(lines[1])):
            k = 0 if _CHAPTER.match(lines[0]) else 1  # "# chương" đứng trước hoặc sau dòng [ảnh]
            chapter = _CHAPTER.match(lines[k]).group(1).strip()
            del lines[k]
        lines = lines or [""]  # cảnh chỉ có tên chương: cảnh trống (dài seconds_per_scene)
        image: Path | None = None
        m = _IMAGE_TAG.match(lines[0]) if pause_value(lines[0]) is None else None
        if m:
            lines = lines[1:]
            image = Path(m.group(1).strip())
            if not image.is_absolute() and folder is not None:
                image = folder / image
            if not image.is_file():
                hint = ""
                if re.match(r"(?i)\s*(nền|nen|background)\b", m.group(1)):
                    hint = f" Nền vẽ sẵn cần dấu hai chấm: [nền: {re.sub(r'(?i)^\s*(nền|nen|background)\s*', '', m.group(1))}]."
                elif folder is None and not image.is_absolute():
                    hint = " Chưa chọn thư mục ảnh ở tab Hoạt hình."
                raise ValueError(f"Cảnh {n}: không tìm thấy ảnh {image}.{hint}")
            if image in pool:
                pool.remove(image)
        elif pool:
            image = pool.pop(0)
        elif scenes:
            image = scenes[-1].image
        else:
            hint = ""
            first = lines[0].strip()
            if _SPEAKER.match(first) and "," in first and costume.looks_like_costume(first):
                hint = (f" Nếu “{first[:40]}” là dòng hoá trang thì dùng dấu = thay cho dấu hai chấm "
                        f"(vd. “{first.split(':', 1)[0].strip()} = {first.split(':', 1)[1].strip()[:30]}”).")
            raise ValueError(f"Cảnh {n} chưa có ảnh: ghi [tên_ảnh] hoặc nền vẽ sẵn như [nền: lâu đài] ở dòng "
                             f"đầu, hoặc chọn thư mục ảnh ở tab Hoạt hình.{hint}")
        scenes.append(Scene(_parse_lines(lines, {lipsync.speaker_key(k) for k in speakers}, auto_mood),
                            image, chapter, sound=sound))
    return scenes


def scene_sound(scene: Scene) -> tuple[str, ...] | Path:
    """Tiếng nền của cảnh: dòng [âm thanh: ...] nếu có, không thì tiếng hợp với nền vẽ sẵn."""
    if scene.sound is not None:
        return scene.sound
    info = backgrounds.animated_key(scene.image)
    return sfx.for_background(info[0] if info else None)


def script_warnings(script: str, cast_names: list[str]) -> list[str]:
    """Dòng trông như "Tên: lời" nhưng tên không khớp nhân vật nào trong dàn (thường do gõ sai).
    Không chặn việc dựng: dòng đó vẫn được đọc nguyên văn như lời nối tiếp."""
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
            found, _key, _mood, bad = _match_speaker(lookup, raw)
            if bad is not None:
                out.append(f"Cảnh {n}: biểu cảm “{bad}” không có, dùng một trong: "
                           f"{', '.join(lipsync.EMOTIONS.values())}. Câu này giữ mặt bình thường.")
                continue
            words = _split_mood(raw)[0].split()
            if (found or not cast_names or not 1 <= len(words) <= 3 or not raw[0].isupper()
                    or any(c.isdigit() for c in raw)):
                continue
            out.append(f"Cảnh {n}: “{raw}:” không khớp nhân vật nào ({', '.join(cast_names)}), "
                       "dòng này sẽ được đọc nguyên văn.")
    return out


def check_script(settings: RenderSettings) -> list[str]:
    """Cảnh báo về kịch bản trước khi dựng (xem script_warnings). Lỗi thật để render_scenes báo."""
    costumes, script = costume.split_script(settings.scene.script)
    out = costume.warnings(costumes) if costumes else []
    out += [f"Không có nền “{n}”. Các nền có sẵn: {backgrounds.names()}." for n in backgrounds.unknown_names(script)]
    dressed = [c.name for c in costumes]
    folder = Path(settings.scene.character_dir) if settings.scene.character_dir.strip() else None
    if not dressed and (folder is None or not folder.is_dir()):
        talkers = sorted({w.split("“", 1)[1].split(":”", 1)[0] for w in script_warnings(script, ["\x00"])
                          if "không khớp" in w})
        if talkers:
            out.append(f"Kịch bản có lời thoại của {', '.join(talkers)} nhưng chưa có nhân vật nào, nên cả "
                       "tên lẫn lời sẽ được người dẫn chuyện đọc liền một mạch. Thêm dòng hoá trang ở đầu "
                       "kịch bản (vd. “Mèo = mèo cam, nơ đỏ”), bấm “Tạo nhân vật…”, hoặc chọn thư mục "
                       "dàn nhân vật ở ô “Nhân vật nói”.")
        return out
    if not dressed and (folder / "body.png").is_file():  # một người kể: chỉ kiểm tra biểu cảm "Kể (...)"
        return out + script_warnings(script, [])
    names = list(dressed)
    if folder is not None and folder.is_dir() and not (folder / "body.png").is_file():
        try:
            names += [m.name for m in lipsync.load_cast(folder).values()]
        except (OSError, ValueError):
            return out
    return out + script_warnings(script, names)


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
    faces: str | None = None  # hướng nhìn trong hình gốc (để lật khi đặt vào ô người nghe)
    top: float = 0.0  # phần trong suốt phía trên hình (lipsync.content_top), để canh theo đầu
    moves: list[tuple[float, float, str]] = field(default_factory=list)  # (từ, đến, biểu cảm): động tác
    cut: bool = False  # hình nửa người (cắt ở đáy): không nhảy lên, chỉ nhún xuống
    padded: bool = False  # khung có lề và tự co giãn/nghiêng (lipsync.Motion): không thở/nhún bằng vị trí


def _between(a: float, b: float) -> str:
    return f"between(t,{a:.3f},{b:.3f})"


def _move_y(actor: Actor, height: int) -> str:
    """Động tác dọc theo biểu cảm, bắt đầu ở câu có biểu cảm: vui nhảy hai nhịp, ngạc nhiên giật nảy
    lên, buồn chùng người xuống (giữ đến câu sau). Nhân vật nửa người thì nhún xuống thay vì nhảy."""
    up = -1 if not actor.cut else 0.6  # nhân vật nửa người: đổi chiều thành nhún xuống
    terms = []
    for a, b, mood in actor.moves:
        if mood == "vui":
            e = min(b, a + 0.8)
            terms.append(f"{up * height * 0.06:.1f}*abs(sin(2*PI*(t-{a:.3f})*1.25))*{_between(a, e)}")
        elif mood == "ngac":
            e = min(b, a + 0.4)
            terms.append(f"{up * height * 0.08:.1f}*sin(PI*(t-{a:.3f})/{e - a:.3f})*{_between(a, e)}")
        elif mood == "buon":
            terms.append(f"{height * 0.03:.1f}*min(1,(t-{a:.3f})/0.6)*{_between(a, b)}")
    return "".join(f"+({t})" for t in terms)


def _move_x(actor: Actor, height: int) -> str:
    """Giận: rung người qua lại rồi tắt dần trong nửa giây đầu câu."""
    terms = []
    for a, b, mood in actor.moves:
        if mood == "gian":
            e = min(b, a + 0.6)
            terms.append(f"{height * 0.02:.1f}*sin(2*PI*(t-{a:.3f})*9)*(1-(t-{a:.3f})/{e - a:.3f})*{_between(a, e)}")
    return "".join(f"+({t})" for t in terms)


def _actor_y(actor: Actor, height: int, motion: bool, base: str = "H-h") -> str:
    """Vị trí dọc theo thời gian: đứng ở đáy khung, thở nhẹ, nhún đầu khi nói. Chỉ dịch xuống
    (phần dưới lấn ra ngoài khung) để nhân vật nửa người không lộ mép cắt ở đáy."""
    if not motion:
        return base
    if actor.padded:  # thở và nhún khi nói đã nằm trong khung hình (co giãn), chỉ còn nhảy/chùng
        return f"'{base}{_move_y(actor, height)}'"
    breath = max(1.0, height * 0.012)
    y = f"{base}+{breath:.1f}*(1+sin(2*PI*t/2.6+{actor.phase:.2f}))/2" + _move_y(actor, height)
    if actor.talk:
        speaking = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in actor.talk)
        y += f"+{max(1.0, height * 0.025):.1f}*abs(sin(2*PI*t*2.2))*min(1,{speaking})"
    return f"'{y}'"


def _content_x(x: str, widen: float) -> str:
    """Vị trí x tính cho hình gốc -> cho khung có lề (rộng gấp `widen`): phần hình nằm đúng chỗ cũ."""
    if widen == 1:
        return x
    inner = x.replace("w", f"(w/{widen:.4f})")
    pad = (widen - 1) / 2 / widen
    return f"({inner})-w*{pad:.4f}"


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
                  actors: list[Actor] = (), *, offset: float = 0.0, fade_in: bool = True,
                  fade_out: bool = True, focus: int | None = None, inset: int | None = None) -> None:
    """`actors`: các nhân vật (chuỗi khung từ lipsync.build_frames) phủ lên cảnh theo thứ tự.

    Một cảnh có thể dựng thành nhiều đoạn quay: `offset` là giây bắt đầu của đoạn trong cảnh
    (khung nhân vật và lời đọc bắt đầu từ đó), `duration` là độ dài đoạn. `focus`: chỉ số nhân vật
    được quay cận (to, giữa khung); `inset`: nhân vật hiện trong ô nhỏ góc trên để thấy phản ứng."""
    o, sc = settings.output, settings.scene
    frames = max(1, round(duration * o.fps))
    bg = _motion_filter(motion, o.width, o.height, o.fps, frames, sc.zoom if sc.motion else 0)
    ch = max(2, int(o.height * sc.character_height) // 2 * 2)
    # Nhiều nhân vật trong khung hẹp (9:16): thu nhỏ để mỗi người vừa phần ngang của mình, không
    # đứng chồng lên nhau. Cho lấn 25% vì hình nhân vật thường có viền trong suốt hai bên.
    fit, slot = "", 0
    if len(actors) > 1:
        slot = max(2, int((o.width - 2 * int(o.width * 0.04)) / len(actors) * 1.25) // 2 * 2)
        fit = f",scale='min(iw,{slot})':-2"
    shown = [focus] if focus is not None else list(range(len(actors)))
    portrait = o.height > o.width
    graph = [f"[0:v]{bg}[b0]"]
    n = 0
    sprites = backgrounds.ambient(scene.image) if sc.character_motion else []
    first_sprite = 2 + len(actors)
    for k, sp in enumerate(sprites):  # nền vẽ sẵn: mây trôi, lá và cánh hoa bay, đốm sáng nhấp nháy
        x, y = _sprite_xy(sp, offset)
        enable = ""
        if sp["blink"]:
            enable = f":enable='lt(mod(t+{offset + sp['ph']:.3f},{sp['blink']:.3f}),0.35)'"
        graph.append(f"[b{n}][{first_sprite + k}:v]overlay=x='{x}':y='{y}'{enable}:format=auto[b{n + 1}]")
        n += 1
    for i in shown:
        actor = actors[i]
        moved = Actor(actor.frames, actor.x, actor.flip, [(a - offset, b - offset) for a, b in actor.talk],
                      actor.phase, moves=[(a - offset, b - offset, m) for a, b, m in actor.moves],
                      cut=actor.cut, padded=actor.padded)
        grow = (1 + lipsync.PAD_TOP) if actor.padded else 1.0  # khung có lề: phóng thêm để hình giữ cỡ
        widen = (1 + 2 * lipsync.PAD_X) if actor.padded else 1.0
        shake = _move_x(moved, ch) if sc.character_motion else ""
        if focus is not None:
            # Quay cận: phần có hình cao hơn khung một chút, đầu cách mép trên 14%, chân ra ngoài
            # đáy khung. Hình quá rộng thì thu lại vừa bề ngang, khi đó vẫn đứng chạm đáy khung.
            top = min(actor.top, 0.8)
            # Nhân vật sắp nhảy (vui) hay giật nảy (ngạc nhiên) vươn dài người và bật lên: chừa thêm
            # khoảng trống trên đầu (hình nhỏ đi một chút, chân vẫn ở chỗ cũ) để vương miện, mũ không
            # ra khỏi mép trên. Cảnh linh vật chào luôn nói với mặt vui nên luôn cần chỗ này.
            jumpy = sc.character_motion and not actor.cut and any(m in ("vui", "ngac") for _a, _b, m in actor.moves)
            room = 0.26 if jumpy else 0.14
            cc = max(2, int(o.height * (1.22 - room) / (1 - top)) // 2 * 2)
            cap = int(o.width * widen) // 2 * 2
            # một bước scale (hình tới đúng cỡ cuối luôn), đỡ tốn hơn phóng to rồi thu lại
            graph.append(f"[{i + 2}:v]scale='min(iw*{cc}/ih,{cap})':-2,format=rgba[c{n}]")
            x = "(W-w)/2" if portrait else f"{int(o.width * 0.42)}-w/2"
            x = f"'{_content_x(x, widen)}{shake}'"
            # Nhảy/giật nảy tính theo cỡ nhân vật ở cảnh toàn (ch), không theo hình đã phóng to: theo
            # cc thì cú nhảy cao tới 9% khung, đẩy vương miện, mũ ra khỏi mép trên ở khung 16:9.
            y = _actor_y(moved, ch, sc.character_motion, base=f"max(H-h,{int(o.height * room)}-h*{top:.4f})")
        else:
            flip = ",hflip" if actor.flip else ""
            hh = int(ch * grow) // 2 * 2
            size = f"'min(iw*{hh}/ih,{int(slot * widen) // 2 * 2})':-2" if fit else f"-2:{hh}"
            graph.append(f"[{i + 2}:v]scale={size}{flip},format=rgba[c{n}]")
            x, y = f"'{_content_x(actor.x, widen)}{shake}'", _actor_y(moved, ch, sc.character_motion)
        graph.append(f"[b{n}][c{n}]overlay=x={x}:y={y}:format=auto[b{n + 1}]")
        n += 1
    if inset is not None:  # ô người nghe: khung trắng góc trên phải, thấy nửa trên nhân vật
        bw = int(o.width * (0.34 if portrait else 0.22)) // 2 * 2
        bh = int(bw * 1.2) // 2 * 2
        pad = max(4, bw // 40)
        bx, by = o.width - bw - int(o.width * 0.04), int(o.height * 0.16)  # dưới tiêu đề
        ih = (bh - 2 * pad) // 2 * 2
        flip = ",hflip" if _needs_flip(actors[inset].faces, 1, 2, "right") else ""
        graph.append(f"[b{n}]drawbox=x={bx}:y={by}:w={bw}:h={bh}:color=white:t=fill,"
                     f"drawbox=x={bx + pad}:y={by + pad}:w={bw - 2 * pad}:h={ih}:color=0xFFF8E1:t=fill[b{n + 1}]")
        n += 1
        top = min(actors[inset].top, 0.8)
        sh = int(ih * 1.8 / (1 - top)) // 2 * 2  # nửa trên phần có hình lấp đầy ô
        graph.append(f"[{inset + 2}:v]scale=-2:{sh},crop='min(iw,{bw - 2 * pad})':{ih}:(iw-ow)/2:"
                     f"{max(0, int(sh * top - ih * 0.06))}{flip},format=rgba[c{n}]")
        graph.append(f"[b{n}][c{n}]overlay=x={bx}+({bw}-w)/2:y={by + pad}:format=auto[b{n + 1}]")
        n += 1
    tail = f"[b{n}]"
    fade = min(sc.fade, duration / 3)
    fades = []
    if fade > 0 and fade_in:
        fades.append(f"fade=t=in:d={fade:.3f}")
    if fade > 0 and fade_out:
        fades.append(f"fade=t=out:st={duration - fade:.3f}:d={fade:.3f}")
    tail += ",".join(fades) + "," if fades else "null,"
    graph.append(tail + "format=yuv420p[v]")
    # -pattern_type none: tên ảnh có ký tự % không bị hiểu nhầm là chuỗi ảnh.
    cmd = [ffmpeg, "-y", "-v", "error", "-f", "image2", "-pattern_type", "none", "-i", str(scene.image)]
    if voice_path is not None:
        cmd += (["-ss", f"{offset:.3f}"] if offset > 0 else []) + ["-i", str(voice_path)]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo"]
    start = str(round(offset * o.fps))
    for actor in actors:
        cmd += ["-framerate", str(o.fps), "-start_number", start, "-i", str(actor.frames)]
    for sp in sprites:
        cmd += ["-loop", "1", "-framerate", str(o.fps), "-i", str(sp["path"])]
    cmd += ["-filter_complex", ";".join(graph), "-map", "[v]", "-map", "1:a:0",
            "-af", f"aresample=44100,aformat=channel_layouts=stereo,apad,atrim=0:{duration:.3f}",
            "-t", f"{duration:.3f}", "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
            "-r", str(o.fps), "-c:a", "aac", "-b:a", "128k", str(out)]
    _run(cmd, cancel)


def _sprite_xy(sp: dict, offset: float) -> tuple[str, str]:
    """Biểu thức x, y (FFmpeg) của một hạt trên nền: trôi đều, lắc qua lại, ra khỏi mép thì vòng lại."""
    t = f"(t+{offset:.3f})"
    x = f"{sp['x']:.1f}+{sp['vx']:.2f}*{t}"
    y = f"{sp['y']:.1f}+{sp['vy']:.2f}*{t}"
    if sp["ax"]:
        x += f"+{sp['ax']:.1f}*sin({sp['f']:.3f}*{t}+{sp['ph']:.3f})"
        y += f"+{sp['ay']:.1f}*sin({2 * sp['f']:.3f}*{t}+{sp['ph']:.3f})"
    if sp["wrap"]:
        x = f"mod({x}+w,W+w)-w"
        y = f"mod({y}+h,H+h)-h" if sp["vy"] else y
    return x, y  # luôn đặt trong dấu nháy đơn khi ghép vào filtergraph


@dataclass(frozen=True)
class Shot:
    """Một đoạn quay trong cảnh (giây tính từ đầu cảnh). focus/inset: như _render_scene."""
    start: float
    end: float
    focus: int | None = None
    inset: int | None = None


def plan_shots(spoken: list["_SpokenLine"], actor_keys: list[str], duration: float) -> list[Shot]:
    """Cảnh hội thoại quay cận: mỗi lượt lời một đoạn, quay cận người nói, ô nhỏ là người vừa nói
    trước đó (hoặc người sắp nói). Lời người dẫn chuyện quay toàn cảnh. Lời liền nhau của cùng một
    người gộp thành một đoạn."""
    if len(actor_keys) < 2 or not spoken:
        return [Shot(0.0, duration)]
    turns: list[tuple[float, str | None]] = []
    for sp in spoken:
        who = sp.line.speaker if sp.line.speaker in actor_keys else None
        if not turns or turns[-1][1] != who:
            turns.append((sp.start, who))
    turns[0] = (0.0, turns[0][1])
    shots: list[Shot] = []
    for k, (start, who) in enumerate(turns):
        end = turns[k + 1][0] if k + 1 < len(turns) else duration
        if end - start < 1e-3:
            continue
        if who is None:
            shots.append(Shot(start, end))
            continue
        before = [w for _s, w in turns[:k] if w not in (None, who)]
        after = [w for _s, w in turns[k + 1:] if w not in (None, who)]
        others = [w for w in actor_keys if w != who]
        listener = (before[-1:] or after[:1] or others[:1])[0]
        shots.append(Shot(start, end, actor_keys.index(who), actor_keys.index(listener)))
    return shots or [Shot(0.0, duration)]


@dataclass
class _SpokenLine:
    line: Line
    start: float
    path: Path | None = None
    duration: float = 0.0
    words: list[captions.Cue] = field(default_factory=list)
    cues: list[captions.Cue] = field(default_factory=list)  # phụ đề của câu, tính từ đầu video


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
    b = settings.brand
    logo = Path(b.logo) if b.logo.strip() and b.logo_on_thumbnail else None
    return thumbnail.make_thumbnail(first.image, text, video.with_name(video.stem + "_thumbnail.jpg"),
                                    settings.title, pose, size, logo=logo)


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
    # Lần đầu dùng giọng offline: tải mô hình trước, có tiến độ theo MB và bấm Dừng được
    offline_tts.prepare({_voice_for(line, cast, settings)[0] for _n, _k, line in jobs},
                        lambda f, m: progress(0.0, m), cancel)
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


MIN_CHAPTER_SECONDS = 10  # theo hướng dẫn chương của YouTube (có thể đổi, nên kiểm tra lại)


def chapters_text(scenes: list[Scene], starts: list[float], total: float | None = None) -> str:
    """Danh sách chương dán vào mô tả YouTube ("00:00 Mở đầu"...). Chương đầu luôn ở 00:00.
    `total`: độ dài cả video; có thì chương ngắn hơn 10 giây được gộp vào chương liền trước (chương
    đầu thì gộp chương sau vào nó), vì YouTube bỏ qua cả danh sách nếu có chương quá ngắn."""
    marks = [(t, sc.chapter) for sc, t in zip(scenes, starts) if sc.chapter]
    if not marks:
        return ""
    # YouTube cần chương đầu ở 00:00 và mỗi chương dài từ 10 giây. Phần trước chương đầu (màn mở đầu
    # của kênh, cảnh linh vật chào) ngắn hơn thế thì gộp vào chương đầu, không thành chương riêng.
    if marks[0][0] >= MIN_CHAPTER_SECONDS:
        marks.insert(0, (0.0, "Mở đầu" if marks[0][1] != "Mở đầu" else "Giới thiệu"))
    marks[0] = (0.0, marks[0][1])
    if total is not None:
        while len(marks) > 1:
            ends = [t for t, _ in marks[1:]] + [total]
            short = [i for i, ((t, _), e) in enumerate(zip(marks, ends)) if e - t < MIN_CHAPTER_SECONDS]
            if not short:
                break
            del marks[max(short[0], 1)]  # chương ngắn gộp vào chương trước; chương đầu ngắn thì nuốt chương sau
    return "".join(f"{_chapter_ts(t)} {title}\n" for t, title in marks)


def write_chapters(scenes: list[Scene], starts: list[float], video: Path, total: float | None = None
                   ) -> Path | None:
    text = chapters_text(scenes, starts, total)
    if not text:
        return None
    path = video.with_name(video.stem + "_chuong.txt")
    path.write_text(text, encoding="utf-8")
    return path


def _shape(char: lipsync.Character) -> tuple[float, bool, float]:
    return (lipsync.content_top(char.body), lipsync.cut_at_bottom(char.body),
            lipsync.springiness(char.body.parent))


# Cài đặt cảnh không ảnh hưởng tới hình và tiếng của từng cảnh (đã có trong khoá dưới dạng khác,
# hoặc chỉ dùng ở bước ghép): bỏ khỏi khoá bộ đệm để đổi chúng không phải dựng lại.
_UNCACHED_SCENE_FIELDS = {"script", "image_dir", "character_dir", "mascot", "intro", "outro",
                          "thumbnail", "thumbnail_text", "also_shorts", "auto_mood"}


def _scene_key(fp: scene_cache.Fingerprints, n: int, scene: Scene, motion: str, duration: float,
               spoken: list["_SpokenLine"], volumes: list[float], characters: list[tuple[Path, str | None]],
               shots: list[Shot], settings: RenderSettings, use_tts: bool, ffmpeg: str) -> str:
    """Khoá bộ đệm của một cảnh (xem scene_cache): mọi thứ quyết định hình và tiếng của nó."""
    o, sc = settings.output, settings.scene
    sprites = backgrounds.ambient(scene.image) if sc.character_motion else []
    return scene_cache.make_key({
        "n": n,  # nhịp chớp mắt và hạt trên nền theo vị trí cảnh
        "motion": motion, "duration": round(duration, 6), "greeting": scene.greeting, "tts": use_tts,
        "image": [scene.image.name, fp.file(scene.image)],
        "sprites": [fp.file(sp["path"]) for sp in sprites],
        "lines": [[sp.line.speaker, sp.line.text, sp.line.mood, round(sp.start, 6), round(sp.duration, 6),
                   fp.file(sp.path), [[w.start, w.end, w.text] for w in sp.words], vol]
                  for sp, vol in zip(spoken, volumes)],
        "characters": [[fp.folder(folder), faces] for folder, faces in characters],
        "shots": [[s.start, s.end, s.focus, s.inset] for s in shots],
        "output": [o.width, o.height, o.fps, o.crf, o.preset],
        "scene": {k: v for k, v in asdict(sc).items() if k not in _UNCACHED_SCENE_FIELDS},
        "rhubarb": lipsync.find_rhubarb() if sc.lipsync != "loudness" else None,
        "ffmpeg": ffmpeg,
    })


class _Named:
    def __init__(self, name: str):
        self.name = name


def preflight(settings: RenderSettings) -> None:
    """Báo ngay những lỗi render_scenes sẽ gặp lúc bắt đầu dựng (kịch bản thiếu ảnh, sai tên nền,
    linh vật không có trong dàn, thiếu file logo...), không vẽ nền, không tạo nhân vật hoá trang
    nên chạy nhanh. Dùng trước khi thêm vào hàng đợi: lỗi hiện lúc bấm thêm, không phải sáng hôm sau."""
    sc, v = settings.scene, settings.voice
    costumes, script = costume.split_script(sc.script)
    script = backgrounds.expand_script(script, settings.output.width, settings.output.height, dry=True)
    cast: dict[str, object] = {}
    narrator = False
    if sc.character_dir.strip():
        folder = Path(sc.character_dir)
        if not folder.is_dir():
            raise ValueError(f"Không tìm thấy thư mục nhân vật {folder} (ô “Nhân vật nói”)")
        if (folder / "body.png").is_file():
            narrator = not costumes
        else:
            cast.update(lipsync.load_cast(folder))
            if not cast and not costumes:
                raise ValueError(f"Thư mục {folder} không có body.png hoặc thư mục nhân vật con nào")
    cast.update({lipsync.speaker_key(c.name): _Named(c.name) for c in costumes})
    scenes = parse_script(script, sc.image_dir, set(cast))
    add_mascot_scenes(scenes, sc.mascot, sc.intro, sc.outro, cast, narrator)
    check_inputs(settings)
    if v.enabled and v.source != "tts":
        raise ValueError("Chế độ hoạt hình hiện chỉ hỗ trợ giọng AI (Edge TTS hoặc giọng offline) hoặc tắt voice.")
    if settings.subtitle.srt_file.strip():
        captions.load_srt(settings.subtitle.srt_file)


def render_scenes(settings: RenderSettings, out_path: str | Path, *, progress: Progress = _noop,
                  cancel: threading.Event | None = None) -> Path:
    """Dựng video hoạt hình từ settings.scene. Voice (nếu bật) đọc riêng từng câu với giọng của
    người nói và quyết định độ dài cảnh; phụ đề lấy mốc từng từ, không có voice thì chia đều.

    Thư mục nhân vật có body.png: một nhân vật đọc mọi lời. Thư mục chứa nhiều thư mục con có
    body.png: dàn nhân vật cho hội thoại, ai được gọi tên trong cảnh thì xuất hiện trong cảnh đó."""
    sc, v = settings.scene, settings.voice
    narrator: lipsync.Character | None = None
    cast: dict[str, lipsync.CastMember] = {}
    preflight(settings)  # lỗi kịch bản, thiếu file: báo trước khi vẽ nền, tạo nhân vật, gọi giọng
    costumes, script = costume.split_script(sc.script)
    script = backgrounds.expand_script(script, settings.output.width, settings.output.height)
    if sc.character_dir.strip():
        folder = Path(sc.character_dir)
        if (folder / "body.png").is_file():
            if not costumes:
                narrator = lipsync.Character.load(folder)
        else:
            cast = lipsync.load_cast(folder)
            if not cast and not costumes:
                raise ValueError(f"Thư mục {folder} không có body.png hoặc thư mục nhân vật con nào")
    if costumes:  # dòng "Tên = mô tả": tạo nhân vật hoá trang, đè lên nhân vật trùng tên trong thư mục
        progress(0.0, "Tạo nhân vật hoá trang")
        cast.update(lipsync.load_cast(costume.build_cast(costumes)))
    scenes = parse_script(script, sc.image_dir, set(cast), sc.auto_mood)
    scenes = add_mascot_scenes(scenes, sc.mascot, sc.intro, sc.outro, cast, narrator is not None)
    check_inputs(settings)
    fixed_cues = captions.load_srt(settings.subtitle.srt_file) if settings.subtitle.srt_file.strip() else None
    use_tts = v.enabled and v.source == "tts"
    if v.enabled and not use_tts:
        raise ValueError("Chế độ hoạt hình hiện chỉ hỗ trợ giọng AI (Edge TTS hoặc giọng offline) hoặc tắt voice.")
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
        bubbles: list[captions.Bubble] = []
        bubbled: set[int] = set()  # phụ đề của các câu đã hiện thành bong bóng
        shapes: dict[str, tuple[float, bool, float]] = {}  # nhân vật -> (top, cắt đáy, độ dẻo), đo một lần
        fingerprints = scene_cache.Fingerprints()  # băm file ảnh, giọng, nhân vật một lần mỗi lượt
        reused = 0  # số cảnh dùng lại từ bộ đệm
        sounds: list[sfx.SceneSound] = []  # tiếng nền từng cảnh (sfx.build_track)
        hits: list[sfx.Hit] = []  # tiếng động tác: nhảy, giật nảy, rung người, chùng xuống
        voiced = _synthesize_all(scenes, cast, settings, work, progress, cancel) if use_tts else {}
        intro_shift = 1 if scenes and scenes[0].greeting else 0
        for n, scene in enumerate(scenes):
            _check(cancel)
            progress((0.25 if use_tts else 0) + (0.6 if use_tts else 0.85) * n / len(scenes),
                     f"Cảnh {n + 1}/{len(scenes)}")
            # Vị trí của cảnh trong truyện (quyết định kiểu lia ảnh, nhịp chớp mắt, khoá bộ đệm), không
            # tính cảnh linh vật chào: bật/tắt câu chào không làm mọi cảnh phía sau phải dựng lại.
            place = (-1 if n == 0 else -2) if scene.greeting else n - intro_shift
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
                sp.cues = [c.shifted(t + pos) for c in line_cues]
                cues += sp.cues
                spoken.append(sp)
                pos += sp.duration + (LINE_GAP if use_tts else 0) + line.pause
            duration = max(0.5, (pos - (LINE_GAP if use_tts and spoken else 0)) + (sc.pause if use_tts else 0))
            if not scene.lines:
                duration = max(0.5, sc.seconds_per_scene)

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

            def moods(owner) -> list[tuple[float, str | None]]:
                return [(sp.start, sp.line.mood) for sp in spoken if owner(sp.line)]

            def acts(owner, index: int) -> tuple[tuple[float, float, str], ...]:
                """Cử chỉ tự diễn theo lời (acting.py): câu của mình thì gật, lắc, nghiêng, nhấn;
                câu của người khác thì phản ứng như người đang nghe."""
                out: list[tuple[float, float, str]] = []
                for sp in spoken:
                    if owner(sp.line):
                        gs = acting.speaker_gestures(sp.line.text, sp.words, sp.duration, sp.line.mood)
                    else:
                        gs = acting.listener_gestures(sp.line.text, sp.words, sp.duration, sp.line.mood, index)
                    out += [(sp.start + g.start, sp.start + g.end, g.kind) for g in gs]
                return tuple(out)

            def actor_motion(shape: tuple[float, bool, float], mv: list, phase: float,
                             gestures: tuple[tuple[float, float, str], ...] = ()
                             ) -> tuple[float, bool, lipsync.Motion | None]:
                """(content_top trong khung, cắt ở đáy, Motion) của một nhân vật trong cảnh này."""
                top, cut, springy = shape
                if not sc.character_motion:
                    return top, cut, None
                motion = lipsync.Motion(phase, tuple(mv), 0.35 if cut else springy, gestures)
                return (lipsync.PAD_TOP + top) / (1 + lipsync.PAD_TOP), cut, motion

            def moves(owner) -> list[tuple[float, float, str]]:
                mine = [sp for sp in spoken if owner(sp.line)]
                return [(sp.start, mine[k + 1].start if k + 1 < len(mine) else duration, sp.line.mood)
                        for k, sp in enumerate(mine) if sp.line.mood]

            def gazes(i: int, flip: bool) -> list[tuple[float, str | None]]:
                """Hướng mắt của nhân vật thứ i (trái sang phải): người nghe nhìn người đang nói,
                người nói nhìn người vừa nói trước mình (hoặc người bên cạnh)."""
                out: list[tuple[float, str | None]] = []
                last: int | None = None
                for sp in spoken:
                    who = names.index(sp.line.speaker) if sp.line.speaker in names else None
                    if who is None:
                        target = None
                    elif who != i:
                        target = who
                    else:
                        target = last if last is not None and last != i else (i + 1 if i + 1 < len(names) else i - 1)
                    if target is None or target < 0 or target == i:
                        out.append((sp.start, None))
                    else:
                        right = target > i
                        out.append((sp.start, "r" if right != flip else "l"))
                    if who is not None:
                        last = who
                return out

            names: list[str] = scene.speakers if narrator is None and cast else []
            starts.append(t)
            pan = MOTIONS[place % len(MOTIONS)] if sc.motion else "none"  # zoom/lia ảnh nền
            if scene.greeting and (narrator is not None or names):
                shots = [Shot(0.0, duration, focus=0)]
            elif sc.camera == "closeup":
                shots = plan_shots(spoken, names, duration)
            else:
                shots = [Shot(0.0, duration)]
            volumes = [_voice_for(sp.line, cast, settings)[3] for sp in spoken]
            characters = ([(narrator.body.parent, None)] if narrator is not None else
                          [(cast[k].character.body.parent, cast[k].faces) for k in names])
            # 3. Âm thanh theo cảnh: không nằm trong đoạn cảnh đã dựng (trộn lúc ghép) nên bật, tắt
            # hay đổi tiếng không phải dựng lại cảnh nào.
            sounds.append(sfx.SceneSound(t, duration, scene_sound(scene) if settings.audio.sfx_ambience else (),
                                         [(t + sp.start, t + sp.start + sp.duration) for sp in spoken
                                          if sp.path is not None]))
            if settings.audio.sfx_actions and sc.character_motion:
                who = [None] if narrator is not None else names
                for i, key in enumerate(who):
                    if sc.camera == "closeup" or scene.greeting or len(who) == 1:
                        pan = 0.0 if sc.camera == "closeup" or scene.greeting else \
                            {"left": -0.6, "center": 0.0}.get(sc.character_side, 0.6)
                    else:
                        pan = -0.7 + 1.4 * i / (len(who) - 1)
                    owner = (lambda _l: True) if key is None else (lambda l, k=key: l.speaker == k)
                    hits += [sfx.Hit(t + a, mood, pan) for a, _b, mood in moves(owner)]
            cache_key = _scene_key(fingerprints, place, scene, pan, duration, spoken, volumes, characters, shots,
                             settings, use_tts, ffmpeg)
            cached = scene_cache.get(cache_key, len(shots), work, f"scene_{n:03d}")
            if cached is not None:
                progress((0.25 if use_tts else 0) + (0.6 if use_tts else 0.85) * n / len(scenes),
                         f"Cảnh {n + 1}/{len(scenes)}: không đổi, dùng lại bản đã dựng")
                parts += cached
                reused += 1
            else:
                voice_path: Path | None = None
                if use_tts and spoken:
                    voice_path = work / f"voice_{n:03d}.wav"
                    _mix_lines(ffmpeg, spoken, volumes, voice_path)
                actors: list[Actor] = []
                if narrator is not None:
                    if not shapes:
                        shapes[""] = _shape(narrator)
                    top, cut, motion = actor_motion(shapes[""], moves(lambda _l: True), 0.0,
                                                     acts(lambda _l: True, 0))
                    frames = lipsync.build_frames(narrator, mouths(lambda _l: True), duration, fps, ffmpeg,
                                                  work, seed=place * 10, moods=moods(lambda _l: True), motion=motion)
                    actors.append(Actor(frames, _positions(1, sc.character_side, settings.output.width)[0],
                                        talk=talks(lambda _l: True), moves=moves(lambda _l: True), top=top,
                                        cut=cut, padded=motion is not None))
                elif cast:
                    xs = _positions(len(names), sc.character_side, settings.output.width)
                    for i, key in enumerate(names):
                        member = cast[key]
                        mine = (lambda l, k=key: l.speaker == k)
                        flip = _needs_flip(member.faces, i, len(names), sc.character_side)
                        if key not in shapes:
                            shapes[key] = _shape(member.character)
                        top, cut, motion = actor_motion(shapes[key], moves(mine), 1.7 * i, acts(mine, i))
                        frames = lipsync.build_frames(member.character, mouths(mine), duration, fps, ffmpeg, work,
                                                      seed=place * 10 + i, moods=moods(mine), gazes=gazes(i, flip),
                                                      motion=motion)
                        actors.append(Actor(frames, xs[i], flip, talk=talks(mine), phase=1.7 * i, faces=member.faces,
                                            top=top, moves=moves(mine), cut=cut, padded=motion is not None))
                for k, shot in enumerate(shots):
                    part = work / f"scene_{n:03d}_{k:02d}.mp4"
                    _render_scene(ffmpeg, scene, pan, shot.end - shot.start, voice_path, settings, part,
                                  cancel, actors, offset=shot.start, fade_in=k == 0,
                                  fade_out=k == len(shots) - 1, focus=shot.focus, inset=shot.inset)
                    parts.append(part)
                scene_cache.put(cache_key, parts[-len(shots):])
            for shot in shots:
                if shot.focus is None or scene.greeting or not names:
                    continue
                # Câu ngắn của người được quay cận: hiện bong bóng lời thay cho phụ đề
                for sp in spoken:
                    if (shot.start - 1e-3 <= sp.start < shot.end and sp.line.speaker == names[shot.focus]
                            and len(sp.line.text.split()) <= BUBBLE_MAX_WORDS):
                        bubbles.append(captions.Bubble(t + sp.start, t + min(shot.end, sp.start + sp.duration
                                                                               + 0.4), sp.line.text))
                        bubbled.update(id(c) for c in sp.cues)
            t += duration

        burned = [c for c in cues if id(c) not in bubbled]
        if fixed_cues is not None:
            cues = burned = fixed_cues
            bubbles = []  # phụ đề sửa tay: giữ nguyên chữ người dùng đã sửa
        note = f" ({reused}/{len(scenes)} cảnh không đổi, dùng lại bản đã dựng)" if reused else ""
        bumpers = branding.make_bumpers(ffmpeg, settings, work, cancel)
        progress(0.9, "Ghép cảnh, chèn chữ và nhạc nền" + note)
        extra: list[tuple[Path, float]] = []
        if hits or any(x.ambience for x in sounds):
            progress(0.9, "Tạo âm thanh theo cảnh" + note)
            track = sfx.build_track(sounds, hits, t, work / "am_thanh_canh.wav", ffmpeg)
            if track is not None:
                extra.append((track, settings.audio.sfx_volume))
        tmp_out = finish_video(ffmpeg, work, parts, t, burned, settings, 1.0 if use_tts else 0, extra, cancel,
                               voice_index=0 if use_tts else None, bubbles=bubbles, bumpers=bumpers)
        shutil.move(str(tmp_out), out_path)
        write_srt(settings, cues, out_path, bumpers.intro_duration)
        write_chapters(scenes, [x + bumpers.intro_duration for x in starts], out_path, probe(out_path).duration)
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
