"""Composants visuels natifs de VoxShift Studio."""

import math
import time
from pathlib import Path
from PySide6.QtCore import QEvent, QPersistentModelIndex, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QCursor, QRadialGradient, QColor, QLinearGradient, QPainter, QPainterPath, QPen, QFont, QPixmap, QIcon
from PySide6.QtWidgets import QWidget, QStyledItemDelegate, QStyle, QDialog, QPushButton

import glass

COLORS = ("#a58bff", "#37d8c3", "#fb9b72", "#69acff", "#ef8cc7", "#c4dc70", "#ae9cf9")
STYLE = """
* {font-family:'Segoe UI Variable Text','Segoe UI',sans-serif;}
QLabel[class="h"] {font-family:'Segoe UI Variable Display','Segoe UI';font-size:16px;font-weight:600;color:#f6f5ff;letter-spacing:0px;}
QLabel#sub {color:#b0b3c9;}
QLabel#heading {font-family:'Segoe UI Variable Display','Segoe UI';font-size:34px;font-weight:600;color:#ffffff;letter-spacing:-1px;}
QLabel#caption {font-size:12px;font-weight:600;color:#9a9eb8;}
QLabel#brand {font-family:'Segoe UI Variable Display','Segoe UI';font-size:20px;font-weight:600;color:white;}
QLabel#mini {font-size:15px;font-weight:600;color:white;}
QPushButton {background:rgba(255,255,255,7%);border:1px solid rgba(255,255,255,12%);padding:9px 15px;border-radius:13px;font-weight:600;color:#f1f0fa;}
QPushButton:hover {background:rgba(255,255,255,13%);border-color:rgba(255,255,255,24%);}
QPushButton:pressed {background:rgba(255,255,255,5%);}
QPushButton:focus {border-color:#a48bff;}
QPushButton:disabled {color:#8a8da3;background:rgba(255,255,255,4%);border-color:rgba(255,255,255,7%);}
QPushButton#nav {text-align:left;background:transparent;border:1px solid transparent;border-radius:14px;color:#c0c3d6;padding:9px 11px;font-size:14px;}
QPushButton#nav:hover {color:white;background:rgba(255,255,255,5%);}
QPushButton#nav:checked {color:white;background:transparent;}
QPushButton#start,QPushButton#boost {color:white;border:1px solid rgba(255,255,255,25%);
    background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #825cec,stop:1 #6440c8);}
QPushButton#start {font-size:15px;padding:12px 24px;border-radius:15px;}
QPushButton#boost {font-size:13px;padding:9px 16px;}
QPushButton#start:hover,QPushButton#boost:hover {border-color:rgba(255,255,255,60%);}
QPushButton#start:disabled,QPushButton#boost:disabled {color:#8a8da3;background:rgba(255,255,255,4%);border-color:rgba(255,255,255,7%);}
QPushButton#fx {font-size:13px;padding:11px 14px;}
QPushButton#fx[on="true"] {background:rgba(55,216,176,17%);border-color:rgba(115,234,208,40%);color:#8ff0da;}
QPushButton#hear {padding:11px 14px;}
QPushButton#hear:checked {background:rgba(55,216,176,17%);border-color:rgba(115,234,208,40%);color:#8ff0da;}
QPushButton#panic {padding:11px 14px;}
QPushButton#panic:checked {background:#8c2a38;border-color:#d2566c;color:white;}
QPushButton#snd {background:rgba(255,255,255,6%);border:1px solid rgba(255,255,255,11%);border-radius:16px;}
QPushButton#snd:hover {background:rgba(255,255,255,12%);border-color:#a48bff;}
QLabel#quickvalue {color:#73ead0;font-weight:600;}
QSpinBox,QLineEdit,QComboBox {background:rgba(0,0,0,26%);border:1px solid rgba(255,255,255,12%);border-radius:12px;padding:8px 12px;selection-background-color:#825cec;}
QSpinBox:hover,QLineEdit:hover,QComboBox:hover {border-color:rgba(255,255,255,24%);}
QSpinBox:focus,QLineEdit:focus,QComboBox:focus {border:1px solid #a48bff;}
QComboBox QAbstractItemView {background:#1a1b28;border:1px solid #3a3c50;selection-background-color:#825cec;outline:0;padding:4px;}
QSpinBox {padding:8px 26px 8px 10px;}
QSpinBox::up-button,QSpinBox::down-button {subcontrol-origin:border;width:24px;border:0;background:transparent;}
QSpinBox::up-button {subcontrol-position:top right;margin-top:4px;}
QSpinBox::down-button {subcontrol-position:bottom right;margin-bottom:4px;}
QSpinBox::up-arrow {image:url(@ASSETS/chevron_up.png);width:10px;height:10px;}
QSpinBox::down-arrow {image:url(@ASSETS/chevron.png);width:10px;height:10px;}
QSlider {min-height:22px;}
QComboBox::drop-down {border:0;width:28px;background:transparent;}
QComboBox::down-arrow {image:url(@ASSETS/chevron.png);width:12px;height:12px;}
QSlider::groove:horizontal {background:rgba(255,255,255,13%);}
QProgressBar {background:rgba(0,0,0,30%);border:1px solid rgba(255,255,255,10%);}
QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;}
QScrollBar:vertical {width:10px;background:transparent;}
QScrollBar::handle:vertical {background:rgba(255,255,255,18%);border-radius:3px;min-height:32px;margin:0 2px;}
QScrollBar::handle:vertical:hover {background:rgba(255,255,255,34%);}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent;}
QToolTip {color:white;background:#20212f;border:1px solid #595b71;padding:6px;}
QListWidget {outline:0;}
QListWidget::item {background:rgba(255,255,255,6%);border:1px solid rgba(255,255,255,10%);}
QListWidget#voices {background:transparent;border:0;}
QDialog {background:#171923;color:white;}
QMenu {background:#1a1b28;color:white;border:1px solid #3a3c50;padding:5px;}
QMenu::item {padding:8px 20px;border-radius:8px;}
QMenu::item:selected {background:#825cec;}
"""


