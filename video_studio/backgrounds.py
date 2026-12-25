"""Bộ nền vẽ sẵn: chọn trong kịch bản bằng dòng `[nền: lâu đài]`. Có nền truyện cổ tích (lâu đài,
khu rừng, bên ao...) và nền đời thường (lớp học, thành phố, công viên, phòng ngủ, phòng khách).

Mỗi nền được vẽ bằng QPainter đúng kích thước video (dọc 9:16 hay ngang 16:9 đều vừa): bầu trời
và mặt đất chuyển màu, các lớp cảnh xa mờ dần, đồ vật tô khối cùng nét "mềm mịn" với nhân vật.
Phần dưới khung (nơi nhân vật đứng) để trống và êm màu để nhân vật nổi lên.
"""

from __future__ import annotations

import math
import random
import re
import tempfile
import unicodedata
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient,
)

# tên trong kịch bản -> (khoá, tên hiển thị)
SCENES = {
    "lau_dai": "Lâu đài",
    "rung": "Khu rừng",
    "ao": "Bên ao",
    "lang": "Làng quê",
    "cung_dien": "Trong cung điện",
    "bien": "Bờ biển",
    "dem": "Đêm trăng",
    "lop_hoc": "Lớp học",
    "thanh_pho": "Thành phố",
    "cong_vien": "Công viên",
    "phong_ngu": "Phòng ngủ",
    "phong_khach": "Phòng khách",
}
_ALIASES = {
    "lau dai": "lau_dai", "toa lau dai": "lau_dai", "castle": "lau_dai",
    "rung": "rung", "khu rung": "rung", "rung cay": "rung", "forest": "rung",
    "ao": "ao", "ben ao": "ao", "gieng": "ao", "ben gieng": "ao", "ho": "ao", "pond": "ao",
    "lang": "lang", "lang que": "lang", "ngoi lang": "lang", "nha": "lang", "village": "lang",
    "cung dien": "cung_dien", "trong cung dien": "cung_dien", "trong lau dai": "cung_dien",
    "phong ngai vang": "cung_dien", "throne": "cung_dien",
    "bien": "bien", "bo bien": "bien", "bai bien": "bien", "beach": "bien",
    "dem": "dem", "dem trang": "dem", "ban dem": "dem", "night": "dem",
    "lop": "lop_hoc", "lop hoc": "lop_hoc", "trong lop": "lop_hoc", "truong": "lop_hoc", "truong hoc": "lop_hoc",
    "o truong": "lop_hoc", "classroom": "lop_hoc", "school": "lop_hoc",
    "thanh pho": "thanh_pho", "pho": "thanh_pho", "duong pho": "thanh_pho", "tren pho": "thanh_pho",
    "ngoai pho": "thanh_pho", "pho phuong": "thanh_pho", "city": "thanh_pho", "street": "thanh_pho",
    "cong vien": "cong_vien", "o cong vien": "cong_vien", "park": "cong_vien",
    "phong ngu": "phong_ngu", "phong cua be": "phong_ngu", "giuong ngu": "phong_ngu", "bedroom": "phong_ngu",
    "phong khach": "phong_khach", "trong nha": "phong_khach", "o nha": "phong_khach", "nha minh": "phong_khach",
    "living room": "phong_khach",
}


def _plain(text: str) -> str:
    s = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    return " ".join("".join(c for c in s if not unicodedata.combining(c)).lower().split())


def scene_key(name: str) -> str | None:
    """"Lâu đài" / "lau dai" / "lau_dai" -> "lau_dai"; None nếu không có nền đó."""
    key = _plain(name).replace("_", " ")
    if key.replace(" ", "_") in SCENES:
        return key.replace(" ", "_")
    return _ALIASES.get(key)


def names() -> str:
    return ", ".join(v.lower() for v in SCENES.values())


# ---------- tiện ích vẽ ----------

def _vgrad(y0: float, y1: float, *stops: tuple[float, str | QColor]) -> QBrush:
    g = QLinearGradient(QPointF(0, y0), QPointF(0, y1))
    for t, c in stops:
        g.setColorAt(t, QColor(c))
    return QBrush(g)


def _glow(p: QPainter, cx: float, cy: float, r: float, color: str, alpha: int = 255):
    c = QColor(color)
    g = QRadialGradient(QPointF(cx, cy), r)
    c.setAlpha(alpha)
    g.setColorAt(0, c)
    c2 = QColor(c)
    c2.setAlpha(0)
    g.setColorAt(1, c2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(QPointF(cx, cy), r, r)


def _fill(p: QPainter, brush, outline: QColor | None = None, width: float = 0):
    p.setBrush(brush if isinstance(brush, QBrush) else QBrush(QColor(brush)))
    if outline is None:
        p.setPen(Qt.PenStyle.NoPen)
    else:
        pen = QPen(outline, width)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)


def _hills(p: QPainter, w: float, h: float, y: float, amp: float, color, phase: float, waves: float = 2.0):
    path = QPainterPath(QPointF(0, h))
    steps = 48
    for i in range(steps + 1):
        x = w * i / steps
        path.lineTo(x, y - amp * (0.6 * math.sin(waves * math.pi * i / steps + phase)
                                  + 0.4 * math.sin(2.3 * waves * math.pi * i / steps + phase * 1.7)))
    path.lineTo(w, h)
    path.closeSubpath()
    _fill(p, color)
    p.drawPath(path)


_CLOUDS: list | None = None  # khi khác None: mây không vẽ lên nền mà ghi lại để làm mây trôi


def _cloud(p: QPainter, x: float, y: float, s: float, alpha: int = 240):
    if _CLOUDS is not None:
        _CLOUDS.append((x, y, s, alpha))
        return
    _draw_cloud(p, x, y, s, alpha)


def _draw_cloud(p: QPainter, x: float, y: float, s: float, alpha: int = 240):
    _fill(p, _vgrad(y - 40 * s, y + 30 * s, (0, QColor(255, 255, 255, alpha)), (1, QColor(225, 236, 250, alpha))))
    for dx, dy, r in ((0, 0, 34), (36, -18, 44), (80, -4, 38), (116, 6, 28), (50, 12, 36)):
        p.drawEllipse(QPointF(x + dx * s, y + dy * s), r * s, r * s * 0.9)


def _sky(p: QPainter, w: float, h: float, horizon: float, top="#6FB8EA", bottom="#D6EEF8"):
    p.fillRect(QRectF(0, 0, w, h), _vgrad(0, horizon, (0, top), (1, bottom)))


def _tree_round(p: QPainter, x: float, base: float, s: float, leaf: str, trunk: str = "#7A5236"):
    _fill(p, _vgrad(base - 90 * s, base, (0, QColor(trunk).lighter(115)), (1, QColor(trunk).darker(115))))
    p.drawRoundedRect(QRectF(x - 9 * s, base - 95 * s, 18 * s, 95 * s), 6 * s, 6 * s)
    c = QColor(leaf)
    for dx, dy, r, k in ((-34, -120, 46, 105), (34, -122, 48, 100), (0, -160, 56, 115), (0, -112, 50, 95)):
        g = QRadialGradient(QPointF(x + dx * s - 12 * s, base + dy * s - 16 * s), r * s * 1.3)
        g.setColorAt(0, c.lighter(k + 18))
        g.setColorAt(1, c.darker(118))
        _fill(p, QBrush(g))
        p.drawEllipse(QPointF(x + dx * s, base + dy * s), r * s, r * s)


def _pine(p: QPainter, x: float, base: float, s: float, color: str):
    c = QColor(color)
    _fill(p, QColor("#5D4037"))
    p.drawRect(QRectF(x - 6 * s, base - 30 * s, 12 * s, 30 * s))
    for k, (wid, top) in enumerate(((70, 120), (56, 165), (40, 205))):
        path = QPainterPath(QPointF(x - wid * s, base - 25 * s - k * 40 * s))
        path.quadTo(QPointF(x, base - 15 * s - k * 40 * s), QPointF(x + wid * s, base - 25 * s - k * 40 * s))
        path.lineTo(x, base - top * s)
        path.closeSubpath()
        _fill(p, _vgrad(base - top * s, base - k * 40 * s, (0, c.lighter(115)), (1, c.darker(115))))
        p.drawPath(path)


def _flowers(p: QPainter, w: float, y0: float, y1: float, s: float, rng: random.Random, n: int = 26):
    for _ in range(n):
        x, y = rng.uniform(0, w), rng.uniform(y0, y1)
        col = rng.choice(["#FFFFFF", "#FFE082", "#F8BBD0", "#E1BEE7"])
        r = s * rng.uniform(4, 7) * (0.6 + 0.6 * (y - y0) / max(1, y1 - y0))
        _fill(p, QColor(col))
        for a in range(5):
            ang = a * 2 * math.pi / 5
            p.drawEllipse(QPointF(x + r * math.cos(ang), y + r * math.sin(ang)), r * 0.7, r * 0.7)
        _fill(p, QColor("#FFB300"))
        p.drawEllipse(QPointF(x, y), r * 0.5, r * 0.5)


def _grass(p: QPainter, w: float, y0: float, h: float, s: float, rng: random.Random, color: str, n: int = 70):
    pen = QPen(QColor(color), 2.2 * s)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for _ in range(n):
        x, y = rng.uniform(0, w), rng.uniform(y0, h)
        k = s * (0.6 + 0.8 * (y - y0) / max(1, h - y0))
        for d in (-1, 0, 1):
            path = QPainterPath(QPointF(x + d * 4 * k, y))
            path.quadTo(QPointF(x + d * 6 * k, y - 10 * k), QPointF(x + d * 10 * k, y - 18 * k))
            p.drawPath(path)


def _castle(p: QPainter, cx: float, base: float, s: float, wall="#E8DCCB", roof="#5C6BC0", far: bool = False):
    wallc, roofc = QColor(wall), QColor(roof)
    if far:
        wallc, roofc = wallc.lighter(105), roofc.lighter(130)

    def tower(x, wid, hei, roof_h):
        _fill(p, _vgrad(base - hei, base, (0, wallc.lighter(108)), (1, wallc.darker(112))))
        p.drawRect(QRectF(x - wid / 2, base - hei, wid, hei))
        _fill(p, QColor(0, 0, 0, 25))  # bóng một bên tháp cho có khối
        p.drawRect(QRectF(x + wid * 0.15, base - hei, wid * 0.35, hei))
        r = QPainterPath(QPointF(x - wid * 0.62, base - hei))
        r.lineTo(x, base - hei - roof_h)
        r.lineTo(x + wid * 0.62, base - hei)
        r.closeSubpath()
        _fill(p, _vgrad(base - hei - roof_h, base - hei, (0, roofc.lighter(125)), (1, roofc.darker(115))))
        p.drawPath(r)
        pen = QPen(QColor("#8D6E63"), 2 * s)
        p.setPen(pen)
        p.drawLine(QPointF(x, base - hei - roof_h), QPointF(x, base - hei - roof_h - 28 * s))
        flag = QPainterPath(QPointF(x, base - hei - roof_h - 28 * s))
        flag.quadTo(QPointF(x + 14 * s, base - hei - roof_h - 30 * s), QPointF(x + 24 * s, base - hei - roof_h - 22 * s))
        flag.lineTo(x, base - hei - roof_h - 16 * s)
        _fill(p, QColor("#EF5350"))
        p.drawPath(flag)
        for k in range(2 if hei > 150 * s else 1):  # cửa sổ vòm sáng đèn
            wy = base - hei + 30 * s + k * 55 * s
            win = QPainterPath(QPointF(x - 7 * s, wy + 24 * s))
            win.lineTo(x - 7 * s, wy + 7 * s)
            win.arcTo(QRectF(x - 7 * s, wy, 14 * s, 14 * s), 180, -180)
            win.lineTo(x + 7 * s, wy + 24 * s)
            win.closeSubpath()
            _fill(p, QColor("#4E5B78") if not far else QColor("#7F8CA8"))
            p.drawPath(win)

    tower(cx - 120 * s, 56 * s, 170 * s, 70 * s)
    tower(cx + 120 * s, 56 * s, 170 * s, 70 * s)
    # tường giữa có răng cưa
    _fill(p, _vgrad(base - 120 * s, base, (0, wallc.lighter(108)), (1, wallc.darker(112))))
    p.drawRect(QRectF(cx - 100 * s, base - 120 * s, 200 * s, 120 * s))
    for k in range(7):
        p.drawRect(QRectF(cx - 100 * s + k * 30 * s, base - 136 * s, 18 * s, 18 * s))
    tower(cx, 76 * s, 240 * s, 95 * s)
    door = QPainterPath(QPointF(cx - 24 * s, base))
    door.lineTo(cx - 24 * s, base - 40 * s)
    door.arcTo(QRectF(cx - 24 * s, base - 64 * s, 48 * s, 48 * s), 180, -180)
    door.lineTo(cx + 24 * s, base)
    door.closeSubpath()
    _fill(p, _vgrad(base - 64 * s, base, (0, "#8D6E63"), (1, "#5D4037")))
    p.drawPath(door)


