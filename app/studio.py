"""Navigation, bibliothèque et outils de VoxShift Studio."""

import json
import shutil
import sys
import time
from pathlib import Path
from collections import deque

from PySide6.QtCore import Qt, QTimer, QSize
from PySide6.QtWidgets import (
    QSlider,
    QApplication,
    QWidget,
    QLabel,
    QLineEdit,
    QComboBox,
    QSpinBox,
    QVBoxLayout,
    QHBoxLayout,
    QStackedWidget,
    QPushButton,
    QScrollArea,
    QListView,
    QFileDialog,
    QInputDialog,
    QMenu,
    QSystemTrayIcon,
    QListWidget,
)
from PySide6.QtGui import QIcon, QPixmap, QPainter, QPen, QColor
import numpy as np
import sounddevice as sd
import soundfile as sf

import engine as eng
import glass
from glass import Glass, PageFade, Rail, Switch
from visuals import Tile, Wave, Wheel, logo, icon
from voice_creator import clean_name, RECORDINGS_DIR, CHECKPOINTS_DIR
from version import VERSION
from audio_import import NATIVE
import studio_audio as audio


def button(text, fn, name=None):
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.clicked.connect(lambda _: fn())
    b.setCursor(Qt.PointingHandCursor)
    return b


def check(text, default=False):
    b = Switch(text)
    b.setChecked(bool(default))
    return b


def column():
    w = QWidget()
    l = QVBoxLayout(w)
    l.setContentsMargins(0, 0, 0, 0)
    l.setSpacing(14)
    return w, l


def row(*items):
    layout = QHBoxLayout()
    layout.setSpacing(9)
    for it in items:
        if it is None:
            layout.addStretch()
        elif isinstance(it, str):
            layout.addWidget(QLabel(it))
        else:
            layout.addWidget(it)
    return layout


def label(text, name):
    w = QLabel(text)
    w.setObjectName(name)
    return w


ABOUT = (
    "Choisis la voix que les autres entendront.",
    "Ton micro, ta sortie et les réglages de la voix.",
    "Lance des sons pendant que tu parles.",
    "Protège ta vraie voix et associe une voix à chaque jeu.",
    "Crée une voix à partir d’enregistrements ou de fichiers.",
    "Convertis, sépare et mélange des fichiers audio.",
    "Trouve le meilleur équilibre entre délai et stabilité.",
    "Change de voix depuis ton téléphone.",
)


class History(QWidget):
    values = []

    def paintEvent(self, e):
        if not self.values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        lo, hi = min(self.values), max(self.values)
        pts = [
            (
                int(10 + (self.width() - 20) * i / max(1, len(self.values) - 1)),
                int(12 + (self.height() - 24) * (hi - v) / max(0.001, hi - lo)),
            )
            for i, v in enumerate(self.values)
        ]
        p.setPen(QPen(QColor("#a688ff"), 2))
        for a, b in zip(pts, pts[1:]):
            p.drawLine(*a, *b)
        p.setPen(QPen(QColor("#58e3c2"), 7, Qt.SolidLine, Qt.RoundCap))
        for x, y in pts:
            p.drawPoint(x, y)
        p.end()


