"""Tạo nhân vật hoạt hình 2D ngay trong app, không cần tự vẽ.

Chọn loài, màu, kiểu mắt, phụ kiện -> vẽ ra bộ PNG đúng định dạng của lipsync.Character:
body.png, mouth_X.png ... mouth_H.png (đủ 9 khẩu hình Rhubarb) và blink.png, kèm nhanvat.json
chứa giọng đọc. Mỗi biểu cảm (vui, buồn, giận, ngạc nhiên) có thêm body_<bc>.png (mặt và tư thế
tay riêng), blink_<bc>.png và mouth_X_<bc>.png (miệng lúc nghỉ). Vẽ bằng QPainter của PySide6 nên không cần thêm thư viện nào."""

from __future__ import annotations

import json
import random
import unicodedata
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPolygonF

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
               "mu_phu_thuy": "Mũ phù thuỷ", "ao_choang": "Áo choàng", "rau": "Râu"}
COSTUME_ONLY = ("mat_ech", "toc_dai", "mu_phu_thuy", "ao_choang", "rau", "vuong_mien_nho")  # không bốc ngẫu nhiên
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
}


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


def _style(p: QPainter, fill: QColor | str | None, outline: QColor | str | None = "auto", width: float = 7):
    """outline="auto": viền đậm hơn màu tô; None: không viền."""
    if outline == "auto":
        outline = QColor(fill).darker(170) if fill is not None else None
    if outline is None:
        p.setPen(Qt.PenStyle.NoPen)
    else:
        pen = QPen(QColor(outline), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
    p.setBrush(QColor(fill) if fill is not None else Qt.BrushStyle.NoBrush)


def _ellipse(p, x, y, w, h, fill, outline="auto", width=7):
    _style(p, fill, outline, width)
    p.drawEllipse(QRectF(x, y, w, h))


def _poly(p, pts, fill, outline="auto", width=7):
    _style(p, fill, outline, width)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))


def _face_color(s: CharacterSpec) -> QColor:
    return QColor(s.color)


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
        return [((x0 + 35, 650), lambda p, x0=x0: _ellipse(p, x0, 630, 70, 115, c, c.darker(150), 7))
                for x0 in (55, 475)]
    human = s.kind == "nguoi"
    limb = a if human else c

    def draw(p, x0):
        _ellipse(p, x0, 480, 80, 230, limb)
        if human:  # bàn tay
            _ellipse(p, x0 + 8, 670, 64, 64, c)
    return [((x0 + 40, 500), lambda p, x0=x0: draw(p, x0)) for x0 in (110, 410)]


def _draw_body(p: QPainter, s: CharacterSpec, mood: str | None = None, arms: bool = True):
    c, a = QColor(s.color), QColor(s.accent)
    human = s.kind == "nguoi"
    limb = a if human else c
    # chân, thân, tay
    for x0 in (205, 315):
        _ellipse(p, x0, 735, 80, 150, QColor("#33415C") if human else c)
    _style(p, a if human else c)
    p.drawRoundedRect(QRectF(165, 445, 270, 335), 110, 110)
    if not human:
        _ellipse(p, 220, 515, 160, 225, a, outline=None)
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


def _draw_slime(p: QPainter, s: CharacterSpec, mood: str | None = None, arms: bool = True):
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
    if arms:  # tay thạch nhỏ hai bên (đổi tư thế theo biểu cảm)
        for (pivot, draw), angle in zip(_arm_specs(s), POSES.get(mood, (0, 0))):
            _arm(p, pivot, angle, lambda draw=draw: draw(p))


def _draw_head(p: QPainter, s: CharacterSpec):
    c = QColor(s.color)
    if s.kind == "slime":  # thân và đầu là một khối, chỉ vẽ má hồng
        for x0 in (150, 390):
            _ellipse(p, x0, 330, 60, 34, QColor(255, 105, 140, 90), outline=None)
        return
    _ellipse(p, 100, 120, 400, 360, c)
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
    # má hồng
    for x0 in (150, 390):
        _ellipse(p, x0, 330, 60, 34, QColor(255, 105, 140, 90), outline=None)


