"""Tạo nhân vật hoạt hình 2D ngay trong app, không cần tự vẽ.

Chọn loài, màu, kiểu mắt, phụ kiện -> vẽ ra bộ PNG đúng định dạng của lipsync.Character:
body.png, mouth_X.png ... mouth_H.png (đủ 9 khẩu hình Rhubarb) và blink.png, kèm nhanvat.json
chứa giọng đọc. Mỗi biểu cảm (vui, buồn, giận, ngạc nhiên) có thêm body_<bc>.png (mặt và tư thế
tay riêng), blink_<bc>.png và mouth_X_<bc>.png (miệng lúc nghỉ). Vẽ bằng QPainter của PySide6 nên không cần thêm thư viện nào."""

from __future__ import annotations

import json
import math
import random
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient,
    QTransform,
)

from .lipsync import EMOTIONS, SHAPES
from .settings import _WINDOWS_RESERVED

W, H = 600, 900  # khung hình nhân vật (dọc), mọi lớp PNG cùng kích thước

KINDS = {"nguoi_ve_tay": "Người (nét vẽ tay)", "slime": "Slime", "meo": "Mèo", "cho": "Chó", "tho": "Thỏ",
         "gau": "Gấu", "nguoi": "Người (hoạt hình)", "quai_vat": "Quái vật"}
HAND_DRAWN = "nguoi_ve_tay"  # bộ Notionists (CC0), xem notionists.py; các loài còn lại app tự vẽ
EYES = {"tron": "Tròn", "long_lanh": "To long lanh", "cham": "Chấm nhỏ"}
ACCESSORIES = {"none": "Không", "no": "Nơ", "kinh": "Kính", "mu": "Mũ", "khan": "Khăn quàng",
               "vuong_mien": "Vương miện", "tai_nghe": "Tai nghe", "mam_la": "Mầm lá", "no_co": "Nơ cổ",
               "mat_ech": "Mắt ếch", "vuong_mien_nho": "Vương miện công chúa", "toc_dai": "Tóc dài",
               "mu_phu_thuy": "Mũ phù thuỷ", "ao_choang": "Áo choàng", "rau": "Râu",
               "toc_xoan": "Tóc dài gợn sóng", "toc_bui": "Tóc búi hai bên", "vay": "Váy xoè", "mi_cong": "Mi cong",
               "mu_luoi_trai": "Mũ lưỡi trai", "khan_quang_do": "Khăn quàng đỏ", "ca_vat": "Cà vạt",
               "kinh_ram": "Kính râm", "mu_tot_nghiep": "Mũ tốt nghiệp", "mu_dau_bep": "Mũ đầu bếp",
               "tap_de": "Tạp dề"}
COSTUME_ONLY = ("mat_ech", "toc_dai", "mu_phu_thuy", "ao_choang", "rau", "vuong_mien_nho", "toc_xoan", "toc_bui",
                "vay", "mu_tot_nghiep", "mu_dau_bep", "tap_de")  # không bốc ngẫu nhiên
# Nét vẽ: "classic" viền đậm màu phẳng (bản đầu); "soft" khối tròn có đổ bóng, viền mảnh, bóng
# thạch; "sticker" màu phẳng có một mảng tối, viền đều và viền trắng bao ngoài như hình dán.
STYLES = {"classic": "Cổ điển", "soft": "Mềm mịn", "sticker": "Hình dán"}
_LOOK = "classic"  # nét vẽ đang dùng, đặt bởi _use() ở đầu mỗi hàm vẽ công khai


def _use(s: "CharacterSpec") -> None:
    global _LOOK
    _LOOK = s.style if s.style in STYLES else "classic"


# Mặc nhiều món một lúc: nối bằng "+", ví dụ "mat_ech+vuong_mien+ao_choang".
_BACK = ("toc_dai", "ao_choang", "mat_ech")  # món vẽ sau lưng (trước khi vẽ thân)


def accessory_items(s: "CharacterSpec") -> list[str]:
    return [a for a in s.accessory.split("+") if a and a != "none"]
# Tư thế tay theo biểu cảm: góc xoay (độ) của tay trái, tay phải. 0 = buông thõng.
POSES = {None: (0, 0), "vui": (0, -150), "buon": (-6, 6), "gian": (25, -25), "ngac": (150, -150)}

# Bảng màu gợi ý cho nút "Ngẫu nhiên"
FUR = ["#F4A340", "#8D6E63", "#BDBDBD", "#FFFFFF", "#5D4037", "#F6D7A7", "#424242", "#E0A96D"]
SKIN = ["#FFDBB4", "#F1C27D", "#E0AC69", "#C68642", "#8D5524"]
BRIGHT = ["#7E57C2", "#26A69A", "#EF5350", "#42A5F5", "#9CCC65", "#FFCA28", "#EC407A"]
SLIME = ["#7ED957", "#4FC3F7", "#FF8AB3", "#B388FF", "#FFB74D", "#4DD0C4"]
HAIR = ["#3B2A20", "#1C1C1C", "#A0522D", "#E6C27A", "#B03A2E"]

EYE_L, EYE_R, EYE_Y = 225, 375, 285
MOUTH = QPointF(300, 400)
MOUTH_DARK, TONGUE, LINE = QColor("#5A1F25"), QColor("#E86A7A"), QColor("#3A1A1A")


@dataclass
class CharacterSpec:
    name: str = "Nhân vật"
    kind: str = "meo"
    color: str = "#F4A340"   # lông (con vật) hoặc da (người)
    accent: str = "#FFFFFF"  # bụng/mõm (con vật) hoặc áo (người)
    hair: str = "#3B2A20"    # chỉ dùng cho người
    eyes: str = "tron"
    accessory: str = "none"
    voice: str = "vi-VN-HoaiMyNeural"
    rate: str = "+0%"
    pitch: str = "+0Hz"
    parts: dict[str, str] = field(default_factory=dict)  # bộ phận đã chọn cho kiểu "nét vẽ tay"
    style: str = "soft"  # nét vẽ, xem STYLES


# Linh vật slime dựng sẵn (nút "Mẫu linh vật" trong cửa sổ Tạo nhân vật). Tên đổi tuỳ ý.
MASCOTS = {
    "Mầm": dict(color="#7ED957", accessory="mam_la", eyes="tron", pitch="+20Hz"),
    "Bíp": dict(color="#4FC3F7", accessory="tai_nghe", eyes="long_lanh", pitch="+10Hz",
                voice="vi-VN-NamMinhNeural"),
    "Dâu": dict(color="#FF8AB3", accessory="no", eyes="long_lanh", pitch="+30Hz"),
    "Vương": dict(color="#B388FF", accessory="vuong_mien", eyes="tron", pitch="+0Hz",
                  voice="vi-VN-NamMinhNeural"),
    "Cam": dict(color="#FFB74D", accessory="mu", eyes="cham", pitch="+15Hz", voice="vi-VN-NamMinhNeural"),
    "Ngọc": dict(color="#4DD0C4", accessory="kinh", eyes="tron", pitch="+5Hz"),
    # nhân vật cho truyện học đường, đời thường
    "Bút": dict(color="#64B5F6", accessory="mu_luoi_trai+khan_quang_do", eyes="long_lanh", pitch="+25Hz"),
    "Thầy Sồi": dict(color="#BCAAA4", accessory="kinh+ca_vat", eyes="tron", pitch="-10Hz",
                     voice="vi-VN-NamMinhNeural"),
    "Bếp Bông": dict(color="#FFAB91", accessory="mu_dau_bep+tap_de", eyes="cham", pitch="+10Hz"),
    "Ngầu": dict(color="#9575CD", accessory="kinh_ram+mu_luoi_trai", eyes="tron", pitch="+5Hz",
                 voice="vi-VN-NamMinhNeural"),
    "Tú": dict(color="#4DB6AC", accessory="mu_tot_nghiep", eyes="long_lanh", pitch="+15Hz"),
}


def mascot_label(name: str) -> str:
    """"Slime Bút (mũ lưỡi trai + khăn quàng đỏ)": tên mẫu kèm các món đồ, cho danh sách chọn mẫu."""
    items = [ACCESSORIES[a].lower() for a in MASCOTS[name]["accessory"].split("+")]
    return f"Slime {name} ({' + '.join(items)})"


def mascot_spec(name: str) -> CharacterSpec:
    """Thông số linh vật slime dựng sẵn theo tên trong MASCOTS."""
    return CharacterSpec(name=name, kind="slime", accent="#FFFFFF", **MASCOTS[name])


def random_spec(seed: int | None = None, name: str = "Nhân vật") -> CharacterSpec:
    rng = random.Random(seed)
    kind = rng.choice(list(KINDS))
    voice = dict(voice=rng.choice(["vi-VN-HoaiMyNeural", "vi-VN-NamMinhNeural"]),
                 pitch=f"{rng.choice([-20, -10, 0, 10, 20, 30]):+d}Hz")
    if kind == HAND_DRAWN:
        from . import notionists as nt
        return CharacterSpec(name=name, kind=kind, color=rng.choice(nt.SKIN), accent=rng.choice(nt.SHIRT),
                             hair=rng.choice(nt.HAIR), parts=nt.random_parts(rng), **voice)
    color = rng.choice(SKIN if kind == "nguoi" else BRIGHT if kind == "quai_vat" else
                       SLIME if kind == "slime" else FUR)
    accent = rng.choice(BRIGHT if kind == "nguoi" else ["#FFFFFF", "#FFF3E0", "#FCE4EC", "#F5F5F5"])
    return CharacterSpec(
        name=name, kind=kind, color=color, accent=accent, hair=rng.choice(HAIR),
        eyes=rng.choice(list(EYES)), accessory=rng.choice([a for a in ACCESSORIES if a not in COSTUME_ONLY]), **voice)


# ---------- vẽ ----------

def _canvas() -> tuple[QImage, QPainter]:
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    return img, p


