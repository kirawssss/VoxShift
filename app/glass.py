"""Habillage de VoxShift : panneaux de verre, fond lumineux et petites animations."""

import ctypes
import sys

import numpy as np
from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import (
    QBrush, QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QCheckBox, QFrame, QWidget

BASE = "#0d0e15"
# accent clair, bouton (début, fin), lueurs du fond (haut gauche, haut droite, bas)
THEMES = (("#9e80ff", "#825cec", "#6440c8", ("#6d45e0", "#23857f", "#3a37a8")),
          ("#47d4d7", "#17808c", "#115a74", ("#127f8c", "#2a55b8", "#0f6a5c")),
          ("#f5b765", "#a75924", "#8a3f2a", ("#a8562a", "#7a3a6c", "#7d5a1c")))
theme = 0


def accent(alpha=255):
    c = QColor(THEMES[theme][0])
    c.setAlpha(alpha)
    return c


def motion():
    """Respecte le réglage Windows « Effets d'animation »."""
    if sys.platform != "win32":
        return True
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


def animate(owner, ms, step, curve=QEasingCurve.OutCubic, done=None):
    a = QVariantAnimation(owner, startValue=0.0, endValue=1.0, duration=ms)
    a.setEasingCurve(curve)
    a.valueChanged.connect(step)
    if done:
        a.finished.connect(done)
    a.start()
    return a


def tint_titlebar(window):
    """Barre de titre Windows de la même couleur que l'application."""
    if QApplication.platformName() != "windows":
        return
    c = QColor(BASE)
    for key, value in ((20, 1), (35, c.red() | c.green() << 8 | c.blue() << 16)):
        v = ctypes.c_int(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(window.winId())), key, ctypes.byref(v), 4)


def backdrop(size, ratio):
    """Fond calculé une seule fois par taille : il ne coûte rien pendant que la voix tourne."""
    pm = QPixmap(size * ratio)
    pm.setDevicePixelRatio(ratio)
    pm.fill(QColor(BASE))
    p = QPainter(pm)
    w, h = size.width(), size.height()
    r = max(w, h)
    for color, x, y, radius, alpha in zip(THEMES[theme][3], (0.04, 1.0, 0.45), (-0.05, 0.05, 1.2),
                                          (0.62, 0.55, 0.6), (120, 85, 95)):
        g = QRadialGradient(w * x, h * y, r * radius)
        c = QColor(color)
        for at, k in ((0, 1), (0.35, 0.55), (0.7, 0.14), (1, 0)):
            c.setAlpha(round(alpha * k))
            g.setColorAt(at, c)
        p.fillRect(0, 0, w, h, g)
    grain = np.zeros((160, 160, 4), np.uint8)          # évite les bandes visibles dans les dégradés sombres
    noise = np.random.default_rng(7)
    grain[..., :3] = noise.integers(0, 2, (160, 160, 1), np.uint8) * 3
    grain[..., 3] = 3
    p.drawTiledPixmap(0, 0, w, h, QPixmap.fromImage(
        QImage(grain.tobytes(), 160, 160, 640, QImage.Format_RGBA8888_Premultiplied)))
    p.end()
    return pm


def pane(p, box, radius, strength=1.0):
    """Surface de verre : reflet en haut à gauche, bord lumineux qui s'efface."""
    box = QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5)
    fill = QLinearGradient(box.topLeft(), box.bottomRight())
    for at, a in ((0, 25), (0.45, 11), (1, 17)):
        fill.setColorAt(at, QColor(255, 255, 255, round(a * strength)))
    edge = QLinearGradient(box.topLeft(), box.bottomRight())
    for at, a in ((0, 88), (0.28, 26), (0.6, 14)):
        edge.setColorAt(at, QColor(255, 255, 255, a))
    edge.setColorAt(1, accent(80))
    p.setBrush(fill)
    p.setPen(QPen(QBrush(edge), 1))
    p.drawRoundedRect(box, radius, radius)


class Glass(QFrame):
    radius = 20

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pane(p, self.rect(), self.radius)
        p.end()


