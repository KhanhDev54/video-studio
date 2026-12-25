"""Hoá trang theo kịch bản: dòng "Tên = mô tả" (thường đặt ở đầu kịch bản) tự tạo nhân vật.

    Ếch = slime xanh lá, mắt ếch, vương miện, giọng nam
    Công chúa = slime hồng, tóc vàng, vương miện công chúa, mắt to

Mô tả là các cụm cách nhau bởi dấu phẩy: loài, màu, trang phục, kiểu mắt, giọng. App chỉ hiểu
các từ khoá trong bảng dưới đây; cụm không hiểu được báo lại để người dùng sửa, nhân vật vẫn được
tạo với những gì hiểu được. Không ghi loài thì là slime.
"""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

_DECLARE = re.compile(r"^\s*([^=:\[\]#\n]{1,40}?)\s*=\s*(\S.*)$")

KIND_WORDS = {"slime": "slime", "thạch": "slime", "mèo": "meo", "chó": "cho", "thỏ": "tho", "gấu": "gau",
              "người": "nguoi", "quái vật": "quai_vat"}
COLORS = {"xanh lá": "#8BC34A", "xanh lục": "#8BC34A", "xanh dương": "#4FC3F7", "xanh biển": "#4FC3F7",
          "xanh da trời": "#81D4FA", "xanh ngọc": "#4DD0C4", "xanh": "#4FC3F7", "hồng": "#FF9EC4",
          "đỏ": "#EF5350", "cam": "#FFB74D", "vàng": "#FFD54F", "tím": "#B388FF", "trắng": "#F5F5F5",
          "xám": "#BDBDBD", "nâu": "#A1887F", "đen": "#616161", "be": "#F6D7A7"}
ITEMS = {"mắt ếch": "mat_ech", "ếch": "mat_ech", "vương miện công chúa": "vuong_mien_nho",
         "vương miện nhỏ": "vuong_mien_nho", "vương miện": "vuong_mien", "mũ phù thuỷ": "mu_phu_thuy",
         "mũ phù thủy": "mu_phu_thuy", "phù thuỷ": "mu_phu_thuy", "phù thủy": "mu_phu_thuy",
         "áo choàng": "ao_choang", "râu": "rau", "tóc dài": "toc_dai", "nơ cổ": "no_co", "nơ": "no",
         "kính": "kinh", "mũ": "mu", "khăn quàng": "khan", "khăn": "khan", "tai nghe": "tai_nghe",
         "mầm lá": "mam_la", "tóc gợn sóng": "toc_xoan", "tóc xoăn": "toc_xoan", "gợn sóng": "toc_xoan",
         "xoăn": "toc_xoan",
         "mũ lưỡi trai": "mu_luoi_trai", "lưỡi trai": "mu_luoi_trai", "mũ tốt nghiệp": "mu_tot_nghiep",
         "mũ cử nhân": "mu_tot_nghiep", "mũ đầu bếp": "mu_dau_bep", "đầu bếp": "mu_dau_bep",
         "khăn quàng đỏ": "khan_quang_do", "khăn đỏ": "khan_quang_do", "cà vạt": "ca_vat", "tạp dề": "tap_de",
         "kính râm": "kinh_ram", "kính đen": "kinh_ram", "kính mát": "kinh_ram", "tóc búi": "toc_bui", "búi tóc": "toc_bui", "búi": "toc_bui", "váy xoè": "vay",
         "váy xòe": "vay", "váy": "vay", "đầm": "vay", "mi cong": "mi_cong", "lông mi": "mi_cong"}
EYE_WORDS = {"mắt to": "long_lanh", "mắt long lanh": "long_lanh", "long lanh": "long_lanh",
             "mắt nhỏ": "cham", "mắt chấm": "cham", "mắt tròn": "tron"}
VOICES = {"giọng trẻ con offline": ("vi-VN-MaiTreConOffline", None),
          "giọng nam offline": ("vi-VN-QuangHuyOffline", None), "giọng nữ offline": ("vi-VN-NgocLanOffline", None),
          "giọng miền nam offline": ("vi-VN-YenNhiOffline", None), "giọng ông già offline": ("vi-VN-QuangHuyTramOffline", None),
          "giọng trầm offline": ("vi-VN-MaiTramOffline", None), "giọng offline": ("vi-VN-MaiOffline", None),
          "giọng nam": ("vi-VN-NamMinhNeural", None), "giọng nữ": ("vi-VN-HoaiMyNeural", None),
          "giọng trầm": (None, "-10Hz"), "giọng cao": (None, "+20Hz"), "giọng trẻ con": (None, "+30Hz"),
          "giọng ông già": ("vi-VN-NamMinhNeural", "-15Hz"), "giọng bà già": ("vi-VN-HoaiMyNeural", "-10Hz")}


@dataclass
class Costume:
    name: str
    description: str
    unknown: list[str] = field(default_factory=list)  # cụm mô tả không hiểu được


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", text).strip()