def _style(p: QPainter, fill, outline: QColor | str | None = "auto", width: float = 7):
    """`fill`: màu, QBrush (dải màu) hoặc None. outline="auto": viền đậm hơn màu tô; None: không viền."""
    if outline == "auto":
        base = fill
        if isinstance(fill, QBrush):  # dải màu: lấy màu giữa dải làm gốc cho viền
            stops = fill.gradient().stops() if fill.gradient() is not None else []
            base = stops[len(stops) // 2][1] if stops else fill.color()
        if base is None:
            outline = None
        elif _LOOK == "soft":
            outline = QColor(base).darker(140)
        elif _LOOK == "sticker":
            outline = QColor("#3A3A46")
        else:
            outline = QColor(base).darker(170)
    if _LOOK == "soft":
        width *= 0.6
    elif _LOOK == "sticker":
        width = max(5.0, width * 0.8)
    if isinstance(fill, QBrush):
        p.setBrush(fill)
        fill = None
        brush_set = True
    else:
        brush_set = False
    if outline is None:
        p.setPen(Qt.PenStyle.NoPen)
    else:
        pen = QPen(QColor(outline), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
    if not brush_set:
        p.setBrush(QColor(fill) if fill is not None else Qt.BrushStyle.NoBrush)


def _soft_brush(c: QColor, cx: float, cy: float, r: float, dy: float = 0) -> QBrush:
    """Dải màu tròn: sáng ở góc trên trái, tối dần ra mép (khối tròn có ánh sáng)."""
    g = QRadialGradient(QPointF(cx, cy), r, QPointF(cx - r * 0.12, cy - r * 0.15))
    g.setColorAt(0.0, QColor(c).lighter(122))
    g.setColorAt(0.5, QColor(c))
    g.setColorAt(1.0, QColor(c).darker(122))
    b = QBrush(g)
    if dy:
        b.setTransform(QTransform.fromTranslate(0, -dy))
    return b


def _fill(s: "CharacterSpec", dy: float = 0):
    """Màu thân để tô: dải màu ở nét "soft", màu phẳng ở nét khác. `dy`: painter đã dời xuống dy."""
    c = QColor(s.color)
    if _LOOK == "soft":
        if s.kind == "slime":
            return _soft_brush(c, 280, 470, 430, dy)
        return _soft_brush(c, 280, 300, 330, dy)
    return c


def _sticker_border(img: QImage, px: int = 12) -> None:
    """Viền trắng bao ngoài hình (nét "sticker"): vẽ bóng trắng của hình lệch quanh 16 hướng phía sau."""
    import math

    mask = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
    mask.fill(Qt.GlobalColor.white)
    mp = QPainter(mask)
    mp.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    mp.drawImage(0, 0, img)
    mp.end()
    p = QPainter(img)
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOver)
    for k in range(16):
        a = 2 * math.pi * k / 16
        p.drawImage(QPointF(px * math.cos(a), px * math.sin(a)), mask)
    p.end()


def _ellipse(p, x, y, w, h, fill, outline="auto", width=7):
    _style(p, fill, outline, width)
    p.drawEllipse(QRectF(x, y, w, h))


def _poly(p, pts, fill, outline="auto", width=7):
    _style(p, fill, outline, width)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _face_color(s: CharacterSpec, dy: float = 0):
    """Màu phủ lên mắt (mắt nhắm, mắt liếc): trùng với màu thân ở chỗ đó, kể cả khi thân tô dải màu."""
    return _fill(s, dy)


def _draw_ears_back(p: QPainter, s: CharacterSpec):
    c, inner = QColor(s.color), QColor("#F8BBD0")
    if s.kind == "meo":
        for sx in (1, -1):
            x = lambda v: 300 + sx * (v - 300)  # noqa: E731
            _poly(p, [(x(125), 230), (x(150), 55), (x(270), 150)], c)
            _poly(p, [(x(150), 200), (x(165), 95), (x(240), 155)], inner, outline=None)
    elif s.kind == "tho":
        for x0 in (180, 350):
            _ellipse(p, x0, 5, 70, 240, c)
            _ellipse(p, x0 + 18, 35, 34, 170, inner, outline=None)
    elif s.kind == "gau":
        for x0 in (105, 385):
            _ellipse(p, x0, 105, 110, 110, c)
            _ellipse(p, x0 + 25, 130, 60, 60, QColor(s.color).darker(125), outline=None)
    elif s.kind == "quai_vat":
        horn = QColor(s.accent)
        _poly(p, [(175, 165), (140, 30), (235, 135)], horn)
        _poly(p, [(425, 165), (460, 30), (365, 135)], horn)
    elif s.kind == "nguoi":
        for x0 in (85, 465):
            _ellipse(p, x0, 270, 50, 75, c)


def _arm(p: QPainter, pivot: tuple[float, float], angle: float, draw) -> None:
    """Vẽ một tay xoay quanh vai `pivot`."""
    p.save()
    p.translate(*pivot)
    p.rotate(angle)
    p.translate(-pivot[0], -pivot[1])
    draw()
    p.restore()


def _arm_specs(s: CharacterSpec) -> list[tuple[tuple[float, float], object]]:
    """[(vai, hàm vẽ tay ở góc 0)] cho tay trái, tay phải."""
    c, a = QColor(s.color), QColor(s.accent)
    if s.kind == "slime":
        if _LOOK == "classic":
            return [((x0 + 35, 650), lambda p, x0=x0: _ellipse(p, x0, 630, 70, 115, c, c.darker(150), 7))
                    for x0 in (55, 475)]
        return [((x0 + 35, 650), lambda p, x0=x0: _ellipse(p, x0, 630, 70, 115,
                                                            _soft_brush(c, x0 + 25, 660, 90)
                                                            if _LOOK == "soft" else c))
                for x0 in (55, 475)]
    human = s.kind == "nguoi"
    limb = a if human else c

    def draw(p, x0):
        _ellipse(p, x0, 480, 80, 230, _soft_brush(limb, x0 + 30, 560, 150) if _LOOK == "soft" else limb)
        if human:  # bàn tay
            _ellipse(p, x0 + 8, 670, 64, 64, c)
    return [((x0 + 40, 500), lambda p, x0=x0: draw(p, x0)) for x0 in (110, 410)]


def _draw_body(p: QPainter, s: CharacterSpec, mood: str | None = None, arms: bool = True):
    c, a = QColor(s.color), QColor(s.accent)
    human = s.kind == "nguoi"
    limb = a if human else c
    # chân, thân, tay
    for x0 in (205, 315):
        leg = QColor("#33415C") if human else c
        _ellipse(p, x0, 735, 80, 150, _soft_brush(leg, x0 + 30, 780, 110) if _LOOK == "soft" else leg)
    torso = a if human else c
    _style(p, _soft_brush(torso, 290, 560, 260) if _LOOK == "soft" else torso)
    p.drawRoundedRect(QRectF(165, 445, 270, 335), 110, 110)
    if not human:
        _ellipse(p, 220, 515, 160, 225, a, outline=None)
    _draw_apron(p, s)
    if arms:
        for (pivot, draw), angle in zip(_arm_specs(s), POSES.get(mood, (0, 0))):
            _arm(p, pivot, angle, lambda draw=draw: draw(p))


SLIME_DY = 185  # slime thấp và bè: mặt (mắt, miệng, phụ kiện) dời xuống so với các loài khác


def face_offset(s: CharacterSpec) -> float:
    """Độ dời dọc của mặt so với EYE_Y/MOUTH (khẩu hình và mắt nhắm dời theo)."""
    return SLIME_DY if s.kind == "slime" else 0


def _slime_path() -> QPainterPath:
    """Khối thạch: đỉnh tròn, hai bên chảy bè ra, đáy gợn sóng."""
    path = QPainterPath(QPointF(25, 815))
    path.cubicTo(QPointF(25, 720), QPointF(95, 690), QPointF(100, 560))
    path.cubicTo(QPointF(105, 400), QPointF(190, 305), QPointF(300, 305))
    path.cubicTo(QPointF(410, 305), QPointF(495, 400), QPointF(500, 560))
    path.cubicTo(QPointF(505, 690), QPointF(575, 720), QPointF(575, 815))
    # đáy gợn sóng (phải -> trái)
    path.cubicTo(QPointF(578, 865), QPointF(510, 880), QPointF(475, 858))
    path.cubicTo(QPointF(440, 885), QPointF(390, 885), QPointF(360, 862))
    path.cubicTo(QPointF(320, 890), QPointF(275, 890), QPointF(240, 862))
    path.cubicTo(QPointF(205, 885), QPointF(155, 885), QPointF(125, 858))
    path.cubicTo(QPointF(90, 880), QPointF(22, 865), QPointF(25, 815))
    return path


def _draw_slime_soft(p: QPainter, s: CharacterSpec):
    """Slime nét "soft": khối thạch tô dải màu, viền mảnh, ánh sáng phản chiếu ở đáy, bóng đổ mờ."""
    c = QColor(s.color)
    sh = QRadialGradient(QPointF(300, 868), 300)
    sh.setColorAt(0, QColor(0, 0, 0, 70))
    sh.setColorAt(1, QColor(0, 0, 0, 0))
    p.save()
    p.setTransform(QTransform(1, 0, 0, 0.12, 0, 868 * 0.88), True)
    _ellipse(p, 0, 568, 600, 600, QBrush(sh), outline=None)
    p.restore()
    path = _slime_path()
    _style(p, _fill(s), QColor(c).darker(140), 8)
    p.drawPath(path)
    p.save()
    p.setClipPath(path)
    glow = QRadialGradient(QPointF(300, 900), 260)  # ánh sáng xuyên qua thạch ở đáy
    glow.setColorAt(0, QColor(255, 255, 255, 80))
    glow.setColorAt(1, QColor(255, 255, 255, 0))
    _ellipse(p, 40, 640, 520, 520, QBrush(glow), outline=None)
    rim = QPen(QColor(255, 255, 255, 70), 10)  # viền sáng bên trong mép trái
    p.setPen(rim)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path.translated(10, 6))
    p.restore()
    hl = QLinearGradient(QPointF(0, 330), QPointF(0, 400))
    hl.setColorAt(0, QColor(255, 255, 255, 220))
    hl.setColorAt(1, QColor(255, 255, 255, 30))
    p.save()
    p.translate(205, 365)
    p.rotate(-28)
    _ellipse(p, -55, -24, 110, 48, QBrush(hl), outline=None)
    p.restore()
    _ellipse(p, 262, 332, 22, 22, QColor(255, 255, 255, 210), outline=None)
    _ellipse(p, 118, 600, 18, 70, QColor(255, 255, 255, 90), outline=None)
    for x0, y0, r in ((440, 700, 14), (470, 735, 8)):
        _ellipse(p, x0, y0, r, r, QColor(255, 255, 255, 120), outline=None)