STYLE = STYLE.replace("@ASSETS", (Path(__file__).resolve().parent.parent / "assets").as_posix())


def font(size, bold=False):
    f = QFont("Segoe UI")
    f.setPixelSize(size)
    f.setWeight(QFont.Bold if bold else QFont.Normal)
    return f


def logo():
    pm = QPixmap(38, 38)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    for i, h in enumerate([8, 20, 31, 16, 24, 10]):
        p.setPen(QPen(QColor("#ad92ff" if i < 3 else "#55dfc7"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(4 + i * 6, 19 - h // 2, 4 + i * 6, 19 + h // 2)
    p.end()
    return pm


def icon(symbol):
    pix = QPixmap(24, 24)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setPen(QColor("#c5bbe9"))
    f = font(17)
    f.setFamily("Segoe MDL2 Assets")
    p.setFont(f)
    p.drawText(pix.rect(), Qt.AlignCenter, chr(symbol))
    p.end()
    return QIcon(pix)


def waves(p, box, index):
    """Illustration d'une voix sans image, différente pour chacune."""
    c = QColor(COLORS[index % len(COLORS)])
    g = QLinearGradient(box.topLeft(), box.bottomRight())
    g.setColorAt(0, c.darker(125))
    g.setColorAt(1, c.darker(330))
    p.fillRect(box, g)
    p.save()
    p.setBrush(Qt.NoBrush)
    p.translate(box.center())
    p.rotate((index * 48) % 70 - 35)
    k = box.width() / 62
    p.scale(k, k)
    for j in range(17):
        p.setPen(QPen(QColor(255, 255, 255, 40 + j * 5), 0.55))
        line = QPainterPath()
        line.moveTo(-46, j * 3 - 24)
        line.cubicTo(-8, -52 + j * 4, 4, 44 - j * 2, 46, j * 3 - 24)
        p.drawPath(line)
    p.restore()


class Tile(QStyledItemDelegate):
    """Carte d'une voix : l'image remplit la carte, le bord s'éclaire sous la souris."""

    def __init__(self, studio):
        super().__init__(studio.w.voice_list)
        self.st = studio
        self.cache = {}
        self.under = None
        studio.w.voice_list.viewport().installEventFilter(self)

    def sizeHint(self, option, index):
        return self.st.w.voice_list.gridSize()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.MouseMove, QEvent.Leave):
            v = self.st.w.voice_list
            now = v.indexAt(event.position().toPoint()) if event.type() == QEvent.MouseMove else None
            for idx in (self.under, now):
                if idx is not None and idx.isValid():
                    v.viewport().update(v.visualRect(v.model().index(idx.row(), 0)))
            self.under = QPersistentModelIndex(now) if now is not None and now.isValid() else None
        return False

    def editorEvent(self, event, model, opt, idx):
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if pos.x() > opt.rect.right() - 55 and pos.y() < opt.rect.top() + 47:
                self.st.context(pos)
                return True
        return super().editorEvent(event, model, opt, idx)

    def art(self, size, row, name, ratio):
        """Dessinée une fois par taille, puis gardée."""
        pic = self.st.pics.get(name)
        key = (name, row, size.width(), size.height(), ratio, pic.cacheKey() if pic else 0)
        old = self.cache.get(name)
        if old and old[0] == key:
            return old[1]
        pm = QPixmap(size * ratio)
        pm.setDevicePixelRatio(ratio)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        box = QRectF(0, 0, size.width(), size.height())
        clip = QPainterPath()
        clip.addRoundedRect(box, 18, 18)
        p.setClipPath(clip)
        if pic and not pic.isNull():
            k = max(box.width() / pic.width(), box.height() / pic.height())
            sw, sh = box.width() / k, box.height() / k
            p.drawPixmap(box, pic, QRectF((pic.width() - sw) / 2, (pic.height() - sh) * 0.3, sw, sh))
        else:
            waves(p, box, row)
        shade = QLinearGradient(0, box.height() * 0.3, 0, box.height())
        shade.setColorAt(0, QColor(13, 14, 21, 0))
        shade.setColorAt(1, QColor(13, 14, 21, 232))
        p.fillRect(box, shade)
        p.end()
        self.cache[name] = key, pm
        return pm

    def paint(self, p, opt, idx):
        w = self.st.w
        if idx.row() >= len(w.models):
            return
        m = w.models[idx.row()]
        box = QRectF(opt.rect).adjusted(4, 4, -8, -8)
        chosen = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.drawPixmap(box.topLeft(), self.art(box.size().toSize(), idx.row(), m.name, p.device().devicePixelRatioF()))
        p.setBrush(Qt.NoBrush)
        edge = box.adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.drawRoundedRect(edge, 18, 18)
        if hover:
            at = w.voice_list.viewport().mapFromGlobal(QCursor.pos())
            g = QRadialGradient(at, 170)
            g.setColorAt(0, QColor(255, 255, 255, 225))
            g.setColorAt(1, QColor(255, 255, 255, 25))
            p.setPen(QPen(QBrush(g), 1.2))
            p.drawRoundedRect(edge, 18, 18)
        if chosen:
            p.setPen(QPen(glass.accent(70), 6))
            p.drawRoundedRect(box.adjusted(-0.5, -0.5, 0.5, 0.5), 19, 19)
            p.setPen(QPen(glass.accent(), 2))
            p.drawRoundedRect(box.adjusted(1, 1, -1, -1), 17, 17)
        # pastille en haut à droite : favori, ou menu de la voix
        star = m.name in self.st.favs
        if star or hover or chosen:
            dot = QRectF(box.right() - 39, box.y() + 9, 30, 30)
            p.setPen(QPen(QColor(255, 255, 255, 48), 1))
            p.setBrush(QColor(13, 14, 21, 150))
            p.drawRoundedRect(dot, 10, 10)
            p.setPen(QColor("#ffd479" if star else "#ffffff"))
            p.setFont(font(15))
            p.drawText(dot, Qt.AlignCenter, "★" if star else "⋯")
        p.setFont(font(15, True))
        p.setPen(QColor("#ffffff"))
        p.drawText(box.adjusted(14, 0, -12, -28), Qt.AlignLeft | Qt.AlignBottom,
                   p.fontMetrics().elidedText(m.name, Qt.ElideRight, int(box.width() - 28)))
        p.setPen(QColor("#ffffff" if chosen else "#c6c9da"))
        p.setFont(font(12))
        p.drawText(box.adjusted(14, 0, -5, -11), Qt.AlignLeft | Qt.AlignBottom,
                   ("Voix choisie" if chosen else "Avec index" if m.index else "Sans index"))
        p.restore()


class Wave(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.st = studio
        self.setFixedHeight(158)
        self.phase = 0.0
        self.beat = QTimer(self, interval=40, timeout=self.flow)
        self.beat.start()

    def flow(self):
        """Ondule seulement à l'accueil, fenêtre au premier plan et voix arrêtée : rien pendant une partie."""
        if self.isVisible() and self.isActiveWindow() and not self.st.w.engine.running and self.moving:
            self.phase += 0.022
            self.update()

    def showEvent(self, e):
        self.moving = glass.motion()
        super().showEvent(e)

    def paintEvent(self, e):
        w = self.st.w
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect())
        mid = self.height() / 2
        glass.pane(p, box, 22, 1.25)
        path = QPainterPath()
        path.addRoundedRect(box.adjusted(1, 1, -1, -1), 21, 21)
        p.setClipPath(path)
        p.setBrush(Qt.NoBrush)
        width = self.width()
        g = QLinearGradient(0.36 * width, 0, width, 0)
        for k, col in [(0, glass.THEMES[glass.theme][1]), (0.45, glass.THEMES[glass.theme][0]), (0.9, "#52e4c9")]:
            g.setColorAt(k, QColor(col))
        if w.engine.running:
            self.meters(p, int(width * 0.38), width - 22)
        for j in range(0 if w.engine.running else 16):
            p.setOpacity(0.3 + j * 0.03)
            p.setPen(QPen(g, 1.15))
            line = QPainterPath()
            for i in range(61):
                t = i / 60
                amp = 6 + 46 * math.sin(math.pi * t) ** 2
                y = (
                    amp * math.sin(t * 12 + j * 0.18 - self.phase * 2) * (1 - 0.028 * j)
                    + 12 * math.cos(j * 0.27 + 6 * t + self.phase)
                )
                x = width * (0.32 + 0.7 * t)
                y = mid + y * min(1, t * 9) * mid / 80
                if i:
                    line.lineTo(x, y)
                else:
                    line.moveTo(x, y)
            p.drawPath(line)
        p.setOpacity(1)
        e = w.engine
        if not e.running:
            col, txt = "#cababf", "○   En veille"
        elif e.panic:
            col, txt = "#ff8a94", "●   Tout coupé"
        elif e.switching:
            col, txt = "#fbbf24", "●   Changement de voix"
        elif sum(time.monotonic() - t < 10 for t in tuple(e.gaps)) >= 2:
            col, txt = "#fbbf24", "●   En direct   ·   coupures détectées"
        elif sum(time.monotonic() - t < 10 for t in tuple(e.late)) >= 2:
            col, txt = "#fbbf24", "●   En direct   ·   retards détectés"
        else:
            col, txt = "#66eac5", "●   En direct   ·   stable"
        p.setPen(QColor(col))
        p.setFont(font(13, True))
        p.drawText(24, int(mid) - 40, txt)
        p.setPen(QColor("#ffffff"))
        p.setFont(font(29, True))
        m = w.current_model()
        p.drawText(
            23,
            int(mid) + 5,
            p.fontMetrics().elidedText(m.name if m else "Ajoute une voix", Qt.ElideRight, int(width * 0.43)),
        )
        p.setFont(font(13))
        p.setPen(QColor("#cec9ea"))
        p.drawText(
            24,
            int(mid) + 40,
            f"Hauteur  {w.s_pitch.value():+d}      •      Index  {w.s_index.value() if m and m.index else 0} %",
        )
        p.end()


    def meters(self, p, left, right):
        """Le vrai son : micro en haut, sortie en bas, le plus récent à droite."""
        data = tuple(self.st.w.engine.history)
        step = 4
        start = left + 62
        shown = data[-((right - start) // step):]
        p.setFont(font(13, True))
        for lane, (name, color) in enumerate((("Micro", "#bca1ff"), ("Sortie", "#52e4c9"))):
            mid = round(self.height() * (0.29 + lane * 0.43))
            p.setPen(QColor(color))
            p.drawText(left, mid + 4, name)
            for i, pair in enumerate(shown):
                h = max(1, round(min(1.0, float(pair[lane])) ** 0.55 * self.height() * 0.17))
                x = right - (len(shown) - i) * step
                p.fillRect(x, mid - h, step - 1, 2 * h, QColor(color))


class Wheel(QDialog):
    def __init__(self, w):
        super().__init__(w, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(460, 460)
        self.page = 0
        self.w = w
        self.buttons = []
        self.draw_buttons()

    def draw_buttons(self):
        for b in self.buttons:
            b.deleteLater()
        self.buttons = []
        items = self.w.models[self.page * 8 : self.page * 8 + 8]
        for j, m in enumerate(items):
            a = 2 * math.pi * j / len(items) - math.pi / 2
            b = QPushButton(m.name[:12], self)
            b.setGeometry(round(174 + 155 * math.cos(a)), round(207 + 155 * math.sin(a)), 112, 46)
            b.clicked.connect(
                lambda _, r=self.page * 8 + j: (self.w.voice_list.setCurrentRow(r), self.accept())
            )
            b.show()
            self.buttons.append(b)
        if len(self.w.models) > 8:
            b = QPushButton("Suite", self)
            b.setGeometry(184, 210, 92, 40)
            b.clicked.connect(self.next_page)
            self.buttons.append(b)
            b.show()

    def next_page(self):
        self.page = (self.page + 1) % math.ceil(len(self.w.models) / 8)
        self.draw_buttons()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(18, 18, 35, 244))
        p.setPen(QPen(QColor("#7762c5"), 2))
        p.drawEllipse(4, 4, 452, 452)
        p.drawPixmap(211, 155, logo())
        p.end()