# ---------- các nền ----------

def _lau_dai(p, w, h, s, rng):
    hz = h * 0.5
    _sky(p, w, h, hz, "#69B4EA", "#DDF1FA")
    _glow(p, w * 0.82, h * 0.13, min(w, h) * 0.32, "#FFF6D5", 220)
    _glow(p, w * 0.82, h * 0.13, min(w, h) * 0.06, "#FFFFFF", 255)
    for x, y, k in ((0.1, 0.12, 1.0), (0.48, 0.07, 0.8), (0.62, 0.22, 0.6)):
        _cloud(p, w * x, h * y, s * k)
    _hills(p, w, h, hz - 20 * s, 40 * s, _vgrad(hz - 80 * s, hz, (0, "#B7D9E8"), (1, "#C9E4D8")), 0.4, 1.5)
    _hills(p, w, h, hz + 25 * s, 30 * s, _vgrad(hz - 20 * s, h, (0, "#A5D68F"), (1, "#7CC26B")), 1.2, 1.3)
    _castle(p, w * 0.5, hz + 10 * s, s * 0.9)
    _hills(p, w, h, hz + 90 * s, 22 * s, _vgrad(hz + 60 * s, h, (0, "#93CF7E"), (1, "#5FAE55")), 2.6, 1.1)
    path = QPainterPath(QPointF(w * 0.47, hz + 30 * s))  # đường đất dẫn vào lâu đài
    path.cubicTo(QPointF(w * 0.4, hz + 160 * s), QPointF(w * 0.62, hz + 260 * s), QPointF(w * 0.35, h))
    path.lineTo(w * 0.75, h)
    path.cubicTo(QPointF(w * 0.8, hz + 260 * s), QPointF(w * 0.5, hz + 160 * s), QPointF(w * 0.53, hz + 30 * s))
    path.closeSubpath()
    _fill(p, _vgrad(hz, h, (0, "#E9D8B4"), (1, "#D4B98A")))
    p.drawPath(path)
    for x in (0.08, 0.9):
        _tree_round(p, w * x, hz + 140 * s, s * 1.1, "#66BB6A")
    _grass(p, w, hz + 120 * s, h, s, rng, "#5FA84F")
    _flowers(p, w, hz + 120 * s, h, s, rng)


def _rung(p, w, h, s, rng):
    hz = h * 0.55
    _sky(p, w, h, hz, "#8FD0C9", "#E8F6E0")
    _glow(p, w * 0.55, h * 0.18, min(w, h) * 0.45, "#FFF8DC", 170)
    for k, (col, y, sc) in enumerate((("#A9D3B0", hz - 30 * s, 0.9), ("#7FBF85", hz + 10 * s, 1.1))):
        for i in range(int(w / (70 * s * sc)) + 2):
            _pine(p, i * 70 * s * sc + (k * 35 * s), y + rng.uniform(-10, 10) * s, s * sc * rng.uniform(0.8, 1.15), col)
    _hills(p, w, h, hz + 40 * s, 14 * s, _vgrad(hz, h, (0, "#9CCB7A"), (1, "#6DAA55")), 0.8, 1.5)
    p.save()  # tia nắng xuyên qua tán lá
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
    for x0 in (0.35, 0.5, 0.68):
        ray = QPainterPath(QPointF(w * x0, 0))
        ray.lineTo(w * x0 + 40 * s, 0)
        ray.lineTo(w * x0 + 180 * s, h * 0.85)
        ray.lineTo(w * x0 + 60 * s, h * 0.85)
        ray.closeSubpath()
        _fill(p, _vgrad(0, h * 0.85, (0, QColor(255, 250, 210, 70)), (1, QColor(255, 250, 210, 0))))
        p.drawPath(ray)
    p.restore()
    for x, sc in ((0.04, 1.6), (0.96, 1.7), (0.22, 1.2)):
        _tree_round(p, w * x, hz + 120 * s * sc, s * sc, "#4CAF50", "#6D4C41")
    for x in (0.7, 0.78):  # nấm
        y = hz + 210 * s + rng.uniform(0, 30) * s
        _fill(p, QColor("#FFF3E0"))
        p.drawRoundedRect(QRectF(w * x - 6 * s, y - 22 * s, 12 * s, 22 * s), 4 * s, 4 * s)
        cap = QPainterPath(QPointF(w * x - 22 * s, y - 18 * s))
        cap.arcTo(QRectF(w * x - 22 * s, y - 42 * s, 44 * s, 48 * s), 180, -180)
        cap.closeSubpath()
        _fill(p, _vgrad(y - 42 * s, y - 18 * s, (0, "#FF7961"), (1, "#E53935")))
        p.drawPath(cap)
        _fill(p, QColor("#FFFFFF"))
        for dx, dy in ((-8, -30), (6, -34), (12, -24)):
            p.drawEllipse(QPointF(w * x + dx * s, y + dy * s), 3.5 * s, 3.5 * s)
    _grass(p, w, hz + 60 * s, h, s, rng, "#5B9B48", 90)
    _flowers(p, w, hz + 80 * s, h, s, rng, 18)


