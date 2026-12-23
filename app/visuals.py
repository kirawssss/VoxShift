"""Composants visuels natifs de VoxShift Studio."""

import math
import time
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QFont, QPixmap, QIcon
from PySide6.QtWidgets import QWidget, QStyledItemDelegate, QStyle, QDialog, QPushButton

COLORS = ("#a58bff", "#37d8c3", "#fb9b72", "#69acff", "#ef8cc7", "#c4dc70", "#ae9cf9")
STYLE = """
QWidget#root {background:#0d0e15;}
QFrame#rail {background:#13151f;border-right:1px solid #252735;}
QFrame#dock {background:#161823;border-top:1px solid #292c3b;}
QFrame[class="card"] {background:#171923;border:1px solid #292c3b;border-radius:16px;}
QLabel#sub {color:#a1a6bd;}
QLabel#heading {font-size:25px;font-weight:700;color:#fafaff;}
QLabel#caption {font-size:11px;font-weight:700;color:#8b91aa;letter-spacing:1px;}
QLabel#brand {font-size:22px;font-weight:800;}
QPushButton#nav {text-align:left;background:transparent;color:#a6abc2;padding:11px 12px;border:0;font-size:14px;font-weight:600;}
QPushButton#nav:hover {background:#222438;color:white;}
QPushButton#nav:checked {background:#312955;color:#d9ceff;}
QPushButton {background:#242737;border:1px solid #34374a;padding:8px 13px;border-radius:9px;font-weight:600;}
QPushButton:hover {background:#323547;border-color:#757396;}
QPushButton:pressed {background:#3a335e;}
QPushButton#start {font-size:15px;background:#825cec;border-radius:11px;padding:12px 20px;}
QPushButton#start:hover {background:#9470fa;}
QPushButton#fx {font-size:13px;padding:10px 12px;}
QPushButton#fx[on="true"] {background:#12352f;border-color:#26524e;color:#73ead0;}
QPushButton#panic:checked {background:#7c2531;border-color:#b8455a;color:white;}
QLabel#quickvalue {color:#73ead0;font-weight:700;}
QPushButton#boost {background:#7654da;font-size:14px;}
QPushButton#boost:hover {background:#916ff8;}
QPushButton:disabled {color:#777a91;background:#1f2130;}
QSpinBox,QLineEdit,QComboBox {background:#1b1e2c;border:1px solid #33374a;padding:7px 10px;selection-background-color:#7353d6;}
QSpinBox:focus,QLineEdit:focus,QComboBox:focus {border:1px solid #a48bff;}
QScrollArea, QScrollArea > QWidget > QWidget {background:transparent;}
QScrollBar:vertical {width:8px;background:transparent;}
QScrollBar::handle:vertical {background:#34374c;border-radius:4px;min-height:28px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QToolTip {color:white;background:#20212f;border:1px solid #595b71;padding:6px;}
QListWidget#voices {background:transparent;outline:0;border:0;}
QCheckBox {spacing:8px;}
QCheckBox::indicator:checked {background:#8965ff;border:3px solid #41346c;width:14px;height:14px;}
QMenu,QDialog {background:#171923;color:white;}
QMenu::item {padding:8px 20px;}
QMenu::item:selected {background:#433879;}
"""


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


def avatar(p, box, index, pic=None):
    c = QColor(COLORS[index % len(COLORS)])
    p.save()
    path = QPainterPath()
    path.addEllipse(box)
    p.setClipPath(path)
    if pic and not pic.isNull():
        size = min(pic.height(), pic.width())
        p.drawPixmap(box, pic, QRectF((pic.width() - size) / 2, (pic.height() - size) / 2, size, size))
    else:
        g = QLinearGradient(box.topLeft(), box.bottomRight())
        g.setColorAt(0, c.lighter(120))
        g.setColorAt(1, c.darker(280))
        p.fillPath(path, g)
        p.setBrush(Qt.NoBrush)
        p.translate(box.center())
        p.rotate((index * 48) % 140 - 65)
        k = box.width() / 48
        p.scale(k, k)
        for j in range(13):
            p.setPen(QPen(QColor(255, 255, 255, 175), 1.2))
            line = QPainterPath()
            line.moveTo(-36, j * 3 - 18)
            line.cubicTo(-6, -45 + j * 4, 2, 38 - j * 2, 36, j * 3 - 18)
            p.drawPath(line)
    p.restore()


