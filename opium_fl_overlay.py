"""
Nocturne — Прозрачный клик-сквозь оверлей поверх FL Studio (Opium Abyss)
Автоматически следует за размером и позицией окна "FL Studio".

Зависимости:
    pip install PyQt6 pywin32

Горячие клавиши:
    F8  — скрыть / показать оверлей
    F9  — сменить режим частиц (stars / crosses / ash / sparkles / mix)
    F10 — выйти
"""

import ctypes
import math
import random
import sys
import time
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QTimer, QPointF, QRectF
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
    QLinearGradient,
)
from PyQt6.QtWidgets import QApplication, QWidget

try:
    import win32gui
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False


# ============================================================
# КОНФИГУРАЦИЯ (экспортировано из Nocturne Studio)
# ============================================================
CONFIG = {
    "name": "Opium Abyss",
    "tintColor": "#050507",
    "accentColor": "#cbd5e1",
    "glowColor": "#dc143c",
    "tintOpacity": 0.00,
    "toolbarDimOpacity": 0.19,
    "browserDimOpacity": 0.38,
    "vignette": 0.86,
    "particleMode": "mix",
    "particleDensity": 95,
    "particleSize": 1.10,
    "particleSpeed": 0.55,
    "particleOpacity": 0.85,
    "constellations": False,
    "shootingStars": True,
    "restrictToPlaylist": True,
    "bracketStyle": "gothic",
    "bracketSize": 1.10,
    "bracketOpacity": 0.78,
    "panelSeamLines": True,
    "seamOpacity": 0.42,
    "scanlines": False,
    "sigilStyle": "opium-star",
    "sigilOpacity": 0.12,
    "sigilScale": 1.05,
    "cornerSealEnabled": True,
    "cornerSealText": "OPIUM",
    "cornerSealSubtext": "NOCTURNE EDITION",
    "cornerSealOpacity": 0.94,
    "autoTrackWindow": True,
    "windowTitleMatch": "FL Studio",
    "zones": {
        "toolbarHeight": 5.80,
        "browserWidth": 17.60,
        "pickerWidth": 6.20,
    },
}

MODES = ["mix", "stars", "crosses", "sparkles", "ash"]

# Win32 флаги: прозрачный для кликов, всегда сверху, не мешает Alt-Tab
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080

# Виртуальные клавиши для глобальных хоткеев
VK_F8 = 0x77
VK_F9 = 0x78
VK_F10 = 0x79


def hex_rgba(hex_color: str, alpha: float) -> QColor:
    c = QColor(hex_color)
    c.setAlphaF(max(0.0, min(1.0, alpha)))
    return c