def _draw_slime_sticker(p: QPainter, s: CharacterSpec):
    """Slime nét "sticker": màu phẳng, một mảng tối bên phải, viền đều; viền trắng thêm sau."""
    c = QColor(s.color)
    path = _slime_path()
    _style(p, c)
    p.drawPath(path)
    p.save()
    p.setClipPath(path)
    shade = QPainterPath(QPointF(600, 250))
    shade.cubicTo(QPointF(420, 420), QPointF(470, 760), QPointF(300, 900))
    shade.lineTo(QPointF(620, 900))
    shade.closeSubpath()
    _style(p, QColor(c).darker(113), outline=None)
    p.drawPath(shade)
    p.restore()
    _style(p, None)
    p.setPen(QPen(QColor("#3A3A46"), 7))
    p.drawPath(path)
    _ellipse(p, 175, 350, 70, 34, QColor(255, 255, 255, 230), outline=None)
    _ellipse(p, 255, 340, 18, 18, QColor(255, 255, 255, 230), outline=None)


_SPLIT = False  # đang vẽ lớp cho khung động: váy và lọn tóc tách ra lớp riêng (xem rig_layers)
LOCK_PIVOTS = {-1: (130, 255), 1: (470, 255)}  # gốc lọn tóc (toạ độ mặt), lọn xoay quanh đây
DRESS_PIVOT = (300, 672)  # eo váy (toạ độ khung): váy lắc và xoè quanh đây


def _draw_lock(p: QPainter, s: CharacterSpec, sx: int):
    """Lọn tóc gợn sóng rủ trước vai (sx = -1 bên trái, 1 bên phải)."""
    hair = QColor(s.hair)
    _style(p, _shade(hair, 92, 300), hair.darker(140) if _LOOK != "classic" else "auto")
    x = lambda v: 300 + sx * (v - 300)  # noqa: E731
    lock = QPainterPath(QPointF(x(110), 250))
    lock.cubicTo(QPointF(x(70), 330), QPointF(x(120), 400), QPointF(x(85), 470))
    lock.cubicTo(QPointF(x(70), 510), QPointF(x(95), 540), QPointF(x(120), 520))
    lock.cubicTo(QPointF(x(150), 470), QPointF(x(115), 380), QPointF(x(150), 300))
    lock.closeSubpath()
    p.drawPath(lock)


def _draw_dress(p: QPainter, s: CharacterSpec):
    """Váy xoè (món "vay") phủ nửa dưới thân slime, viền bèo và chuỗi ngọc; vẽ trước tay."""
    if "vay" not in accessory_items(s) or s.kind != "slime" or _SPLIT:
        return
    col = QColor(s.accent if s.accent.upper() not in ("#FFFFFF", "#FFF") else "#F8BBD0")
    skirt = QPainterPath(QPointF(102, 680))
    skirt.cubicTo(QPointF(230, 662), QPointF(370, 662), QPointF(498, 680))
    skirt.cubicTo(QPointF(520, 740), QPointF(565, 790), QPointF(585, 830))
    for x0 in (510, 430, 350, 270, 190, 110):  # viền bèo
        skirt.quadTo(QPointF(x0 + 40, 900), QPointF(x0, 862))
    skirt.quadTo(QPointF(40, 880), QPointF(15, 830))
    skirt.cubicTo(QPointF(35, 790), QPointF(80, 740), QPointF(102, 680))
    _style(p, _shade(col, 640, 900), col.darker(140))
    p.drawPath(skirt)
    _style(p, None, QColor(col).darker(118), 5)
    for x0, x1 in ((200, 150), (300, 300), (400, 450)):  # nếp váy
        p.drawLine(QPointF(x0, 700), QPointF(x1, 850))
    _style(p, None, QColor(255, 255, 255, 200), 10)  # đai lưng
    p.drawArc(QRectF(100, 655, 400, 70), 200 * 16, 140 * 16)
    for k in range(9):  # chuỗi ngọc
        x = 200 + k * 25
        y = 640 + 20 * (1 - ((k - 4) / 4) ** 2)
        _ellipse(p, x - 8, y - 8, 16, 16, "#FFFFFF", "#B0BEC5", 3)


def _draw_apron(p: QPainter, s: CharacterSpec):
    """Tạp dề (món "tap_de") ở lớp thân, vẽ trước tay: slime đeo tạp dề ngang eo, loài khác có yếm."""
    if "tap_de" not in accessory_items(s):
        return
    cloth, trim = QColor("#FFFFFF"), QColor("#EF6F6C")
    edge = QColor("#B0BEC5")
    if s.kind == "slime":
        top, bot, x0, x1 = 690, 850, 150, 450
        _style(p, None, trim, 12)  # dây buộc eo
        p.drawArc(QRectF(95, top - 40, 410, 80), 200 * 16, 140 * 16)
    else:
        top, bot, x0, x1 = 600, 770, 195, 405
        _style(p, None, trim, 10)  # dây đeo cổ
        p.drawArc(QRectF(240, 400, 120, 150), 20 * 16, 140 * 16)
        bib = QPainterPath(QPointF(240, top + 5))
        bib.lineTo(245, 480)
        bib.quadTo(QPointF(300, 470), QPointF(355, 480))
        bib.lineTo(360, top + 5)
        bib.closeSubpath()
        _style(p, _shade(cloth, 470, top), edge, 5)
        p.drawPath(bib)
    skirt = QPainterPath(QPointF(x0 + 10, top))
    skirt.quadTo(QPointF(300, top + 12), QPointF(x1 - 10, top))
    skirt.lineTo(x1, bot - 40)
    skirt.quadTo(QPointF(x1, bot), QPointF(x1 - 40, bot))
    skirt.lineTo(x0 + 40, bot)
    skirt.quadTo(QPointF(x0, bot), QPointF(x0, bot - 40))
    skirt.closeSubpath()
    _style(p, _shade(cloth, top, bot), edge, 5)
    p.drawPath(skirt)
    _style(p, None, trim, 8)  # viền màu ở gấu tạp dề
    p.drawLine(QPointF(x0 + 30, bot - 14), QPointF(x1 - 30, bot - 14))
    pk = QRectF(300 - 45, top + 45, 90, 55)  # túi trước có trái tim
    _style(p, _shade(trim.lighter(160), pk.top(), pk.bottom()), trim, 5)
    p.drawRoundedRect(pk, 12, 12)
    heart = QPainterPath(QPointF(300, pk.top() + 42))
    heart.cubicTo(QPointF(272, pk.top() + 24), QPointF(285, pk.top() + 6), QPointF(300, pk.top() + 18))
    heart.cubicTo(QPointF(315, pk.top() + 6), QPointF(328, pk.top() + 24), QPointF(300, pk.top() + 42))
    _style(p, trim, outline=None)
    p.drawPath(heart)