def _draw_eyes(p: QPainter, s: CharacterSpec, mood: str | None = None, look: int = 0):
    """`look`: -1 liếc sang trái, 1 liếc sang phải (chỉ với mặt bình thường)."""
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
            _ellipse(p, cx - 28 + d, EYE_Y - 26, 56, 64, "#3E2723", outline=None)
            _ellipse(p, cx - 16 + d, EYE_Y - 18, 18, 18, "#FFFFFF", outline=None)
            _ellipse(p, cx + 6 + d, EYE_Y + 14, 9, 9, "#FFFFFF", outline=None)
        else:
            d = look * 14
            _ellipse(p, cx - 35, EYE_Y - 40, 70, 80, "#FFFFFF", "#2B2B2B", 5)
            _ellipse(p, cx - 18 + d, EYE_Y - 14, 36, 40, "#1E1E1E", outline=None)
            _ellipse(p, cx - 9 + d, EYE_Y - 8, 12, 12, "#FFFFFF", outline=None)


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
            _ellipse(p, cx - rx - 3, EYE_Y - ry - 6, rx * 2 + 6, ry * 0.9, _face_color(s), outline=None)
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
        _style(p, red)
        p.drawPath(path)
    if "toc_dai" in items:
        hair = QColor(s.hair)
        path = QPainterPath(QPointF(300, 110 + dy))
        path.cubicTo(QPointF(80, 100 + dy), QPointF(60, 400 + dy), QPointF(40, 560 + dy))
        path.cubicTo(QPointF(90, 600 + dy), QPointF(140, 560 + dy), QPointF(150, 520 + dy))
        path.lineTo(QPointF(450, 520 + dy))
        path.cubicTo(QPointF(460, 560 + dy), QPointF(510, 600 + dy), QPointF(560, 560 + dy))
        path.cubicTo(QPointF(540, 400 + dy), QPointF(520, 100 + dy), QPointF(300, 110 + dy))
        _style(p, hair)
        p.drawPath(path)
    if "mat_ech" in items:
        c = QColor(s.color)
        for x0 in (95, 365):
            _ellipse(p, x0, 85 + dy, 140, 130, c, c.darker(150), 8)
            _ellipse(p, x0 + 28, 107 + dy, 84, 76, QColor("#FFFFFF"))
            _ellipse(p, x0 + 52, 127 + dy, 38, 40, QColor("#2B2B2B"), outline=None)
            _ellipse(p, x0 + 60, 133 + dy, 12, 12, QColor("#FFFFFF"), outline=None)


def _draw_accessory(p: QPainter, s: CharacterSpec):
    for item in accessory_items(s):
        _draw_item(p, s, item)


def _draw_item(p: QPainter, s: CharacterSpec, item: str):
    if item == "no":
        red = QColor("#E84A5F")
        _poly(p, [(395, 140), (340, 105), (340, 175)], red)
        _poly(p, [(395, 140), (450, 105), (450, 175)], red)
        _ellipse(p, 378, 123, 34, 34, red)
    elif item == "kinh":
        _draw_glasses(p)
    elif item == "mu":
        hat = QColor("#2E3A59")
        _style(p, hat)
        p.drawRoundedRect(QRectF(200, 30, 200, 120), 30, 30)
        p.drawRoundedRect(QRectF(140, 130, 320, 34), 17, 17)
        _style(p, QColor("#E84A5F"), outline=None)
        p.drawRect(QRectF(204, 108, 192, 20))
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
            _style(p, QColor("#E84A5F"), band, 7)
            p.drawRoundedRect(QRectF(x0, 230, 60, 120), 24, 24)
    elif item == "mam_la":
        _style(p, None, "#5D4037", 9)
        p.drawLine(QPointF(300, 130), QPointF(300, 70))
        leaf = QColor("#66BB6A")
        for sx in (-1, 1):
            path = QPainterPath(QPointF(300, 80))
            path.cubicTo(QPointF(300 + sx * 30, 30), QPointF(300 + sx * 90, 40), QPointF(300 + sx * 95, 60))
            path.cubicTo(QPointF(300 + sx * 80, 95), QPointF(300 + sx * 30, 100), QPointF(300, 80))
            _style(p, leaf)
            p.drawPath(path)
    elif item == "no_co":
        red = QColor("#E84A5F")
        _poly(p, [(300, 480), (240, 450), (240, 510)], red)
        _poly(p, [(300, 480), (360, 450), (360, 510)], red)
        _ellipse(p, 284, 464, 32, 32, red)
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
        _style(p, hair)
        p.drawPath(path)
    elif item == "mu_phu_thuy":
        hat = QColor("#4A2C6F")
        _poly(p, [(190, 140), (330, -120), (420, 140)], hat)
        _style(p, hat)
        p.drawEllipse(QRectF(110, 115, 380, 60))
        _style(p, QColor("#FFC93C"), outline=None)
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
    elif item == "khan":
        scarf = QColor("#E84A5F")
        _style(p, scarf)
        p.drawRoundedRect(QRectF(185, 440, 230, 52), 26, 26)
        p.drawRoundedRect(QRectF(330, 470, 50, 120), 20, 20)