def find_fl_window(title_match: str):
    if not HAS_WIN32:
        return None
    matches = []
    needle = title_match.lower()

    def enum_handler(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and not win32gui.IsIconic(hwnd):
            text = win32gui.GetWindowText(hwnd) or ""
            if needle in text.lower():
                rect = win32gui.GetWindowRect(hwnd)
                area = max(0, rect[2] - rect[0]) * max(0, rect[3] - rect[1])
                if area > 400 * 300:
                    matches.append((area, rect))

    win32gui.EnumWindows(enum_handler, None)
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


@dataclass
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    size: float
    phase: float
    twinkle_speed: float
    kind: str  # "dot", "sparkle", "cross", "ash"
    rotation: float


@dataclass
class Meteor:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    length: float


class NocturneOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nocturne FL Overlay")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        self.overlay_visible = True
        self.mode = CONFIG["particleMode"]
        self.start_time = time.perf_counter()
        self.last_time = self.start_time
        self.prev_keys = {VK_F8: False, VK_F9: False, VK_F10: False}
        self.particles: list[Particle] = []
        self.meteors: list[Meteor] = []
        self.next_meteor_in = 1.6

        screen = QApplication.primaryScreen().geometry()
        self.setGeometry(screen)
        self._init_particles()
        self._apply_click_through()

        # ~60 FPS отрисовка
        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._tick)
        self.anim_timer.start(16)

        # Проверка позиции окна FL Studio и хоткеев
        self.track_timer = QTimer(self)
        self.track_timer.timeout.connect(self._track_and_hotkeys)
        self.track_timer.start(120)

    def _apply_click_through(self):
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(
                hwnd,
                GWL_EXSTYLE,
                style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW,
            )
        except Exception:
            pass

    def _pick_kind(self, mode: str) -> str:
        r = random.random()
        if mode == "stars":
            return "sparkle" if r > 0.78 else "dot"
        if mode == "crosses":
            return "cross" if r > 0.35 else "dot"
        if mode == "ash":
            return "ash"
        if mode == "sparkles":
            return "sparkle" if r > 0.25 else "dot"
        # mix
        if r < 0.50:
            return "dot"
        if r < 0.74:
            return "sparkle"
        if r < 0.90:
            return "cross"
        return "ash"

    def _init_particles(self):
        self.particles.clear()
        count = max(10, int(CONFIG["particleDensity"]))
        for _ in range(count):
            kind = self._pick_kind(self.mode)
            speed_factor = 0.032 if kind == "ash" else 0.012
            vx = random.uniform(-0.6, 0.6) * speed_factor
            vy = (random.uniform(0.35, 1.0) if kind == "ash" else random.uniform(-0.35, 0.35)) * speed_factor
            self.particles.append(
                Particle(
                    x=random.random(),
                    y=random.random(),
                    vx=vx,
                    vy=vy,
                    size=random.uniform(0.65, 1.45),
                    phase=random.uniform(0.0, math.tau),
                    twinkle_speed=random.uniform(0.8, 2.8),
                    kind=kind,
                    rotation=random.uniform(-0.18, 0.18),
                )
            )

    def _track_and_hotkeys(self):
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            for vk in (VK_F8, VK_F9, VK_F10):
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not self.prev_keys[vk]:
                    if vk == VK_F8:
                        self.overlay_visible = not self.overlay_visible
                        self.update()
                    elif vk == VK_F9:
                        idx = (MODES.index(self.mode) + 1) % len(MODES) if self.mode in MODES else 0
                        self.mode = MODES[idx]
                        self._init_particles()
                    elif vk == VK_F10:
                        QApplication.quit()
                self.prev_keys[vk] = down

        if CONFIG["autoTrackWindow"] and HAS_WIN32:
            rect = find_fl_window(CONFIG["windowTitleMatch"])
            if rect is not None:
                left, top, right, bottom = rect
                w = max(100, right - left)
                h = max(100, bottom - top)
                geo = self.geometry()
                if (geo.x(), geo.y(), geo.width(), geo.height()) != (left, top, w, h):
                    self.setGeometry(left, top, w, h)
                if not self.isVisible():
                    self.show()
            else:
                if self.isVisible():
                    self.hide()

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self.last_time)
        self.last_time = now
        speed = float(CONFIG["particleSpeed"])

        if self.overlay_visible:
            for p in self.particles:
                p.x = (p.x + p.vx * dt * speed) % 1.0
                p.y = (p.y + p.vy * dt * speed) % 1.0
                p.phase += p.twinkle_speed * dt

            if CONFIG["shootingStars"]:
                self.next_meteor_in -= dt
                if self.next_meteor_in <= 0:
                    self.next_meteor_in = random.uniform(2.8, 6.2)
                    self.meteors.append(
                        Meteor(
                            x=random.uniform(0.15, 0.92),
                            y=random.uniform(0.04, 0.35),
                            vx=-random.uniform(0.32, 0.52),
                            vy=random.uniform(0.16, 0.28),
                            life=0.0,
                            max_life=random.uniform(0.55, 0.95),
                            length=random.uniform(90, 170),
                        )
                    )
                alive = []
                for m in self.meteors:
                    m.x += m.vx * dt
                    m.y += m.vy * dt
                    m.life += dt
                    if m.life < m.max_life:
                        alive.append(m)
                self.meteors = alive

        self.update()

    def paintEvent(self, _event):
        if not self.overlay_visible:
            return

        w = float(self.width())
        h = float(self.height())
        if w < 10 or h < 10:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        zones = CONFIG["zones"]
        tb_h = h * (zones["toolbarHeight"] / 100.0)
        br_w = w * (zones["browserWidth"] / 100.0)
        pk_w = w * (zones["pickerWidth"] / 100.0)
        pl_x = br_w + pk_w
        pl_y = tb_h
        pl_w = max(10.0, w - pl_x)
        pl_h = max(10.0, h - pl_y)

        # 1. Зональная тонировка (верхняя панель чуть светлее, чтобы BPM читался)
        painter.fillRect(QRectF(0, 0, w, tb_h), hex_rgba(CONFIG["tintColor"], CONFIG["toolbarDimOpacity"]))
        painter.fillRect(QRectF(0, tb_h, br_w, h - tb_h), hex_rgba(CONFIG["tintColor"], CONFIG["browserDimOpacity"]))
        painter.fillRect(QRectF(br_w, tb_h, pk_w, h - tb_h), hex_rgba(CONFIG["tintColor"], CONFIG["tintOpacity"] * 0.88))
        painter.fillRect(QRectF(pl_x, pl_y, pl_w, pl_h), hex_rgba(CONFIG["tintColor"], CONFIG["tintOpacity"]))

        # 2. Атмосферная виньетка
        vig = float(CONFIG["vignette"])
        if vig > 0.01:
            grad = QRadialGradient(pl_x + pl_w * 0.5, pl_y + pl_h * 0.5, max(w, h) * 0.62)
            grad.setColorAt(0.0, hex_rgba(CONFIG["tintColor"], 0.0))
            grad.setColorAt(0.72, hex_rgba(CONFIG["glowColor"], vig * 0.14))
            grad.setColorAt(1.0, hex_rgba("#000000", vig * 0.85))
            painter.fillRect(QRectF(0, 0, w, h), grad)

        # 3. Линии по швам панелей FL Studio
        if CONFIG["panelSeamLines"]:
            so = float(CONFIG["seamOpacity"])
            seam_pen = QPen(hex_rgba(CONFIG["accentColor"], so * 0.45), 1.0)
            painter.setPen(seam_pen)
            painter.drawLine(QPointF(0, tb_h), QPointF(w, tb_h))
            painter.drawLine(QPointF(br_w, tb_h), QPointF(br_w, h))
            if pk_w > 4:
                painter.drawLine(QPointF(pl_x, tb_h), QPointF(pl_x, h))

        # 4. Центральный готический / звёздный знак
        if CONFIG["sigilStyle"] != "none" and CONFIG["sigilOpacity"] > 0.01:
            cx = pl_x + pl_w * 0.5
            cy = pl_y + pl_h * 0.5
            r = min(pl_w, pl_h) * 0.22 * float(CONFIG["sigilScale"])
            painter.save()
            painter.translate(cx, cy)
            pen = QPen(hex_rgba(CONFIG["accentColor"], CONFIG["sigilOpacity"]), 1.2)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            style = CONFIG["sigilStyle"]
            if style == "gothic-cross":
                painter.drawLine(QPointF(0, -r), QPointF(0, r * 1.15))
                painter.drawLine(QPointF(-r * 0.62, -r * 0.2), QPointF(r * 0.62, -r * 0.2))
                painter.drawEllipse(QPointF(0, -r * 0.2), r * 0.22, r * 0.22)
            elif style == "eclipse":
                painter.drawEllipse(QPointF(0, 0), r * 0.68, r * 0.68)
                painter.drawEllipse(QPointF(r * 0.22, -r * 0.14), r * 0.56, r * 0.56)
            else:
                self._draw_star_4(painter, 0, 0, r * 0.9, r * 0.16, hex_rgba(CONFIG["accentColor"], CONFIG["sigilOpacity"]), stroke_only=True)
                painter.drawEllipse(QPointF(0, 0), r * 0.28, r * 0.28)
            painter.restore()

        # 5. Частицы, звёзды, созвездия
        rx = pl_x if CONFIG["restrictToPlaylist"] else 0.0
        ry = pl_y if CONFIG["restrictToPlaylist"] else tb_h
        rw = pl_w if CONFIG["restrictToPlaylist"] else w
        rh = pl_h if CONFIG["restrictToPlaylist"] else max(10.0, h - tb_h)

        painter.save()
        painter.setClipRect(QRectF(rx, ry, rw, rh))

        coords = []
        base_size = float(CONFIG["particleSize"])
        base_alpha = float(CONFIG["particleOpacity"])
        accent = CONFIG["accentColor"]
        glow = CONFIG["glowColor"]

        for p in self.particles:
            px = rx + p.x * rw
            py = ry + p.y * rh
            tw = 0.55 + 0.45 * math.sin(p.phase)
            a = base_alpha * tw
            coords.append((px, py, a))

            if p.kind == "dot":
                rad = p.size * base_size * 1.4
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hex_rgba(accent, a))
                painter.drawEllipse(QPointF(px, py), rad, rad)
            elif p.kind == "sparkle":
                rad = p.size * base_size * 7.2
                self._draw_star_4(painter, px, py, rad, rad * 0.16, hex_rgba(accent, a))
            elif p.kind == "cross":
                rad = p.size * base_size * 7.0
                pen = QPen(hex_rgba(accent, a), 1.15)
                painter.setPen(pen)
                painter.drawLine(QPointF(px, py - rad), QPointF(px, py + rad * 1.35))
                painter.drawLine(QPointF(px - rad * 0.72, py - rad * 0.15), QPointF(px + rad * 0.72, py - rad * 0.15))
            else:
                rad = p.size * base_size * 1.8
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(hex_rgba(glow, a * 0.72))
                painter.drawEllipse(QPointF(px, py), rad, rad)

        if CONFIG["constellations"] and len(coords) > 2:
            max_dist = min(rw, rh) * 0.14
            for i in range(min(len(coords), 90)):
                x1, y1, a1 = coords[i]
                for j in range(i + 1, min(len(coords), 90)):
                    x2, y2, a2 = coords[j]
                    dist = math.hypot(x2 - x1, y2 - y1)
                    if dist < max_dist:
                        line_a = (1.0 - dist / max_dist) * 0.22 * min(a1, a2)
                        painter.setPen(QPen(hex_rgba(accent, line_a), 0.7))
                        painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))

        for m in self.meteors:
            mx = rx + m.x * rw
            my = ry + m.y * rh
            t = m.life / m.max_life
            alpha = math.sin(t * math.pi) * base_alpha
            norm = math.hypot(m.vx, m.vy) or 1.0
            tx = mx - (m.vx / norm) * m.length
            ty = my - (m.vy / norm) * m.length
            grad = QLinearGradient(mx, my, tx, ty)
            grad.setColorAt(0.0, hex_rgba(accent, alpha))
            grad.setColorAt(1.0, hex_rgba(accent, 0.0))
            painter.setPen(QPen(grad, 1.4))
            painter.drawLine(QPointF(mx, my), QPointF(tx, ty))

        painter.restore()

        # 6. Сканлайны
        if CONFIG["scanlines"]:
            painter.setPen(QPen(QColor(0, 0, 0, 38), 1.0))
            step = 4
            y = 0
            while y < h:
                painter.drawLine(QPointF(0, y), QPointF(w, y))
                y += step

        # 7. Угловые скобы / готические рамки
        if CONFIG["bracketStyle"] != "none" and CONFIG["bracketOpacity"] > 0.01:
            self._draw_brackets(painter, pl_x, pl_y, pl_w, pl_h)

        # 8. Угловой бейдж (перекрывает Activate Windows внизу справа)
        if CONFIG["cornerSealEnabled"]:
            self._draw_corner_seal(painter, w, h)

    def _draw_star_4(self, painter: QPainter, cx: float, cy: float, outer: float, inner: float, color: QColor, stroke_only: bool = False):
        path = QPainterPath()
        for i in range(8):
            angle = i * math.pi / 4.0 - math.pi / 2.0
            r = outer if i % 2 == 0 else inner
            px = cx + math.cos(angle) * r
            py = cy + math.sin(angle) * r
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        path.closeSubpath()
        if stroke_only:
            painter.setPen(QPen(color, 1.2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(color)
        painter.drawPath(path)

    def _draw_brackets(self, painter: QPainter, x: float, y: float, w: float, h: float):
        pad = 14.0
        arm = 44.0 * float(CONFIG["bracketSize"])
        pen = QPen(hex_rgba(CONFIG["accentColor"], CONFIG["bracketOpacity"]), 1.25)
        painter.setPen(pen)
        corners = [
            (x + pad, y + pad, 1, 1),
            (x + w - pad, y + pad, -1, 1),
            (x + pad, y + h - pad, 1, -1),
            (x + w - pad, y + h - pad, -1, -1),
        ]
        for cx, cy, dx, dy in corners:
            painter.drawLine(QPointF(cx, cy), QPointF(cx + dx * arm, cy))
            painter.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * arm))
            if CONFIG["bracketStyle"] in ("gothic", "chrome", "barbed"):
                self._draw_star_4(painter, cx + dx * 8, cy + dy * 8, 5.5, 1.2, hex_rgba(CONFIG["accentColor"], CONFIG["bracketOpacity"]))

    def _draw_corner_seal(self, painter: QPainter, w: float, h: float):
        box_w = max(210.0, w * 0.14)
        box_h = 62.0
        bx = w - box_w - 18.0
        by = h - box_h - 14.0
        alpha = float(CONFIG["cornerSealOpacity"])
        painter.setPen(QPen(hex_rgba(CONFIG["accentColor"], alpha * 0.35), 1.0))
        painter.setBrush(hex_rgba(CONFIG["tintColor"], min(0.95, alpha * 0.9)))
        painter.drawRect(QRectF(bx, by, box_w, box_h))

        painter.setPen(hex_rgba(CONFIG["accentColor"], alpha))
        title_font = QFont("Georgia", 13, QFont.Weight.DemiBold)
        title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 3.0)
        painter.setFont(title_font)
        painter.drawText(QRectF(bx + 14, by + 10, box_w - 28, 24), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, CONFIG["cornerSealText"])

        if CONFIG["cornerSealSubtext"]:
            sub_font = QFont("Consolas", 8)
            sub_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.6)
            painter.setFont(sub_font)
            painter.setPen(hex_rgba(CONFIG["accentColor"], alpha * 0.55))
            painter.drawText(QRectF(bx + 14, by + 34, box_w - 28, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, CONFIG["cornerSealSubtext"])


def main():
    app = QApplication(sys.argv)
    overlay = NocturneOverlay()
    overlay.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