def _draw_slime(p: QPainter, s: CharacterSpec, mood: str | None = None, arms: bool = True):
    if _LOOK != "classic":
        (_draw_slime_soft if _LOOK == "soft" else _draw_slime_sticker)(p, s)
        _draw_dress(p, s)
        _draw_apron(p, s)
        if arms:
            for (pivot, draw), angle in zip(_arm_specs(s), POSES.get(mood, (0, 0))):
                _arm(p, pivot, angle, lambda draw=draw: draw(p))
        return
    c = QColor(s.color)
    _ellipse(p, 15, 845, 570, 45, QColor(0, 0, 0, 40), outline=None)  # bóng đổ
    path = _slime_path()
    _style(p, c, c.darker(150), 8)
    p.drawPath(path)
    # vùng tối ở đáy cho cảm giác khối; vùng mặt giữ đúng màu gốc (mắt nhắm phủ màu gốc lên)
    p.save()
    p.setClipPath(path)
    _ellipse(p, -60, 735, 720, 260, QColor(c).darker(115), outline=None)
    p.restore()
    p.setPen(QPen(QColor(c).darker(150), 8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawPath(path)
    # bóng sáng kiểu thạch
    _ellipse(p, 165, 345, 85, 46, QColor(255, 255, 255, 170), outline=None)
    _ellipse(p, 258, 330, 24, 20, QColor(255, 255, 255, 170), outline=None)
    _ellipse(p, 120, 640, 22, 60, QColor(255, 255, 255, 90), outline=None)
    for x0, y0, r in ((440, 700, 16), (200, 770, 13), (470, 770, 10)):  # bọt nhỏ
        _ellipse(p, x0, y0, r, r, QColor(255, 255, 255, 110), outline=None)
    _draw_apron(p, s)
    if arms:  # tay thạch nhỏ hai bên (đổi tư thế theo biểu cảm)
        for (pivot, draw), angle in zip(_arm_specs(s), POSES.get(mood, (0, 0))):
            _arm(p, pivot, angle, lambda draw=draw: draw(p))


def _cheeks(p: QPainter):
    if _LOOK == "soft":  # má hồng tan dần ra mép
        for cx in (180, 420):
            g = QRadialGradient(QPointF(cx, 347), 42)
            g.setColorAt(0, QColor(255, 105, 140, 150))
            g.setColorAt(1, QColor(255, 105, 140, 0))
            _ellipse(p, cx - 42, 347 - 42, 84, 84, QBrush(g), outline=None)
        return
    for x0 in (150, 390):
        _ellipse(p, x0, 330, 60, 34, QColor(255, 105, 140, 90), outline=None)


def _draw_head(p: QPainter, s: CharacterSpec):
    c = QColor(s.color)
    if s.kind == "slime":  # thân và đầu là một khối, chỉ vẽ má hồng
        _cheeks(p)
        return
    _ellipse(p, 100, 120, 400, 360, _fill(s), c.darker(140 if _LOOK != "classic" else 170))
    if s.kind == "cho":  # tai cụp phủ hai bên đầu
        ear = QColor(s.color).darker(135)
        _ellipse(p, 60, 160, 115, 240, ear)
        _ellipse(p, 425, 160, 115, 240, ear)
    if s.kind in ("meo", "cho", "gau", "tho"):  # mõm sáng màu quanh miệng
        _ellipse(p, 215, 335, 170, 115, QColor(s.accent), outline=None)
    if s.kind == "nguoi":  # tóc
        path = QPainterPath()
        path.moveTo(95, 280)
        path.arcTo(QRectF(95, 95, 410, 360), 180, -180)
        path.cubicTo(470, 200, 380, 175, 300, 190)
        path.cubicTo(220, 175, 130, 200, 95, 280)
        _style(p, QColor(s.hair))
        p.drawPath(path)
    # mũi
    if s.kind in ("cho", "gau"):
        _ellipse(p, 272, 330, 56, 38, "#2B2B2B", outline=None)
    elif s.kind in ("meo", "tho"):
        _poly(p, [(282, 340), (318, 340), (300, 360)], "#F48FB1", outline="#C2185B", width=4)
    elif s.kind == "nguoi":
        _style(p, None, QColor(s.color).darker(150), 5)
        p.drawArc(QRectF(288, 330, 24, 24), 200 * 16, 140 * 16)
    _cheeks(p)


def _draw_eyes(p: QPainter, s: CharacterSpec, mood: str | None = None, look: int = 0):
    """`look`: -1 liếc sang trái, 1 liếc sang phải (chỉ với mặt bình thường)."""
    _draw_eyes_only(p, s, mood, look)
    if "mi_cong" in accessory_items(s) and mood != "vui":  # ba sợi mi cong ở đuôi mắt
        rx, ry = _eye_box(s, mood)
        _style(p, None, "#2B2B2B", 6)
        for cx, sx in ((EYE_L, -1), (EYE_R, 1)):
            for k, (ax, ay) in enumerate(((0.55, -0.85), (0.8, -0.6), (0.95, -0.3))):
                x0, y0 = cx + sx * rx * ax, EYE_Y + ry * ay
                path = QPainterPath(QPointF(x0, y0))
                path.quadTo(QPointF(x0 + sx * 14, y0 - 6), QPointF(x0 + sx * (20 + 3 * k), y0 - 16 + 4 * k))
                p.drawPath(path)


def _soft_eye(p: QPainter, cx: float, cy: float, rx: float, ry: float, iris_r: float, d: float,
              iris_col: str, lid: bool = True):
    """Mắt nét "soft": tròng trắng có bóng mí phía trên, tròng mắt có viền và con ngươi, hai đốm sáng,
    đường mí trên đậm (kẻ mắt)."""
    white = QRectF(cx - rx, cy - ry, 2 * rx, 2 * ry)
    g = QLinearGradient(QPointF(0, cy - ry), QPointF(0, cy + ry))
    g.setColorAt(0, QColor("#DCE3EE"))
    g.setColorAt(0.35, QColor("#FFFFFF"))
    g.setColorAt(1, QColor("#FFFFFF"))
    p.setPen(QPen(QColor("#3A3036"), 3))
    p.setBrush(QBrush(g))
    p.drawEllipse(white)
    clip = QPainterPath()
    clip.addEllipse(white)
    p.save()
    p.setClipPath(clip)
    ix, iy = cx + d, cy + ry * 0.12
    ig = QRadialGradient(QPointF(ix, iy + iris_r * 0.45), iris_r * 1.15)
    ig.setColorAt(0, QColor(iris_col).lighter(175))
    ig.setColorAt(0.5, QColor(iris_col))
    ig.setColorAt(1, QColor(iris_col).darker(160))
    p.setPen(QPen(QColor(iris_col).darker(200), 2.5))
    p.setBrush(QBrush(ig))
    p.drawEllipse(QPointF(ix, iy), iris_r, iris_r * 1.12)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#140E10"))
    p.drawEllipse(QPointF(ix, iy + 2), iris_r * 0.48, iris_r * 0.55)
    p.setBrush(QColor(0, 0, 0, 45))  # bóng mí đổ lên tròng mắt
    p.drawEllipse(QRectF(cx - rx * 1.2, cy - ry * 1.55, rx * 2.4, ry * 1.0))
    p.restore()
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 245))
    p.drawEllipse(QPointF(ix - iris_r * 0.38, iy - iris_r * 0.42), iris_r * 0.34, iris_r * 0.34)
    p.setBrush(QColor(255, 255, 255, 200))
    p.drawEllipse(QPointF(ix + iris_r * 0.42, iy + iris_r * 0.45), iris_r * 0.15, iris_r * 0.15)
    if lid:  # kẻ mí trên
        pen = QPen(QColor("#2B2228"), 6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(white.adjusted(-1, -1, 1, 1), 30 * 16, 120 * 16)


def _draw_eyes_only(p: QPainter, s: CharacterSpec, mood: str | None = None, look: int = 0):
    if _LOOK == "soft" and mood in (None, "ngac", "buon", "gian") and not (s.eyes == "cham" and mood in (None, "gian")):
        for cx in (EYE_L, EYE_R):
            if mood == "ngac":
                _soft_eye(p, cx, EYE_Y, 44, 50, 13, 0, "#4E342E", lid=False)
            elif mood == "buon":
                _soft_eye(p, cx, EYE_Y + 4, 30, 34, 17, 0, "#4E342E")
            elif s.eyes == "long_lanh":
                _soft_eye(p, cx, EYE_Y, 42, 48, 29, look * 12, "#7B4B36")
            else:
                _soft_eye(p, cx, EYE_Y, 35, 40, 20, look * 14, "#5D3A2C")
        return
    if mood == "vui":  # mắt cười cong
        for cx in (EYE_L, EYE_R):
            _style(p, None, "#2B2B2B", 9)
            p.drawArc(QRectF(cx - 32, EYE_Y - 15, 64, 50), 20 * 16, 140 * 16)
        return
    if mood == "ngac":  # mắt mở to, con ngươi nhỏ
        for cx in (EYE_L, EYE_R):
            _ellipse(p, cx - 44, EYE_Y - 50, 88, 100, "#FFFFFF", "#2B2B2B", 5)
            _ellipse(p, cx - 9, EYE_Y - 10, 18, 20, "#1E1E1E", outline=None)
        return
    if mood == "buon":  # mắt nhỏ, nhìn xuống
        for cx in (EYE_L, EYE_R):
            _ellipse(p, cx - 30, EYE_Y - 30, 60, 70, "#FFFFFF", "#2B2B2B", 5)
            _ellipse(p, cx - 15, EYE_Y - 2, 30, 34, "#1E1E1E", outline=None)
            _ellipse(p, cx - 7, EYE_Y + 4, 10, 10, "#FFFFFF", outline=None)
        return
    for cx in (EYE_L, EYE_R):
        if s.eyes == "cham":  # mắt chấm: cả con mắt dịch theo hướng nhìn
            d = look * 8
            _ellipse(p, cx - 16 + d, EYE_Y - 22, 32, 44, "#1E1E1E", outline=None)
            _ellipse(p, cx - 6 + d, EYE_Y - 14, 10, 10, "#FFFFFF", outline=None)
        elif s.eyes == "long_lanh":
            d = look * 12
            _ellipse(p, cx - 42, EYE_Y - 48, 84, 96, "#FFFFFF", "#2B2B2B", 5)
            _ellipse(p, cx - 28 + d, EYE_Y - 26, 56, 64, _iris(cx + d, EYE_Y + 6, 34, "#6D4C41"), outline=None)
            _ellipse(p, cx - 16 + d, EYE_Y - 18, 18, 18, "#FFFFFF", outline=None)
            _ellipse(p, cx + 6 + d, EYE_Y + 14, 9, 9, "#FFFFFF", outline=None)
        else:
            d = look * 14
            _ellipse(p, cx - 35, EYE_Y - 40, 70, 80, "#FFFFFF", "#2B2B2B", 5)
            _ellipse(p, cx - 18 + d, EYE_Y - 14, 36, 40, _iris(cx + d, EYE_Y + 6, 22, "#4E342E"), outline=None)
            _ellipse(p, cx - 9 + d, EYE_Y - 8, 12, 12, "#FFFFFF", outline=None)


def _iris(cx: float, cy: float, r: float, color: str):
    """Tròng mắt: màu phẳng ở nét cổ điển, dải màu nâu sang đen (sâu hơn) ở nét "soft"."""
    if _LOOK != "soft":
        return "#3E2723" if color == "#6D4C41" else "#1E1E1E"
    g = QRadialGradient(QPointF(cx, cy + r * 0.4), r * 1.2)
    g.setColorAt(0, QColor(color).lighter(140))
    g.setColorAt(0.55, QColor(color))
    g.setColorAt(1, QColor("#141414"))
    return QBrush(g)


def _eye_box(s: CharacterSpec, mood: str | None = None) -> tuple[float, float]:
    if mood == "ngac":
        return 48, 54
    if mood == "buon":
        return 34, 44
    return {"cham": (20, 26), "long_lanh": (46, 52)}.get(s.eyes, (39, 44))


def _draw_mood_marks(p: QPainter, s: CharacterSpec, mood: str | None):
    """Lông mày và dấu hiệu đi kèm biểu cảm: má đỏ, giọt nước mắt, dấu giận, tia ngạc nhiên."""
    if mood is None:
        return
    _style(p, None, "#2B2B2B", 11)
    for cx, sx in ((EYE_L, -1), (EYE_R, 1)):
        if mood == "buon":  # đầu trong nhướng lên
            p.drawLine(QPointF(cx - sx * 35, EYE_Y - 85), QPointF(cx + sx * 40, EYE_Y - 62))
        elif mood == "gian":  # chau mày hình chữ V
            p.drawLine(QPointF(cx - sx * 35, EYE_Y - 50), QPointF(cx + sx * 40, EYE_Y - 82))
        elif mood == "ngac":
            p.drawArc(QRectF(cx - 40, EYE_Y - 110, 80, 40), 30 * 16, 120 * 16)
    if mood == "gian":  # mi trên sụp: phủ nửa trên của mắt
        rx, ry = _eye_box(s)
        for cx in (EYE_L, EYE_R):
            _ellipse(p, cx - rx - 3, EYE_Y - ry - 6, rx * 2 + 6, ry * 0.9, _face_color(s, face_offset(s)),
                     outline=None)
    if mood in ("vui", "gian"):
        blush = QColor(255, 80, 120, 140) if mood == "vui" else QColor(230, 40, 40, 120)
        for x0 in (140, 385):
            _ellipse(p, x0, 325, 75, 42, blush, outline=None)
    if mood == "buon":
        _style(p, QColor("#64B5F6"), QColor("#1E88E5"), 4)
        t = QPainterPath(QPointF(EYE_R + 20, EYE_Y + 40))
        t.quadTo(QPointF(EYE_R + 42, EYE_Y + 80), QPointF(EYE_R + 20, EYE_Y + 88))
        t.quadTo(QPointF(EYE_R - 2, EYE_Y + 80), QPointF(EYE_R + 20, EYE_Y + 40))
        p.drawPath(t)
    elif mood == "gian":  # dấu giận kiểu truyện tranh
        _style(p, None, "#E53935", 9)
        cx0, cy0 = 470, 140
        for sx in (-1, 1):
            for sy in (-1, 1):
                p.drawLine(QPointF(cx0 + sx * 25, cy0 + sy * 8), QPointF(cx0 + sx * 8, cy0 + sy * 8))
                p.drawLine(QPointF(cx0 + sx * 8, cy0 + sy * 8), QPointF(cx0 + sx * 8, cy0 + sy * 25))
    elif mood == "ngac":
        _style(p, None, "#FFB300", 10)
        for a, b in (((480, 100), (510, 50)), ((505, 140), (560, 120)), ((450, 80), (455, 25))):
            p.drawLine(QPointF(*a), QPointF(*b))


def _draw_sunglasses(p: QPainter):
    """Kính râm: hai tròng tối bo tròn có vệt sáng, gọng mảnh."""
    frame = QColor("#263238")
    for cx in (EYE_L, EYE_R):
        r = QRectF(cx - 68, EYE_Y - 52, 136, 100)
        if _LOOK == "soft":
            g = QLinearGradient(QPointF(0, r.top()), QPointF(0, r.bottom()))
            g.setColorAt(0, QColor("#455A64"))
            g.setColorAt(1, QColor("#101820"))
            lens = QBrush(g)
        else:
            lens = QBrush(QColor("#263238"))
        _style(p, lens, frame, 7)
        p.drawRoundedRect(r, 40, 40)
        _style(p, None, QColor(255, 255, 255, 150), 8)
        p.drawLine(QPointF(cx - 40, EYE_Y - 22), QPointF(cx - 16, EYE_Y - 34))
    _style(p, None, frame, 9)
    p.drawLine(QPointF(EYE_L + 66, EYE_Y - 16), QPointF(EYE_R - 66, EYE_Y - 16))


def _draw_glasses(p: QPainter):
    for cx in (EYE_L, EYE_R):
        _ellipse(p, cx - 56, EYE_Y - 56, 112, 112, QColor(200, 230, 255, 60), "#222222", 8)
    _style(p, None, "#222222", 8)
    p.drawLine(QPointF(EYE_L + 56, EYE_Y - 8), QPointF(EYE_R - 56, EYE_Y - 8))


def _draw_accessory_back(p: QPainter, s: CharacterSpec):
    """Phần nằm sau thân: tóc dài, áo choàng, hai u mắt ếch (thân vẽ đè lên nửa dưới)."""
    items = accessory_items(s)
    dy = face_offset(s)
    if "ao_choang" in items:
        red = QColor("#C62828")
        path = QPainterPath(QPointF(130, 330 + dy))
        path.cubicTo(QPointF(40, 480 + dy), QPointF(10, 640 + dy), QPointF(0, 700 + dy))
        path.lineTo(QPointF(600, 700 + dy))
        path.cubicTo(QPointF(590, 640 + dy), QPointF(560, 480 + dy), QPointF(470, 330 + dy))
        path.closeSubpath()
        _style(p, _shade(red, 330 + dy, 700 + dy), red.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(path)
    if "toc_dai" in items:
        hair = QColor(s.hair)
        path = QPainterPath(QPointF(300, 110 + dy))
        path.cubicTo(QPointF(80, 100 + dy), QPointF(60, 400 + dy), QPointF(40, 560 + dy))
        path.cubicTo(QPointF(90, 600 + dy), QPointF(140, 560 + dy), QPointF(150, 520 + dy))
        path.lineTo(QPointF(450, 520 + dy))
        path.cubicTo(QPointF(460, 560 + dy), QPointF(510, 600 + dy), QPointF(560, 560 + dy))
        path.cubicTo(QPointF(540, 400 + dy), QPointF(520, 100 + dy), QPointF(300, 110 + dy))
        _style(p, _shade(hair, 110 + dy, 600 + dy), hair.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(path)
    if "toc_xoan" in items:  # tóc dài gợn sóng sau lưng, đuôi tóc xoăn lọn
        hair = QColor(s.hair)
        path = QPainterPath(QPointF(300, 95 + dy))
        path.cubicTo(QPointF(120, 90 + dy), QPointF(70, 250 + dy), QPointF(80, 380 + dy))
        path.cubicTo(QPointF(90, 470 + dy), QPointF(40, 520 + dy), QPointF(55, 600 + dy))
        path.cubicTo(QPointF(65, 660 + dy), QPointF(120, 690 + dy), QPointF(150, 650 + dy))
        path.cubicTo(QPointF(170, 690 + dy), QPointF(230, 680 + dy), QPointF(230, 640 + dy))
        path.lineTo(QPointF(370, 640 + dy))
        path.cubicTo(QPointF(370, 680 + dy), QPointF(430, 690 + dy), QPointF(450, 650 + dy))
        path.cubicTo(QPointF(480, 690 + dy), QPointF(535, 660 + dy), QPointF(545, 600 + dy))
        path.cubicTo(QPointF(560, 520 + dy), QPointF(510, 470 + dy), QPointF(520, 380 + dy))
        path.cubicTo(QPointF(530, 250 + dy), QPointF(480, 90 + dy), QPointF(300, 95 + dy))
        _style(p, _shade(hair, 95 + dy, 690 + dy), hair.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(path)
    if "toc_bui" in items:  # hai búi tóc tròn trên đỉnh đầu
        hair = QColor(s.hair)
        for cx in (150, 450):
            b = _soft_brush(hair, cx, 115 + dy, 85) if _LOOK == "soft" else hair
            _ellipse(p, cx - 72, 45 + dy, 144, 140, b, hair.darker(140))
            _style(p, None, QColor(hair).darker(125), 5)
            p.drawArc(QRectF(cx - 45, 75 + dy, 90, 80), 30 * 16, 120 * 16)
    if "mat_ech" in items:
        c = QColor(s.color)
        for x0 in (95, 365):
            dome = _soft_brush(c, x0 + 60, 140 + dy, 90) if _LOOK == "soft" else c
            _ellipse(p, x0, 85 + dy, 140, 130, dome, c.darker(140 if _LOOK != "classic" else 150), 8)
            _ellipse(p, x0 + 28, 107 + dy, 84, 76, QColor("#FFFFFF"))
            _ellipse(p, x0 + 52, 127 + dy, 38, 40, QColor("#2B2B2B"), outline=None)
            _ellipse(p, x0 + 60, 133 + dy, 12, 12, QColor("#FFFFFF"), outline=None)


def _shade(color, y0: float, y1: float):
    """Màu món đồ: nét "soft" tô dải sáng ở trên, tối dần xuống dưới; nét khác giữ màu phẳng."""
    c = QColor(color)
    if _LOOK != "soft":
        return c
    g = QLinearGradient(QPointF(0, y0), QPointF(0, y1))
    g.setColorAt(0, c.lighter(125))
    g.setColorAt(1, c.darker(118))
    return QBrush(g)


def _gold(y0: float, y1: float):
    if _LOOK != "soft":
        return QColor("#FFC93C")
    g = QLinearGradient(QPointF(0, y0), QPointF(0, y1))
    g.setColorAt(0, QColor("#FFF1A8"))
    g.setColorAt(0.5, QColor("#FFC93C"))
    g.setColorAt(1, QColor("#E09A1A"))
    return QBrush(g)


def _crown(p: QPainter, cx: float, base: float, k: float, gems: tuple[str, str, str]):
    """Vương miện bo tròn: ba đỉnh có hạt tròn, đáy cong, đá quý có chấm sáng."""
    w, h = 190 * k, 95 * k
    path = QPainterPath(QPointF(cx - w / 2, base))
    path.lineTo(cx - w / 2 - 6 * k, base - h * 0.8)
    path.quadTo(QPointF(cx - w * 0.3, base - h * 0.25), QPointF(cx - w * 0.22, base - h * 0.35))
    path.lineTo(cx, base - h)
    path.lineTo(cx + w * 0.22, base - h * 0.35)
    path.quadTo(QPointF(cx + w * 0.3, base - h * 0.25), QPointF(cx + w / 2 + 6 * k, base - h * 0.8))
    path.lineTo(cx + w / 2, base)
    path.quadTo(QPointF(cx, base + 14 * k), QPointF(cx - w / 2, base))
    _style(p, _gold(base - h, base), QColor("#B9770E"), 6)
    p.drawPath(path)
    for x0, y0 in ((cx - w / 2 - 6 * k, base - h * 0.8), (cx, base - h), (cx + w / 2 + 6 * k, base - h * 0.8)):
        _ellipse(p, x0 - 11 * k, y0 - 11 * k, 22 * k, 22 * k, _gold(y0 - 11 * k, y0 + 11 * k), QColor("#B9770E"), 5)
    for (x0, col) in zip((cx - w * 0.28, cx, cx + w * 0.28), gems):
        r = (15 if x0 == cx else 11) * k
        _ellipse(p, x0 - r, base - 30 * k - r, 2 * r, 2 * r, col, QColor(col).darker(140), 4)
        _ellipse(p, x0 - r * 0.45, base - 30 * k - r * 0.6, r * 0.6, r * 0.6, QColor(255, 255, 255, 200),
                 outline=None)


# Món đội trên đầu: ở khung động được tách thành lớp riêng (rig_top.png) đung đưa theo quán tính.
TOP_ITEMS = ("vuong_mien", "vuong_mien_nho", "mu", "mu_phu_thuy", "no", "mam_la", "mu_luoi_trai", "mu_tot_nghiep",
             "mu_dau_bep")
TOP_PIVOT = (300, 150)  # điểm tựa của lớp đội đầu (toạ độ mặt, chưa cộng face_offset)


def _draw_accessory(p: QPainter, s: CharacterSpec, which: str = "all"):
    """which: "all" mọi món; "body" trừ món đội đầu; "top" chỉ món đội đầu."""
    for item in accessory_items(s):
        top = item in TOP_ITEMS
        if which == "all" or (which == "top") == top:
            _draw_item(p, s, item)


def _draw_item(p: QPainter, s: CharacterSpec, item: str):
    if item == "no":
        red = QColor("#E84A5F")
        bow = _shade(red, 105, 175)
        _poly(p, [(395, 140), (340, 105), (340, 175)], bow, red.darker(150))
        _poly(p, [(395, 140), (450, 105), (450, 175)], bow, red.darker(150))
        _ellipse(p, 378, 123, 34, 34, bow, red.darker(150))
    elif item == "kinh":
        _draw_glasses(p)
    elif item == "mu":
        hat = QColor("#2E3A59")
        _style(p, _shade(hat, 30, 165), hat.darker(150))
        p.drawRoundedRect(QRectF(200, 30, 200, 120), 30, 30)
        p.drawRoundedRect(QRectF(140, 130, 320, 34), 17, 17)
        _style(p, QColor("#E84A5F"), outline=None)
        p.drawRect(QRectF(204, 108, 192, 20))
    elif item == "vuong_mien" and _LOOK != "classic":
        _crown(p, 300, 150, 1.0, ("#E84A5F", "#42A5F5", "#E84A5F"))
    elif item == "vuong_mien_nho" and _LOOK != "classic":
        p.save()
        p.translate(300, 150)
        p.rotate(-12)
        _crown(p, 0, 0, 0.72, ("#81D4FA", "#F06292", "#81D4FA"))
        p.restore()
    elif item == "vuong_mien":
        gold = QColor("#FFC93C")
        _poly(p, [(205, 150), (215, 60), (255, 110), (300, 45), (345, 110), (385, 60), (395, 150)], gold)
        for x0, col in ((240, "#E84A5F"), (288, "#42A5F5"), (336, "#E84A5F")):
            _ellipse(p, x0, 115, 24, 24, col, outline=None)
    elif item == "tai_nghe":
        band = QColor("#37474F")
        _style(p, None, band, 22)
        p.drawArc(QRectF(95, 90, 410, 380), 15 * 16, 150 * 16)
        for x0 in (70, 470):
            _style(p, _shade("#E84A5F", 230, 350), band, 7)
            p.drawRoundedRect(QRectF(x0, 230, 60, 120), 24, 24)
    elif item == "mam_la":
        _style(p, None, "#5D4037", 9)
        p.drawLine(QPointF(300, 130), QPointF(300, 70))
        leaf = QColor("#66BB6A")
        for sx in (-1, 1):
            path = QPainterPath(QPointF(300, 80))
            path.cubicTo(QPointF(300 + sx * 30, 30), QPointF(300 + sx * 90, 40), QPointF(300 + sx * 95, 60))
            path.cubicTo(QPointF(300 + sx * 80, 95), QPointF(300 + sx * 30, 100), QPointF(300, 80))
            _style(p, _shade(leaf, 30, 100), leaf.darker(150))
            p.drawPath(path)
    elif item == "no_co":
        red = QColor("#E84A5F")
        bow = _shade(red, 450, 510)
        _poly(p, [(300, 480), (240, 450), (240, 510)], bow, red.darker(150))
        _poly(p, [(300, 480), (360, 450), (360, 510)], bow, red.darker(150))
        _ellipse(p, 284, 464, 32, 32, bow, red.darker(150))
    elif item == "vuong_mien_nho":  # vương miện nhỏ cài lệch, đá hồng
        gold = QColor("#FFD54F")
        p.save()
        p.translate(300, 120)
        p.rotate(-12)
        _poly(p, [(-75, 30), (-68, -25), (-38, 5), (0, -45), (38, 5), (68, -25), (75, 30)], gold)
        _ellipse(p, -14, -8, 28, 28, "#F06292", outline=None)
        for x0 in (-56, 40):
            _ellipse(p, x0, 2, 16, 16, "#81D4FA", outline=None)
        p.restore()
    elif item == "toc_dai":  # mái tóc phía trước
        hair = QColor(s.hair)
        path = QPainterPath(QPointF(120, 250))
        path.cubicTo(QPointF(130, 120), QPointF(220, 105), QPointF(300, 110))
        path.cubicTo(QPointF(380, 105), QPointF(470, 120), QPointF(480, 250))
        path.cubicTo(QPointF(430, 190), QPointF(360, 170), QPointF(300, 185))
        path.cubicTo(QPointF(240, 170), QPointF(170, 190), QPointF(120, 250))
        _style(p, _shade(hair, 105, 250), hair.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(path)
    elif item == "mu_phu_thuy":
        hat = QColor("#4A2C6F")
        if _LOOK == "soft":  # chóp mũ hơi cong, gập nhẹ ở đỉnh
            cone = QPainterPath(QPointF(190, 140))
            cone.cubicTo(QPointF(250, 60), QPointF(290, -40), QPointF(345, -110))
            cone.quadTo(QPointF(350, -60), QPointF(380, -40))
            cone.cubicTo(QPointF(390, 20), QPointF(405, 90), QPointF(420, 140))
            cone.closeSubpath()
            _style(p, _shade(hat, -110, 140), hat.darker(150))
            p.drawPath(cone)
        else:
            _poly(p, [(190, 140), (330, -120), (420, 140)], hat)
        _style(p, _shade(hat, 115, 175), hat.darker(150))
        p.drawEllipse(QRectF(110, 115, 380, 60))
        _style(p, _gold(110, 132), outline=None)
        p.drawRect(QRectF(205, 110, 200, 22))
    elif item == "ao_choang":  # cổ áo lông trắng
        _style(p, QColor("#FFFFFF"), QColor("#9E9E9E"), 6)
        p.drawRoundedRect(QRectF(130, 470, 340, 50), 25, 25)
        for x0 in (170, 240, 310, 380):
            _ellipse(p, x0, 488, 12, 14, "#2B2B2B", outline=None)
        _ellipse(p, 285, 515, 30, 30, "#FFC93C")
    elif item == "rau":  # bộ râu trắng dưới miệng
        beard = QColor("#F5F5F5")
        path = QPainterPath(QPointF(190, 420))
        path.cubicTo(QPointF(200, 560), QPointF(260, 600), QPointF(300, 610))
        path.cubicTo(QPointF(340, 600), QPointF(400, 560), QPointF(410, 420))
        path.cubicTo(QPointF(360, 450), QPointF(240, 450), QPointF(190, 420))
        _style(p, beard, QColor("#BDBDBD"), 6)
        p.drawPath(path)
    elif item == "toc_xoan":  # mái lệch có lọn rủ hai bên mặt, ánh tóc
        hair = QColor(s.hair)
        fringe = QPainterPath(QPointF(105, 300))
        fringe.cubicTo(QPointF(100, 150), QPointF(200, 92), QPointF(300, 95))
        fringe.cubicTo(QPointF(410, 92), QPointF(505, 150), QPointF(495, 300))
        fringe.cubicTo(QPointF(470, 230), QPointF(430, 190), QPointF(380, 175))
        fringe.cubicTo(QPointF(350, 215), QPointF(300, 225), QPointF(250, 205))
        fringe.cubicTo(QPointF(220, 230), QPointF(170, 235), QPointF(150, 215))
        fringe.cubicTo(QPointF(130, 240), QPointF(115, 270), QPointF(105, 300))
        _style(p, _shade(hair, 92, 300), hair.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(fringe)
        if not _SPLIT:  # khung động vẽ lọn tóc ở lớp riêng để lọn tóc đung đưa
            for sx in (-1, 1):
                _draw_lock(p, s, sx)
        if _LOOK == "soft":  # sợi tóc
            _style(p, None, QColor(hair).darker(122), 3)
            for x0, c1, x1 in ((180, 150, 160), (230, 200, 215), (300, 270, 290), (360, 400, 380), (420, 450, 440)):
                path = QPainterPath(QPointF(x0, 112))
                path.quadTo(QPointF(c1, 150), QPointF(x1, 200))
                p.drawPath(path)
        _style(p, None, QColor(255, 255, 255, 150 if _LOOK == "soft" else 110), 9)
        p.drawArc(QRectF(170, 120, 260, 120), 40 * 16, 70 * 16)
    elif item == "toc_bui":  # mái bằng cong và nơ trên hai búi
        hair = QColor(s.hair)
        fringe = QPainterPath(QPointF(125, 250))
        fringe.cubicTo(QPointF(120, 140), QPointF(210, 100), QPointF(300, 102))
        fringe.cubicTo(QPointF(390, 100), QPointF(480, 140), QPointF(475, 250))
        for x0 in (420, 360, 300, 240, 180):
            fringe.quadTo(QPointF(x0 + 30, 195), QPointF(x0, 215))
        fringe.quadTo(QPointF(150, 200), QPointF(125, 250))
        _style(p, _shade(hair, 100, 250), hair.darker(140) if _LOOK != "classic" else "auto")
        p.drawPath(fringe)
        for cx in (150, 450):
            red = QColor("#FF6F91")
            bow = _shade(red, 100, 150)
            _poly(p, [(cx, 125), (cx - 45, 100), (cx - 45, 152)], bow, red.darker(150), 5)
            _poly(p, [(cx, 125), (cx + 45, 100), (cx + 45, 152)], bow, red.darker(150), 5)
            _ellipse(p, cx - 13, 112, 26, 26, bow, red.darker(150), 5)
    elif item == "kinh_ram":
        _draw_sunglasses(p)
    elif item == "mu_luoi_trai":  # mũ lưỡi trai nhìn thẳng: chỏm tròn chia múi, lưỡi trai cong phía trước
        cap = QColor("#3E7CD6")
        dome = QPainterPath(QPointF(165, 170))
        dome.cubicTo(QPointF(165, 40), QPointF(435, 40), QPointF(435, 170))
        dome.quadTo(QPointF(300, 150), QPointF(165, 170))
        _style(p, _shade(cap, 50, 170), cap.darker(145))
        p.drawPath(dome)
        _style(p, None, cap.darker(125), 4)
        for x0, x1 in ((300, 300), (300, 230), (300, 370)):
            path = QPainterPath(QPointF(300, 60))
            path.quadTo(QPointF((x0 + x1) / 2 + (x1 - 300) * 0.3, 110), QPointF(x1, 158))
            p.drawPath(path)
        _ellipse(p, 288, 50, 24, 16, cap.darker(115), cap.darker(145), 4)
        _ellipse(p, 262, 92, 76, 50, QColor("#FFFFFF"), cap.darker(125), 4)  # miếng vá hình ngôi sao
        star = QPainterPath(QPointF(300, 99))
        for k in range(1, 10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = 18 if k % 2 == 0 else 8
            star.lineTo(300 + rr * math.cos(a), 118 + rr * math.sin(a))
        star.closeSubpath()
        _style(p, QColor("#FFC93C"), outline=None)
        p.drawPath(star)
        brim = QPainterPath(QPointF(140, 172))
        brim.quadTo(QPointF(300, 140), QPointF(460, 172))
        brim.quadTo(QPointF(300, 225), QPointF(140, 172))
        _style(p, _shade(cap.darker(110), 150, 210), cap.darker(150))
        p.drawPath(brim)
    elif item == "mu_tot_nghiep":  # mũ vuông tốt nghiệp có tua vàng
        navy = QColor("#283A5E")
        _style(p, _shade(navy, 100, 165), navy.darker(140))
        band = QPainterPath(QPointF(200, 100))
        band.lineTo(400, 100)
        band.lineTo(400, 150)
        band.quadTo(QPointF(300, 180), QPointF(200, 150))
        band.closeSubpath()
        p.drawPath(band)
        _poly(p, [(300, 38), (480, 88), (300, 138), (120, 88)], _shade(navy.lighter(130), 38, 138), navy.darker(150))
        _ellipse(p, 290, 78, 20, 20, _gold(78, 98), QColor("#B9770E"), 4)
        _style(p, None, QColor("#FFC93C"), 6)
        p.drawLine(QPointF(300, 88), QPointF(450, 98))
        p.drawLine(QPointF(450, 98), QPointF(452, 190))
        tassel = QPainterPath(QPointF(440, 185))
        tassel.lineTo(464, 185)
        tassel.lineTo(470, 235)
        tassel.lineTo(434, 235)
        tassel.closeSubpath()
        _style(p, _gold(185, 235), QColor("#B9770E"), 4)
        p.drawPath(tassel)
    elif item == "mu_dau_bep":  # mũ đầu bếp trắng phồng
        white = QColor("#FFFFFF")
        edge = QColor("#B0BEC5")
        puff = QPainterPath()
        puff.addRect(QRectF(195, 80, 210, 60))
        for cx, cy, r in ((215, 85, 62), (300, 52, 74), (385, 85, 62)):
            ball = QPainterPath()
            ball.addEllipse(QPointF(cx, cy), r, r)
            puff = puff.united(ball)
        if _LOOK == "soft":
            g = QRadialGradient(QPointF(260, 30), 220)
            g.setColorAt(0, QColor("#FFFFFF"))
            g.setColorAt(1, QColor("#DCE3EA"))
            fill = QBrush(g)
        else:
            fill = QBrush(white)
        _style(p, fill, edge, 6)
        p.drawPath(puff)
        _style(p, None, QColor(edge).lighter(110), 4)
        for x0 in (255, 345):
            p.drawLine(QPointF(x0, 70), QPointF(x0 + (8 if x0 > 300 else -8), 125))
        _style(p, _shade(white, 115, 168), edge, 6)
        p.drawRoundedRect(QRectF(190, 115, 220, 52), 16, 16)
    elif item == "khan_quang_do":  # khăn quàng đỏ thắt nút trước cổ, hai đuôi tam giác
        red = QColor("#E53935")
        _style(p, _shade(red, 440, 500), red.darker(140), 6)
        collar = QPainterPath(QPointF(185, 445))
        collar.quadTo(QPointF(300, 500), QPointF(415, 445))
        collar.lineTo(QPointF(410, 470))
        collar.quadTo(QPointF(300, 525), QPointF(190, 470))
        collar.closeSubpath()
        p.drawPath(collar)
        _poly(p, [(292, 492), (240, 600), (282, 588)], _shade(red, 490, 600), red.darker(140), 6)
        _poly(p, [(308, 492), (352, 598), (318, 590)], _shade(red.darker(108), 490, 600), red.darker(140), 6)
        _ellipse(p, 280, 474, 40, 36, _shade(red.lighter(108), 474, 510), red.darker(140), 6)
    elif item == "ca_vat":  # cổ áo trắng và cà vạt sọc
        _poly(p, [(300, 470), (235, 448), (250, 505)], "#FFFFFF", "#B0BEC5", 5)
        _poly(p, [(300, 470), (365, 448), (350, 505)], "#FFFFFF", "#B0BEC5", 5)
        tie = QColor("#3F51B5")
        blade = QPainterPath(QPointF(288, 495))
        blade.lineTo(312, 495)
        blade.lineTo(332, 610)
        blade.lineTo(300, 645)
        blade.lineTo(268, 610)
        blade.closeSubpath()
        _style(p, _shade(tie, 495, 645), tie.darker(140), 5)
        p.drawPath(blade)
        p.save()
        p.setClipPath(blade)
        _style(p, None, QColor("#FFC93C"), 7)
        for k in range(5):
            y = 515 + k * 28
            p.drawLine(QPointF(260, y + 16), QPointF(340, y - 16))
        p.restore()
        _poly(p, [(282, 466), (318, 466), (312, 498), (288, 498)], _shade(tie.lighter(115), 466, 498),
              tie.darker(140), 5)
    elif item == "khan":
        scarf = QColor("#E84A5F")
        _style(p, _shade(scarf, 440, 590), scarf.darker(150))
        p.drawRoundedRect(QRectF(185, 440, 230, 52), 26, 26)
        p.drawRoundedRect(QRectF(330, 470, 50, 120), 20, 20)


def draw_body(s: CharacterSpec, mood: str | None = None, part: str = "all") -> QImage:
    """Thân + mặt (không có miệng). `mood`: biểu cảm trong lipsync.EMOTIONS, None = bình thường.
    `part`: "all" cả hình; "base" thân không tay, không mặt; "face" đầu và mặt; "face_only" đầu và
    mặt không có món đội đầu; "top" chỉ món đội đầu (để dựng khung động: thân, tay xoay theo góc,
    mặt, rồi món đội đầu đung đưa)."""
    _use(s)
    img, p = _canvas()
    if part in ("all", "base"):
        _draw_accessory_back(p, s)
        if s.kind == "slime":
            _draw_slime(p, s, mood, arms=part == "all")
        else:
            _draw_ears_back(p, s)
            _draw_body(p, s, mood, arms=part == "all")
    if part == "base":
        p.end()
        if _LOOK == "sticker":
            _sticker_border(img)
        return img
    p.translate(0, face_offset(s))
    if part == "top":
        _draw_accessory(p, s, "top")
        p.end()
        return img
    if part in ("lock_l", "lock_r"):
        _draw_lock(p, s, -1 if part == "lock_l" else 1)
        p.end()
        return img
    _draw_head(p, s)
    _draw_eyes(p, s, mood)
    _draw_mood_marks(p, s, mood)
    _draw_accessory(p, s, "body" if part == "face_only" else "all")
    p.end()
    if _LOOK == "sticker" and part == "all":
        _sticker_border(img)
    return img


def draw_blink(s: CharacterSpec, mood: str | None = None) -> QImage:
    """Mắt nhắm: phủ màu mặt lên mắt rồi vẽ đường cong; vẽ lại kính nếu có."""
    _use(s)
    img, p = _canvas()
    p.translate(0, face_offset(s))
    rx, ry = _eye_box(s, mood)
    for cx in (EYE_L, EYE_R):
        _ellipse(p, cx - rx, EYE_Y - ry, rx * 2, ry * 2, _face_color(s, face_offset(s)), outline=None)
        _style(p, None, "#2B2B2B", 7)
        p.drawArc(QRectF(cx - rx * 0.8, EYE_Y - 20, rx * 1.6, 34), 200 * 16, 140 * 16)
    if "kinh" in accessory_items(s):
        _draw_glasses(p)
    if "kinh_ram" in accessory_items(s):
        _draw_sunglasses(p)
    p.end()
    return img


def draw_look(s: CharacterSpec, look: int) -> QImage:
    """Lớp mắt liếc (look_l.png / look_r.png): phủ màu mặt lên mắt rồi vẽ lại con ngươi lệch
    sang một bên. Dùng khi nhân vật nghe người khác nói (mặt bình thường)."""
    _use(s)
    img, p = _canvas()
    p.translate(0, face_offset(s))
    rx, ry = _eye_box(s)
    for cx in (EYE_L, EYE_R):
        _ellipse(p, cx - rx - 2, EYE_Y - ry - 2, rx * 2 + 4, ry * 2 + 4, _face_color(s, face_offset(s)),
                 outline=None)
    _draw_eyes(p, s, None, look)
    if "kinh" in accessory_items(s):
        _draw_glasses(p)
    if "kinh_ram" in accessory_items(s):
        _draw_sunglasses(p)
    p.end()
    return img


def _mouth_fill(y0: float, y1: float):
    """Lòng miệng: nét "soft" tối ở trên, đỏ ấm dần xuống dưới."""
    if _LOOK != "soft":
        return MOUTH_DARK
    g = QLinearGradient(QPointF(0, y0), QPointF(0, y1))
    g.setColorAt(0, QColor("#3A0F16"))
    g.setColorAt(1, QColor("#8A2D3A"))
    return QBrush(g)


def draw_mouth(shape: str, dy: float = 0) -> QImage:
    """Khẩu hình theo chuẩn Rhubarb: X nghỉ, A mím, B hé răng, C mở vừa, D mở to, E tròn,
    F chu môi, G răng chạm môi, H lưỡi."""
    if shape not in SHAPES:  # kiểm tra trước khi mở QPainter: QPainter bỏ dở sẽ làm sập Qt
        raise ValueError(f"Khẩu hình không hợp lệ: {shape}")
    img, p = _canvas()
    x, y = MOUTH.x(), MOUTH.y() + dy
    teeth = QColor("#FFFFFF")
    if shape == "X":
        _style(p, None, LINE, 7)
        path = QPainterPath(QPointF(x - 35, y - 5))
        path.quadTo(QPointF(x, y + 20), QPointF(x + 35, y - 5))
        p.drawPath(path)
    elif shape == "A":
        _style(p, None, LINE, 9)
        p.drawLine(QPointF(x - 26, y + 2), QPointF(x + 26, y + 2))
    elif shape in ("B", "G"):
        _style(p, MOUTH_DARK, LINE, 5)
        p.drawRoundedRect(QRectF(x - 30, y - 12, 60, 26), 12, 12)
        _style(p, teeth, outline=None)
        p.drawRoundedRect(QRectF(x - 25, y - 9, 50, 10 if shape == "B" else 13), 4, 4)
        if shape == "G":  # môi dưới chạm răng trên
            _style(p, None, TONGUE.darker(130), 7)
            p.drawLine(QPointF(x - 24, y + 8), QPointF(x + 24, y + 8))
    elif shape in ("C", "D", "H"):
        w, h = (64, 46) if shape == "C" else (84, 72) if shape == "D" else (64, 52)
        _ellipse(p, x - w / 2, y - h / 2, w, h, _mouth_fill(y - h / 2, y + h / 2), LINE, 5)
        if shape == "H":  # lưỡi chạm lợi trên
            _ellipse(p, x - 17, y - h / 2 + 5, 34, 18, TONGUE, outline=None)
        else:
            _ellipse(p, x - w * 0.3, y + h * 0.08, w * 0.6, h * 0.38, TONGUE, outline=None)
        if shape == "D":
            _style(p, teeth, outline=None)
            p.drawChord(QRectF(x - w / 2 + 6, y - h / 2 + 4, w - 12, h * 0.5), 30 * 16, 120 * 16)
    elif shape == "E":
        _ellipse(p, x - 24, y - 25, 48, 50, _mouth_fill(y - 25, y + 25), LINE, 5)
        _ellipse(p, x - 13, y + 3, 26, 15, TONGUE, outline=None)
    else:  # F
        _ellipse(p, x - 15, y - 13, 30, 26, MOUTH_DARK, TONGUE.darker(130), 8)
    p.end()
    return img


def draw_rest_mouth(mood: str, dy: float = 0) -> QImage:
    """Miệng lúc không nói của từng biểu cảm (mouth_X_<bc>.png)."""
    img, p = _canvas()
    x, y = MOUTH.x(), MOUTH.y() + dy
    if mood == "vui":  # cười tươi
        _style(p, MOUTH_DARK, LINE, 5)
        path = QPainterPath(QPointF(x - 50, y - 12))
        path.quadTo(QPointF(x, y - 2), QPointF(x + 50, y - 12))
        path.quadTo(QPointF(x, y + 75), QPointF(x - 50, y - 12))
        p.drawPath(path)
        _ellipse(p, x - 20, y + 18, 40, 20, TONGUE, outline=None)
    elif mood == "buon":  # mếu
        _style(p, None, LINE, 8)
        path = QPainterPath(QPointF(x - 35, y + 15))
        path.quadTo(QPointF(x, y - 15), QPointF(x + 35, y + 15))
        p.drawPath(path)
    elif mood == "gian":  # nghiến răng
        _style(p, MOUTH_DARK, LINE, 5)
        p.drawRoundedRect(QRectF(x - 38, y - 14, 76, 30), 10, 10)
        _style(p, QColor("#FFFFFF"), outline=None)
        p.drawRect(QRectF(x - 33, y - 10, 66, 10))
        p.drawRect(QRectF(x - 33, y + 5, 66, 8))
    elif mood == "ngac":  # há miệng chữ O
        _ellipse(p, x - 26, y - 22, 52, 62, MOUTH_DARK, LINE, 5)
    else:
        p.end()
        raise ValueError(f"Biểu cảm không hợp lệ: {mood}")
    p.end()
    return img


def layers(s: CharacterSpec) -> dict[str, QImage]:
    """Đủ bộ lớp cho lipsync.Character: body, blink, mouth_X..H và lớp của từng biểu cảm."""
    if s.kind == HAND_DRAWN:
        from . import notionists as nt
        return nt.layers({**nt.default_parts(), **s.parts}, (s.color, s.hair, s.accent))
    dy = face_offset(s)
    out = {"body": draw_body(s), "blink": draw_blink(s), **{f"mouth_{m}": draw_mouth(m, dy) for m in SHAPES},
           "look_l": draw_look(s, -1), "look_r": draw_look(s, 1)}
    out.update(rig_layers(s))
    for mood in EMOTIONS:
        out[f"body_{mood}"] = draw_body(s, mood)
        if mood != "vui":  # mắt cười đã híp, không cần chớp
            out[f"blink_{mood}"] = draw_blink(s, mood)
        out[f"mouth_X_{mood}"] = draw_rest_mouth(mood, dy)
    return out


def draw_arm(s: CharacterSpec, side: int) -> QImage:
    """Một tay (0 trái, 1 phải) ở tư thế buông, để khung động xoay quanh vai."""
    _use(s)
    img, p = _canvas()
    _arm_specs(s)[side][1](p)
    p.end()
    if _LOOK == "sticker":
        _sticker_border(img, 8)
    return img


def rig_layers(s: CharacterSpec) -> dict[str, QImage]:
    """Lớp tách rời cho khung động (lipsync.Rig): thân không tay, hai tay, mặt từng biểu cảm."""
    global _SPLIT
    split = has_top(s)
    face = "face_only" if split else "face"
    items = accessory_items(s)
    _SPLIT = True
    try:
        out = {"rig_base": draw_body(s, None, "base"), "rig_face": draw_body(s, None, face),
               "arm_l": draw_arm(s, 0), "arm_r": draw_arm(s, 1)}
        for mood in EMOTIONS:
            out[f"rig_face_{mood}"] = draw_body(s, mood, face)
    finally:
        _SPLIT = False
    if split:
        out["rig_top"] = draw_body(s, None, "top")
    if "toc_xoan" in items:
        out["rig_lock_l"] = draw_body(s, None, "lock_l")
        out["rig_lock_r"] = draw_body(s, None, "lock_r")
    if "vay" in items and s.kind == "slime":
        img, p = _canvas()
        _use(s)
        _draw_dress(p, s)
        p.end()
        out["rig_skirt"] = img
    return out


def has_top(s: CharacterSpec) -> bool:
    return any(item in TOP_ITEMS for item in accessory_items(s))


def rig_config(s: CharacterSpec) -> dict:
    """Vai của hai tay và góc tay theo biểu cảm, ghi vào nhanvat.json (khoá "rig")."""
    cfg = {"arms": [list(pivot) for pivot, _draw in _arm_specs(s)],
           "poses": {k: list(v) for k, v in POSES.items() if k is not None}}
    if has_top(s):
        cfg["top"] = [TOP_PIVOT[0], TOP_PIVOT[1] + face_offset(s)]
    items = accessory_items(s)
    swing = []  # lớp đung đưa: váy (lắc và xoè dưới tay), lọn tóc (xoay quanh gốc, trên mặt)
    if "vay" in items and s.kind == "slime":
        swing.append({"file": "rig_skirt.png", "pivot": list(DRESS_PIVOT), "kind": "skirt"})
    if "toc_xoan" in items:
        for side, name in ((-1, "rig_lock_l.png"), (1, "rig_lock_r.png")):
            px, py = LOCK_PIVOTS[side]
            swing.append({"file": name, "pivot": [px, py + face_offset(s)], "kind": "lock"})
    if swing:
        cfg["swing"] = swing
    return cfg


def compose(layer_set: dict[str, QImage], mouth: str = "X", blink: bool = False,
            mood: str | None = None) -> QImage:
    """Ghép lớp như lipsync khi dựng video: biểu cảm thiếu lớp nào thì dùng lớp thường."""
    sfx = f"_{mood}" if mood and f"body_{mood}" in layer_set else ""
    img = layer_set[f"body{sfx}"].copy()
    p = QPainter(img)
    p.drawImage(0, 0, layer_set.get(f"mouth_{mouth}{sfx}", layer_set[f"mouth_{mouth}"]))
    if blink and (not sfx or f"blink{sfx}" in layer_set):
        p.drawImage(0, 0, layer_set[f"blink{sfx}"])
    p.end()
    return img


def preview(s: CharacterSpec, mouth: str = "X", blink: bool = False, mood: str | None = None) -> QImage:
    """Ảnh ghép body + miệng (+ mắt nhắm) để xem trước."""
    return compose(layers(s), mouth, blink, mood)


# ---------- lưu ----------

def safe_folder_name(name: str) -> str:
    # NFC trước: ở dạng tách dấu, dấu thanh là ký tự riêng (không phải chữ) và sẽ bị lọc mất
    safe = "".join(c for c in unicodedata.normalize("NFC", name) if c.isalnum() or c in " -_").strip()
    if not safe:
        raise ValueError("Tên nhân vật không hợp lệ")
    if safe.upper() in _WINDOWS_RESERVED:
        safe += "_"
    return safe


def make_character(s: CharacterSpec, cast_dir: str | Path, overwrite: bool = False) -> Path:
    """Ghi nhân vật vào `cast_dir/<tên>/`. Tên thư mục là tên dùng trong kịch bản ("Tên: lời")."""
    if s.kind not in KINDS:
        raise ValueError(f"Loài không hợp lệ: {s.kind}")
    folder = Path(cast_dir) / safe_folder_name(s.name)
    if (folder / "body.png").exists() and not overwrite:
        raise FileExistsError(f"Đã có nhân vật {folder.name} trong {cast_dir}")
    folder.mkdir(parents=True, exist_ok=True)
    for name, img in layers(s).items():
        if not img.save(str(folder / f"{name}.png")):
            raise OSError(f"Không ghi được {folder / name}.png")
    cfg = {"voice": s.voice, "rate": s.rate, "pitch": s.pitch, "tao_boi_app": asdict(s)}
    if s.kind != HAND_DRAWN:
        cfg["rig"] = rig_config(s)
    if s.kind == HAND_DRAWN:
        cfg["faces"] = "right"  # bộ Notionists vẽ nghiêng sang phải; app tự lật để quay vào giữa
    (folder / "nhanvat.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    return folder


def load_spec(folder: str | Path) -> CharacterSpec | None:
    """Đọc lại thông số nhân vật đã tạo bằng app (để sửa tiếp); None nếu nhân vật tự vẽ."""
    path = Path(folder) / "nhanvat.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig")).get("tao_boi_app")
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(data, dict):
        return None
    known = CharacterSpec.__dataclass_fields__
    return CharacterSpec(**{k: v for k, v in data.items() if k in known})