def draw_body(s: CharacterSpec, mood: str | None = None, part: str = "all") -> QImage:
    """Thân + mặt (không có miệng). `mood`: biểu cảm trong lipsync.EMOTIONS, None = bình thường.
    `part`: "all" cả hình; "base" thân không tay, không mặt; "face" đầu và mặt (để dựng khung động:
    thân, rồi tay xoay theo góc, rồi mặt)."""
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
        return img
    p.translate(0, face_offset(s))
    _draw_head(p, s)
    _draw_eyes(p, s, mood)
    _draw_mood_marks(p, s, mood)
    _draw_accessory(p, s)
    p.end()
    return img


def draw_blink(s: CharacterSpec, mood: str | None = None) -> QImage:
    """Mắt nhắm: phủ màu mặt lên mắt rồi vẽ đường cong; vẽ lại kính nếu có."""
    img, p = _canvas()
    p.translate(0, face_offset(s))
    rx, ry = _eye_box(s, mood)
    for cx in (EYE_L, EYE_R):
        _ellipse(p, cx - rx, EYE_Y - ry, rx * 2, ry * 2, _face_color(s), outline=None)
        _style(p, None, "#2B2B2B", 7)
        p.drawArc(QRectF(cx - rx * 0.8, EYE_Y - 20, rx * 1.6, 34), 200 * 16, 140 * 16)
    if "kinh" in accessory_items(s):
        _draw_glasses(p)
    p.end()
    return img


def draw_look(s: CharacterSpec, look: int) -> QImage:
    """Lớp mắt liếc (look_l.png / look_r.png): phủ màu mặt lên mắt rồi vẽ lại con ngươi lệch
    sang một bên. Dùng khi nhân vật nghe người khác nói (mặt bình thường)."""
    img, p = _canvas()
    p.translate(0, face_offset(s))
    rx, ry = _eye_box(s)
    for cx in (EYE_L, EYE_R):
        _ellipse(p, cx - rx - 2, EYE_Y - ry - 2, rx * 2 + 4, ry * 2 + 4, _face_color(s), outline=None)
    _draw_eyes(p, s, None, look)
    if "kinh" in accessory_items(s):
        _draw_glasses(p)
    p.end()
    return img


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
        _ellipse(p, x - w / 2, y - h / 2, w, h, MOUTH_DARK, LINE, 5)
        if shape == "H":  # lưỡi chạm lợi trên
            _ellipse(p, x - 17, y - h / 2 + 5, 34, 18, TONGUE, outline=None)
        else:
            _ellipse(p, x - w * 0.3, y + h * 0.08, w * 0.6, h * 0.38, TONGUE, outline=None)
        if shape == "D":
            _style(p, teeth, outline=None)
            p.drawChord(QRectF(x - w / 2 + 6, y - h / 2 + 4, w - 12, h * 0.5), 30 * 16, 120 * 16)
    elif shape == "E":
        _ellipse(p, x - 24, y - 25, 48, 50, MOUTH_DARK, LINE, 5)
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
    img, p = _canvas()
    _arm_specs(s)[side][1](p)
    p.end()
    return img


def rig_layers(s: CharacterSpec) -> dict[str, QImage]:
    """Lớp tách rời cho khung động (lipsync.Rig): thân không tay, hai tay, mặt từng biểu cảm."""
    out = {"rig_base": draw_body(s, None, "base"), "rig_face": draw_body(s, None, "face"),
           "arm_l": draw_arm(s, 0), "arm_r": draw_arm(s, 1)}
    for mood in EMOTIONS:
        out[f"rig_face_{mood}"] = draw_body(s, mood, "face")
    return out


def rig_config(s: CharacterSpec) -> dict:
    """Vai của hai tay và góc tay theo biểu cảm, ghi vào nhanvat.json (khoá "rig")."""
    return {"arms": [list(pivot) for pivot, _draw in _arm_specs(s)],
            "poses": {k: list(v) for k, v in POSES.items() if k is not None}}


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