def _ao(p, w, h, s, rng):
    hz = h * 0.5
    _sky(p, w, h, hz, "#7CC3EE", "#E3F4FB")
    _glow(p, w * 0.2, h * 0.1, min(w, h) * 0.28, "#FFF6D5", 200)
    for x, y, k in ((0.5, 0.1, 0.9), (0.78, 0.17, 0.7)):
        _cloud(p, w * x, h * y, s * k)
    _hills(p, w, h, hz - 10 * s, 30 * s, _vgrad(hz - 60 * s, hz, (0, "#B9DCE0"), (1, "#CDE8D4")), 2.0, 1.2)
    _hills(p, w, h, hz + 30 * s, 14 * s, _vgrad(hz, h, (0, "#A8D892"), (1, "#74BB63")), 0.5, 1.4)
    # ao nước có bóng trời
    pond = QRectF(w * 0.22, hz + 90 * s, w * 0.95, 190 * s)
    g = QRadialGradient(pond.center(), pond.width() * 0.55)
    g.setColorAt(0, QColor("#B3E5FC"))
    g.setColorAt(1, QColor("#4FA3D1"))
    _fill(p, QBrush(g), QColor("#8FBF73"), 6 * s)
    p.drawEllipse(pond)
    _fill(p, QColor(255, 255, 255, 120))
    for dx in (0.35, 0.6, 0.85):
        p.drawRoundedRect(QRectF(w * dx, pond.center().y() - 3 * s, 60 * s, 5 * s), 3 * s, 3 * s)
    for x, y, r in ((0.45, 30, 26), (0.7, 70, 22), (0.9, 40, 30)):  # lá súng, hoa súng
        cx, cy = w * x, pond.top() + y * s + 40 * s
        leaf = QPainterPath(QPointF(cx, cy))
        leaf.arcTo(QRectF(cx - r * s, cy - r * s * 0.5, 2 * r * s, r * s), 20, 320)
        leaf.closeSubpath()
        _fill(p, _vgrad(cy - r * s * 0.5, cy + r * s * 0.5, (0, "#81C784"), (1, "#43A047")))
        p.drawPath(leaf)
    _fill(p, QColor("#F8BBD0"))
    p.drawEllipse(QPointF(w * 0.71, pond.top() + 105 * s), 9 * s, 7 * s)
    # giếng đá (truyện Hoàng tử ếch)
    wx, wy = w * 0.13, hz + 150 * s
    _fill(p, _vgrad(wy - 70 * s, wy, (0, "#B0BEC5"), (1, "#78909C")))
    p.drawRoundedRect(QRectF(wx - 60 * s, wy - 70 * s, 120 * s, 70 * s), 10 * s, 10 * s)
    pen = QPen(QColor(255, 255, 255, 60), 2 * s)
    p.setPen(pen)
    for k in range(3):
        p.drawLine(QPointF(wx - 60 * s, wy - 50 * s + k * 20 * s), QPointF(wx + 60 * s, wy - 50 * s + k * 20 * s))
    _fill(p, QColor("#37474F"))
    p.drawEllipse(QRectF(wx - 52 * s, wy - 82 * s, 104 * s, 24 * s))
    _fill(p, QColor("#8D6E63"))
    for d in (-56, 48):
        p.drawRect(QRectF(wx + d * s, wy - 160 * s, 8 * s, 92 * s))
    roof = QPainterPath(QPointF(wx - 80 * s, wy - 150 * s))
    roof.lineTo(wx, wy - 200 * s)
    roof.lineTo(wx + 80 * s, wy - 150 * s)
    roof.closeSubpath()
    _fill(p, _vgrad(wy - 200 * s, wy - 150 * s, (0, "#E57373"), (1, "#C62828")))
    p.drawPath(roof)
    for x in (0.97, 0.03):  # lau sậy
        pen = QPen(QColor("#6A994E"), 4 * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        for k in range(5):
            p.setPen(pen)
            bx = w * x + (k - 2) * 10 * s
            p.drawLine(QPointF(bx, h * 0.95), QPointF(bx + (k - 2) * 6 * s, hz + 120 * s + k * 12 * s))
            _fill(p, QColor("#8D6E63"))
            p.drawRoundedRect(QRectF(bx + (k - 2) * 6 * s - 5 * s, hz + 105 * s + k * 12 * s, 10 * s, 30 * s), 5 * s, 5 * s)
    _grass(p, w, hz + 300 * s, h, s, rng, "#5FA84F")
    _flowers(p, w, hz + 300 * s, h, s, rng, 14)


def _lang(p, w, h, s, rng):
    hz = h * 0.5
    _sky(p, w, h, hz, "#F7C59F", "#FDEBD3")  # chiều vàng
    _glow(p, w * 0.7, hz - 40 * s, min(w, h) * 0.35, "#FFE0B2", 230)
    _glow(p, w * 0.7, hz - 40 * s, 40 * s, "#FFF8E1", 255)
    for x, y, k in ((0.12, 0.14, 1.0), (0.55, 0.08, 0.8), (0.35, 0.28, 0.6)):  # mây chiều hồng
        _cloud(p, w * x, h * y, s * k, 200)
    pen = QPen(QColor("#6D4C41"), 3 * s)  # đàn chim
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for bx, by in ((0.62, 0.2), (0.67, 0.18), (0.71, 0.22)):
        for sx in (-1, 1):
            wing = QPainterPath(QPointF(w * bx, h * by))
            wing.quadTo(QPointF(w * bx + sx * 8 * s, h * by - 8 * s), QPointF(w * bx + sx * 16 * s, h * by - 2 * s))
            p.drawPath(wing)
    _hills(p, w, h, hz - 10 * s, 36 * s, _vgrad(hz - 60 * s, hz, (0, "#D8B9A8"), (1, "#E6CDB4")), 1.0, 1.4)
    _hills(p, w, h, hz + 20 * s, 10 * s, _vgrad(hz, h, (0, "#C5D98A"), (1, "#8DBB5A")), 0.2, 1.0)
    for i in range(7):  # ruộng bậc thang
        y = hz + 40 * s + i * i * 9 * s
        pen = QPen(QColor(255, 255, 255, 60), 2 * s)
        p.setPen(pen)
        p.drawLine(QPointF(0, y), QPointF(w, y + 10 * s * math.sin(i)))
    for x, sc in ((0.25, 1.0), (0.62, 0.8)):  # nhà mái rơm
        bx, by = w * x, hz + 70 * s
        k = s * sc
        _fill(p, _vgrad(by - 70 * k, by, (0, "#F3E5C8"), (1, "#D7C29A")))
        p.drawRect(QRectF(bx - 70 * k, by - 70 * k, 140 * k, 70 * k))
        roof = QPainterPath(QPointF(bx - 95 * k, by - 62 * k))
        roof.quadTo(QPointF(bx, by - 150 * k), QPointF(bx + 95 * k, by - 62 * k))
        roof.closeSubpath()
        _fill(p, _vgrad(by - 140 * k, by - 62 * k, (0, "#E0B66B"), (1, "#A9772F")))
        p.drawPath(roof)
        _fill(p, QColor("#6D4C41"))
        p.drawRoundedRect(QRectF(bx - 18 * k, by - 46 * k, 36 * k, 46 * k), 4 * k, 4 * k)
        _fill(p, QColor("#FFE082"))
        p.drawRect(QRectF(bx + 34 * k, by - 50 * k, 22 * k, 18 * k))
    for x in (0.05, 0.12, 0.88, 0.95):  # tre
        base = hz + 160 * s
        pen = QPen(QColor("#7CB342"), 7 * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(pen)
        top = base - rng.uniform(260, 330) * s
        p.drawLine(QPointF(w * x, base), QPointF(w * x + 15 * s, top))
        for k in range(6):
            yy = base - (k + 1) * (base - top) / 7
            _fill(p, QColor("#689F38") if k % 2 else QColor("#8BC34A"))
            leaf = QPainterPath(QPointF(w * x + 8 * s, yy))
            leaf.quadTo(QPointF(w * x + (40 if k % 2 else -40) * s, yy - 18 * s), QPointF(w * x + (62 if k % 2 else -62) * s, yy + 4 * s))
            leaf.quadTo(QPointF(w * x + (34 if k % 2 else -34) * s, yy + 6 * s), QPointF(w * x + 8 * s, yy))
            p.drawPath(leaf)
    fence_y = hz + 200 * s  # hàng rào gỗ
    _fill(p, _vgrad(fence_y - 50 * s, fence_y, (0, "#BCAAA4"), (1, "#8D6E63")))
    for i in range(int(w / (40 * s)) + 1):
        x = i * 40 * s
        if w * 0.3 < x < w * 0.7:
            continue
        p.drawRoundedRect(QRectF(x, fence_y - 55 * s, 16 * s, 55 * s), 6 * s, 6 * s)
    _grass(p, w, hz + 210 * s, h, s, rng, "#7BA84A")
    _flowers(p, w, hz + 220 * s, h, s, rng, 16)


def _cung_dien(p, w, h, s, rng):
    floor = h * 0.62
    p.fillRect(QRectF(0, 0, w, floor), _vgrad(0, floor, (0, "#C9B8E8"), (1, "#E9DFF5")))
    pen = QPen(QColor(255, 255, 255, 70), 2 * s)  # gạch đá
    p.setPen(pen)
    for r in range(int(floor / (40 * s)) + 1):
        y = r * 40 * s
        p.drawLine(QPointF(0, y), QPointF(w, y))
        for c in range(int(w / (80 * s)) + 2):
            x = c * 80 * s + (40 * s if r % 2 else 0)
            p.drawLine(QPointF(x, y), QPointF(x, y + 40 * s))
    for x in (0.22, 0.78):  # cửa sổ vòm có nắng
        cx, top, wid = w * x, floor * 0.18, 110 * s
        win = QPainterPath(QPointF(cx - wid / 2, floor * 0.7))
        win.lineTo(cx - wid / 2, top + wid / 2)
        win.arcTo(QRectF(cx - wid / 2, top, wid, wid), 180, -180)
        win.lineTo(cx + wid / 2, floor * 0.7)
        win.closeSubpath()
        _fill(p, _vgrad(top, floor * 0.7, (0, "#90CAF9"), (1, "#E3F2FD")), QColor("#8E7CC3"), 10 * s)
        p.drawPath(win)
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
        ray = QPainterPath(QPointF(cx - wid / 2, floor * 0.7))
        ray.lineTo(cx + wid / 2, floor * 0.7)
        ray.lineTo(cx + wid * 1.2, h)
        ray.lineTo(cx - wid * 0.2, h)
        ray.closeSubpath()
        _fill(p, _vgrad(floor * 0.7, h, (0, QColor(255, 248, 220, 90)), (1, QColor(255, 248, 220, 0))))
        p.drawPath(ray)
        p.restore()
    for x in (0.08, 0.36, 0.64, 0.92):  # cờ treo
        cx = w * x
        ban = QPainterPath(QPointF(cx - 28 * s, 0))
        ban.lineTo(cx + 28 * s, 0)
        ban.lineTo(cx + 28 * s, floor * 0.42)
        ban.lineTo(cx, floor * 0.36)
        ban.lineTo(cx - 28 * s, floor * 0.42)
        ban.closeSubpath()
        _fill(p, _vgrad(0, floor * 0.42, (0, "#E57373"), (1, "#B71C1C")))
        p.drawPath(ban)
        _fill(p, QColor("#FFD54F"))
        p.drawEllipse(QPointF(cx, floor * 0.16), 10 * s, 10 * s)
    # ngai vàng
    tx, ty = w * 0.5, floor + 10 * s
    back = QPainterPath(QPointF(tx - 60 * s, ty))
    back.lineTo(tx - 60 * s, ty - 160 * s)
    back.quadTo(QPointF(tx, ty - 230 * s), QPointF(tx + 60 * s, ty - 160 * s))
    back.lineTo(tx + 60 * s, ty)
    back.closeSubpath()
    _fill(p, _vgrad(ty - 230 * s, ty, (0, "#FFE082"), (1, "#F9A825")), QColor("#C17900"), 4 * s)
    p.drawPath(back)
    _fill(p, _vgrad(ty - 150 * s, ty, (0, "#EF5350"), (1, "#B71C1C")))
    p.drawRoundedRect(QRectF(tx - 42 * s, ty - 150 * s, 84 * s, 110 * s), 18 * s, 18 * s)
    # sàn và thảm đỏ
    p.fillRect(QRectF(0, floor, w, h - floor), _vgrad(floor, h, (0, "#D7CCE9"), (1, "#A99BC6")))
    carpet = QPainterPath(QPointF(tx - 50 * s, floor))
    carpet.lineTo(tx + 50 * s, floor)
    carpet.lineTo(tx + w * 0.32, h)
    carpet.lineTo(tx - w * 0.32, h)
    carpet.closeSubpath()
    _fill(p, _vgrad(floor, h, (0, "#E53935"), (1, "#9A1B1B")))
    p.drawPath(carpet)
    pen = QPen(QColor("#FFD54F"), 4 * s)
    p.setPen(pen)
    p.drawLine(QPointF(tx - 42 * s, floor), QPointF(tx - w * 0.29, h))
    p.drawLine(QPointF(tx + 42 * s, floor), QPointF(tx + w * 0.29, h))
    for x in (0.12, 0.88):  # chân nến
        cx, cy = w * x, floor + 60 * s
        _fill(p, _vgrad(cy - 130 * s, cy, (0, "#FFE082"), (1, "#C49000")))
        p.drawRect(QRectF(cx - 5 * s, cy - 120 * s, 10 * s, 120 * s))
        p.drawEllipse(QRectF(cx - 22 * s, cy - 8 * s, 44 * s, 14 * s))
        _fill(p, QColor("#FFF8E1"))
        p.drawRoundedRect(QRectF(cx - 7 * s, cy - 150 * s, 14 * s, 32 * s), 4 * s, 4 * s)
        _glow(p, cx, cy - 162 * s, 40 * s, "#FFCC80", 200)
        _fill(p, QColor("#FF9800"))
        p.drawEllipse(QPointF(cx, cy - 160 * s), 6 * s, 10 * s)


def _bien(p, w, h, s, rng):
    hz = h * 0.48
    _sky(p, w, h, hz, "#4FB3E8", "#CFEFFC")
    _glow(p, w * 0.75, h * 0.12, min(w, h) * 0.3, "#FFF6D5", 220)
    for x, y, k in ((0.12, 0.1, 0.9), (0.45, 0.18, 0.7)):
        _cloud(p, w * x, h * y, s * k)
    p.fillRect(QRectF(0, hz, w, 140 * s), _vgrad(hz, hz + 140 * s, (0, "#2A9AD6"), (1, "#7FD3F0")))
    pen = QPen(QColor(255, 255, 255, 110), 3 * s)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    for _ in range(16):
        x, y = rng.uniform(0, w), rng.uniform(hz + 10 * s, hz + 120 * s)
        p.drawLine(QPointF(x, y), QPointF(x + 30 * s, y))
    shore = QPainterPath(QPointF(0, hz + 130 * s))  # sóng vỗ bờ
    for i in range(25):
        x = w * (i + 1) / 24
        shore.quadTo(QPointF(x - w / 48, hz + 115 * s), QPointF(x, hz + 135 * s + 8 * s * math.sin(i)))
    shore.lineTo(w, h)
    shore.lineTo(0, h)
    shore.closeSubpath()
    _fill(p, QColor("#FFFFFF"))
    p.drawPath(shore)
    p.save()
    p.translate(0, 10 * s)
    _fill(p, _vgrad(hz + 120 * s, h, (0, "#FBE7C0"), (1, "#E8C98F")))
    p.drawPath(shore)
    p.restore()
    for x in (0.08, 0.93):  # cây dừa
        bx, by = w * x, hz + 330 * s
        trunk = QPainterPath(QPointF(bx - 10 * s, by))
        trunk.quadTo(QPointF(bx + 10 * s, by - 160 * s), QPointF(bx + (40 if x < 0.5 else -40) * s, by - 300 * s))
        trunk.lineTo(bx + (54 if x < 0.5 else -26) * s, by - 296 * s)
        trunk.quadTo(QPointF(bx + 26 * s, by - 160 * s), QPointF(bx + 10 * s, by))
        trunk.closeSubpath()
        _fill(p, _vgrad(by - 300 * s, by, (0, "#A1887F"), (1, "#6D4C41")))
        p.drawPath(trunk)
        tx, ty = bx + (47 if x < 0.5 else -33) * s, by - 300 * s
        for a in range(7):
            ang = math.radians(a * 51 + 10)
            leaf = QPainterPath(QPointF(tx, ty))
            ex, ey = tx + 120 * s * math.cos(ang), ty + 60 * s * math.sin(ang) + 30 * s
            leaf.quadTo(QPointF((tx + ex) / 2, ty - 40 * s), QPointF(ex, ey))
            leaf.quadTo(QPointF((tx + ex) / 2, ty - 10 * s), QPointF(tx, ty))
            _fill(p, QColor("#43A047") if a % 2 else QColor("#66BB6A"))
            p.drawPath(leaf)
    for x in (0.3, 0.66):  # vỏ sò
        cx, cy = w * x, h * 0.9
        _fill(p, _vgrad(cy - 12 * s, cy + 12 * s, (0, "#FFCCBC"), (1, "#FF8A65")))
        p.drawPie(QRectF(cx - 16 * s, cy - 14 * s, 32 * s, 32 * s), 0, 180 * 16)


def _dem(p, w, h, s, rng):
    hz = h * 0.55
    _sky(p, w, h, hz, "#1B2350", "#5A4E8C")
    for _ in range(90):  # sao
        x, y = rng.uniform(0, w), rng.uniform(0, hz * 0.9)
        r = rng.uniform(1, 3) * s
        _glow(p, x, y, r * 3, "#FFFFFF", 160)
        _fill(p, QColor("#FFFFFF"))
        p.drawEllipse(QPointF(x, y), r * 0.6, r * 0.6)
    mx, my, mr = w * 0.75, h * 0.14, 60 * s
    _glow(p, mx, my, mr * 4, "#FFF3C4", 90)
    _fill(p, _vgrad(my - mr, my + mr, (0, "#FFFDE7"), (1, "#FFE082")))
    p.drawEllipse(QPointF(mx, my), mr, mr)
    _fill(p, QColor(255, 236, 179, 160))
    for dx, dy, r in ((-18, -12, 12), (16, 14, 9), (-6, 24, 6)):
        p.drawEllipse(QPointF(mx + dx * s, my + dy * s), r * s, r * s)
    _hills(p, w, h, hz - 20 * s, 40 * s, _vgrad(hz - 80 * s, hz, (0, "#3D3F75"), (1, "#4A4F86")), 0.4, 1.5)
    _castle(p, w * 0.3, hz + 10 * s, s * 0.6, wall="#6E6A9E", roof="#3E3A7A", far=True)
    p.save()
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Screen)
    _glow(p, w * 0.3, hz - 60 * s, 120 * s, "#FFD54F", 60)
    p.restore()
    _hills(p, w, h, hz + 40 * s, 20 * s, _vgrad(hz, h, (0, "#2F5D50"), (1, "#1E3B36")), 1.6, 1.2)
    for _ in range(18):  # đom đóm
        x, y = rng.uniform(0, w), rng.uniform(hz + 60 * s, h * 0.95)
        _glow(p, x, y, 14 * s, "#E6FF8A", 200)
    for x in (0.06, 0.94):
        _tree_round(p, w * x, hz + 200 * s, s * 1.4, "#2E6B4F", "#3E2E2A")


# ---------- nền đời thường: lớp học, thành phố, công viên, trong nhà ----------

def _wall(p: QPainter, w: float, floor: float, top: str, bottom: str):
    p.fillRect(QRectF(0, 0, w, floor), _vgrad(0, floor, (0, top), (1, bottom)))


def _wood_floor(p: QPainter, w: float, floor: float, h: float, s: float, light="#E2B98A", dark="#B9875A"):
    """Sàn gỗ: ván chạy ngang, xa nhạt gần đậm, có đường ván mảnh và vệt sáng phản chiếu."""
    p.fillRect(QRectF(0, floor, w, h - floor), _vgrad(floor, h, (0, light), (1, dark)))
    k, y = 0, floor
    while y < h:
        gap = 16 * s * (1 + 2.2 * (y - floor) / max(1.0, h - floor))  # ván gần to hơn ván xa
        p.setPen(QPen(QColor(120, 78, 45, 60), 1.6 * s))
        p.drawLine(QPointF(0, y), QPointF(w, y))
        step = 160 * s * (1 + (y - floor) / max(1.0, h - floor))
        x = (k * 0.37 % 1) * step
        while x < w:
            p.drawLine(QPointF(x, y), QPointF(x, y + gap))
            x += step
        y += gap
        k += 1
    _glow(p, w * 0.5, floor + (h - floor) * 0.35, w * 0.45, "#FFF3E0", 60)


def _baseboard(p: QPainter, w: float, floor: float, s: float, color="#FFFFFF"):
    c = QColor(color)
    p.fillRect(QRectF(0, floor - 14 * s, w, 14 * s), _vgrad(floor - 14 * s, floor, (0, c), (1, c.darker(112))))
    p.fillRect(QRectF(0, floor, w, 5 * s), QColor(0, 0, 0, 30))


def _window(p: QPainter, x: float, y: float, wid: float, hei: float, s: float, frame="#FFFFFF",
            curtain: str | None = "#F48FB1", night: bool = False):
    """Cửa sổ nhìn ra trời (có mây, đồi xa), khung trắng chia ô, rèm hai bên buộc túm."""
    sky = _vgrad(y, y + hei, (0, "#1F2A5C"), (1, "#5A5A9A")) if night else _vgrad(y, y + hei, (0, "#7CC3EE"), (1, "#E3F4FB"))
    p.fillRect(QRectF(x, y, wid, hei), sky)
    p.save()
    p.setClipRect(QRectF(x, y, wid, hei))
    if night:
        _fill(p, QColor("#FFF8E1"))
        p.drawEllipse(QPointF(x + wid * 0.7, y + hei * 0.28), 16 * s, 16 * s)
    else:
        _draw_cloud(p, x + wid * 0.12, y + hei * 0.3, s * 0.45, 230)
        _draw_cloud(p, x + wid * 0.6, y + hei * 0.18, s * 0.35, 220)
    _hills(p, x + wid, y + hei, y + hei * 0.78, 10 * s, QColor("#A5D68F") if not night else QColor("#3D4F6E"), 0.7, 1.2)
    p.restore()
    fc = QColor(frame)
    pen = QPen(fc, 9 * s)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(QRectF(x, y, wid, hei))
    p.setPen(QPen(fc, 6 * s))
    p.drawLine(QPointF(x + wid / 2, y), QPointF(x + wid / 2, y + hei))
    p.drawLine(QPointF(x, y + hei * 0.45), QPointF(x + wid, y + hei * 0.45))
    _fill(p, _vgrad(y + hei, y + hei + 14 * s, (0, fc), (1, fc.darker(115))))  # bậu cửa
    p.drawRoundedRect(QRectF(x - 14 * s, y + hei, wid + 28 * s, 14 * s), 5 * s, 5 * s)
    if curtain:
        c = QColor(curtain)
        _fill(p, _vgrad(y - 30 * s, y - 16 * s, (0, "#BCAAA4"), (1, "#8D6E63")))
        p.drawRoundedRect(QRectF(x - 40 * s, y - 28 * s, wid + 80 * s, 10 * s), 5 * s, 5 * s)
        for sx in (-1, 1):
            edge = x - 36 * s if sx < 0 else x + wid + 36 * s
            inner = x + wid * 0.16 if sx < 0 else x + wid * 0.84
            tie = y + hei * 0.55
            path = QPainterPath(QPointF(edge, y - 18 * s))
            path.lineTo(inner, y - 18 * s)
            path.cubicTo(QPointF(inner, tie - hei * 0.2), QPointF(edge + sx * -10 * s, tie - 20 * s),
                         QPointF(edge + sx * -14 * s, tie))
            path.cubicTo(QPointF(edge + sx * -6 * s, tie + hei * 0.25), QPointF(edge + sx * -24 * s, y + hei + 20 * s),
                         QPointF(edge + sx * -30 * s, y + hei + 40 * s))
            path.lineTo(edge, y + hei + 40 * s)
            path.closeSubpath()
            g = QLinearGradient(QPointF(edge, 0), QPointF(inner, 0))
            g.setColorAt(0, c.darker(112))
            g.setColorAt(0.6, c.lighter(108))
            g.setColorAt(1, c)
            _fill(p, QBrush(g))
            p.drawPath(path)
            p.setPen(QPen(c.darker(125), 2 * s))  # nếp rèm
            for t in (0.35, 0.7):
                xx = edge + (inner - edge) * t
                p.drawLine(QPointF(xx, y - 10 * s), QPointF(xx + sx * -6 * s, tie - 10 * s))
            _fill(p, QColor("#FFD54F"))
            p.drawRoundedRect(QRectF(edge + sx * -14 * s - 10 * s, tie - 5 * s, 20 * s, 10 * s), 4 * s, 4 * s)


def _plant(p: QPainter, x: float, base: float, s: float, pot="#E07A5F"):
    """Chậu cây lá to: chậu bo tròn tô khối, lá hình giọt xoè quạt."""
    leaf = QColor("#4CAF50")
    for ang, ln in ((-60, 120), (-30, 150), (0, 165), (28, 145), (58, 118), (-12, 125), (14, 130)):
        a = math.radians(ang - 90)
        tip = QPointF(x + ln * s * math.cos(a), base - 70 * s + ln * s * math.sin(a))
        side = QPointF(-math.sin(a) * 26 * s, math.cos(a) * 26 * s)
        mid = QPointF(x + ln * 0.55 * s * math.cos(a), base - 70 * s + ln * 0.55 * s * math.sin(a))
        path = QPainterPath(QPointF(x, base - 70 * s))
        path.quadTo(mid + side, tip)
        path.quadTo(mid - side, QPointF(x, base - 70 * s))
        _fill(p, _vgrad(tip.y(), base - 70 * s, (0, leaf.lighter(118)), (1, leaf.darker(115))))
        p.drawPath(path)
    c = QColor(pot)
    path = QPainterPath(QPointF(x - 46 * s, base - 80 * s))
    path.lineTo(x + 46 * s, base - 80 * s)
    path.lineTo(x + 34 * s, base)
    path.lineTo(x - 34 * s, base)
    path.closeSubpath()
    _fill(p, _vgrad(base - 80 * s, base, (0, c.lighter(112)), (1, c.darker(115))))
    p.drawPath(path)
    _fill(p, c.lighter(115))
    p.drawRoundedRect(QRectF(x - 52 * s, base - 88 * s, 104 * s, 18 * s), 8 * s, 8 * s)


def _frame_pic(p: QPainter, x: float, y: float, wid: float, hei: float, s: float, kind: int = 0, frame="#C49A6C"):
    """Tranh treo tường: khung gỗ, bên trong là núi và mặt trời (kind 0) hoặc bông hoa (kind 1)."""
    _fill(p, QColor(0, 0, 0, 30))
    p.drawRoundedRect(QRectF(x + 5 * s, y + 7 * s, wid, hei), 4 * s, 4 * s)
    fc = QColor(frame)
    _fill(p, _vgrad(y, y + hei, (0, fc.lighter(115)), (1, fc.darker(115))))
    p.drawRoundedRect(QRectF(x, y, wid, hei), 4 * s, 4 * s)
    inner = QRectF(x + 9 * s, y + 9 * s, wid - 18 * s, hei - 18 * s)
    p.fillRect(inner, _vgrad(inner.top(), inner.bottom(), (0, "#FFF8E1"), (1, "#FFE0B2")))
    p.save()
    p.setClipRect(inner)
    if kind == 0:
        _fill(p, QColor("#FFB74D"))
        p.drawEllipse(QPointF(inner.right() - inner.width() * 0.28, inner.top() + inner.height() * 0.32), 9 * s, 9 * s)
        _hills(p, inner.right(), inner.bottom(), inner.bottom() - inner.height() * 0.3, inner.height() * 0.22,
               QColor("#81C784"), 1.0, 1.6)
    else:
        cx, cy = inner.center().x(), inner.center().y()
        p.setPen(QPen(QColor("#66BB6A"), 3 * s))
        p.drawLine(QPointF(cx, cy), QPointF(cx, inner.bottom()))
        _fill(p, QColor("#F48FB1"))
        for a in range(6):
            ang = a * math.pi / 3
            p.drawEllipse(QPointF(cx + 10 * s * math.cos(ang), cy - 6 * s + 10 * s * math.sin(ang)), 8 * s, 8 * s)
        _fill(p, QColor("#FFD54F"))
        p.drawEllipse(QPointF(cx, cy - 6 * s), 7 * s, 7 * s)
    p.restore()


def _clock(p: QPainter, cx: float, cy: float, r: float, s: float):
    _fill(p, QColor(0, 0, 0, 30))
    p.drawEllipse(QPointF(cx + 4 * s, cy + 6 * s), r, r)
    _fill(p, _vgrad(cy - r, cy + r, (0, "#FF8A80"), (1, "#E53935")))
    p.drawEllipse(QPointF(cx, cy), r, r)
    _fill(p, QColor("#FFFDF7"))
    p.drawEllipse(QPointF(cx, cy), r * 0.8, r * 0.8)
    p.setPen(QPen(QColor("#9E9E9E"), 2 * s))
    for k in range(12):
        a = k * math.pi / 6
        p.drawLine(QPointF(cx + r * 0.66 * math.cos(a), cy + r * 0.66 * math.sin(a)),
                   QPointF(cx + r * 0.74 * math.cos(a), cy + r * 0.74 * math.sin(a)))
    pen = QPen(QColor("#37474F"), 4 * s)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawLine(QPointF(cx, cy), QPointF(cx, cy - r * 0.55))
    p.drawLine(QPointF(cx, cy), QPointF(cx + r * 0.4, cy + r * 0.1))


def _bunting(p: QPainter, x0: float, x1: float, y: float, s: float, sag: float):
    """Dây cờ đuôi nheo nhiều màu căng ngang."""
    p.setPen(QPen(QColor("#8D6E63"), 2 * s))
    p.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath(QPointF(x0, y))
    path.quadTo(QPointF((x0 + x1) / 2, y + sag * 2), QPointF(x1, y))
    p.drawPath(path)
    colors = ["#EF5350", "#FFCA28", "#66BB6A", "#42A5F5", "#AB47BC", "#FF7043"]
    n = max(4, int((x1 - x0) / (46 * s)))
    for i in range(n):
        t = (i + 0.5) / n
        px = x0 + (x1 - x0) * t
        py = y + sag * 4 * t * (1 - t)
        flag = QPainterPath(QPointF(px - 15 * s, py))
        flag.lineTo(px + 15 * s, py)
        flag.lineTo(px, py + 34 * s)
        flag.closeSubpath()
        c = QColor(colors[i % len(colors)])
        _fill(p, _vgrad(py, py + 34 * s, (0, c.lighter(112)), (1, c.darker(110))))
        p.drawPath(flag)


def _lop_hoc(p, w, h, s, rng):
    floor = h * 0.64
    _wall(p, w, floor, "#FFF4DC", "#FBE3C0")
    p.fillRect(QRectF(0, floor - 110 * s, w, 110 * s), _vgrad(floor - 110 * s, floor, (0, "#A8D8C8"), (1, "#86C3AF")))
    p.fillRect(QRectF(0, floor - 116 * s, w, 8 * s), QColor("#FFFFFF"))
    _baseboard(p, w, floor, s, "#6FAE98")
    # bảng xanh có khung gỗ, máng phấn và nét phấn
    bw = min(w * 0.6, 600 * s)
    bh = bw * 0.42
    bx, by = w * 0.5 - bw / 2, floor * 0.3
    _fill(p, QColor(0, 0, 0, 35))
    p.drawRoundedRect(QRectF(bx - 10 * s, by - 8 * s, bw + 28 * s, bh + 26 * s), 10 * s, 10 * s)
    _fill(p, _vgrad(by - 14 * s, by + bh + 14 * s, (0, "#C9925E"), (1, "#8D5B34")))
    p.drawRoundedRect(QRectF(bx - 16 * s, by - 14 * s, bw + 32 * s, bh + 28 * s), 10 * s, 10 * s)
    g = QRadialGradient(QPointF(bx + bw * 0.4, by + bh * 0.35), bw * 0.75)
    g.setColorAt(0, QColor("#3F7D5E"))
    g.setColorAt(1, QColor("#2A5A43"))
    _fill(p, QBrush(g))
    p.drawRect(QRectF(bx, by, bw, bh))
    _fill(p, QColor(255, 255, 255, 18))  # vết phấn lau dở
    p.drawRoundedRect(QRectF(bx + bw * 0.55, by + bh * 0.15, bw * 0.35, bh * 0.25), 20 * s, 20 * s)
    chalk = QPen(QColor(255, 255, 255, 215), 4 * s * bw / (600 * s))
    chalk.setCapStyle(Qt.PenCapStyle.RoundCap)
    chalk.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    p.setPen(chalk)
    p.setBrush(Qt.BrushStyle.NoBrush)
    u = bw / 600  # nét phấn vẽ theo cỡ bảng: chữ A, B, C, phép cộng, ngôi nhà, mặt trời
    ox, oy = bx + 40 * u, by + 40 * u
    a = QPainterPath(QPointF(ox, oy + 60 * u))
    a.lineTo(ox + 22 * u, oy)
    a.lineTo(ox + 44 * u, oy + 60 * u)
    a.moveTo(ox + 9 * u, oy + 36 * u)
    a.lineTo(ox + 35 * u, oy + 36 * u)
    b = ox + 64 * u
    a.moveTo(b, oy + 60 * u)
    a.lineTo(b, oy)
    a.cubicTo(QPointF(b + 40 * u, oy - 2 * u), QPointF(b + 40 * u, oy + 30 * u), QPointF(b, oy + 30 * u))
    a.cubicTo(QPointF(b + 46 * u, oy + 28 * u), QPointF(b + 46 * u, oy + 62 * u), QPointF(b, oy + 60 * u))
    c0 = ox + 160 * u
    a.moveTo(c0, oy + 8 * u)
    a.cubicTo(QPointF(c0 - 30 * u, oy - 10 * u), QPointF(c0 - 52 * u, oy + 30 * u), QPointF(c0 - 34 * u, oy + 52 * u))
    a.cubicTo(QPointF(c0 - 22 * u, oy + 66 * u), QPointF(c0 - 4 * u, oy + 60 * u), QPointF(c0 + 2 * u, oy + 52 * u))
    p.drawPath(a)
    m = QPainterPath()  # 1 + 2 = 3
    yy = oy + 120 * u
    m.moveTo(ox + 4 * u, yy + 10 * u)
    m.lineTo(ox + 16 * u, yy)
    m.lineTo(ox + 16 * u, yy + 50 * u)
    m.moveTo(ox + 40 * u, yy + 25 * u)
    m.lineTo(ox + 70 * u, yy + 25 * u)
    m.moveTo(ox + 55 * u, yy + 10 * u)
    m.lineTo(ox + 55 * u, yy + 40 * u)
    m.moveTo(ox + 90 * u, yy + 12 * u)
    m.cubicTo(QPointF(ox + 100 * u, yy - 6 * u), QPointF(ox + 128 * u, yy + 6 * u), QPointF(ox + 112 * u, yy + 26 * u))
    m.lineTo(ox + 90 * u, yy + 50 * u)
    m.lineTo(ox + 124 * u, yy + 50 * u)
    for dy in (18, 32):
        m.moveTo(ox + 146 * u, yy + dy * u)
        m.lineTo(ox + 176 * u, yy + dy * u)
    m.moveTo(ox + 198 * u, yy + 4 * u)
    m.cubicTo(QPointF(ox + 230 * u, yy - 4 * u), QPointF(ox + 232 * u, yy + 22 * u), QPointF(ox + 208 * u, yy + 24 * u))
    m.cubicTo(QPointF(ox + 238 * u, yy + 26 * u), QPointF(ox + 232 * u, yy + 58 * u), QPointF(ox + 196 * u, yy + 48 * u))
    p.drawPath(m)
    hx, hy = bx + bw * 0.72, by + bh * 0.82
    house = QPainterPath(QPointF(hx - 50 * u, hy))
    house.lineTo(hx - 50 * u, hy - 55 * u)
    house.lineTo(hx, hy - 100 * u)
    house.lineTo(hx + 50 * u, hy - 55 * u)
    house.lineTo(hx + 50 * u, hy)
    house.closeSubpath()
    house.addRect(QRectF(hx - 14 * u, hy - 36 * u, 28 * u, 36 * u))
    p.drawPath(house)
    sx_, sy_ = bx + bw * 0.88, by + bh * 0.22
    p.drawEllipse(QPointF(sx_, sy_), 22 * u, 22 * u)
    for k in range(8):
        ang = k * math.pi / 4
        p.drawLine(QPointF(sx_ + 32 * u * math.cos(ang), sy_ + 32 * u * math.sin(ang)),
                   QPointF(sx_ + 44 * u * math.cos(ang), sy_ + 44 * u * math.sin(ang)))
    _fill(p, _vgrad(by + bh, by + bh + 16 * s, (0, "#B07A4A"), (1, "#7A4D2B")))
    p.drawRoundedRect(QRectF(bx - 6 * s, by + bh + 4 * s, bw + 12 * s, 14 * s), 5 * s, 5 * s)
    for k, col in enumerate(("#FFFFFF", "#FFF59D", "#F8BBD0")):
        _fill(p, QColor(col))
        p.drawRoundedRect(QRectF(bx + bw * 0.1 + k * 34 * s, by + bh + 1 * s, 24 * s, 7 * s), 3 * s, 3 * s)
    _bunting(p, 0, w, floor * 0.06, s, 26 * s)
    # đồng hồ, cửa sổ, kệ sách và quả địa cầu hai bên bảng
    side = (w - bw) / 2
    if side > 150 * s:  # khung ngang: hai bên bảng còn chỗ
        _window(p, side * 0.5 - 75 * s, floor * 0.22, 150 * s, 190 * s, s, curtain="#FFB74D")
        _clock(p, w - side * 0.5, floor * 0.22, 42 * s, s)
        shelf_x = w - side * 0.5
    else:  # khung dọc: đồng hồ trên bảng, cửa sổ thì bỏ
        _clock(p, w * 0.5, by - 70 * s, 34 * s, s)
        shelf_x = w * 0.86
    sy = floor - 16 * s
    _fill(p, _vgrad(sy - 150 * s, sy, (0, "#C9925E"), (1, "#8D5B34")))
    p.drawRoundedRect(QRectF(shelf_x - 70 * s, sy - 150 * s, 140 * s, 150 * s), 6 * s, 6 * s)
    _fill(p, QColor("#6D4426"))
    for k in range(2):
        p.drawRect(QRectF(shelf_x - 60 * s, sy - 140 * s + k * 70 * s, 120 * s, 58 * s))
    books = ["#EF5350", "#42A5F5", "#FFCA28", "#66BB6A", "#AB47BC", "#FF7043"]
    for k in range(2):
        x = shelf_x - 58 * s
        base = sy - 82 * s + k * 70 * s
        while x < shelf_x + 50 * s:
            bwid = rng.uniform(10, 18) * s
            bh_ = rng.uniform(36, 52) * s
            c = QColor(rng.choice(books))
            _fill(p, _vgrad(base - bh_, base, (0, c.lighter(110)), (1, c.darker(110))))
            p.drawRoundedRect(QRectF(x, base - bh_, bwid, bh_), 2 * s, 2 * s)
            x += bwid + 2 * s
    gx, gy = shelf_x, sy - 150 * s  # quả địa cầu trên nóc kệ
    _fill(p, QColor("#8D6E63"))
    p.drawRect(QRectF(gx - 4 * s, gy - 30 * s, 8 * s, 30 * s))
    p.drawRoundedRect(QRectF(gx - 24 * s, gy - 8 * s, 48 * s, 8 * s), 4 * s, 4 * s)
    g = QRadialGradient(QPointF(gx - 10 * s, gy - 70 * s), 46 * s)
    g.setColorAt(0, QColor("#81D4FA"))
    g.setColorAt(1, QColor("#1E88E5"))
    _fill(p, QBrush(g))
    p.drawEllipse(QPointF(gx, gy - 62 * s), 34 * s, 34 * s)
    _fill(p, QColor("#7CB342"))
    p.drawEllipse(QPointF(gx - 12 * s, gy - 72 * s), 13 * s, 9 * s)
    p.drawEllipse(QPointF(gx + 14 * s, gy - 52 * s), 10 * s, 13 * s)
    _wood_floor(p, w, floor, h, s)
    if w > h:  # khung ngang: bàn học hai bên mép, chừa giữa cho nhân vật
        for x in (0.07, 0.93):
            dx, base, k = w * x, floor + (h - floor) * 0.62, s * 1.25
            _fill(p, QColor(0, 0, 0, 28))
            p.drawEllipse(QRectF(dx - 80 * k, base - 8 * k, 160 * k, 16 * k))
            _fill(p, QColor("#5D4037"))
            for lx in (-58, 50):
                p.drawRoundedRect(QRectF(dx + lx * k, base - 96 * k, 8 * k, 96 * k), 3 * k, 3 * k)
            _fill(p, _vgrad(base - 110 * k, base - 88 * k, (0, "#E8B985"), (1, "#B07A4A")))
            p.drawRoundedRect(QRectF(dx - 74 * k, base - 112 * k, 148 * k, 22 * k), 6 * k, 6 * k)
            _fill(p, _vgrad(base - 92 * k, base - 70 * k, (0, "#C48C58"), (1, "#8D5B34")))
            p.drawRect(QRectF(dx - 64 * k, base - 90 * k, 128 * k, 18 * k))
            for j, col in enumerate(("#FF8A65", "#4FC3F7")):  # sách và hộp bút trên bàn
                c = QColor(col)
                _fill(p, _vgrad(base - 130 * k, base - 112 * k, (0, c.lighter(110)), (1, c.darker(110))))
                p.drawRoundedRect(QRectF(dx - 50 * k + j * 4 * k, base - 122 * k - j * 10 * k, 56 * k, 10 * k), 3 * k, 3 * k)
            _fill(p, QColor("#FFCA28"))
            p.drawRoundedRect(QRectF(dx + 22 * k, base - 132 * k, 12 * k, 20 * k), 3 * k, 3 * k)

def _building(p: QPainter, x: float, base: float, wid: float, hei: float, s: float, color: str,
              rng: random.Random, roof: str = "flat", lit: float = 0.25):
    c = QColor(color)
    _fill(p, _vgrad(base - hei, base, (0, c.lighter(108)), (1, c.darker(108))))
    p.drawRect(QRectF(x, base - hei, wid, hei))
    _fill(p, QColor(0, 0, 0, 22))
    p.drawRect(QRectF(x + wid * 0.78, base - hei, wid * 0.22, hei))
    if roof == "flat":
        _fill(p, c.darker(118))
        p.drawRect(QRectF(x - 6 * s, base - hei - 10 * s, wid + 12 * s, 12 * s))
    else:
        r = QPainterPath(QPointF(x - 10 * s, base - hei))
        r.lineTo(x + wid / 2, base - hei - wid * 0.35)
        r.lineTo(x + wid + 10 * s, base - hei)
        r.closeSubpath()
        _fill(p, _vgrad(base - hei - wid * 0.35, base - hei, (0, "#EF7A5A"), (1, "#C0533A")))
        p.drawPath(r)
    cols = max(2, int(wid / (34 * s)))
    rows = max(1, int((hei - 30 * s) / (42 * s)))
    ww = wid / cols * 0.55
    for r_ in range(rows):
        for c_ in range(cols):
            wx = x + (c_ + 0.22) * wid / cols
            wy = base - hei + 18 * s + r_ * 42 * s
            if wy + 26 * s > base - 8 * s:
                continue
            col = "#FFE9A8" if rng.random() < lit else "#BFE3F5"
            _fill(p, _vgrad(wy, wy + 26 * s, (0, QColor(col).lighter(108)), (1, QColor(col).darker(108))))
            p.drawRoundedRect(QRectF(wx, wy, ww, 26 * s), 3 * s, 3 * s)
            _fill(p, QColor(255, 255, 255, 120))
            p.drawRect(QRectF(wx + 3 * s, wy + 3 * s, ww * 0.25, 10 * s))


def _shop(p: QPainter, x: float, base: float, wid: float, s: float, awning: str, wall: str):
    """Cửa hàng tầng trệt: tường, tủ kính, cửa và mái hiên sọc vỏ sò."""
    hei = 120 * s
    c = QColor(wall)
    _fill(p, _vgrad(base - hei, base, (0, c.lighter(105)), (1, c.darker(108))))
    p.drawRect(QRectF(x, base - hei, wid, hei))
    _fill(p, _vgrad(base - 80 * s, base, (0, "#D9F1FB"), (1, "#9FD3EC")))
    p.drawRoundedRect(QRectF(x + 12 * s, base - 82 * s, wid * 0.55, 66 * s), 4 * s, 4 * s)
    _fill(p, QColor(255, 255, 255, 140))
    p.drawRect(QRectF(x + 20 * s, base - 76 * s, 10 * s, 50 * s))
    _fill(p, _vgrad(base - 90 * s, base, (0, "#8D6E63"), (1, "#5D4037")))
    p.drawRoundedRect(QRectF(x + wid * 0.66, base - 92 * s, wid * 0.26, 92 * s), 4 * s, 4 * s)
    _fill(p, QColor("#FFD54F"))
    p.drawEllipse(QPointF(x + wid * 0.7, base - 46 * s), 3.5 * s, 3.5 * s)
    a = QColor(awning)
    n = max(3, int(wid / (36 * s)))
    sw = (wid + 16 * s) / n
    top = base - hei - 6 * s
    for i in range(n):
        x0 = x - 8 * s + i * sw
        path = QPainterPath(QPointF(x0, top))
        path.lineTo(x0 + sw, top)
        path.lineTo(x0 + sw, top + 30 * s)
        path.arcTo(QRectF(x0, top + 30 * s - sw / 2, sw, sw), 0, -180)
        path.closeSubpath()
        col = a if i % 2 == 0 else QColor("#FFFFFF")
        _fill(p, _vgrad(top, top + 30 * s + sw / 2, (0, col.lighter(108)), (1, col.darker(110))))
        p.drawPath(path)


def _lamp_post(p: QPainter, x: float, base: float, s: float, glow: bool = False):
    _fill(p, _vgrad(base - 230 * s, base, (0, "#546E7A"), (1, "#37474F")))
    p.drawRoundedRect(QRectF(x - 5 * s, base - 220 * s, 10 * s, 220 * s), 4 * s, 4 * s)
    p.drawRoundedRect(QRectF(x - 14 * s, base - 14 * s, 28 * s, 14 * s), 5 * s, 5 * s)
    if glow:
        _glow(p, x, base - 238 * s, 70 * s, "#FFE082", 130)
    _fill(p, _vgrad(base - 262 * s, base - 222 * s, (0, "#FFF8E1"), (1, "#FFD54F")))
    p.drawRoundedRect(QRectF(x - 16 * s, base - 260 * s, 32 * s, 40 * s), 10 * s, 10 * s)
    _fill(p, QColor("#37474F"))
    p.drawRoundedRect(QRectF(x - 20 * s, base - 268 * s, 40 * s, 10 * s), 5 * s, 5 * s)


def _thanh_pho(p, w, h, s, rng):
    hz = h * 0.6
    _sky(p, w, h, hz, "#66B6EC", "#DDF0FA")
    _glow(p, w * 0.8, h * 0.1, min(w, h) * 0.3, "#FFF6D5", 210)
    for x, y, k in ((0.08, 0.1, 0.9), (0.5, 0.06, 0.7), (0.7, 0.2, 0.55)):
        _cloud(p, w * x, h * y, s * k)
    x = -20 * s  # dãy nhà cao tầng xa, mờ xanh
    while x < w:
        wid, hei = rng.uniform(60, 110) * s, rng.uniform(160, 330) * s
        _fill(p, _vgrad(hz - hei, hz, (0, "#B9D6EA"), (1, "#C9E1EE")))
        p.drawRect(QRectF(x, hz - hei - 20 * s, wid, hei))
        x += wid + rng.uniform(4, 14) * s
    palette = ["#F6C28B", "#F29E8E", "#A9D3E9", "#C5B3E6", "#F7D98C", "#9ED5B8"]
    awnings = ["#E85D5D", "#3E9BD6", "#43A047", "#F4A340", "#8E5BD6"]
    street = hz + 30 * s
    x, i = -10 * s, 0
    while x < w:
        wid = rng.uniform(150, 210) * s
        hei = rng.uniform(250, 380) * s
        _building(p, x, street - 120 * s, wid, hei - 120 * s, s, palette[i % len(palette)], rng,
                  "peak" if i % 3 == 1 else "flat")
        _shop(p, x, street, wid, s, awnings[i % len(awnings)], palette[(i + 2) % len(palette)])
        x += wid
        i += 1
    p.fillRect(QRectF(0, street, w, 50 * s), _vgrad(street, street + 50 * s, (0, "#D7D2CC"), (1, "#C2BBB3")))
    p.setPen(QPen(QColor(255, 255, 255, 90), 2 * s))
    for k in range(int(w / (60 * s)) + 1):
        p.drawLine(QPointF(k * 60 * s, street), QPointF(k * 60 * s - 10 * s, street + 50 * s))
    p.fillRect(QRectF(0, street + 50 * s, w, 12 * s), QColor("#9E968C"))  # bó vỉa
    road = street + 62 * s
    p.fillRect(QRectF(0, road, w, h - road), _vgrad(road, h, (0, "#8A8F99"), (1, "#5F646E")))
    for k in range(int(w / (120 * s)) + 2):  # vạch kẻ đường
        _fill(p, QColor(255, 255, 255, 200))
        p.drawRoundedRect(QRectF(k * 120 * s - 20 * s, road + (h - road) * 0.42, 60 * s, 8 * s), 4 * s, 4 * s)
    zx = w * 0.5  # vạch qua đường giữa khung
    for k in range(-3, 4):
        path = QPainterPath(QPointF(zx + k * 46 * s - 14 * s, road + 6 * s))
        path.lineTo(zx + k * 46 * s + 14 * s, road + 6 * s)
        path.lineTo(zx + k * 62 * s + 20 * s, h)
        path.lineTo(zx + k * 62 * s - 20 * s, h)
        path.closeSubpath()
        _fill(p, QColor(255, 255, 255, 150))
        p.drawPath(path)
    for xf in (0.1, 0.9):
        _lamp_post(p, w * xf, street + 40 * s, s)
    for xf in (0.32, 0.7):  # cây trên vỉa hè
        if 0.2 * w < w * xf < 0.8 * w:
            _tree_round(p, w * xf, street + 36 * s, s * 0.7, "#66BB6A")
    tx = w * 0.97 if w > h else w * 0.94  # đèn giao thông
    _fill(p, QColor("#455A64"))
    p.drawRect(QRectF(tx - 4 * s, street - 150 * s, 8 * s, 190 * s))
    _fill(p, _vgrad(street - 230 * s, street - 140 * s, (0, "#37474F"), (1, "#263238")))
    p.drawRoundedRect(QRectF(tx - 20 * s, street - 236 * s, 40 * s, 96 * s), 10 * s, 10 * s)
    for k, col in enumerate(("#5D2B2B", "#5D4E21", "#66E07A")):
        if k == 2:
            _glow(p, tx, street - 158 * s, 24 * s, "#7CFF8E", 150)
        _fill(p, QColor(col))
        p.drawEllipse(QPointF(tx, street - 218 * s + k * 30 * s), 10 * s, 10 * s)


def _bench(p: QPainter, x: float, base: float, s: float):
    _fill(p, QColor("#455A64"))
    for lx in (-62, 52):
        p.drawRoundedRect(QRectF(x + lx * s, base - 50 * s, 10 * s, 50 * s), 3 * s, 3 * s)
    wood = QColor("#C8864F")
    for k, yy in enumerate((-60, -78, -112, -134)):
        _fill(p, _vgrad(base + yy * s, base + (yy + 14) * s, (0, wood.lighter(112)), (1, wood.darker(112))))
        p.drawRoundedRect(QRectF(x - 76 * s, base + yy * s, 152 * s, 14 * s), 5 * s, 5 * s)
    _fill(p, QColor("#455A64"))
    for lx in (-58, 50):
        p.drawRect(QRectF(x + lx * s, base - 140 * s, 8 * s, 80 * s))


def _cong_vien(p, w, h, s, rng):
    hz = h * 0.52
    _sky(p, w, h, hz, "#72BDEE", "#E0F3FB")
    _glow(p, w * 0.15, h * 0.1, min(w, h) * 0.3, "#FFF6D5", 210)
    for x, y, k in ((0.35, 0.08, 0.85), (0.72, 0.15, 0.7)):
        _cloud(p, w * x, h * y, s * k)
    x = w * 0.45  # nhà cao tầng xa sau rặng cây
    while x < w * 1.05:
        wid, hei = rng.uniform(50, 80) * s, rng.uniform(110, 210) * s
        _fill(p, _vgrad(hz - hei, hz, (0, "#C3DCEB"), (1, "#D2E6EE")))
        p.drawRect(QRectF(x, hz - hei, wid, hei))
        x += wid + rng.uniform(6, 20) * s
    wx, wy, wr = w * 0.22, hz - 60 * s, 110 * s  # vòng quay xa
    p.setPen(QPen(QColor("#E3A8B8"), 4 * s))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(wx, wy), wr, wr)
    for k in range(8):
        a = k * math.pi / 4
        p.drawLine(QPointF(wx, wy), QPointF(wx + wr * math.cos(a), wy + wr * math.sin(a)))
    p.drawLine(QPointF(wx, wy), QPointF(wx - 50 * s, hz + 20 * s))
    p.drawLine(QPointF(wx, wy), QPointF(wx + 50 * s, hz + 20 * s))
    for k in range(8):
        a = k * math.pi / 4 + 0.2
        c = QColor(["#F48FB1", "#FFD54F", "#81D4FA", "#A5D6A7"][k % 4])
        _fill(p, c)
        p.drawRoundedRect(QRectF(wx + wr * math.cos(a) - 11 * s, wy + wr * math.sin(a) - 6 * s, 22 * s, 18 * s), 5 * s, 5 * s)
    _hills(p, w, h, hz + 10 * s, 24 * s, _vgrad(hz - 30 * s, hz + 40 * s, (0, "#8FC98A"), (1, "#78B970")), 0.9, 2.2)
    for k in range(int(w / (90 * s)) + 2):  # rặng cây xa
        _tree_round(p, k * 90 * s + rng.uniform(-20, 20) * s, hz + 30 * s, s * 0.55, "#7CB872")
    _hills(p, w, h, hz + 40 * s, 10 * s, _vgrad(hz, h, (0, "#A6DA8E"), (1, "#6EB65E")), 2.0, 1.0)
    path = QPainterPath(QPointF(0, hz + 150 * s))  # lối đi lát gạch uốn ngang
    path.cubicTo(QPointF(w * 0.35, hz + 90 * s), QPointF(w * 0.65, hz + 210 * s), QPointF(w, hz + 130 * s))
    path.lineTo(w, hz + 230 * s)
    path.cubicTo(QPointF(w * 0.65, hz + 320 * s), QPointF(w * 0.35, hz + 190 * s), QPointF(0, hz + 260 * s))
    path.closeSubpath()
    _fill(p, _vgrad(hz + 90 * s, hz + 320 * s, (0, "#EBDCC2"), (1, "#D7C2A0")))
    p.drawPath(path)
    fx, fy = w * 0.5, hz + 110 * s  # đài phun nước
    _fill(p, _vgrad(fy - 30 * s, fy + 20 * s, (0, "#CFD8DC"), (1, "#90A4AE")))
    p.drawEllipse(QRectF(fx - 110 * s, fy - 26 * s, 220 * s, 52 * s))
    _fill(p, _vgrad(fy - 20 * s, fy + 10 * s, (0, "#81D4FA"), (1, "#4FA3D1")))
    p.drawEllipse(QRectF(fx - 96 * s, fy - 20 * s, 192 * s, 36 * s))
    _fill(p, _vgrad(fy - 80 * s, fy, (0, "#ECEFF1"), (1, "#B0BEC5")))
    p.drawRect(QRectF(fx - 10 * s, fy - 80 * s, 20 * s, 80 * s))
    p.drawEllipse(QRectF(fx - 46 * s, fy - 92 * s, 92 * s, 20 * s))
    pen = QPen(QColor(225, 245, 254, 220), 5 * s)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for sx in (-1, 1):
        for k in range(3):
            arc = QPainterPath(QPointF(fx, fy - 100 * s))
            arc.quadTo(QPointF(fx + sx * (30 + k * 18) * s, fy - (150 - k * 12) * s), QPointF(fx + sx * (50 + k * 18) * s, fy - 10 * s))
            p.drawPath(arc)
    _glow(p, fx, fy - 110 * s, 30 * s, "#FFFFFF", 160)
    _bench(p, w * 0.15 if w > h else w * 0.2, hz + 200 * s, s * 0.9)
    _lamp_post(p, w * 0.83, hz + 210 * s, s * 0.9)
    for x, sc in ((0.03, 1.5), (0.97, 1.6)):
        _tree_round(p, w * x, hz + 160 * s * sc, s * sc, "#57B05A")
    for x0 in (0.3, 0.68):  # bồn hoa
        bx, by = w * x0, hz + 250 * s
        _fill(p, _vgrad(by - 10 * s, by + 30 * s, (0, "#BCAAA4"), (1, "#8D6E63")))
        p.drawRoundedRect(QRectF(bx - 70 * s, by, 140 * s, 30 * s), 12 * s, 12 * s)
        _fill(p, QColor("#66BB6A"))
        p.drawEllipse(QRectF(bx - 66 * s, by - 22 * s, 132 * s, 40 * s))
        for k in range(9):
            col = QColor(["#EF5350", "#FFCA28", "#F48FB1", "#FFFFFF"][k % 4])
            cx, cy = bx - 52 * s + k * 13 * s, by - 8 * s - 10 * s * math.sin(k * 1.3) ** 2
            _fill(p, col)
            for a in range(5):
                ang = a * 2 * math.pi / 5
                p.drawEllipse(QPointF(cx + 5 * s * math.cos(ang), cy + 5 * s * math.sin(ang)), 4 * s, 4 * s)
            _fill(p, QColor("#FFB300"))
            p.drawEllipse(QPointF(cx, cy), 3 * s, 3 * s)
    bx, by = w * (0.88 if w > h else 0.8), hz + 60 * s  # chùm bóng bay buộc vào cột đèn
    for k, (dx, dy, col) in enumerate(((-24, -40, "#EF5350"), (10, -60, "#42A5F5"), (34, -30, "#FFCA28"))):
        cx, cy = bx + dx * s, by + dy * s
        p.setPen(QPen(QColor("#757575"), 1.5 * s))
        p.drawLine(QPointF(cx, cy + 26 * s), QPointF(w * 0.83 + 8 * s, hz + 30 * s))
        g = QRadialGradient(QPointF(cx - 8 * s, cy - 10 * s), 34 * s)
        g.setColorAt(0, QColor(col).lighter(140))
        g.setColorAt(1, QColor(col))
        _fill(p, QBrush(g))
        p.drawEllipse(QPointF(cx, cy), 21 * s, 26 * s)
    _grass(p, w, hz + 260 * s, h, s, rng, "#5FA84F", 60)
    _flowers(p, w, hz + 280 * s, h, s, rng, 14)


