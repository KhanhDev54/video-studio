"""Bộ nền truyện cổ tích vẽ sẵn: chọn trong kịch bản bằng dòng `[nền: lâu đài]`.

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


_DRAW = {"lau_dai": _lau_dai, "rung": _rung, "ao": _ao, "lang": _lang, "cung_dien": _cung_dien,
         "bien": _bien, "dem": _dem}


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