class Tile(QStyledItemDelegate):
    def __init__(self, studio):
        super().__init__(studio.w.voice_list)
        self.st = studio

    def sizeHint(self, option, index):
        return self.st.w.voice_list.gridSize()

    def editorEvent(self, event, model, opt, idx):
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            if pos.x() > opt.rect.right() - 55 and pos.y() < opt.rect.top() + 47:
                self.st.context(pos)
                return True
        return super().editorEvent(event, model, opt, idx)

    def paint(self, p, opt, idx):
        w = self.st.w
        if idx.row() >= len(w.models):
            return
        m = w.models[idx.row()]
        box = QRectF(opt.rect).adjusted(3, 4, -7, -6)
        chosen = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor("#2b2449" if chosen else "#202432" if hover else "#191b27"))
        p.setPen(
            QPen(
                QColor(self.st.accent if chosen else "#393e53" if hover else "#292d3e"), 1.6 if chosen else 1
            )
        )
        p.drawRoundedRect(box, 14, 14)
        avatar(p, QRectF(box.x() + 15, box.y() + 14, 50, 50), idx.row(), self.st.pics.get(m.name))
        p.setPen(QColor("#ece9ff" if chosen else "#adb2cb"))
        p.setFont(font(18))
        p.drawText(
            box.adjusted(0, 10, -16, 0),
            Qt.AlignRight | Qt.AlignTop,
            "★" if m.name in self.st.favs else "✓" if chosen else "· · ·",
        )
        p.setFont(font(15, True))
        p.setPen(QColor("#fcfcff"))
        p.drawText(
            box.adjusted(15, 70, -10, 0),
            Qt.AlignLeft | Qt.AlignTop,
            p.fontMetrics().elidedText(m.name, Qt.ElideRight, int(box.width() - 24)),
        )
        p.setPen(QColor("#aaaec4"))
        p.setFont(font(12))
        p.drawText(
            box.adjusted(15, 95, -5, 0),
            Qt.AlignLeft | Qt.AlignTop,
            "RVC   /   Index associé" if m.index else "RVC   /   Sans index",
        )
        p.restore()


class Wave(QWidget):
    def __init__(self, studio):
        super().__init__()
        self.st = studio
        self.setFixedHeight(158)

    def paintEvent(self, e):
        w = self.st.w
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(box, 18, 18)
        p.setClipPath(path)
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0, QColor("#292046"))
        grad.setColorAt(0.55, QColor("#201d39"))
        grad.setColorAt(1, QColor("#102b34"))
        p.fillPath(path, grad)
        width = self.width()
        g = QLinearGradient(0.36 * width, 0, width, 0)
        for k, col in [(0, "#7852e0"), (0.45, "#bca1ff"), (0.9, "#52e4c9")]:
            g.setColorAt(k, QColor(col))
        if w.engine.running:
            self.meters(p, int(width * 0.38), width - 22)
        for j in range(0 if w.engine.running else 25):
            p.setOpacity(0.28 + j * 0.019)
            p.setPen(QPen(g, 1.15))
            line = QPainterPath()
            for i in range(151):
                t = i / 150
                amp = 6 + 46 * math.sin(math.pi * t) ** 2
                y = (
                    80
                    + amp * math.sin(t * 12 + j * 0.115) * (1 - 0.018 * j)
                    + 12 * math.cos(j * 0.17 + 6 * t)
                )
                x = width * (0.32 + 0.7 * t)
                y = 80 + (y - 80) * min(1, t * 9)
                if i:
                    line.lineTo(x, y)
                else:
                    line.moveTo(x, y)
            p.drawPath(line)
        p.setOpacity(1)
        e = w.engine
        if not e.running:
            col, txt = "#cababf", "○   EN VEILLE"
        elif e.panic:
            col, txt = "#ff8a94", "●   TOUT COUPÉ"
        elif e.switching:
            col, txt = "#fbbf24", "●   CHANGEMENT DE VOIX"
        elif sum(time.monotonic() - t < 10 for t in tuple(e.gaps)) >= 2:
            col, txt = "#fbbf24", "●   EN DIRECT   ·   COUPURES DÉTECTÉES"
        elif sum(time.monotonic() - t < 10 for t in tuple(e.late)) >= 2:
            col, txt = "#fbbf24", "●   EN DIRECT   ·   RETARDS DÉTECTÉS"
        else:
            col, txt = "#66eac5", "●   EN DIRECT   ·   STABLE"
        p.setPen(QColor(col))
        p.setFont(font(11, True))
        p.drawText(24, 34, txt)
        p.setPen(QColor("#ffffff"))
        p.setFont(font(29, True))
        m = w.current_model()
        p.drawText(
            23,
            81,
            p.fontMetrics().elidedText(m.name if m else "Ajoute une voix", Qt.ElideRight, int(width * 0.43)),
        )
        p.setFont(font(13))
        p.setPen(QColor("#cec9ea"))
        p.drawText(
            24,
            122,
            f"Hauteur  {w.s_pitch.value():+d}      •      Index  {w.s_index.value() if m and m.index else 0} %",
        )
        p.end()


    def meters(self, p, left, right):
        """Le vrai son : micro en haut, sortie en bas, le plus récent à droite."""
        data = tuple(self.st.w.engine.history)
        step = 4
        start = left + 62
        shown = data[-((right - start) // step):]
        p.setFont(font(11, True))
        for lane, (name, color) in enumerate((("MICRO", "#bca1ff"), ("SORTIE", "#52e4c9"))):
            mid = 47 + lane * 69
            p.setPen(QColor(color))
            p.drawText(left, mid + 4, name)
            for i, pair in enumerate(shown):
                h = max(1, round(min(1.0, float(pair[lane])) ** 0.55 * 27))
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