class Rail(Glass):
    """Menu : la pastille glisse jusqu'à la page choisie."""
    radius = 22

    def __init__(self):
        super().__init__()
        self.current, self.origin, self.t, self.anim = None, None, 1.0, None

    def pill(self):
        end = QRectF(self.current.geometry())
        if self.t == 1 or self.origin is None:
            return end
        a, t = self.origin, self.t
        return QRectF(end.x(), a.y() + (end.y() - a.y()) * t, end.width(), a.height() + (end.height() - a.height()) * t)

    def select(self, button):
        if button is self.current:
            return
        self.origin = self.pill() if self.current is not None else None
        self.current = button
        if self.anim:
            self.anim.stop()
        if self.origin is None or not self.isVisible() or not motion():
            self.t = 1.0
            self.update()
            return
        curve = QEasingCurve(QEasingCurve.OutBack)
        curve.setOvershoot(1.1)
        self.t = 0.0
        self.anim = animate(self, 360, self.step, curve)

    def step(self, t):
        self.t = t
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.current is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = self.pill().adjusted(0.5, 0.5, -0.5, -0.5)
        _, a, b, _ = THEMES[theme]
        g = QLinearGradient(box.topLeft(), box.topRight())
        for at, col, alpha in ((0, a, 215), (1, b, 105)):
            c = QColor(col)
            c.setAlpha(alpha)
            g.setColorAt(at, c)
        rim = QLinearGradient(box.topLeft(), box.bottomLeft())
        rim.setColorAt(0, QColor(255, 255, 255, 105))
        rim.setColorAt(1, QColor(255, 255, 255, 18))
        p.setBrush(g)
        p.setPen(QPen(QBrush(rim), 1))
        p.drawRoundedRect(box, 14, 14)
        p.end()


class Switch(QCheckBox):
    """Case à cocher dessinée comme un interrupteur."""

    def __init__(self, *args):
        super().__init__(*args)
        self.t, self.anim = float(self.isChecked()), None
        self.setCursor(Qt.PointingHandCursor)
        self.toggled.connect(self.slide)

    def slide(self, on):
        if self.anim:
            self.anim.stop()
        if not self.isVisible() or not motion():
            self.t = float(on)
            self.update()
            return
        start = self.t
        self.anim = animate(self, 150, lambda k: self.move_to(start + (float(on) - start) * k))

    def move_to(self, t):
        self.t = t
        self.update()

    def sizeHint(self):
        m = self.fontMetrics()
        return QSize(48 + m.horizontalAdvance(self.text()) + 4, max(26, m.height() + 6))

    minimumSizeHint = sizeHint

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setOpacity(1 if self.isEnabled() else 0.45)
        y = (self.height() - 20) / 2
        track = QRectF(1.5, y, 36, 20)
        c = QColor(THEMES[theme][1])
        p.setBrush(QColor(255, 255, 255, 26))
        p.setPen(QPen(accent() if self.hasFocus() else QColor(255, 255, 255, 60), 1.4 if self.hasFocus() else 1))
        p.drawRoundedRect(track, 10, 10)
        if self.t > 0:
            c.setAlphaF(self.t)
            p.setBrush(c)
            p.drawRoundedRect(track, 10, 10)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        p.drawEllipse(QPointF(11.5 + 16 * self.t, y + 10), 7, 7)
        p.setPen(QColor("#e7e7f0"))
        p.setFont(self.font())
        p.drawText(self.rect().adjusted(48, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        p.end()


class PageFade(QWidget):
    """L'ancienne page s'efface au-dessus de la nouvelle."""

    def __init__(self, stack):
        super().__init__(stack)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.shot, self.t, self.anim = None, 0.0, None
        self.hide()

    def start(self, change):
        stack = self.parentWidget()
        if self.anim:
            self.anim.stop()
        self.hide()
        if not stack.isVisible() or not motion():
            change()
            return
        self.shot = stack.currentWidget().grab()
        change()
        self.t = 0.0
        self.setGeometry(stack.rect())
        self.raise_()
        self.show()
        self.anim = animate(self, 170, self.step, done=self.finish)

    def step(self, t):
        self.t = t
        self.update()

    def finish(self):
        self.hide()
        self.shot = None

    def paintEvent(self, e):
        if self.shot is None:
            return
        p = QPainter(self)
        p.setOpacity((1 - self.t) ** 2)
        p.drawPixmap(0, round(-10 * self.t), self.shot)
        p.end()


class Root(QWidget):
    """Fenêtre au fond lumineux."""
    _backdrop = None

    def paintEvent(self, e):
        key = (self.size(), self.devicePixelRatioF(), theme)
        if self._backdrop is None or self._backdrop[0] != key:
            self._backdrop = key, backdrop(self.size(), self.devicePixelRatioF())
        p = QPainter(self)
        p.setClipRegion(e.region())
        p.drawPixmap(0, 0, self._backdrop[1])
        p.end()

    def showEvent(self, e):
        super().showEvent(e)
        tint_titlebar(self)
