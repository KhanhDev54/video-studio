"""Tự "diễn" theo lời thoại: gật đầu, lắc đầu, nghiêng đầu khi hỏi, nhấn nhá theo từ, suy nghĩ,
và phản ứng của người đang nghe. Chỉ dựa vào chữ trong câu và mốc thời gian từng từ của giọng
đọc, không cần thêm gì trong kịch bản.

Cử chỉ (Gesture.kind):
    nod     gật đầu (đồng ý: "ừ", "vâng", "đúng rồi"...)
    shake   lắc đầu (phủ định: "không", "chẳng", "đừng"...)
    tilt    nghiêng đầu, nhún vai (câu hỏi)
    beat    nhấn một nhịp (từ trước dấu "!" hoặc viết HOA)
    think   lắc lư chậm, đưa tay lên cằm ("...", "hmm", "để xem", "chắc là")
    flinch  giật mình (người nghe khi người nói hét, giận)
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from .captions import Cue

GESTURES = ("nod", "shake", "tilt", "beat", "think", "flinch")
DURATION = {"nod": 0.7, "shake": 0.65, "beat": 0.3, "flinch": 0.35}

# Từ ngắn so đúng dấu (NFC, viết thường) để "dạ" không nhầm với "đã", "chưa" với "chùa"...
_AGREE_WORDS = {"ừ", "ừm", "ờ", "vâng", "dạ", "ok", "oke", "okay", "uh"}
_AGREE = ("dung roi", "dung vay", "dung the", "dong y", "phai roi", "chac chan", "tat nhien", "duoc thoi",
          "duoc roi")
_DENY_WORDS = {"không", "chẳng", "chả", "chưa", "đừng", "hông", "ko", "k"}
_DENY = ("dau co", "khong phai")
_THINK = ("hmm", "hm", "de xem", "chac la", "co le", "de minh nghi", "nghi xem", "khong biet nua")


@dataclass(frozen=True)
class Gesture:
    start: float
    end: float
    kind: str


def _plain(word: str) -> str:
    s = unicodedata.normalize("NFD", word.replace("đ", "d").replace("Đ", "D"))
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def _tokens(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", unicodedata.normalize("NFC", text).strip()) if w]


def _word_times(text: str, words: list[Cue], duration: float) -> list[tuple[float, float]]:
    """Mốc (bắt đầu, kết thúc) của từng từ trong câu, giây tính từ đầu câu. Có mốc của giọng đọc
    thì dùng (từ thứ k của câu ứng với mốc thứ k), thiếu thì chia đều theo số chữ cái."""
    toks = _tokens(text)
    if words and len(words) >= len(toks):
        return [(w.start, w.end) for w in words[:len(toks)]]
    total = sum(len(t) for t in toks) or 1
    out, pos = [], 0.0
    for t in toks:
        d = duration * len(t) / total
        out.append((pos, pos + d))
        pos += d
    return out


def _find(plain_words: list[str], phrases: tuple[str, ...]) -> list[int]:
    """Vị trí từ bắt đầu mỗi cụm trong `phrases` (so không dấu, bỏ dấu câu)."""
    hits = []
    for k in range(len(plain_words)):
        for ph in phrases:
            parts = ph.split()
            if [re.sub(r"\W", "", w) for w in plain_words[k:k + len(parts)]] == parts:
                hits.append(k)
                break
    return hits


def speaker_gestures(text: str, words: list[Cue], duration: float, mood: str | None = None) -> list[Gesture]:
    """Cử chỉ của người đang nói trong câu `text` (thời gian tính từ đầu câu)."""
    toks = _tokens(text)
    if not toks:
        return []
    times = _word_times(text, words, duration)
    plain = [_plain(t) for t in toks]
    out: list[Gesture] = []

    def add(k: int, kind: str) -> None:
        a = times[min(k, len(times) - 1)][0]
        out.append(Gesture(a, min(duration + 0.3, a + DURATION[kind]), kind))

    # Gật ở từ đồng ý đứng đầu câu ("Ừ, ...", "Đúng rồi!"), lắc ở từ phủ định (không tính "không"
    # cuối câu hỏi: "Cậu đi không?" là câu hỏi, không phải lắc đầu).
    question = text.rstrip().endswith("?")
    exact = [re.sub(r"[^\w]", "", unicodedata.normalize("NFC", t).lower()) for t in toks]
    agree = [k for k in range(min(2, len(toks))) if exact[k] in _AGREE_WORDS] + _find(plain[:3], _AGREE)
    if agree:
        add(min(agree), "nod")
    deny = sorted([k for k, w in enumerate(exact) if w in _DENY_WORDS] + _find(plain, _DENY))
    for k in deny:
        if question and k >= len(toks) - 2:
            continue
        add(k, "shake")
        break
    thinking = "..." in text or "…" in text or bool(_find(plain[:4], _THINK))
    if thinking and mood is None:
        out.append(Gesture(0.0, duration, "think"))
    if question:  # nghiêng đầu, nhún vai từ giữa câu đến hết câu (và giữ thêm một chút)
        out.append(Gesture(duration * 0.35, duration + 0.6, "tilt"))
    # Nhấn: từ ngay trước "!", từ viết HOA (từ 2 chữ cái), tối đa 3 nhịp mỗi câu
    beats = [k for k, t in enumerate(toks)
             if t.endswith("!") or (len(re.sub(r"\W", "", t)) >= 2 and re.sub(r"\W", "", t).isupper())]
    for k in beats[:3]:
        add(k, "beat")
    return sorted(out, key=lambda g: g.start)


def listener_gestures(text: str, words: list[Cue], duration: float, speaker_mood: str | None,
                      index: int) -> list[Gesture]:
    """Phản ứng của người đang nghe câu `text` (thời gian tính từ đầu câu). `index`: thứ tự người
    nghe, để hai người nghe không gật cùng lúc như máy."""
    toks = _tokens(text)
    if not toks:
        return []
    out: list[Gesture] = []
    shout = text.count("!") >= 2 or speaker_mood == "gian"
    if shout:
        out.append(Gesture(0.05, 0.4, "flinch"))
    elif speaker_mood == "ngac":
        out.append(Gesture(0.1, 0.45, "flinch"))
    if text.rstrip().endswith("?"):  # nghe câu hỏi: nghiêng đầu suy nghĩ ở cuối câu
        out.append(Gesture(duration * 0.6, duration + 0.4, "tilt"))
    elif len(toks) >= 4 and not shout:  # câu kể: gật nhẹ khi người nói sắp dứt câu
        a = max(0.0, duration - 0.5 + 0.15 * (index % 2))
        out.append(Gesture(a, a + DURATION["nod"], "nod"))
    return out