def split_script(script: str) -> tuple[list[Costume], str]:
    """Tách các dòng "Tên = mô tả" ra khỏi kịch bản. Trả về (danh sách hoá trang, kịch bản còn lại)."""
    costumes: list[Costume] = []
    kept: list[str] = []
    for row in unicodedata.normalize("NFC", script.replace("\r\n", "\n")).split("\n"):
        m = _DECLARE.match(row)
        if m and m.group(1).strip()[0].isalpha() and not any(ch.isdigit() for ch in m.group(1)):
            costumes.append(Costume(_nfc(m.group(1)), _nfc(m.group(2))))
        else:
            kept.append(row)
    rest = re.sub(r"\n\s*\n(\s*\n)+", "\n\n", "\n".join(kept)).strip("\n")
    return costumes, rest


def looks_like_costume(row: str) -> bool:
    """Dòng "Tên: mô tả" (gõ nhầm dấu hai chấm thay cho dấu =) mà phần sau toàn là cụm hoá trang
    app hiểu được, vd. "Ếch: slime xanh lá, vương miện". Dùng để gợi ý khi báo lỗi."""
    if ":" not in row:
        return False
    parts = [p.strip().lower() for p in _nfc(row.split(":", 1)[1]).split(",") if p.strip()]
    known = {**KIND_WORDS, **COLORS, **ITEMS, **EYE_WORDS, **VOICES}
    return len(parts) >= 2 and all(_take(p, known)[0] is not None or p.startswith("giọng") for p in parts)


def _take(text: str, table: dict) -> tuple[object | None, str]:
    """Tìm cụm dài nhất trong `table` xuất hiện như một cụm từ trọn vẹn trong `text`."""
    for key in sorted(table, key=len, reverse=True):
        m = re.search(rf"(?<!\w){re.escape(key)}(?!\w)", text)
        if m:
            return table[key], (text[:m.start()] + " " + text[m.end():]).strip()
    return None, text


def to_spec(costume: Costume):
    """Costume -> character_maker.CharacterSpec. Ghi cụm không hiểu vào costume.unknown."""
    from .character_maker import CharacterSpec  # cần PySide6: chỉ nhập khi thật sự tạo nhân vật

    spec = CharacterSpec(name=costume.name, kind="slime", color="#7ED957")
    items: list[str] = []
    color_set = False
    costume.unknown = []
    for part in re.split(r"[,;]", costume.description):
        text = _nfc(part).lower()
        if not text:
            continue
        rest = text
        has_item = False  # "mũ đỏ": màu đi kèm món đồ là màu của món đồ, không đổi màu nhân vật
        while rest:
            before = rest
            kind, rest = _take(rest, KIND_WORDS)
            if kind:
                spec.kind = kind
            if rest.startswith("tóc ") or rest == "tóc":
                hair, rest = _take(rest[4:], COLORS)
                if hair:
                    spec.hair = hair
                if spec.kind == "slime" and "toc_dai" not in items:
                    items.append("toc_dai")
                rest = rest.replace("dài", "").strip()
            eye, rest = _take(rest, EYE_WORDS)
            if eye:
                spec.eyes = eye
            voice, rest = _take(rest, VOICES)
            if voice:
                spec.voice = voice[0] or spec.voice
                spec.pitch = voice[1] or spec.pitch
            item, rest = _take(rest, ITEMS)
            if item:
                has_item = item
                if item not in items:
                    items.append(item)
            color, rest = _take(rest, COLORS)
            if color and has_item == "vay":  # "váy tím": màu váy
                spec.accent = color
            elif color and not has_item:
                if not color_set:
                    spec.color = color
                    color_set = True
                else:
                    spec.accent = color
            rest = re.sub(r"\b(màu|mặc|đội|đeo|có|và|với|cái|chiếc|bộ)\b", " ", rest).strip(" .")
            rest = re.sub(r"\s+", " ", rest)
            if rest == before:
                costume.unknown.append(_nfc(part))
                break
    if "toc_dai" in items and ("toc_xoan" in items or "toc_bui" in items):  # đã có kiểu tóc riêng
        items.remove("toc_dai")
    if "mat_ech" in items and not color_set:
        spec.color = COLORS["xanh lá"]
    spec.accessory = "+".join(items) or "none"
    return spec


def warnings(costumes: list[Costume]) -> list[str]:
    out = []
    for c in costumes:
        to_spec(c)
        if c.unknown:
            out.append(f"Nhân vật {c.name}: app chưa hiểu “{'”, “'.join(c.unknown)}”, phần này bị bỏ qua.")
    return out


def build_cast(costumes: list[Costume]) -> Path:
    """Tạo nhân vật cho các dòng hoá trang, trong một thư mục tạm dùng lại được giữa các lần dựng
    (cùng mô tả thì không vẽ lại). Trả về thư mục dàn nhân vật."""
    from .character_maker import make_character

    specs = [to_spec(c) for c in costumes]
    key = hashlib.sha1(json.dumps([asdict(s) for s in specs], ensure_ascii=False, sort_keys=True)
                       .encode("utf-8")).hexdigest()[:16]
    folder = Path(tempfile.gettempdir()) / "vstudio_hoa_trang" / key
    done = folder / ".xong"
    if not done.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        for s in specs:
            make_character(s, folder, overwrite=True)
        done.write_text("ok", encoding="utf-8")
    return folder
