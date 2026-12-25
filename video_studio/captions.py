"""Tạo phụ đề và tiêu đề dưới dạng một file ASS để ffmpeg/libass vẽ lên video.

Dùng ASS thay cho drawtext vì libass tự tìm font hệ thống theo tên (hiển thị
tiếng Việt đúng) và tránh phải escape đường dẫn font trên Windows."""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass

from .settings import SubtitleSettings, TitleSettings


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    # Mốc từng từ trong dòng (để tô từ đang đọc); trống khi không biết, vd. phụ đề từ file .srt.
    words: tuple["Cue", ...] = ()

    def shifted(self, offset: float) -> "Cue":
        """Cùng dòng phụ đề, lùi (hoặc tiến) mọi mốc thời gian, kể cả mốc từng từ."""
        return Cue(self.start + offset, self.end + offset, self.text,
                   tuple(w.shifted(offset) for w in self.words))


def group_words(words: list[Cue], max_words: int) -> list[Cue]:
    """Gộp các mốc từng-từ thành dòng phụ đề, ngắt ở dấu câu hoặc khi đủ max_words.
    Vế câu dài hơn max_words được chia thành các dòng dài gần bằng nhau, để không còn một hai từ
    đứng lẻ cuối vế (vd. "rồi!" hiện một mình chưa tới 0,2 giây, không kịp đọc)."""
    phrases: list[list[Cue]] = [[]]
    for w in words:
        phrases[-1].append(w)
        if re.search(r"[.!?,;:…]$", w.text):
            phrases.append([])
    lines: list[Cue] = []
    for phrase in phrases:
        count = -(-len(phrase) // max_words)  # số dòng ít nhất
        chunks, i = [], 0
        for k in range(count):
            n = len(phrase) // count + (k < len(phrase) % count)  # dòng đầu dài hơn khi chia lẻ
            chunks.append(phrase[i:i + n])
            i += n
        lines += [Cue(c[0].start, c[-1].end, " ".join(x.text for x in c), tuple(c)) for c in chunks]
    return lines


def even_cues(text: str, duration: float, max_words: int) -> list[Cue]:
    """Chia đều văn bản theo thời gian, dùng khi không có mốc thời gian từ TTS."""
    words = text.split()
    if not words or duration <= 0:
        return []
    step = duration / len(words)
    timed = [Cue(i * step, (i + 1) * step, w) for i, w in enumerate(words)]
    return group_words(timed, max_words)


MIN_ALIGNED = 0.3  # dưới tỉ lệ từ khớp này coi như kịch bản không phải lời trong file thu


def _norm_word(w: str) -> str:
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFC", w).lower())


def align_words(text: str, heard: list[Cue]) -> list[Cue] | None:
    """Khớp kịch bản vào mốc từng từ Whisper nghe được (forced alignment đơn giản): chữ lấy từ
    kịch bản (đúng chính tả, dấu câu), thời gian lấy từ lời nghe được. Từ Whisper nghe sai hoặc
    bỏ sót được chia đều trong khoảng giữa hai từ khớp hai bên. None khi kịch bản gần như không
    khớp lời trong file (vd. chọn nhầm file), để người gọi dùng thẳng lời Whisper."""
    words = text.split()
    if not words or not heard:
        return None
    a, b = [_norm_word(w) for w in words], [_norm_word(c.text) for c in heard]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    times: list[tuple[float, float] | None] = [None] * len(words)
    matched = 0
    for i, j, n in sm.get_matching_blocks():
        for k in range(n):
            if a[i + k]:
                times[i + k] = (heard[j + k].start, heard[j + k].end)
                matched += 1
    if matched < MIN_ALIGNED * len(words):
        return None
    end = heard[-1].end
    i = 0
    while i < len(words):  # lấp các đoạn chưa khớp bằng cách chia đều khoảng trống quanh nó
        if times[i] is not None:
            i += 1
            continue
        j = i
        while j < len(words) and times[j] is None:
            j += 1
        lo = times[i - 1][1] if i > 0 else heard[0].start
        hi = times[j][0] if j < len(words) else end
        lo, hi = min(lo, hi), max(lo, hi)
        step = (hi - lo) / (j - i)
        for k in range(i, j):
            times[k] = (lo + (k - i) * step, lo + (k - i + 1) * step)
        i = j
    return [Cue(t[0], t[1], w) for w, t in zip(words, times)]


def _ass_color(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = h[0:2], h[2:4], h[4:6]
    return f"&H00{b}{g}{r}".upper()


def _ts(seconds: float) -> str:
    seconds = max(0.0, seconds)
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _srt_ts(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build_srt(cues: list[Cue]) -> str:
    """Phụ đề dạng SRT (YouTube nhận trực tiếp)."""
    # dòng trống trong lời sẽ cắt đôi khối SRT: bỏ đi
    blocks = [f"{i}\n{_srt_ts(c.start)} --> {_srt_ts(c.end)}\n{re.sub(r'\n\s*\n+', chr(10), c.text.strip())}\n"
              for i, c in enumerate((c for c in cues if c.text.strip()), 1)]
    return "\n".join(blocks)


_SRT_TIME = re.compile(r"(\d+):(\d{1,2}):(\d{1,2})[,.](\d{1,3})")


def _srt_seconds(ts: str) -> float:
    m = _SRT_TIME.fullmatch(ts.strip())
    if not m:
        raise ValueError(ts)
    h, mi, s, frac = m.groups()
    return int(h) * 3600 + int(mi) * 60 + int(s) + int(frac.ljust(3, "0")) / 1000


def parse_srt(text: str) -> list[Cue]:
    """Đọc phụ đề SRT (vd. file .srt app xuất ra rồi bạn sửa lại). Dòng chữ nhiều dòng được giữ
    ngắt dòng; số thứ tự không bắt buộc; bỏ thẻ định dạng <i>, <b>... ."""
    cues: list[Cue] = []
    blocks = re.split(r"\n\s*\n", text.replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n"))
    for n, block in enumerate(b for b in blocks if b.strip()):
        rows = block.strip().split("\n")
        k = next((i for i, r in enumerate(rows[:2]) if "-->" in r), None)
        if k is None:
            raise ValueError(f"Khối phụ đề thứ {n + 1} thiếu dòng thời gian \"00:00:01,000 --> 00:00:02,000\": "
                             f"{rows[0][:40]}")
        a, _, b = rows[k].partition("-->")
        try:
            start, end = _srt_seconds(a), _srt_seconds(b.split()[0] if b.split() else "")
        except ValueError:
            raise ValueError(f"Thời gian sai ở khối phụ đề thứ {n + 1}: {rows[k].strip()}") from None
        if end < start:
            raise ValueError(f"Khối phụ đề thứ {n + 1} kết thúc trước khi bắt đầu: {rows[k].strip()}")
        body = "\n".join(re.sub(r"</?[a-zA-Z][^>]*>", "", r).strip() for r in rows[k + 1:]).strip()
        if body:
            cues.append(Cue(start, end, body))
    return sorted(cues, key=lambda c: c.start)


def load_srt(path) -> list[Cue]:
    from pathlib import Path

    p = Path(path)
    if not p.is_file():
        raise ValueError(f"Không tìm thấy file phụ đề {p}")
    raw = p.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1258", errors="replace")  # file lưu bằng Notepad cũ trên Windows tiếng Việt
    cues = parse_srt(unicodedata.normalize("NFC", text))  # cp1258 tách dấu thanh thành ký tự riêng
    if not cues:
        raise ValueError(f"File phụ đề {p.name} không có dòng nào")
    return cues


def _escape(text: str) -> str:
    # ASS không có cách thoát dấu "\": chèn ký tự rộng 0 sau nó để "\N", "\h"... không thành lệnh.
    return text.replace("\\", "\\\u200b").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


@dataclass(frozen=True)
class Bubble:
    """Bong bóng lời thoại (câu ngắn của nhân vật đang quay cận), vẽ phía trên đầu nhân vật."""
    start: float
    end: float
    text: str


def _bubble_events(width: int, height: int, b: Bubble, font_size: int) -> list[str]:
    """Bóng trắng viền đậm có đuôi chỉ xuống nhân vật, chữ to đậm ở giữa, bật ra khi xuất hiện.
    Hình vẽ bằng lệnh vẽ ASS (\\p1), toạ độ tính từ tâm bóng để phóng to quanh tâm."""
    text = " ".join(b.text.split())
    size = font_size
    est = lambda sz: len(text) * sz * 0.58  # noqa: E731  (ước lượng bề rộng chữ đậm, một dòng)
    portrait = height > width
    # Bóng nằm bên trái, dưới tiêu đề, không lấn sang ô người nghe ở góc trên phải. Câu dài thì
    # ngắt thành hai dòng trước khi phải thu nhỏ chữ.
    room = width * 0.5
    lines = [text]
    words = text.split()
    if est(size) + size * 1.4 > room and len(words) > 1:
        cut = min(range(1, len(words)), key=lambda k: abs(len(" ".join(words[:k])) - len(" ".join(words[k:]))))
        lines = [" ".join(words[:cut]), " ".join(words[cut:])]
    longest = max(lines, key=len)
    width_of = lambda sz: len(longest) * sz * 0.58 + sz * 1.4  # noqa: E731
    while width_of(size) > room and size > 20:
        size = int(size * 0.9)
    w = int(width_of(size))
    h = int(size * (0.7 + 1.2 * len(lines)))
    cx = int(max(width * (0.32 if portrait else 0.22), w / 2 + width * 0.04))
    cy = int(max(height * 0.2, height * 0.165 + h / 2))  # dưới tiêu đề (phía trên giữa)
    r = min(h // 2, 40)
    x0, y0, x1, y1 = -w // 2, -h // 2, w // 2, h // 2
    rect = (f"m {x0 + r} {y0} l {x1 - r} {y0} b {x1} {y0} {x1} {y0} {x1} {y0 + r} l {x1} {y1 - r} "
            f"b {x1} {y1} {x1} {y1} {x1 - r} {y1} l {x0 + r} {y1} b {x0} {y1} {x0} {y1} {x0} {y1 - r} "
            f"l {x0} {y0 + r} b {x0} {y0} {x0} {y0} {x0 + r} {y0}")
    tail = f"m {w // 8} {y1 - 6} l {w // 8 + size} {y1 - 6} l {w // 4 + size} {y1 + int(size * 1.3)}"
    pop = "\\fscx40\\fscy40\\t(0,140,\\fscx100\\fscy100)\\fad(60,120)"
    shape = f"\\an7\\pos({cx},{cy})\\bord6\\shad0\\1c&HFFFFFF&\\3c&H222222&{pop}\\p1"
    t0, t1 = _ts(b.start), _ts(b.end)
    body = "\\N".join(_escape(line) for line in lines)
    return [f"Dialogue: 2,{t0},{t1},Bubble,,0,0,0,,{{{shape}}}{tail}{{\\p0}}",
            f"Dialogue: 3,{t0},{t1},Bubble,,0,0,0,,{{{shape}}}{rect}{{\\p0}}",
            f"Dialogue: 4,{t0},{t1},Bubble,,0,0,0,,{{\\an5\\pos({cx},{cy})\\fs{size}\\bord0\\shad0"
            f"\\1c&H2B2BE5&{pop}}}{body}"]


POP = "{\\fscx70\\fscy70\\t(0,130,\\fscx100\\fscy100)}"  # dòng phụ đề mới bật ra từ 70% lên 100%
FADE_IN = "{\\fad(90,0)}"


def _karaoke_events(c: Cue, end: float, highlight: str, pop: bool = False, box: bool = False) -> list[str]:
    """Dòng phụ đề tô màu từ đang đọc (kiểu phụ đề Shorts): mỗi từ một sự kiện, từ đó đổi màu và
    to lên một chút. Từ giữ màu tới khi từ sau bắt đầu, nên khoảng nghỉ giữa hai từ không nhấp nháy.
    Trước từ đầu tiên thì hiện cả dòng một màu.

    `box` (nền mờ sau chữ): libass vẽ một hộp cho mỗi đoạn chữ có thẻ riêng, nên từ được tô sẽ có
    hộp riêng chồng lên hộp của dòng. Vì vậy hộp được vẽ một lần cho cả dòng (chữ trong suốt, lớp
    dưới), chữ vẽ ở lớp trên bằng kiểu SubText không có hộp, và từ được tô chỉ đổi màu, không to
    lên, để chữ nằm gọn trong hộp."""
    words = [w for w in c.words if w.text.strip()]
    texts = [_escape(w.text) for w in words]
    out = []
    if words[0].start > c.start + 0.01:
        out.append((c.start, words[0].start, " ".join(texts)))
    color = _ass_color(highlight) + "&"
    for i, w in enumerate(words):
        t1 = words[i + 1].start if i + 1 < len(words) else c.end
        start = max(w.start, c.start)
        if t1 - start < 0.01:
            continue
        grow = "" if box else "\\fscx112\\fscy112"
        body = " ".join(f"{{\\1c{color}{grow}}}{t}{{\\r}}" if k == i else t
                        for k, t in enumerate(texts))
        out.append((start, t1, body))
    if pop and out:
        # Dòng tô từ: từ đang đọc đã to lên và "{\\r}" trả cỡ chữ về 100%, nên dòng mới chỉ hiện dần
        # thay vì phóng to, để các từ không nhảy cỡ trong lúc bật ra.
        out[0] = (out[0][0], out[0][1], FADE_IN + out[0][2])
    if box:
        fade = FADE_IN if pop else ""
        back = f"Dialogue: 0,{_ts(c.start)},{_ts(min(c.end, end))},Sub,,0,0,0,,{fade}{{\\1a&HFF&}}{' '.join(texts)}"
        return [back] + [f"Dialogue: 1,{_ts(a)},{_ts(min(b, end))},SubText,,0,0,0,,{body}"
                         for a, b, body in out if a < end]
    return [f"Dialogue: 0,{_ts(a)},{_ts(min(b, end))},Sub,,0,0,0,,{body}" for a, b, body in out if a < end]


def build_ass(width: int, height: int, duration: float, title: TitleSettings,
              subtitle: SubtitleSettings, cues: list[Cue], bubbles: list[Bubble] = ()) -> str:
    def style(name, s, align, box=None):
        outline_color, border, outline, shadow = _ass_color(s.outline_color), 1, s.outline, 1
        if getattr(s, "box", False) if box is None else box:
            # Nền mờ sau chữ (BorderStyle 3): libass vẽ hộp màu OutlineColour, "Outline" là phần đệm.
            # Đọc rõ cả khi phụ đề nằm đè lên nhân vật hay cảnh nhiều màu.
            alpha = round(255 * (100 - max(0, min(100, s.box_opacity))) / 100)
            outline_color, border, outline, shadow = f"&H{alpha:02X}000000", 3, max(6, s.font_size // 6), 0
        return (f"Style: {name},{s.font},{s.font_size},{_ass_color(s.color)},&H000000FF,"
                f"{outline_color},&H64000000,-1,0,0,0,100,100,0,0,{border},{outline},{shadow},"
                f"{align},60,60,{s.margin_v},1")

    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding",
        style("Title", title, 8),  # 8 = giữa phía trên
        style("Sub", subtitle, 2),  # 2 = giữa phía dưới
        style("SubText", subtitle, 2, box=False),  # chữ không hộp, vẽ trên hộp của dòng (tô từ + nền mờ)
        f"Style: Bubble,{subtitle.font},{subtitle.font_size},&H00222222,&H000000FF,&H00222222,&H00000000,"
        "-1,0,0,0,100,100,0,0,1,0,0,5,0,0,0,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if title.enabled and title.text.strip():
        lines.append(f"Dialogue: 1,{_ts(0)},{_ts(duration)},Title,,0,0,0,,{_escape(title.text.strip())}")
    if subtitle.enabled:
        for c in cues:
            if not (c.text.strip() and c.start < duration):
                continue
            if subtitle.highlight_word and any(w.text.strip() for w in c.words):
                lines += _karaoke_events(c, duration, subtitle.highlight_color, subtitle.pop, subtitle.box)
            else:
                body = (POP if subtitle.pop else "") + _escape(c.text)
                lines.append(f"Dialogue: 0,{_ts(c.start)},{_ts(min(c.end, duration))},Sub,,0,0,0,,{body}")
    for b in bubbles:
        if b.text.strip() and b.start < duration:
            lines += _bubble_events(width, height, Bubble(b.start, min(b.end, duration), b.text),
                                    int(min(width, height) * 0.08))
    return "\n".join(lines) + "\n"