class Studio:
    def __init__(self, w):
        self.w = w
        self.cfg = w.cfg.setdefault("studio", {})
        self.accent = "#9e80ff"
        self.favs = self.cfg.get("favorites", [])
        self.pics = {}
        self.jobs = []
        self.base_block = None
        self.remote = None
        self.snapshot = ("", [])
        self.last_switch = 0
        self.last_profile = None
        self.loads = deque(maxlen=50)
        self.test_type = None
        self.sample = None
        self.curve_key = None
        self.base_css = QApplication.instance().styleSheet()
        self.pages = []
        self.nav = []

    def build(self, audio_page, sounds, perf, controls):
        w = self.w
        main = QHBoxLayout(w)
        main.setContentsMargins(12, 12, 0, 12)
        main.setSpacing(0)
        rail = self.rail = Rail()
        rail.setFixedWidth(214)
        main.addWidget(rail)
        side = QVBoxLayout(rail)
        side.setContentsMargins(12, 16, 12, 12)
        side.setSpacing(3)
        symbol = QLabel()
        symbol.setPixmap(logo())
        symbol.setContentsMargins(6, 0, 0, 0)
        side.addLayout(row(symbol, label("VoxShift", "brand"), None))
        center, col = column()
        col.setContentsMargins(24, 8, 24, 0)
        main.addWidget(center, 1)
        self.heading = label("Mes voix", "heading")
        self.theme = QComboBox()
        self.theme.addItems(["Iris", "Océan", "Ambre"])
        self.theme.currentIndexChanged.connect(self.theme_changed)
        self.about = label("", "sub")
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(self.heading)
        titles.addWidget(self.about)
        head = row(None, w.upd_btn, self.theme, button("Réduire", self.minimize))
        head.insertLayout(0, titles)
        col.addLayout(head)
        self.stack = QStackedWidget()
        self.fade = PageFade(self.stack)
        col.addWidget(self.stack, 1)
        self.hold = check("Maintenir pour transformer", self.cfg.get("hold", False))
        self.key = QLineEdit(self.cfg.get("key", "f6"))
        self.key.setMaximumWidth(110)
        self.key.editingFinished.connect(w.register_hotkeys)
        self.panic_key = QLineEdit(self.cfg.get("panic_key", "ctrl+alt+m"))
        self.panic_key.setMaximumWidth(130)
        self.panic_key.editingFinished.connect(w.register_hotkeys)
        home = self.library()
        tools = self.tools()
        gaming = self.gaming(controls)
        timeline = self.training_page()
        mobile = self.mobile_page()
        self.routing = w.sub("")
        perf.layout().insertWidget(0, self.routing)
        self.diag = w.sub("")
        perf.layout().insertWidget(0, self.diag)
        self.pitch = QSpinBox()
        self.pitch.setRange(-12, 12)
        self.pitch.setValue(self.cfg.get("sound_pitch", 0))
        self.echo = check("Écho court", self.cfg.get("echo", False))
        sounds.layout().insertLayout(
            0,
            row(
                "Hauteur des sons", self.pitch, self.echo, None, button("Importer un son", self.import_sound)
            ),
        )
        self.pitch.valueChanged.connect(self.sound_settings)
        self.echo.toggled.connect(self.sound_settings)
        self.sound_settings()
        for i, (name, code, page) in enumerate(
            [
                ("Mes voix", 0xE8A9, home),
                ("Micro et voix", 0xE720, audio_page),
                ("Soundboard", 0xE995, sounds),
                ("Mode jeu", 0xE7FC, gaming),
                ("Entraînement", 0xE945, timeline),
                ("Atelier audio", 0xE8D6, tools),
                ("Performances", 0xE9D9, perf),
                ("Télécommande", 0xE8EA, mobile),
            ]
        ):
            if i in (0, 4, 6):
                side.addSpacing(9)
                side.addWidget(label("   " + {0: "Studio", 4: "Création", 6: "Système"}[i], "caption"))
            b = button("  " + name, lambda i=i: self.goto(i), "nav")
            b.setIcon(icon(code))
            b.setIconSize(QSize(21, 21))
            b.setCheckable(True)
            side.addWidget(b)
            self.pages.append(name)
            self.nav.append(b)
            if i not in (0, 2):
                scroll = QScrollArea()
                scroll.setWidgetResizable(True)
                scroll.setWidget(page)
                self.stack.addWidget(scroll)
            else:
                self.stack.addWidget(page)
        side.addStretch()
        self.now = Glass()
        self.now.radius = 16
        now = QVBoxLayout(self.now)
        now.setContentsMargins(14, 10, 14, 11)
        now.setSpacing(1)
        self.mini = label("Aucune voix", "mini")
        now.addWidget(label("Voix choisie", "caption"))
        now.addWidget(self.mini)
        now.addLayout(row(w.lat_lbl, None, w.lat_big))
        self.now.setToolTip(f"{eng.gpu_name()}  ·  VoxShift {VERSION}")
        side.addWidget(self.now)
        self.goto(0)
        w.status.setMaximumHeight(35)
        col.addWidget(w.status)
        dock = Glass()
        bottom = QHBoxLayout(dock)
        bottom.setContentsMargins(12, 11, 12, 11)
        bottom.setSpacing(9)
        bottom.addWidget(w.fx_btn)
        self.panic_btn = QPushButton("Couper tout")
        self.panic_btn.setObjectName("panic")
        self.panic_btn.setCheckable(True)
        self.panic_btn.setToolTip("Coupe immédiatement la voix et les sons, même pendant un changement de voix")
        self.panic_btn.toggled.connect(self.panic)
        bottom.addWidget(self.panic_btn)
        self.hear = QPushButton("M'entendre")
        self.hear.setObjectName("hear")
        self.hear.setCheckable(True)
        self.hear.setToolTip("Entendre ta voix transformée dans ton casque. Les autres t'entendent dans les deux cas.")
        self.hear.toggled.connect(w.c_mon.setChecked)
        self.hear.clicked.connect(lambda _: w.save_cfg())
        w.c_mon.toggled.connect(self.hearing)
        self.hearing(w.c_mon.isChecked())
        bottom.addWidget(self.hear)
        bottom.addWidget(w.test_btn)
        bottom.addStretch()
        bottom.addWidget(w.start_btn)
        col.addWidget(dock)
        self.tray = QSystemTrayIcon(QIcon(str(eng.ROOT / "assets/voxshift.ico")), w)
        self.menu = QMenu(w)
        self.menu.addAction("Afficher VoxShift", self.restore)
        self.menu.addAction("Quitter", w.close)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda reason: self.restore() if reason == QSystemTrayIcon.Trigger else None
        )

    def panic(self, on):
        w = self.w
        w.engine.panic = on
        if on:
            w.engine.stop_sounds()
        self.panic_btn.setText("Réactiver le son" if on else "Couper tout")
        w.status.setText("Voix et sons coupés." if on else "Son réactivé.")
        self.wave.update()
        w.update_overlay()

    def hearing(self, on):
        self.hear.setChecked(on)

    def quick(self, name, source, text):
        """Petit curseur de l'accueil, relié à celui de la page Micro et voix."""
        box, l = column()
        l.setSpacing(4)
        value = label("", "quickvalue")
        l.addLayout(row(label(name, "sub"), None, value))
        s = QSlider(Qt.Horizontal)
        s.setRange(source.minimum(), source.maximum())
        s.setAccessibleName(name)
        s.setMinimumHeight(22)

        def show(v):
            s.setValue(v)
            value.setText(text(v))

        s.valueChanged.connect(source.setValue)
        source.valueChanged.connect(show)
        show(source.value())
        l.addWidget(s)
        return box

    def level(self):
        """Règle le volume de cette voix d'après ce qui vient d'être dit."""
        w = self.w
        if not w.engine.running or not w.engine.effect_on:
            w.status.setText("Démarre la voix, parle quelques secondes, puis clique sur Égaliser.")
            return
        trim = w.engine.master.suggested_trim()
        if trim is None:
            w.status.setText("Parle encore quelques secondes, puis clique sur Égaliser.")
            return
        w.s_vol.setValue(trim)
        w.save_cfg()
        w.status.setText(f"Volume de cette voix réglé à {trim:+d} dB. Fais pareil avec les autres : "
                         "elles auront toutes le même niveau.")

    def goto(self, i):
        self.heading.setText(self.pages[i])
        self.about.setText(ABOUT[i])
        self.rail.select(self.nav[i])
        if i != self.stack.currentIndex():
            self.fade.start(lambda: self.stack.setCurrentIndex(i))
        for k, b in enumerate(self.nav):
            b.setChecked(k == i)

    def ready(self):
        self.theme.setCurrentIndex(self.cfg.get("theme", 0))
        self.safety()
        if self.hold.isChecked():
            self.hold_changed(True)
        self.selected(self.w.current_model())
        self.refresh()
        self.history()
        self.timer = QTimer(self.w, interval=110, timeout=self.tick)
        self.timer.start()
        self.slow = QTimer(self.w, interval=2000, timeout=self.poll)
        self.slow.start()
        if not getattr(sys.modules["__main__"], "SELFTEST", False) and self.cfg.get("tray", False):
            QTimer.singleShot(500, self.minimize)

    def library(self):
        w = self.w
        page, l = column()
        self.wave = Wave(self)
        l.addWidget(self.wave)
        quick = QHBoxLayout()
        quick.setSpacing(22)
        for args in (
            ("Hauteur", w.s_pitch, lambda v: f"{v:+d}"),
            ("Formant", w.s_form, lambda v: f"{v / 10:+.1f}"),
            ("Seuil silence", w.s_thr, lambda v: f"{v} dB"),
            ("Volume", w.s_vol, lambda v: f"{v:+d} dB"),
            ("Mon retour", w.s_mon, lambda v: f"{v} %"),
        ):
            quick.addWidget(self.quick(*args), 1)
        quick.itemAt(3).widget().setToolTip("Volume de cette voix pour les autres")
        quick.itemAt(4).widget().setToolTip("Volume de ta voix dans ton casque. Les autres n'entendent aucune différence.")
        eq = button("Égaliser", self.level)
        eq.setToolTip("Parle quelques secondes, puis clique : toutes tes voix auront le même volume")
        quick.addWidget(eq)
        l.addLayout(quick)
        self.find = QLineEdit()
        self.find.setClearButtonEnabled(True)
        self.find.setPlaceholderText("Rechercher une voix…")
        self.find.textChanged.connect(self.filter)
        self.only = check("Favoris")
        self.only.toggled.connect(self.filter)
        self.count = label("", "caption")
        l.addLayout(
            row(
                self.count,
                self.find,
                self.only,
                button("Roue", self.wheel),
                button("Actualiser", w.refresh_models),
                button("+  Importer", self.import_voice, "boost"),
            )
        )
        v = w.voice_list
        v.setViewMode(QListView.IconMode)
        v.setMovement(QListView.Static)
        v.setResizeMode(QListView.Adjust)
        v.setWrapping(True)
        v.setMouseTracking(True)
        v.setGridSize(QSize(210, 146))
        v.setUniformItemSizes(True)
        v.setVerticalScrollMode(QListView.ScrollPerPixel)
        v.setObjectName("voices")
        v.setItemDelegate(Tile(self))
        v.setContextMenuPolicy(Qt.CustomContextMenu)
        v.customContextMenuRequested.connect(self.context)
        v.itemDoubleClicked.connect(lambda _: self.goto(1))
        l.addWidget(v, 1)
        self.empty = w.sub("")
        l.addWidget(self.empty)
        w.voice_info.setMaximumHeight(35)
        l.addLayout(
            row(
                w.voice_info,
                None,
                button("★  Favori", self.favorite),
                button("Avatar", self.avatar),
                button("Dossier", lambda: w.open_dir(eng.MODELS_DIR)),
                button("Calibrer · 15 s", self.calibrate),
            )
        )
        return page

    def tick(self):
        w = self.w
        v = w.voice_list
        low = w.height() < 740
        self.about.setVisible(not low)
        if self.stack.currentIndex() == 0:
            width = v.viewport().width()
            size = QSize(max(155, (width - 12) // max(1, width // 210) - 1), 146)
            self.wave.setFixedHeight(122 if low else 158)
            if v.gridSize() != size:
                v.setGridSize(size)
            if w.engine.running:
                self.wave.update()
        if self.stack.currentIndex() == 6:
            hints = []
            if w.in_cb.currentIndex() < 0 or w.out_cb.currentIndex() < 0:
                hints.append("Micro ou sortie indisponible")
            if "CABLE" in w.in_cb.currentText().upper():
                hints.append("Risque de boucle : sélectionne un micro physique")
            if "CABLE" not in w.out_cb.currentText().upper():
                hints.append("Pour Discord, sélectionne CABLE Input comme sortie")
            if w.c_mon.isChecked() and w.mon_cb.currentText() == w.out_cb.currentText():
                hints.append("Le retour casque utilise la sortie virtuelle")
            if w.c_aec.isChecked() and w.engine.aec_error:
                hints.append(w.engine.aec_error)
            if w.engine.clip_count > 3:
                hints.append("Saturation détectée : réduis le gain")
            if w.engine.drop_count > 3:
                hints.append("Coupures détectées : augmente la taille du bloc")
            self.routing.setText("  /  ".join(hints) or "Routage cohérent · aucune anomalie détectée")
            if not w.engine.running:
                self.diag.setText("Démarre la voix pour mesurer les étapes de conversion.")
        if w.engine.running and self.stack.currentIndex() == 6:
            e = w.engine
            steps = getattr(e.rvc, "timings", None)
            info = (
                ""
                if not steps
                else "  ·  ".join(
                    f"{n} {t:.1f} ms" for n, t in zip(("Contenu", "Index", "Hauteur", "Synthèse"), steps)
                )
            )
            self.diag.setText(
                ("Veille audio" if e.sleeping else info)
                + f"\nDébordements et interruptions {e.drop_count}   ·   Blocs saturés {e.clip_count}   ·   Durées indicatives CPU/GPU"
            )
        self.snapshot = (self.w._cur_voice or "", [p.name for p in w.sounds])

    def selected(self, m):
        title = m.name if m else "Aucune voix"
        self.mini.setText(self.mini.fontMetrics().elidedText(title, Qt.ElideRight, 158))
        self.wave.update()

    def refresh(self):
        w = self.w
        for combo in (self.second, self.profile_voice):
            old = combo.currentText()
            combo.clear()
            combo.addItems([m.name for m in w.models])
            combo.setCurrentText(old)
        self.pics = {}
        for m in w.models:
            pic = eng.ROOT / "avatars" / (m.name + ".png")
            if pic.is_file():
                self.pics[m.name] = QPixmap(str(pic))
        self.filter()

    def filter(self, *_):
        v = self.w.voice_list
        n = 0
        for i, m in enumerate(self.w.models):
            show = self.find.text().lower() in m.name.lower() and (
                not self.only.isChecked() or m.name in self.favs
            )
            v.setRowHidden(i, not show)
            n += int(show)
        self.count.setText(f"{n} voix")
        self.empty.setText(
            ""
            if n
            else "Aucune correspondance."
            if self.w.models
            else "Importe un fichier .pth ou crée ta première voix dans Entraînement."
        )
        self.empty.setVisible(not n)
        v.viewport().update()

    def context(self, pos):
        v = self.w.voice_list
        item = v.itemAt(pos)
        if not item:
            return
        v.setCurrentItem(item)
        menu = QMenu(self.w)
        menu.addAction("Ajouter / retirer des favoris", self.favorite)
        menu.addAction("Personnaliser l’avatar", self.avatar)
        menu.addAction("Réglages", lambda: self.goto(1))
        menu.exec(v.mapToGlobal(pos))

    def favorite(self):
        m = self.w.current_model()
        if not m:
            return
        if m.name in self.favs:
            self.favs.remove(m.name)
        else:
            self.favs.append(m.name)
        self.filter()
        self.w.save_cfg()

    def avatar(self):
        m = self.w.current_model()
        if not m:
            return
        f, _ = QFileDialog.getOpenFileName(self.w, "Avatar", "", "Images (*.png *.jpg *.jpeg *.webp)")
        if not f:
            return
        dest = eng.ROOT / "avatars"
        dest.mkdir(exist_ok=True)
        pix = QPixmap(f)
        if not pix.isNull() and pix.scaled(512, 512, Qt.KeepAspectRatio, Qt.SmoothTransformation).save(
            str(dest / (m.name + ".png"))
        ):
            self.refresh()
        else:
            self.w.status.setText("Image illisible.")

    def wheel(self):
        if not self.w.models or self.w.busy():
            return
        self.popup = Wheel(self.w)
        self.popup.move(
            QApplication.primaryScreen().availableGeometry().center() - self.popup.rect().center()
        )
        self.popup.show()

    def theme_changed(self, i):
        glass.theme = i
        self.accent, start, end, _ = glass.THEMES[i]
        css = self.base_css
        for old, new in (("#825cec", start), ("#8b5cf6", start), ("#6440c8", end), ("#a48bff", self.accent)):
            css = css.replace(old, new)
        QApplication.instance().setStyleSheet(css)
        self.w.update()

    def gaming(self, controls):
        w = self.w
        page, l = column()
        box, g = w.card("Confidentialité et performances")
        self.safe = check("Couper le micro virtuel lorsque l’IA est inactive", self.cfg.get("safe", True))
        self.safe.toggled.connect(self.safety)
        self.hold.toggled.connect(self.hold_changed)
        self.eco = check("Économie pendant les silences", self.cfg.get("eco", True))
        self.guard = check("Protéger les consonnes", self.cfg.get("guard", True))
        self.auto = check("Mode jeu · adapter la taille du bloc à la charge", self.cfg.get("auto", False))
        self.eco.toggled.connect(self.safety)
        self.guard.toggled.connect(self.safety)
        g.addWidget(self.safe)
        g.addLayout(row(self.hold, self.key, None, "Roue   Ctrl + Alt + V"))
        g.addLayout(row("Couper tout (voix et sons)", self.panic_key, None))
        g.addWidget(
            w.sub(
                "Sans verrouillage, ta voix réelle est transmise hors maintien. En cas d’erreur du moteur, la sortie est coupée."
            )
        )
        g.addLayout(row(self.eco, None, self.guard))
        g.addWidget(self.auto)
        g.addWidget(
            w.sub("L’adaptation redémarre brièvement le flux. Taille maximale automatique de 200 ms.")
        )
        self.tray_start = check("Lancer dans la zone de notification", self.cfg.get("tray", False))
        self.opacity = QSpinBox()
        self.opacity.setRange(30, 100)
        self.opacity.setValue(self.cfg.get("opacity", 95))
        self.opacity.setSuffix(" %")
        self.opacity.valueChanged.connect(lambda v: w.overlay.setWindowOpacity(v / 100))
        w.overlay.setWindowOpacity(self.opacity.value() / 100)
        g.addLayout(row(self.tray_start, None, "Opacité de l’overlay", self.opacity))
        l.addWidget(box)
        box, g = w.card("Profils automatiques")
        self.game = QLineEdit()
        self.game.setPlaceholderText("Exécutable du jeu, ex. r5apex.exe")
        self.profile_voice = QComboBox()
        self.profiles = self.cfg.get("profiles", {})
        self.games = QComboBox()
        self.games.addItems(list(self.profiles))
        g.addLayout(row(self.game, self.profile_voice, button("Associer", self.associate)))
        g.addLayout(row(self.games, button("Retirer", self.remove_profile), None))
        g.addWidget(
            w.sub(
                "Active la voix associée quand le jeu passe au premier plan. Le micro ne démarre jamais tout seul."
            )
        )
        l.addWidget(box)
        l.addWidget(controls)
        l.addStretch()
        return page

    def safety(self, *_):
        w = self.w
        w.engine.lock_raw = self.safe.isChecked()
        w.engine.eco = self.eco.isChecked()
        w.engine.protect = self.guard.isChecked()
        w.update_fx_btn()
        w.update_overlay()

    def hold_changed(self, on):
        self.w.engine.set_effect(not on)
        self.w.fx_btn.setEnabled(not on)
        self.w.register_hotkeys()
        self.safety()

    def stats(self, ms, load, lat):
        w = self.w
        self.loads.append(load)
        w.overlay.load = load
        if not self.auto.isChecked() or w.busy() or not w.engine.running or self.test_type:
            return
        if len(self.loads) < 30 or time.monotonic() - self.last_switch < 20:
            return
        p90 = np.percentile(self.loads, 90)
        current = w.s_block.value()
        if self.base_block is None:
            self.base_block = current
        if p90 >= 0.9 and current < 20:
            next_size = min(20, current + 2)
        elif (
            0.1 < p90 < 0.42
            and current > self.base_block
            and not w.engine.sleeping
            and time.monotonic() - self.last_switch > 90
        ):
            next_size = max(self.base_block, current - 2)
        else:
            return
        self.last_switch = time.monotonic()
        self.loads.clear()
        w.start_stop()
        w.s_block.setValue(next_size)
        w.start_stop()

    def associate(self):
        name = Path(self.game.text().strip()).name.lower()
        if not name.endswith(".exe") or not self.profile_voice.currentText():
            self.w.status.setText("Indique un nom de jeu en .exe et sélectionne sa voix.")
            return
        self.profiles[name] = self.profile_voice.currentText()
        self.games.clear()
        self.games.addItems(list(self.profiles))
        self.w.save_cfg()

    def remove_profile(self):
        self.profiles.pop(self.games.currentText(), None)
        self.games.clear()
        self.games.addItems(list(self.profiles))
        self.w.save_cfg()

    def poll(self):
        w = self.w
        if self.stack.currentIndex() == 4:
            self.history()
        if self.remote and time.monotonic() > self.expiry:
            self.stop_remote()
        if self.profiles and not w.busy() and not w.creator.training and not self.test_type:
            import capture

            try:
                import ctypes

                capture.user32.GetForegroundWindow.restype = ctypes.c_void_p
                pid = capture._win_pid(capture.user32.GetForegroundWindow())
                name = Path(capture._exe_path(pid) or "").name.lower()
                if name != self.last_profile:
                    self.last_profile = name
                    for i, m in enumerate(w.models):
                        if m.name == self.profiles.get(name):
                            w.voice_list.setCurrentRow(i)
            except OSError:
                pass

    def tools(self):
        w = self.w
        page, l = column()
        box, g = w.card("Calibration et comparaison")
        g.addWidget(
            w.sub(
                "Démarre la voix, puis parle normalement pendant 15 secondes avec quelques pauses. Ajoute une référence pour ajuster hauteur et formant. Sans référence, seul le seuil de silence change."
            )
        )
        self.ref = None
        self.ref_label = w.sub("Aucune référence")
        g.addLayout(
            row(
                button("Charger une référence", self.choose_ref),
                self.ref_label,
                None,
                button("Calibrer · 15 s", self.calibrate, "boost"),
            )
        )
        self.result = w.sub("Le test A/B conserve uniquement le dernier essai en mémoire.")
        g.addWidget(self.result)
        g.addLayout(
            row(
                button("A   Micro", lambda: self.listen(0)),
                button("B   Transformé", lambda: self.listen(1)),
                button("Effacer la prise", self.forget),
                None,
            )
        )
        l.addWidget(box)
        box, g = w.card("Mixer deux voix")
        self.second = QComboBox()
        self.ratio = QSpinBox()
        self.ratio.setRange(1, 99)
        self.ratio.setValue(50)
        self.ratio.setSuffix(" %")
        g.addWidget(
            w.sub(
                "Fusion expérimentale des poids de la voix active et d’un second modèle compatible. Le pourcentage indique la part du second modèle."
            )
        )
        g.addLayout(
            row(self.second, self.ratio, button("Créer le mix", self.mix), button("Précharger", self.preload))
        )
        l.addWidget(box)
        box, g = w.card("Conversion de fichiers")
        g.addWidget(
            w.sub(
                "Pour nettoyer une prise musicale avant entraînement, isole la voix en WAV puis importe le résultat. HDemucs conserve toutes les voix et fonctionne hors ligne après téléchargement (335 Mo)."
            )
        )
        g.addWidget(button("Isoler les voix de la musique · HDemucs", self.separate))
        self.clean_media = check("Atténuer le bruit de fond")
        self.media_bar = w.sub(
            "Sélectionne une voix, arrête le direct et choisis un fichier. Pour la vidéo, installe FFmpeg. Toute la piste audio sera traitée."
        )
        g.addWidget(self.media_bar)
        g.addLayout(
            row(
                self.clean_media,
                None,
                button("Convertir en WAV", lambda: self.convert(False)),
                button("Exporter une vidéo", lambda: self.convert(True)),
            )
        )
        l.addWidget(box)
        l.addStretch()
        return page

    def choose_ref(self):
        f, _ = QFileDialog.getOpenFileName(
            self.w, "Voix de référence", "", "Audio (*.wav *.mp3 *.ogg *.flac)"
        )
        self.ref = Path(f) if f else None
        self.ref_label.setText(self.ref.name if f else "Aucune référence")

    def calibrate(self):
        w = self.w
        if (
            not w.engine.running
            or self.test_type
            or w.busy()
            or not w.engine.effect_on
            or self.hold.isChecked()
        ):
            w.status.setText("Démarre la voix IA en mode continu avant de calibrer.")
            return
        self.test_type = "cal"
        self.test_voice = w._cur_voice
        w.engine.record_test(15)
        w.test_btn.setEnabled(False)
        w.test_btn.setText("Écoute · 15 s")
        w.status.setText("Parle normalement avec quelques pauses. Le direct reste actif.")

    def reset_test(self):
        self.test_type = None
        self.w.test_btn.setText("Test A/B · 5 s")
        self.w.test_btn.setEnabled(True)

    def finish_test(self, y, sr):
        w = self.w
        if not self.test_type:
            return
        kind = self.test_type
        self.reset_test()
        raw = w.engine.raw_test
        self.sample = (raw, y, sr)
        if kind == "ab":
            self.result.setText("Prise disponible · compare les deux versions sur le casque.")
            self.listen(1)
            return
        if self.test_voice != w._cur_voice or w.busy():
            w.status.setText("Voix modifiée pendant la calibration. Recommence.")
            return
        ref = self.ref
        if not ref:
            folder = RECORDINGS_DIR / self.test_voice
            if folder.exists():
                ref = next((f for f in sorted(folder.iterdir()) if f.suffix.lower() in NATIVE), None)

        def work(_):
            src = audio.profile(raw, sr)
            target = audio.profile(audio.read_sample(ref), 16000) if ref else None
            return src, audio.calibration(src, target)

        def done(pair):
            src, params = pair
            if w._cur_voice != self.test_voice:
                return
            w.s_thr.setValue(params["threshold"])
            if ref:
                w.s_pitch.setValue(params["pitch"])
                w.s_form.setValue(round(params["formant"] * 10))
            text = f"Micro {src['pitch']:.0f} Hz  ·  seuil {params['threshold']} dB"
            text += (
                f"  ·  hauteur {params['pitch']:+d}  ·  formant {params['formant']:+.1f}"
                if ref
                else "  ·  ajoute une référence dans Atelier audio pour régler le timbre"
            )
            w.status.setText(text)
            self.result.setText(text)
            w.save_cfg()
            self.wave.update()

        w.launch(work, done)

    def forget(self):
        self.sample = None
        if self.test_type:
            self.reset_test()
        self.w.engine.cancel_test()
        sd.stop()
        self.result.setText("Prise effacée.")

    def play(self, data, sr):
        w = self.w
        i = w.mon_cb.currentIndex()
        if (
            i < 0
            or w.mon_cb.currentText() == w.out_cb.currentText()
            or "CABLE" in w.mon_cb.currentText().upper()
        ):
            w.status.setText("Choisis un casque séparé du micro virtuel.")
            return
        try:
            dev = w._outs[i][0]
            target = int(sd.query_devices(dev)["default_samplerate"])
            if sr != target:
                from scipy.signal import resample_poly

                data = resample_poly(data, target, sr).astype("float32")
            sd.play(data * 0.85, target, device=dev)
        except Exception as exc:
            w.status.setText(str(exc))

    def listen(self, i):
        if self.sample is not None:
            self.play(self.sample[i], self.sample[2])
        else:
            self.w.status.setText("Lance d’abord le test A/B.")

    def available(self):
        if self.w.busy() or self.w.creator.training or self.w.creator.recording:
            self.w.status.setText("Une opération est déjà en cours.")
            return False
        return True

    def ask_name(self, title, suggest=""):
        name, ok = QInputDialog.getText(self.w, title, "Nom de la nouvelle voix", text=suggest)
        name = clean_name(name)
        if not ok or not name:
            return
        if name.lower() in [m.name.lower() for m in self.w.models] or (eng.MODELS_DIR / name).exists():
            self.w.status.setText("Nom déjà utilisé.")
            return
        return name

    def import_voice(self):
        w = self.w
        if not self.available():
            return
        f, _ = QFileDialog.getOpenFileName(w, "Modèle RVC de confiance", "", "Modèle (*.pth)")
        if not f:
            return
        name = self.ask_name("Importer", Path(f).stem)
        if not name:
            return
        idx, _ = QFileDialog.getOpenFileName(
            w, "Index associé (Annuler pour ignorer)", str(Path(f).parent), "Index (*.index)"
        )

        def copy(_):
            import torch

            d = torch.load(f, map_location="cpu", weights_only=True)
            if not isinstance(d, dict) or not {"config", "weight"} <= d.keys():
                raise ValueError("Format RVC inconnu.")
            target = eng.MODELS_DIR / name
            target.mkdir(parents=True)
            if idx:
                shutil.copy2(idx, target / Path(idx).name)
            shutil.copy2(f, target / (name + ".pth"))
            return name

        w.launch(copy, self.added)

    def added(self, name):
        self.find.clear()
        self.only.setChecked(False)
        self.w.refresh_models()
        self.w.voice_list.setCurrentRow([m.name for m in self.w.models].index(name))
        self.w.status.setText("Voix ajoutée · " + name)

    def import_sound(self):
        files, _ = QFileDialog.getOpenFileNames(self.w, "Sons", "", "Audio (*.mp3 *.wav *.ogg *.flac)")
        try:
            for src in files:
                dest = eng.SOUNDS_DIR / Path(src).name
                if not dest.exists():
                    shutil.copy2(src, dest)
            self.w.refresh_sounds()
        except OSError as e:
            self.w.status.setText(str(e))

    def sound_settings(self, *_):
        self.w.engine.sound_pitch = self.pitch.value()
        self.w.engine.sound_echo = self.echo.isChecked()

    def mix(self):
        w = self.w
        if not self.available() or not w.models:
            return
        a, b = w.current_model(), w.models[self.second.currentIndex()]
        if not a or a == b:
            w.status.setText("Sélectionne deux voix différentes.")
            return
        name = self.ask_name("Mix")
        if not name:
            return
        ratio = self.ratio.value() / 100
        w.launch(lambda _: audio.merge(a.pth, b.pth, ratio, eng.MODELS_DIR / name), self.added)

    def preload(self):
        w = self.w
        if not self.available() or not w.models:
            return
        m = w.models[self.second.currentIndex()]
        preset = w.cfg["presets"].get(m.name, {})
        w.launch(lambda _: w.engine.preload(m, preset), lambda _: w.status.setText(m.name + " en mémoire."))

    def separate(self):
        w = self.w
        if not self.available():
            return
        if w.engine.running:
            w.status.setText("Arrête le direct pour isoler une piste.")
            return
        f, _ = QFileDialog.getOpenFileName(w, "Isoler les voix", "", "Audio (*.wav *.mp3 *.flac *.ogg)")
        if not f:
            return
        target, _ = QFileDialog.getSaveFileName(
            w, "Enregistrer une copie", str(Path(f).with_suffix("")) + "-voix.wav", "WAV (*.wav)"
        )
        if not target:
            return
        w.engine.spare = w.engine.rvc = None
        self.media_bar.setText("Préparation du séparateur…")

        def work(worker):
            from separation import export

            return export(Path(f), Path(target).with_suffix(".wav"), worker.progress.emit)

        w.launch(
            work,
            lambda p: self.media_bar.setText("Voix isolées · " + p),
            lambda _: self.media_bar.setText("Isolation interrompue."),
            lambda k, n, t: self.media_bar.setText(f"{t} · {k / n:.0%}"),
        )

    def convert(self, video):
        w = self.w
        if not self.available():
            return
        if w.engine.running or not w.current_model():
            w.status.setText("Choisis une voix et arrête le direct avant de convertir.")
            return
        f, _ = QFileDialog.getOpenFileName(
            w,
            "Source",
            "",
            "Média (*.mp4 *.mov *.mkv *.webm)"
            if video
            else "Média (*.wav *.flac *.ogg *.mp3 *.mp4 *.mkv *.mov *.m4a)",
        )
        if not f:
            return
        ext = ".mp4" if video else ".wav"
        out, _ = QFileDialog.getSaveFileName(
            w, "Export", str(Path(f).with_suffix("")) + "-VoxShift" + ext, "Export (*" + ext + ")"
        )
        if not out:
            return
        try:
            s = w.gather()
        except Exception as exc:
            w.status.setText(str(exc))
            return
        w.engine.spare = w.engine.rvc = None
        clean = self.clean_media.isChecked()
        self.media_bar.setText("Préparation du fichier…")
        w.launch(
            lambda worker: audio.process_media(
                Path(f), Path(out).with_suffix(ext), s, clean, worker.progress.emit
            ),
            lambda path: self.media_bar.setText("Export terminé · " + path),
            lambda _: self.media_bar.setText("Conversion interrompue."),
            lambda k, n, t: self.media_bar.setText(f"{t} · {k / n:.0%}"),
        )

    def training_page(self):
        w = self.w
        page, l = column()
        c = w.creator
        l.addWidget(c)
        box, g = w.card("Analyse et historique")
        self.score = w.sub("Le score indique la qualité technique des prises, pas la ressemblance du clone.")
        g.addWidget(self.score)
        g.addLayout(
            row(
                button("Analyser les prises", self.audit),
                button("Écouter la validation", self.preview),
                None,
            )
        )
        self.curve = History()
        self.curve.setFixedHeight(86)
        self.curve_label = w.sub("")
        g.addWidget(self.curve)
        g.addWidget(self.curve_label)
        l.addWidget(box)
        box, g = w.card("File d’entraînement")
        self.queue = QListWidget()
        self.queue.setFixedHeight(104)
        g.addWidget(self.queue)
        g.addLayout(
            row(
                button("Ajouter la voix", self.enqueue),
                button("Retirer", self.dequeue),
                button("Lancer la file", self.next_job, "boost"),
                button("Après cette voix, arrêter", self.stop_queue),
            )
        )
        g.addWidget(
            w.sub(
                "La file reste en mémoire pendant cette session. Une erreur ou une pause interrompt la suite."
            )
        )
        l.addWidget(box)
        l.addStretch()
        return page

    def audit(self):
        w = self.w
        if not self.available():
            return
        name = clean_name(w.creator.name.text())
        if not name:
            self.score.setText("Donne un nom à la voix avant l’analyse.")
            return
        self.score.setText("Analyse en cours…")
        w.launch(
            lambda _: audio.audit(RECORDINGS_DIR / name),
            self.score.setText,
            lambda _: self.score.setText("Analyse indisponible."),
        )

    def history(self):
        folder = CHECKPOINTS_DIR / clean_name(self.w.creator.name.text())
        f = folder / "history.jsonl"
        try:
            key = (str(f), f.stat().st_mtime_ns if f.exists() else 0)
            if key == self.curve_key:
                return
            data = [json.loads(line) for line in f.read_text("utf8").splitlines()] if key[1] else []
            data = [d for d in data if d["data"] == data[-1]["data"]]
            self.curve.values = [d["loss"] for d in data]
            self.curve.setVisible(bool(data))
            self.curve.update()
            self.curve_label.setText(
                f"Écart spectral de validation · étape {data[-1]['step']} · meilleur à {data[-1]['best']} · plus bas = mieux"
                if data
                else "Historique disponible à la première validation (12 extraits minimum)."
            )
            self.curve_key = key
        except (ValueError, OSError, KeyError):
            pass

    def preview(self):
        name = clean_name(self.w.creator.name.text())
        p = CHECKPOINTS_DIR / name / "preview.wav"
        try:
            if not name or not p.exists():
                raise ValueError("Aucune préécoute disponible pour cette voix.")
            self.play(*sf.read(p, dtype="float32"))
        except Exception as exc:
            self.w.status.setText(str(exc))

    def enqueue(self):
        c = self.w.creator
        name = clean_name(c.name.text())
        if not c.train_btn.isEnabled() or not name or c.training or not c.consent.isChecked():
            self.w.status.setText("Sélectionne des prises, une qualité et confirme l’accord avant d’ajouter.")
            return
        if any(j[0] == name for j in self.jobs):
            return
        if any(m.name.lower() == name.lower() for m in self.w.models):
            self.w.status.setText("Pour remplacer une voix existante, lance-la individuellement.")
            return
        self.jobs.append(
            (name, c.quality.currentIndex(), c.smart.isChecked(), c.clean.isChecked(), c.cache.isChecked())
        )
        self.queue.addItem(name + "    /    " + c.quality.currentText())

    def dequeue(self):
        i = self.queue.currentRow()
        if 0 <= i < len(self.jobs):
            self.jobs.pop(i)
            self.queue.takeItem(i)

    def stop_queue(self):
        self.w.creator.chain = False
        self.w.status.setText("Enchaînement désactivé.")

    def next_job(self):
        c = self.w.creator
        if not self.jobs or not self.available():
            c.chain = False
            return
        name, q, smart, clean, cache = self.jobs[0]
        if (eng.MODELS_DIR / name).exists():
            self.w.status.setText("File suspendue · la voix existe déjà.")
            c.chain = False
            return
        c.name.setText(name)
        c.quality.setCurrentIndex(q)
        c.smart.setChecked(smart)
        c.clean.setChecked(clean)
        c.cache.setChecked(cache)
        c.consent.setChecked(True)
        c.update_state()
        if not c.train_btn.isEnabled():
            self.w.status.setText("File suspendue · vérifie les prises de " + name)
            c.chain = False
            return
        self.jobs.pop(0)
        self.queue.takeItem(0)
        c.chain = True
        c.start_training()

    def training(self, on):
        if on:
            self.reset_test()
            self.w.engine.spare = None

    def mobile_page(self):
        page, l = column()
        box, g = self.w.card("Télécommande mobile")
        g.addWidget(
            self.w.sub(
                "Active sur un réseau privé de confiance uniquement. Depuis le téléphone sur le même réseau, ouvre l’adresse et entre le code. HTTP local non chiffré. La session expire après une heure."
            )
        )
        self.address = label("Déconnecté", "heading")
        self.address.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.remote_btn = button("Activer la télécommande", self.toggle_remote, "boost")
        g.addWidget(self.address)
        g.addWidget(self.remote_btn)
        g.addWidget(
            self.w.sub(
                "Commandes disponibles : voix précédente ou suivante, coupure, activation IA et soundboard. Aucun accès aux enregistrements ou au micro du téléphone."
            )
        )
        l.addWidget(box)
        l.addStretch()
        return page

    def stop_remote(self):
        if self.remote:
            self.remote.shutdown()
            self.remote.server_close()
        self.remote = None
        self.address.setText("Déconnecté")
        self.remote_btn.setText("Activer la télécommande")

    def toggle_remote(self):
        if self.remote:
            return self.stop_remote()
        try:
            import remote

            self.remote, url, pin = remote.start(self.w.bridge.action.emit, lambda: self.snapshot)
            self.expiry = time.monotonic() + 3600
            self.address.setText(url + "   ·   " + pin)
            self.remote_btn.setText("Fermer la session")
        except Exception as e:
            self.w.status.setText(str(e))

    def minimize(self):
        if not self.tray.isSystemTrayAvailable():
            self.w.showMinimized()
            return
        self.tray.show()
        self.w.hide()

    def restore(self):
        self.w.showNormal()
        self.w.raise_()
        self.w.activateWindow()

    def persist(self):
        self.cfg.update(
            favorites=self.favs,
            theme=self.theme.currentIndex(),
            hold=self.hold.isChecked(),
            key=self.key.text(),
            panic_key=self.panic_key.text(),
            eco=self.eco.isChecked(),
            safe=self.safe.isChecked(),
            guard=self.guard.isChecked(),
            auto=self.auto.isChecked(),
            tray=self.tray_start.isChecked(),
            opacity=self.opacity.value(),
            profiles=self.profiles,
            sound_pitch=self.pitch.value(),
            echo=self.echo.isChecked(),
        )

    def close(self):
        self.stop_remote()
        self.tray.hide()
        self.forget()