def _bed(p: QPainter, x: float, base: float, s: float, flip: int = 1):
    """Giường đơn nhìn nghiêng: đầu giường gỗ bo tròn, nệm, gối, chăn chấm bi."""
    hb = QPainterPath()
    x0 = x if flip > 0 else x - 60 * s
    hb.addRoundedRect(QRectF(x0, base - 190 * s, 60 * s, 190 * s), 24 * s, 24 * s)
    _fill(p, _vgrad(base - 190 * s, base, (0, "#D7A574"), (1, "#A8743F")))
    p.drawPath(hb)
    ln = 300 * s
    bx = x + 30 * s if flip > 0 else x - 30 * s - ln
    _fill(p, _vgrad(base - 40 * s, base, (0, "#B98552"), (1, "#8A5A30")))
    p.drawRoundedRect(QRectF(bx, base - 44 * s, ln, 30 * s), 8 * s, 8 * s)
    p.drawRect(QRectF(bx + (ln - 14 * s if flip > 0 else 4 * s), base - 30 * s, 10 * s, 30 * s))
    _fill(p, _vgrad(base - 80 * s, base - 40 * s, (0, "#FFFFFF"), (1, "#E3E7EE")))
    p.drawRoundedRect(QRectF(bx, base - 82 * s, ln, 44 * s), 16 * s, 16 * s)
    px = bx + 14 * s if flip > 0 else bx + ln - 104 * s
    _fill(p, _vgrad(base - 118 * s, base - 76 * s, (0, "#FFFFFF"), (1, "#DDE3EC")))
    p.drawRoundedRect(QRectF(px, base - 116 * s, 90 * s, 42 * s), 20 * s, 20 * s)
    qx = bx + 100 * s if flip > 0 else bx
    blanket = QPainterPath(QPointF(qx, base - 92 * s))
    blanket.lineTo(qx + ln - 100 * s, base - 92 * s)
    blanket.quadTo(QPointF(qx + ln - 90 * s, base - 40 * s), QPointF(qx + ln - 96 * s, base - 22 * s))
    blanket.lineTo(qx + 6 * s, base - 22 * s)
    blanket.closeSubpath()
    _fill(p, _vgrad(base - 92 * s, base - 22 * s, (0, "#90CAF9"), (1, "#5C9CE6")))
    p.drawPath(blanket)
    _fill(p, QColor(255, 255, 255, 170))
    for k in range(9):
        p.drawEllipse(QPointF(qx + 20 * s + (k % 5) * 40 * s + (k // 5) * 20 * s, base - 76 * s + (k // 5) * 26 * s), 5 * s, 5 * s)


def _lamp_table(p: QPainter, x: float, base: float, s: float):
    _fill(p, _vgrad(base - 90 * s, base, (0, "#E8C39A"), (1, "#B98552")))
    p.drawRoundedRect(QRectF(x - 40 * s, base - 90 * s, 80 * s, 90 * s), 8 * s, 8 * s)
    _fill(p, QColor("#8A5A30"))
    p.drawRoundedRect(QRectF(x - 32 * s, base - 70 * s, 64 * s, 26 * s), 5 * s, 5 * s)
    _fill(p, QColor("#FFD54F"))
    p.drawEllipse(QPointF(x, base - 57 * s), 4 * s, 4 * s)
    _fill(p, QColor("#90A4AE"))
    p.drawRect(QRectF(x - 3 * s, base - 140 * s, 6 * s, 50 * s))
    p.drawEllipse(QRectF(x - 18 * s, base - 98 * s, 36 * s, 10 * s))
    _glow(p, x, base - 150 * s, 80 * s, "#FFE9B0", 120)
    shade = QPainterPath(QPointF(x - 22 * s, base - 178 * s))
    shade.lineTo(x + 22 * s, base - 178 * s)
    shade.lineTo(x + 38 * s, base - 132 * s)
    shade.lineTo(x - 38 * s, base - 132 * s)
    shade.closeSubpath()
    _fill(p, _vgrad(base - 178 * s, base - 132 * s, (0, "#FFF3D6"), (1, "#FFCC80")))
    p.drawPath(shade)


def _rug(p: QPainter, cx: float, cy: float, rw: float, rh: float, s: float, color: str):
    c = QColor(color)
    _fill(p, QColor(0, 0, 0, 25))
    p.drawEllipse(QPointF(cx, cy + 6 * s), rw, rh)
    g = QRadialGradient(QPointF(cx, cy), rw)
    g.setColorAt(0, c.lighter(115))
    g.setColorAt(1, c.darker(108))
    _fill(p, QBrush(g))
    p.drawEllipse(QPointF(cx, cy), rw, rh)
    p.setPen(QPen(QColor(255, 255, 255, 120), 4 * s))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(QPointF(cx, cy), rw * 0.8, rh * 0.75)


def _phong_ngu(p, w, h, s, rng):
    floor = h * 0.66
    _wall(p, w, floor, "#E6E0FA", "#F4EEFB")
    for _ in range(int(w * floor / (9000 * s * s)) + 10):  # giấy dán tường hoạ tiết sao nhỏ
        x, y = rng.uniform(0, w), rng.uniform(0, floor - 30 * s)
        _fill(p, QColor(255, 255, 255, 170))
        r = 5 * s
        star = QPainterPath(QPointF(x, y - r))
        for k in range(1, 10):
            a = -math.pi / 2 + k * math.pi / 5
            rr = r if k % 2 == 0 else r * 0.45
            star.lineTo(x + rr * math.cos(a), y + rr * math.sin(a))
        star.closeSubpath()
        p.drawPath(star)
    _baseboard(p, w, floor, s)
    win_w = min(w * 0.3, 260 * s)
    _window(p, w * 0.5 - win_w / 2, floor * 0.18, win_w, floor * 0.42, s, curtain="#CE93D8")
    _bunting(p, w * 0.05, w * 0.95, floor * 0.07, s, 18 * s)
    if w > h:
        _frame_pic(p, w * 0.73, floor * 0.2, 110 * s, 86 * s, s, 1)
        _frame_pic(p, w * 0.18, floor * 0.24, 90 * s, 110 * s, s, 0)
    else:
        _frame_pic(p, w * 0.06, floor * 0.12, 80 * s, 66 * s, s, 1)
    shelf_y = floor * 0.66  # kệ treo có gấu bông và sách
    sx0 = w * (0.72 if w > h else 0.66)
    _fill(p, _vgrad(shelf_y, shelf_y + 14 * s, (0, "#D7A574"), (1, "#A8743F")))
    p.drawRoundedRect(QRectF(sx0, shelf_y, 170 * s, 14 * s), 4 * s, 4 * s)
    bear = QColor("#C8956A")
    for dx, dy, r in ((0, -30, 26), (-20, -54, 9), (20, -54, 9), (0, -58, 20)):
        _fill(p, QBrush(_soft(bear, sx0 + 40 * s + dx * s, shelf_y + dy * s, r * s)))
        p.drawEllipse(QPointF(sx0 + 40 * s + dx * s, shelf_y + dy * s), r * s, r * s)
    _fill(p, QColor("#3E2723"))
    for dx in (-7, 7):
        p.drawEllipse(QPointF(sx0 + 40 * s + dx * s, shelf_y - 60 * s), 2.6 * s, 2.6 * s)
    for k, col in enumerate(("#EF5350", "#42A5F5", "#FFCA28", "#66BB6A")):
        _fill(p, QColor(col))
        p.drawRoundedRect(QRectF(sx0 + 90 * s + k * 17 * s, shelf_y - 50 * s + (k % 2) * 6 * s, 14 * s, 50 * s - (k % 2) * 6 * s), 2 * s, 2 * s)
    _wood_floor(p, w, floor, h, s, "#E9C9A0", "#C29467")
    _rug(p, w * 0.5, floor + (h - floor) * 0.55, min(w * 0.42, 420 * s), (h - floor) * 0.3, s, "#F8BBD0")
    if w > h:
        _bed(p, 0, floor + 40 * s, s)
        _lamp_table(p, w * 0.86, floor + 30 * s, s)
    else:
        _bed(p, 0, floor + 40 * s, s * 0.72)
        _lamp_table(p, w * 0.86, floor + 30 * s, s * 0.9)


def _soft(c: QColor, cx: float, cy: float, r: float) -> QRadialGradient:
    g = QRadialGradient(QPointF(cx - r * 0.35, cy - r * 0.4), r * 1.3)
    g.setColorAt(0, c.lighter(125))
    g.setColorAt(1, c.darker(115))
    return g


def _sofa(p: QPainter, cx: float, base: float, s: float, color: str):
    c = QColor(color)
    sw = 360 * s
    _fill(p, QColor(0, 0, 0, 30))
    p.drawEllipse(QRectF(cx - sw / 2 - 10 * s, base - 14 * s, sw + 20 * s, 26 * s))
    _fill(p, _vgrad(base - 170 * s, base - 70 * s, (0, c.lighter(112)), (1, c.darker(105))))
    p.drawRoundedRect(QRectF(cx - sw / 2 + 20 * s, base - 170 * s, sw - 40 * s, 110 * s), 30 * s, 30 * s)
    p.setPen(QPen(c.darker(118), 2.5 * s))
    p.drawLine(QPointF(cx, base - 160 * s), QPointF(cx, base - 80 * s))
    _fill(p, _vgrad(base - 90 * s, base - 30 * s, (0, c.lighter(108)), (1, c.darker(112))))
    p.drawRoundedRect(QRectF(cx - sw / 2 + 30 * s, base - 92 * s, sw - 60 * s, 60 * s), 20 * s, 20 * s)
    for sx in (-1, 1):
        ax = cx + sx * (sw / 2 - 30 * s)
        _fill(p, QBrush(_soft(c, ax, base - 90 * s, 50 * s)))
        p.drawRoundedRect(QRectF(ax - 34 * s, base - 130 * s, 68 * s, 110 * s), 30 * s, 30 * s)
    _fill(p, QColor("#6D4C41"))
    for sx in (-1, 1):
        p.drawRoundedRect(QRectF(cx + sx * (sw / 2 - 40 * s) - 6 * s, base - 24 * s, 12 * s, 24 * s), 3 * s, 3 * s)
    for dx, col in ((-80, "#FFD54F"), (80, "#80CBC4")):  # gối tựa
        pc = QColor(col)
        _fill(p, QBrush(_soft(pc, cx + dx * s, base - 118 * s, 40 * s)))
        p.drawRoundedRect(QRectF(cx + dx * s - 38 * s, base - 150 * s, 76 * s, 64 * s), 20 * s, 20 * s)


def _phong_khach(p, w, h, s, rng):
    floor = h * 0.66
    _wall(p, w, floor, "#FFF1DE", "#FCE7CC")
    pen = QPen(QColor(230, 196, 150, 70), 10 * s)  # sọc tường dọc
    p.setPen(pen)
    for k in range(int(w / (60 * s)) + 1):
        p.drawLine(QPointF(k * 60 * s, 0), QPointF(k * 60 * s, floor))
    _baseboard(p, w, floor, s, "#FFFFFF")
    if w > h:
        _window(p, w * 0.08, floor * 0.18, 200 * s, floor * 0.48, s, curtain="#81C784")
        _frame_pic(p, w * 0.5 - 140 * s, floor * 0.22, 130 * s, 96 * s, s, 0)
        _frame_pic(p, w * 0.5 + 20 * s, floor * 0.18, 90 * s, 116 * s, s, 1)
        _clock(p, w * 0.86, floor * 0.26, 36 * s, s)
    else:
        _frame_pic(p, w * 0.5 - 110 * s, floor * 0.3, 110 * s, 86 * s, s, 0)
        _frame_pic(p, w * 0.5 + 20 * s, floor * 0.26, 80 * s, 104 * s, s, 1)
        _clock(p, w * 0.82, floor * 0.12, 30 * s, s)
    for k, xf in enumerate((0.38, 0.62) if w > h else (0.3, 0.7)):  # đèn thả trần
        x = w * xf
        p.setPen(QPen(QColor("#8D6E63"), 2 * s))
        p.drawLine(QPointF(x, 0), QPointF(x, floor * 0.1))
        _glow(p, x, floor * 0.1 + 26 * s, 70 * s, "#FFE9B0", 110)
        shade = QPainterPath(QPointF(x - 14 * s, floor * 0.1))
        shade.lineTo(x + 14 * s, floor * 0.1)
        shade.lineTo(x + 34 * s, floor * 0.1 + 34 * s)
        shade.lineTo(x - 34 * s, floor * 0.1 + 34 * s)
        shade.closeSubpath()
        _fill(p, _vgrad(floor * 0.1, floor * 0.1 + 34 * s, (0, "#FFAB91"), (1, "#F4511E")))
        p.drawPath(shade)
    _wood_floor(p, w, floor, h, s, "#DDB58A", "#AE7D4F")
    _sofa(p, w * 0.5, floor + 24 * s, s * (1.0 if w > h else 0.95), "#7FA7D9")
    _rug(p, w * 0.5, floor + (h - floor) * 0.58, min(w * 0.45, 460 * s), (h - floor) * 0.3, s, "#FFCC80")
    _plant(p, w * 0.06 if w > h else w * 0.1, floor + 40 * s, s)
    if w > h:  # tủ thấp có sách và bình hoa
        cx, base = w * 0.86, floor + 30 * s
        _fill(p, _vgrad(base - 110 * s, base, (0, "#E8C39A"), (1, "#B98552")))
        p.drawRoundedRect(QRectF(cx - 90 * s, base - 110 * s, 180 * s, 110 * s), 8 * s, 8 * s)
        _fill(p, QColor("#8A5A30"))
        p.drawRoundedRect(QRectF(cx - 80 * s, base - 96 * s, 75 * s, 80 * s), 5 * s, 5 * s)
        p.drawRoundedRect(QRectF(cx + 5 * s, base - 96 * s, 75 * s, 80 * s), 5 * s, 5 * s)
        _fill(p, QColor("#FFD54F"))
        for dx in (-12, 18):
            p.drawEllipse(QPointF(cx + dx * s, base - 56 * s), 4 * s, 4 * s)
        _fill(p, _vgrad(base - 160 * s, base - 110 * s, (0, "#80DEEA"), (1, "#26A69A")))
        p.drawRoundedRect(QRectF(cx - 60 * s, base - 160 * s, 34 * s, 50 * s), 12 * s, 12 * s)
        for dx, dy, col in ((-52, -176, "#F06292"), (-36, -184, "#FFD54F"), (-44, -196, "#EF5350")):
            _fill(p, QColor(col))
            p.drawEllipse(QPointF(cx + dx * s, base + dy * s), 10 * s, 10 * s)
        for k, col in enumerate(("#5C6BC0", "#EF5350", "#66BB6A")):
            _fill(p, QColor(col))
            p.drawRoundedRect(QRectF(cx + 20 * s + k * 18 * s, base - 160 * s, 15 * s, 50 * s), 2 * s, 2 * s)


_DRAW = {"lau_dai": _lau_dai, "rung": _rung, "ao": _ao, "lang": _lang, "cung_dien": _cung_dien,
         "bien": _bien, "dem": _dem, "lop_hoc": _lop_hoc, "thanh_pho": _thanh_pho, "cong_vien": _cong_vien,
         "phong_ngu": _phong_ngu, "phong_khach": _phong_khach}


def render(key: str, width: int, height: int, seed: int = 7, clouds: list | None = None) -> QImage:
    """Vẽ nền `key` (xem SCENES) ở kích thước width x height. Truyền `clouds` (danh sách rỗng) để
    không vẽ mây lên nền mà nhận lại vị trí mây (x, y, cỡ, độ đục) cho lớp mây trôi."""
    global _CLOUDS
    if key not in _DRAW:
        raise ValueError(f"Không có nền “{key}”. Các nền có sẵn: {names()}")
    img = QImage(width, height, QImage.Format.Format_RGB32)
    img.fill(QColor("#FFFFFF"))
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    _CLOUDS = clouds
    try:
        # chi tiết theo cạnh ngắn; khung dọc có nhiều trời nên vẽ cảnh to hơn cho đỡ trống
        s = min(width, height) / 720 * (1.35 if height > width else 1.0)
        _DRAW[key](p, float(width), float(height), s, random.Random(seed))
    finally:
        p.end()
        _CLOUDS = None
    return img


def save(key: str, width: int, height: int, folder: str | Path, animated: bool = True) -> Path:
    """Ghi nền ra PNG trong `folder` (dùng lại nếu đã có cùng kích thước). `animated`: nền không có
    mây, mây và các hạt bay (lá, cánh hoa, đom đóm...) do `ambient` thêm khi dựng."""
    path = Path(folder) / f"nen_{key}_{width}x{height}{'_dong' if animated else ''}.png"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        if not render(key, width, height, clouds=[] if animated else None).save(str(path)):
            raise OSError(f"Không ghi được {path}")
    return path


# ---------- cảnh động: mây trôi, hạt bay ----------

_ANIMATED = re.compile(r"^nen_([a-z_]+?)_(\d+)x(\d+)_dong\.png$")


def animated_key(image: str | Path) -> tuple[str, int, int] | None:
    """Ảnh nền động do save() ghi -> (khoá nền, rộng, cao); ảnh khác -> None."""
    m = _ANIMATED.match(Path(image).name)
    if not m or m.group(1) not in SCENES:
        return None
    return m.group(1), int(m.group(2)), int(m.group(3))


def _sprite(folder: Path, name: str, w: int, h: int, draw) -> Path:
    path = folder / f"hat_{name}_{w}x{h}.png"
    if not path.is_file():
        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        try:
            draw(p)
        finally:
            p.end()
        img.save(str(path))
    return path


def _petal(color: str):
    def draw(p: QPainter):
        c = QColor(color)
        path = QPainterPath(QPointF(4, 12))
        path.cubicTo(QPointF(8, 0), QPointF(22, 0), QPointF(28, 10))
        path.cubicTo(QPointF(20, 20), QPointF(10, 22), QPointF(4, 12))
        _fill(p, _vgrad(0, 22, (0, c.lighter(120)), (1, c.darker(110))))
        p.drawPath(path)
    return draw


def _leaf(color: str):
    def draw(p: QPainter):
        c = QColor(color)
        path = QPainterPath(QPointF(2, 16))
        path.quadTo(QPointF(16, -4), QPointF(34, 10))
        path.quadTo(QPointF(18, 30), QPointF(2, 16))
        _fill(p, _vgrad(0, 30, (0, c.lighter(115)), (1, c.darker(115))))
        p.drawPath(path)
        p.setPen(QPen(c.darker(140), 1.5))
        p.drawLine(QPointF(4, 16), QPointF(30, 11))
    return draw


def _dot(color: str, size: int):
    def draw(p: QPainter):
        _glow(p, size / 2, size / 2, size / 2, color, 230)
        _fill(p, QColor(255, 255, 255, 230))
        p.drawEllipse(QPointF(size / 2, size / 2), size * 0.1, size * 0.1)
    return draw


def _star(p: QPainter):
    _glow(p, 16, 16, 16, "#FFFFFF", 150)
    path = QPainterPath(QPointF(16, 0))
    for x, y in ((19, 13), (32, 16), (19, 19), (16, 32), (13, 19), (0, 16), (13, 13)):
        path.lineTo(x, y)
    path.closeSubpath()
    _fill(p, QColor(255, 255, 255, 240))
    p.drawPath(path)


# loại hạt theo nền: (tên, hàm vẽ, cỡ px ở khung 720, số hạt, vận tốc x, vận tốc y, biên độ lắc)
_PARTICLES = {
    "lau_dai": [("canh_hoa", _petal("#F8BBD0"), 30, 10, 28, 46, 40)],
    "rung": [("la", _leaf("#8BC34A"), 36, 9, 22, 52, 55), ("la_vang", _leaf("#FFB74D"), 36, 5, 18, 48, 50),
             ("bui", _dot("#FFF9C4", 22), 22, 10, 6, -12, 20)],
    "ao": [("lap_lanh", _star, 32, 7, 0, 0, 0), ("canh_hoa", _petal("#FFFFFF"), 26, 5, 30, 40, 40)],
    "lang": [("la_vang", _leaf("#FFB74D"), 32, 8, 34, 40, 45)],
    "cung_dien": [("bui", _dot("#FFF3E0", 22), 22, 16, 4, -14, 18)],
    "bien": [("lap_lanh", _star, 32, 9, 0, 0, 0)],
    "dem": [("dom_dom", _dot("#E6FF8A", 30), 30, 16, 10, -6, 40)],
    "lop_hoc": [("bui", _dot("#FFF8E1", 22), 22, 12, 4, -10, 18)],
    "thanh_pho": [("la", _leaf("#8BC34A"), 30, 5, 30, 44, 50)],
    "cong_vien": [("canh_hoa", _petal("#F8BBD0"), 28, 8, 26, 42, 40), ("la", _leaf("#8BC34A"), 32, 5, 22, 48, 50)],
    "phong_ngu": [("bui", _dot("#FFF3E0", 22), 22, 12, 4, -12, 18)],
    "phong_khach": [("bui", _dot("#FFF3E0", 22), 22, 12, 4, -12, 18)],
}


def ambient(image: str | Path, folder: str | Path | None = None, seed: int = 3) -> list[dict]:
    """Lớp động cho nền vẽ sẵn: mỗi phần tử là một ảnh nhỏ và đường đi theo thời gian, dùng làm
    lớp overlay của FFmpeg (xem scenes._ambient_filters). Ảnh không phải nền động -> []."""
    info = animated_key(image)
    if info is None:
        return []
    key, w, h = info
    folder = Path(folder) if folder else Path(image).parent
    s = min(w, h) / 720 * (1.35 if h > w else 1.0)
    rng = random.Random(seed)
    out: list[dict] = []
    clouds: list = []
    render(key, 64, 64 * h // w, clouds=clouds)  # chỉ để lấy vị trí mây (vẽ nhỏ cho nhanh)
    k = w / 64
    for n, (x, y, cs, alpha) in enumerate(clouds):
        size = cs * k  # cỡ mây ở khung thật
        path = _sprite(folder, f"may{n}_{key}", max(8, int(180 * size)), max(8, int(112 * size)),
                       lambda p, size=size, alpha=alpha: _draw_cloud(p, 34 * size, 62 * size, size, alpha))
        out.append(dict(path=path, x=x * k - 34 * size, y=y * k - 62 * size, vx=(6 + 4 * n) * s, vy=0.0,
                        ax=0.0, ay=0.0, f=0.0, ph=0.0, wrap=True, blink=0.0))
    for name, draw, px, count, vx, vy, amp in _PARTICLES.get(key, []):
        size = max(6, int(px * s))
        path = _sprite(folder, name, size, size, lambda p, draw=draw, size=size, px=px: (p.scale(size / px, size / px), draw(p)))
        for _ in range(count):
            if name == "lap_lanh":  # đốm sáng nhấp nháy trên mặt nước, đứng yên
                band = (0.5, 0.62) if key == "bien" else (0.6, 0.72)
                out.append(dict(path=path, x=rng.uniform(0.1 if key == "bien" else 0.32, 0.9) * w, y=rng.uniform(*band) * h, vx=0.0, vy=0.0,
                                ax=0.0, ay=0.0, f=0.0, ph=rng.uniform(0, 3), wrap=False,
                                blink=rng.uniform(1.6, 2.8)))
                continue
            out.append(dict(path=path, x=rng.uniform(0, w), y=rng.uniform(0, h), vx=vx * s * rng.uniform(0.6, 1.3),
                            vy=vy * s * rng.uniform(0.6, 1.3), ax=amp * s * rng.uniform(0.5, 1.2),
                            ay=amp * 0.4 * s * rng.uniform(0.5, 1.2), f=rng.uniform(0.6, 1.4),
                            ph=rng.uniform(0, 6.28), wrap=True, blink=0.0))
    return out


_TAG = re.compile(r"^\s*\[\s*(?:nền|nen|background)\s*:\s*(.+?)\s*\]\s*$", re.IGNORECASE)


def unknown_names(script: str) -> list[str]:
    """Tên nền trong các dòng `[nền: ...]` mà bộ nền không có."""
    out = []
    for row in unicodedata.normalize("NFC", script).splitlines():
        m = _TAG.match(row)
        if m and scene_key(m.group(1)) is None:
            out.append(m.group(1))
    return out


def expand_script(script: str, width: int, height: int, folder: str | Path | None = None,
                  dry: bool = False) -> str:
    """Thay mỗi dòng `[nền: lâu đài]` bằng `[đường/dẫn/ảnh.png]` của nền đã vẽ đúng cỡ video.
    `dry`: chỉ kiểm tra tên nền, không vẽ; dòng nền được thay bằng một file có sẵn (chính file
    này) để bước đọc kịch bản phía sau thấy cảnh đã có ảnh."""
    folder = Path(folder) if folder else Path(tempfile.gettempdir()) / "vstudio_nen"
    rows = []
    for row in unicodedata.normalize("NFC", script.replace("\r\n", "\n")).split("\n"):
        m = _TAG.match(row)
        if m:
            key = scene_key(m.group(1))
            if key is None:
                raise ValueError(f"Không có nền “{m.group(1)}”. Các nền có sẵn: {names()}")
            row = f"[{Path(__file__).resolve() if dry else save(key, width, height, folder)}]"
        rows.append(row)
    return "\n".join(rows)
