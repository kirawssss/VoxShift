"""VoxShift : voice changer IA en temps réel (interface, overlay, soundboard, raccourcis)."""

import json
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Le dossier des dépendances peut être en lecture seule.
os.environ.setdefault("NUMBA_CACHE_DIR", str(ROOT / ".cache" / "numba"))

# Lancé sans console (pythonw) : tout ce qui s'affiche va dans voxshift.log
if (sys.stdout is None or sys.stderr is None) and "--selftest" not in sys.argv:
    _log = open(ROOT / "voxshift.log", "w", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = _log

from PySide6.QtCore import QObject, QPoint, Qt, QThread, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QPainter, QPainterPath  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QComboBox, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton,
    QScrollArea, QSlider, QTabWidget, QVBoxLayout, QWidget,
)

_server = _splash = None
SELFTEST = "--selftest" in sys.argv         # lancé par la mise à jour : ouvre l'appli à vide puis quitte


def _startup():
    """Avant le chargement de l'IA (plusieurs secondes) : une seule copie ouverte et un écran d'attente."""
    global _server, _splash
    import ctypes
    import hashlib
    from PySide6.QtNetwork import QLocalServer, QLocalSocket

    app = QApplication(sys.argv)
    if (ROOT / ".update" / "applying").exists():
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import updater
        if updater.applying():
            ctypes.windll.user32.MessageBoxW(None, "Une mise à jour s'installe. Réessaie dans une minute.",
                                             "VoxShift", 0x40)
            sys.exit(0)
    name = "VoxShift-" + hashlib.sha1(str(ROOT).lower().encode()).hexdigest()[:12]
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(500):          # déjà ouvert : on affiche cette fenêtre-là
        ctypes.windll.user32.AllowSetForegroundWindow(-1)
        sock.write(b"show")
        sock.waitForBytesWritten(1000)
        sys.exit(0)
    _server = QLocalServer()
    _server.listen(name)

    def failed(kind, err, tb):
        traceback.print_exception(kind, err, tb)
        ctypes.windll.user32.MessageBoxW(None, f"VoxShift n'a pas pu démarrer :\n{err}\n\n"
                                         "Détails dans voxshift.log.", "VoxShift", 0x10)
    sys.excepthook = failed
    _splash = QLabel("<span style='font-size:26px; font-weight:800'>Vox<span style='color:#22d3ee'>Shift</span>"
                     "</span><br><br>Chargement, quelques secondes…")
    _splash.setWindowFlags(Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
                           | Qt.WindowTransparentForInput)
    _splash.setAlignment(Qt.AlignCenter)
    _splash.setFixedSize(360, 150)
    _splash.setStyleSheet("background: #151521; color: #e7e7f0; border: 1px solid #8b5cf6;"
                          "font-family: 'Segoe UI'; font-size: 13px;")
    _splash.show()
    for _ in range(5):
        app.processEvents()


if __name__ == "__main__" and not SELFTEST:
    _startup()

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine as eng  # noqa: E402
import shell  # noqa: E402
import updater  # noqa: E402
from version import VERSION  # noqa: E402
from studio import Studio
from visuals import STYLE
from glass import Glass, Root, Switch
from voice_creator import VoiceCreator  # noqa: E402

try:
    import keyboard  # raccourcis globaux (marchent même en jeu)
except Exception:  # pragma: no cover
    keyboard = None

import sounddevice as sd  # noqa: E402

CONFIG_PATH = ROOT / "config.json"
ICON_PATH = ROOT / "assets" / "voxshift.ico"
ACCENT = "#8b5cf6"
ACCENT2 = "#22d3ee"
PRESET_KEYS = ("pitch", "index_rate", "rms_mix_rate", "threshold", "formant")

QSS = f"""
* {{ font-family: 'Segoe UI', 'Inter', sans-serif; color: #e7e7f0; font-size: 13px; }}
QWidget#root {{ background: #0d0d14; }}
QLabel[class="h"] {{ font-size: 12px; font-weight: 700; color: #a5a5c8; letter-spacing: 1px; }}
QLabel[class="val"] {{ color: {ACCENT2}; font-weight: 600; min-width: 50px; }}
QLabel#title {{ font-size: 24px; font-weight: 800; }}
QLabel#sub {{ color: #7a7a99; }}
QComboBox, QLineEdit {{ background: #1c1c2b; border: 1px solid #2c2c45; border-radius: 8px; padding: 6px 10px; }}
QComboBox QAbstractItemView {{ background: #1c1c2b; selection-background-color: {ACCENT}; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ background: #1c1c2b; border: 1px solid #2c2c45; border-radius: 10px; padding: 12px; margin: 3px 0; }}
QListWidget::item:selected {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 #5b3fd1);
    border: 1px solid {ACCENT}; color: white; }}
QSlider::groove:horizontal {{ height: 6px; background: #2a2a40; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 {ACCENT2});
    border-radius: 3px; }}
QSlider::handle:horizontal {{ background: white; width: 16px; margin: -6px 0; border-radius: 8px; }}
QPushButton {{ background: #23233a; border: 1px solid #30304d; border-radius: 10px; padding: 8px 14px; }}
QPushButton:hover {{ background: #2d2d4a; }}
QPushButton:disabled {{ color: #66667a; }}
QPushButton#start {{ font-size: 16px; font-weight: 700; padding: 14px;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ACCENT}, stop:1 #6d28d9); border: none; }}
QPushButton#start[running="true"] {{ background: #3a1d2b; border: 1px solid #ef4444; color: #fca5a5; }}
QPushButton#fx {{ font-size: 15px; font-weight: 700; padding: 12px; }}
QPushButton#fx[on="true"] {{ background: #0f3b2c; border: 1px solid #22c55e; color: #86efac; }}
QPushButton#fx[on="false"] {{ background: #3a1d1d; border: 1px solid #ef4444; color: #fca5a5; }}
QPushButton#snd {{ padding: 14px 8px; font-weight: 600; background: #1c1c2b; border: 1px solid #2c2c45; }}
QPushButton#snd:hover {{ border: 1px solid {ACCENT}; background: #241f3d; }}
QPushButton#boost {{ font-weight: 700; padding: 12px;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #0e7490, stop:1 {ACCENT}); border: none; }}
QPushButton#start:disabled, QPushButton#boost:disabled {{ background: #23233a; color: #77778c; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: #151521; border: 1px solid #23233a; padding: 8px 16px; margin-right: 4px;
    border-top-left-radius: 10px; border-top-right-radius: 10px; color: #8a8aa8; font-weight: 600; }}
QTabBar::tab:selected {{ background: #1f1b33; color: white; border-bottom: 2px solid {ACCENT}; }}
QScrollArea {{ background: transparent; border: none; }}
QProgressBar {{ background: #1c1c2b; border: 1px solid #2c2c45; border-radius: 6px; height: 10px; text-align: center; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
"""


def restyle(w):
    w.style().unpolish(w)
    w.style().polish(w)


# ------------------------------------------------------------------ overlay
class Overlay(QWidget):
    """Pastille toujours au-dessus (Fortnite en « plein écran fenêtré »)."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.on, self.running, self.loading = False, False, False
        self.voice, self.ms, self.corner = "", 0, "haut-gauche"
        self.resize(260, 46)
        self._keep_top = QTimer(self, interval=2000, timeout=self.raise_)
        self._keep_top.start()

    def place(self):
        scr = QApplication.primaryScreen().geometry()
        m = 18
        x = scr.left() + m if "gauche" in self.corner else scr.right() - self.width() - m
        y = scr.top() + m if "haut" in self.corner else scr.bottom() - self.height() - m
        self.move(QPoint(x, y))

    def update_state(self, running=None, on=None, voice=None, ms=None, loading=None):
        for k, v in (("running", running), ("on", on), ("voice", voice), ("ms", ms), ("loading", loading)):
            if v is not None:
                setattr(self, k, v)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(0, 0, self.width(), self.height(), 23, 23)
        p.fillPath(path, QColor(13, 13, 20, 215))
        if self.loading:
            col, txt = QColor("#f59e0b"), "CHARGEMENT…"
        elif not self.running:
            col, txt = QColor("#6b7280"), "VOIX : ARRÊTÉE"
        elif getattr(self, "panic", False):
            col, txt = QColor("#ef4444"), "TOUT COUPÉ"
        elif self.on:
            col, txt = QColor("#22c55e"), self.voice[:12]
        else:
            col, txt = QColor("#ef4444"), "MUET" if getattr(self,"lock_raw",True) else "VRAIE VOIX"
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(col))
        p.drawEllipse(16, 16, 14, 14)
        p.setPen(QColor("white"))
        f = QFont("Segoe UI", 10)
        f.setBold(True)
        p.setFont(f)
        p.drawText(40, 0, 160, self.height(), Qt.AlignVCenter, txt)
        if self.running and not self.loading:
            p.setPen(QColor("#9ca3af"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(0, 0, self.width() - 16, self.height(), Qt.AlignVCenter | Qt.AlignRight,
                       f"{getattr(self, 'load', 0):.0%}  ·  ~{self.ms} ms")


# ----------------------------------------------------- tâches en arrière-plan
class Worker(QThread):
    ok = Signal(object)
    fail = Signal(str)
    progress = Signal(int, int, str)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            self.ok.emit(self.fn(self))
        except Exception as e:
            traceback.print_exc()
            self.fail.emit(str(e))


class Bridge(QObject):
    stats = Signal(int, float, int)
    error = Signal(str)
    warn = Signal(str)
    action = Signal(str)
    test_done = Signal(object, int)


# --------------------------------------------------------------- fenêtre
class Main(Root):
    def __init__(self):
        super().__init__()
        self.setObjectName("root")
        self.setWindowTitle("VoxShift — voice changer IA")
        if ICON_PATH.exists():
            self.setWindowIcon(QIcon(str(ICON_PATH)))
        self.resize(1220, 800)
        self.setMinimumSize(960, 640)
        self.bridge = Bridge()
        self.bridge.stats.connect(self.on_stats)
        self.bridge.error.connect(self.on_error)
        self.bridge.warn.connect(lambda m: self.status.setText("⚠ " + m))
        self.bridge.action.connect(self.on_action)
        self.bridge.test_done.connect(self.on_test_done)
        self.engine = eng.VoiceEngine(on_stats=self.bridge.stats.emit, on_error=self.bridge.error.emit,
                                      on_warn=self.bridge.warn.emit, on_test_done=self.bridge.test_done.emit)
        self.overlay = Overlay()
        self.cfg = self.load_cfg()
        self.cfg.setdefault("presets", {})
        self.cfg.setdefault("sound_keys", {})
        self.models, self.sounds = [], []
        self.worker = None
        self.upd_worker = None
        self.upd_ready, self.upd_relaunch, self.session_ending = "", False, False
        QApplication.instance().commitDataRequest.connect(lambda _: setattr(self, "session_ending", True))
        self._last_err = ""
        self._cur_voice = None
        self._loading_preset = False
        self.build()
        self.refresh_devices()
        self.refresh_models()
        self.refresh_sounds()
        self.apply_cfg()
        self.register_hotkeys()
        self.update_overlay()
        self.studio.ready()
        self.level_timer = QTimer(self, interval=60, timeout=self.update_level)
        self.level_timer.start()

    def update_level(self):
        aec = self.engine.aec
        if self.engine.running and self.engine.s.headset_aec:
            msg = aec.status if aec else "Inactif · " + self.engine.aec_error
            self.aec_info.setText("Anti-écho · " + msg)
        elif self.c_aec.isChecked():
            self.aec_info.setText("Choisis le casque par défaut de Windows dans Discord, puis démarre la voix.")
        else:
            self.aec_info.setText("")
        self.aec_info.setVisible(bool(self.aec_info.text()))
        if not self.engine.running:
            self.level_bar.setValue(-60)
            self.level_lbl.setText("—")
            return
        db = max(-60, min(0, int(self.engine.in_level_db)))
        self.engine.in_level_db -= 3          # retombée douce
        self.level_bar.setValue(db)
        thr = self.s_thr.value()
        col = "#ef4444" if db > -3 else ("#22c55e" if db > thr else "#6b7280")
        self.level_bar.setStyleSheet(f"QProgressBar::chunk {{ background: {col}; border-radius: 6px; }}")
        self.level_lbl.setText(f"{db} dB")

    # ================================================================ UI
    def card(self, title):
        f = Glass()
        lay = QVBoxLayout(f)
        lay.setContentsMargins(20, 16, 20, 18)
        lay.setSpacing(10)
        if title:
            h = QLabel(title)
            h.setProperty("class", "h")
            lay.addWidget(h)
        return f, lay

    def sub(self, text):
        lab = QLabel(text)
        lab.setObjectName("sub")
        lab.setWordWrap(True)
        return lab

    def slider(self, grid, row, label, lo, hi, val, fmt, cb, scale=1.0):
        grid.addWidget(QLabel(label), row, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        v = QLabel()
        v.setProperty("class", "val")
        v.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def changed(x):
            v.setText(fmt(x * scale))
            if not self._loading_preset:
                cb(x * scale)
                if hasattr(self.studio,"wave"):
                    self.studio.wave.update()
                self.store_preset()
        s.valueChanged.connect(changed)
        self._loading_preset = True
        s.setValue(int(round(val / scale)))
        changed(s.value())
        self._loading_preset = False
        grid.addWidget(s, row, 1)
        grid.addWidget(v, row, 2)
        return s

    def build(self):
        self.studio = Studio(self)
        self.upd_btn = QPushButton()
        self.upd_btn.hide()
        self.upd_btn.clicked.connect(self.install_update)
        self.voice_list = QListWidget()
        self.voice_list.currentRowChanged.connect(self.on_voice_changed)
        self.voice_info = self.sub("")
        self.status = self.sub("Prêt.")
        self.creator = VoiceCreator(self)
        audio = self.build_tab_voice()
        sounds = self.build_tab_sounds()
        perf = self.build_tab_perf()
        cc, cl = self.card("Contrôles en jeu")
        self.start_btn = QPushButton("▶︎  DÉMARRER")
        self.start_btn.setObjectName("start")
        self.start_btn.clicked.connect(self.start_stop)
        self.fx_btn = QPushButton()
        self.fx_btn.setObjectName("fx")
        self.fx_btn.clicked.connect(self.toggle_effect)
        self.test_btn = QPushButton("Test A/B · 5 s")
        self.test_btn.clicked.connect(self.run_test)

        cl.addWidget(self.sub("Raccourcis (marchent en jeu)"))
        hk = QGridLayout()
        self.hk_fx, self.hk_next, self.hk_prev, self.hk_stop = (QLineEdit() for _ in range(4))
        for r, (lbl, w, ph) in enumerate([("ON/OFF", self.hk_fx, "f8"), ("Voix +", self.hk_next, "f9"),
                                          ("Voix −", self.hk_prev, "f7"), ("Stop sons", self.hk_stop, "f10")]):
            w.setPlaceholderText(ph)
            w.editingFinished.connect(self.register_hotkeys)
            hk.addWidget(QLabel(lbl), r, 0)
            hk.addWidget(w, r, 1)
        cl.addLayout(hk)

        self.c_mon = Switch("M'entendre dans le casque")
        self.c_mon.toggled.connect(self.engine.set_monitor)
        cl.addWidget(self.c_mon)
        orow = QHBoxLayout()
        self.c_ov = Switch("Overlay")
        self.c_ov.toggled.connect(self.update_overlay)
        self.ov_pos = QComboBox()
        self.ov_pos.addItems(["haut-gauche", "haut-droite", "bas-gauche", "bas-droite"])
        self.ov_pos.currentTextChanged.connect(self.update_overlay)
        orow.addWidget(self.c_ov)
        orow.addWidget(self.ov_pos, 1)
        cl.addLayout(orow)
        cl.addStretch()
        self.lat_big = QLabel("—")
        self.lat_big.setStyleSheet(f"font-size: 22px; font-weight: 800; color: {ACCENT2};")
        self.lat_lbl = self.sub("Latence estimée")
        self.studio.build(audio,sounds,perf,cc)
        self.update_fx_btn()

    def build_tab_voice(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)
        dc, dl = self.card("Audio")
        g = QGridLayout()
        self.api_cb = QComboBox()
        self.api_cb.currentTextChanged.connect(lambda _: self.refresh_devices(keep_api=True))
        self.in_cb, self.out_cb, self.mon_cb = QComboBox(), QComboBox(), QComboBox()
        for r, (lbl, cb) in enumerate([("API audio", self.api_cb), ("Micro", self.in_cb),
                                       ("Sortie (micro virtuel)", self.out_cb),
                                       ("Casque (t'entendre)", self.mon_cb)]):
            g.addWidget(QLabel(lbl), r, 0)
            g.addWidget(cb, r, 1)
        g.setColumnStretch(1, 1)
        dl.addLayout(g)
        g4 = QGridLayout()
        g4.setColumnStretch(1, 1)
        self.s_gain = self.slider(g4, 0, "Gain micro", 0, 40, 0, lambda x: f"+{int(x)} dB",
                                  self.engine.set_input_gain)
        g4.addWidget(QLabel("Niveau micro"), 1, 0)
        self.level_bar = QProgressBar()
        self.level_bar.setRange(-60, 0)
        self.level_bar.setValue(-60)
        self.level_bar.setTextVisible(False)
        self.level_bar.setFixedHeight(12)
        g4.addWidget(self.level_bar, 1, 1)
        self.level_lbl = QLabel("—")
        self.level_lbl.setProperty("class", "val")
        self.level_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        g4.addWidget(self.level_lbl, 1, 2)
        self.s_mon = self.slider(g4, 2, "Volume du retour casque", 0, 200, 1.0, lambda x: f"{x:.0%}",
                                 self.engine.set_monitor_volume, scale=0.01)
        dl.addLayout(g4)
        self.c_aec = Switch("Anti-écho casque (bêta) · redémarre la voix")
        self.c_aec.setToolTip("Utilise le son de la sortie Windows par défaut en mémoire, sans fichier. "
                              "Choisis le même casque dans Windows et Discord.")
        dl.addWidget(self.c_aec)
        self.aec_info = self.sub("")
        dl.addWidget(self.aec_info)
        self.sr_warn = self.sub("")
        self.sr_warn.setStyleSheet("color: #fbbf24;")
        dl.addWidget(self.sr_warn)
        for cb in (self.in_cb, self.out_cb):
            cb.currentIndexChanged.connect(self.check_sr)
        dl.addWidget(self.sub("Sortie = « CABLE Input ». Dans Discord / Fortnite / OBS, choisis le micro « CABLE Output »."))
        lay.addWidget(dc)

        sc, sl = self.card("Réglages de la voix (en direct, mémorisés par voix)")
        g2 = QGridLayout()
        g2.setColumnStretch(1, 1)
        e = self.engine
        self.s_pitch = self.slider(g2, 0, "Hauteur", -24, 24, 0, lambda x: f"{int(x):+d}", e.set_pitch)
        self.s_index = self.slider(g2, 1, "Ressemblance (index)", 0, 100, 0.5,
                                   lambda x: f"{int(round(x * 100))}%", e.set_index_rate, 0.01)
        self.s_rms = self.slider(g2, 2, "Dynamique du modèle", 0, 100, 0.3,
                                 lambda x: f"{int(round(x * 100))}%", e.set_rms_mix, 0.01)
        self.s_thr = self.slider(g2, 3, "Seuil silence", -60, 0, -50, lambda x: f"{int(x)} dB", e.set_threshold)
        self.s_form = self.slider(g2, 4, "Formant", -20, 20, 0.0, lambda x: f"{x:+.1f}", e.set_formant, 0.1)
        self.s_vol = self.slider(g2, 5, "Volume de la voix", -18, 9, 0, lambda x: f"{int(x):+d} dB", e.set_trim)
        sl.addLayout(g2)
        lay.addWidget(sc)
        lay.addStretch()
        return w

    def build_tab_sounds(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        c, cl = self.card("Soundboard")
        top = QHBoxLayout()
        b1 = QPushButton("↻ Actualiser")
        b1.clicked.connect(self.refresh_sounds)
        b2 = QPushButton("📂 Dossier sounds")
        b2.clicked.connect(lambda: self.open_dir(eng.SOUNDS_DIR))
        b3 = QPushButton("⏹ Stop tout")
        b3.clicked.connect(self.engine.stop_sounds)
        for b in (b1, b2, b3):
            top.addWidget(b)
        cl.addLayout(top)
        g = QGridLayout()
        g.setColumnStretch(1, 1)
        self.s_svol = self.slider(g, 0, "Volume des sons", 0, 100, 0.7,
                                  lambda x: f"{int(round(x * 100))}%", self.engine.set_sound_volume, 0.01)
        cl.addLayout(g)
        self.c_smon = Switch("Entendre les sons dans mon casque")
        self.c_smon.setChecked(True)
        self.c_smon.toggled.connect(lambda on: setattr(self.engine.s, "sound_to_monitor", on))
        cl.addWidget(self.c_smon)
        cl.addWidget(self.sub("Clic = jouer (tes potes l'entendent dans le vocal). Clic droit = choisir un raccourci. "
                              "Mets tes .mp3 / .wav (par exemple tes clips TrollBoard) dans le dossier « sounds »."))
        self.snd_grid_host = QWidget()
        self.snd_grid = QGridLayout(self.snd_grid_host)
        self.snd_grid.setSpacing(8)
        self.snd_grid.setAlignment(Qt.AlignTop)
        for col in range(3):
            self.snd_grid.setColumnStretch(col, 1)
        self.snd_grid_host.setStyleSheet("background: transparent;")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.snd_grid_host)
        scroll.viewport().setStyleSheet("background: transparent;")
        cl.addWidget(scroll, 1)
        lay.addWidget(c, 1)
        return w

    def build_tab_perf(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)
        bc, bl = self.card("Réglage automatique")
        bl.addWidget(self.sub("Teste ta carte graphique avec la voix sélectionnée et choisit la latence la plus "
                              "basse qui ne craque pas. Teste aussi en jeu pour tenir compte de la charge GPU."))
        self.boost_btn = QPushButton("⚡  Optimiser automatiquement")
        self.boost_btn.setObjectName("boost")
        self.boost_btn.clicked.connect(self.run_benchmark)
        bl.addWidget(self.boost_btn)
        self.bench_bar = QProgressBar()
        self.bench_bar.setVisible(False)
        bl.addWidget(self.bench_bar)
        self.bench_txt = self.sub("")
        self.bench_txt.setStyleSheet("font-family: Consolas, monospace; color: #9a9ab8;")
        bl.addWidget(self.bench_txt)
        lay.addWidget(bc)

        ac, al = self.card("Réglages manuels (redémarre la voix)")
        g3 = QGridLayout()
        g3.setColumnStretch(1, 1)
        self.f0_cb = QComboBox()
        self.f0_cb.addItems(["rmvpe", "fcpe", "pm"])
        g3.addWidget(QLabel("Détection de la voix"), 0, 0)
        g3.addWidget(self.f0_cb, 0, 1, 1, 2)
        self.s_block = self.slider(g3, 1, "Taille de bloc", 4, 60, 0.2,
                                   lambda x: f"{int(round(x * 1000))} ms", lambda x: None, 0.01)
        self.s_extra = self.slider(g3, 2, "Contexte", 5, 50, 2.0, lambda x: f"{x:.1f} s", lambda x: None, 0.1)
        al.addLayout(g3)
        chk = QHBoxLayout()
        self.c_nin = Switch("Anti-bruit micro")
        self.c_nout = Switch("Anti-bruit sortie")
        self.c_excl = Switch("WASAPI exclusif")
        for c in (self.c_nin, self.c_nout, self.c_excl):
            chk.addWidget(c)
        al.addLayout(chk)
        al.addWidget(self.sub("Pour gagner encore : API audio « Windows WASAPI » + WASAPI exclusif "
                              "(le micro n'est alors plus utilisable par d'autres applis)."))
        lay.addWidget(ac)

        uc, ul = self.card("Mises à jour")
        urow = QHBoxLayout()
        self.c_upd = Switch("Mettre à jour automatiquement")
        self.c_upd.setChecked(True)
        urow.addWidget(self.c_upd, 1)
        self.chk_btn = QPushButton("Vérifier maintenant")
        self.chk_btn.clicked.connect(lambda: self.check_update(manual=True))
        urow.addWidget(self.chk_btn)
        ul.addLayout(urow)
        self.upd_txt = self.sub(f"Version {VERSION}. Une nouvelle version s'installe quand tu fermes l'appli.")
        ul.addWidget(self.upd_txt)
        lay.addWidget(uc)
        lay.addStretch()
        return w

    # ======================================================== mises à jour
    def start_updates(self):
        """Vérifie au lancement puis toutes les 6 h, sans jamais interrompre la voix."""
        if "--updated" in sys.argv:
            self.status.setText(f"VoxShift est à jour (version {VERSION}).")
        elif "--update-failed" in sys.argv:
            self.status.setText("La mise à jour n'a pas pu s'installer, l'ancienne version a été remise.")
        self.upd_timer = QTimer(self, interval=6 * 3600 * 1000, timeout=self.check_update)
        self.upd_timer.start()
        QTimer.singleShot(3000, self.check_update)

    def check_update(self, manual=False):
        if self.upd_worker is not None or (not manual and not self.c_upd.isChecked()):
            return
        if updater.is_dev():
            if manual:
                self.upd_txt.setText("Dossier de développement : utilise git pour le mettre à jour.")
            return

        def job(w):
            info = updater.check(VERSION)
            if not info or (not manual and info["version"] == updater.failed_version()):
                return None
            if updater.staged_version() != info["version"]:
                updater.download(info)
            return info["version"]

        def finish(text):
            self.upd_worker = None
            self.chk_btn.setEnabled(True)
            self.upd_txt.setText(text)

        def ok(version):
            if version:
                self.upd_ready = version
                self.upd_btn.setText(f"⬆  Installer la version {version}")
                self.upd_btn.setVisible(True)
                finish(f"La version {version} est prête : clique sur le bouton vert, ou ferme l'appli "
                       "et elle s'installera toute seule.")
            else:
                finish(f"Version {VERSION} : tu as la dernière version.")

        self.chk_btn.setEnabled(False)
        self.upd_txt.setText("Recherche d'une mise à jour…")
        self.upd_worker = Worker(job)
        self.upd_worker.ok.connect(ok)
        self.upd_worker.fail.connect(lambda m: finish("Vérification impossible : " + m))
        self.upd_worker.start()

    def install_update(self):
        self.upd_relaunch = True
        if not self.close():                # une voix est en cours de création : l'utilisateur a refusé
            self.upd_relaunch = False

    # ============================================================ config
    def load_cfg(self):
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def save_cfg(self):
        self.studio.persist()
        c = self.cfg
        c.update({
            "voice": self.current_model().name if self.current_model() else "",
            "hostapi": self.api_cb.currentText(), "input": self.in_cb.currentText(),
            "output": self.out_cb.currentText(), "monitor_dev": self.mon_cb.currentText(),
            "f0method": self.f0_cb.currentText(),
            "block_time": self.s_block.value() / 100, "extra_time": self.s_extra.value() / 10,
            "headset_aec": self.c_aec.isChecked(),
            "noise_in": self.c_nin.isChecked(), "noise_out": self.c_nout.isChecked(),
            "wasapi_exclusive": self.c_excl.isChecked(), "monitor": self.c_mon.isChecked(),
            "overlay": self.c_ov.isChecked(), "overlay_pos": self.ov_pos.currentText(),
            "hk_fx": self.hk_fx.text().strip(), "hk_next": self.hk_next.text().strip(),
            "hk_prev": self.hk_prev.text().strip(), "hk_stop": self.hk_stop.text().strip(),
            "sound_volume": self.s_svol.value() / 100, "sound_to_monitor": self.c_smon.isChecked(),
            "monitor_volume": self.s_mon.value() / 100,
            "input_gain_db": self.s_gain.value(), "auto_update": self.c_upd.isChecked(),
        })
        try:
            CONFIG_PATH.write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")
        except Exception:
            traceback.print_exc()

    def apply_cfg(self):
        c = self.cfg
        for cb, key in ((self.in_cb, "input"), (self.out_cb, "output"), (self.mon_cb, "monitor_dev")):
            i = cb.findText(c.get(key, ""))
            if i >= 0:
                cb.setCurrentIndex(i)
        self.f0_cb.setCurrentText(c.get("f0method", "rmvpe"))
        self.s_block.setValue(int(round(c.get("block_time", 0.2) * 100)))
        self.s_extra.setValue(int(round(c.get("extra_time", 2.0) * 10)))
        self.c_aec.setChecked(c.get("headset_aec", False))
        self.c_nin.setChecked(c.get("noise_in", True))
        self.c_nout.setChecked(c.get("noise_out", False))
        self.c_excl.setChecked(c.get("wasapi_exclusive", False))
        self.c_mon.setChecked(c.get("monitor", False))
        self.c_ov.setChecked(c.get("overlay", True))
        self.ov_pos.setCurrentText(c.get("overlay_pos", "haut-gauche"))
        self.hk_fx.setText(c.get("hk_fx", "f8"))
        self.hk_next.setText(c.get("hk_next", "f9"))
        self.hk_prev.setText(c.get("hk_prev", "f7"))
        self.hk_stop.setText(c.get("hk_stop", "f10"))
        self.s_svol.setValue(int(round(c.get("sound_volume", 0.7) * 100)))
        self.c_smon.setChecked(c.get("sound_to_monitor", True))
        self.s_gain.setValue(int(c.get("input_gain_db", 0)))
        self.s_mon.setValue(int(round(c.get("monitor_volume", 1.0) * 100)))
        self.c_upd.setChecked(c.get("auto_update", True))
        names = [m.name for m in self.models]
        if c.get("voice") in names:
            self.voice_list.setCurrentRow(names.index(c["voice"]))
        self.check_sr()

    # ------------------------------------------------- presets par voix
    def preset_values(self):
        return {"pitch": self.s_pitch.value(), "index_rate": self.s_index.value() / 100,
                "rms_mix_rate": self.s_rms.value() / 100, "threshold": self.s_thr.value(),
                "formant": self.s_form.value() / 10, "trim_db": self.s_vol.value()}

    def store_preset(self):
        if self._cur_voice:
            self.cfg["presets"][self._cur_voice] = self.preset_values()

    def load_preset(self, name):
        p = self.cfg["presets"].get(name)
        if not p:
            p = {}
        self._loading_preset = True
        self.s_pitch.setValue(int(p.get("pitch", 0)))
        self.s_index.setValue(int(round(p.get("index_rate", 0.5) * 100)))
        self.s_rms.setValue(int(round(p.get("rms_mix_rate", 0.3) * 100)))
        self.s_thr.setValue(int(p.get("threshold", -50)))
        self.s_form.setValue(int(round(p.get("formant", 0) * 10)))
        self.s_vol.setValue(int(p.get("trim_db", 0)))
        self._loading_preset = False

    # ============================================================ voix
    def refresh_models(self):
        cur = self.current_model().name if self.current_model() else self.cfg.get("voice")
        self.models = eng.scan_models()
        self.voice_list.blockSignals(True)
        self.voice_list.clear()
        for i, m in enumerate(self.models):
            QListWidgetItem(("🎙  " if m.index else "◌  ") + m.name, self.voice_list)
        self.voice_list.blockSignals(False)
        self.studio.refresh()
        if not self.models:
            self._cur_voice=None
            self.studio.selected(None)
            self.voice_info.setText("Aucune voix. Mets un dossier avec un .pth (+ .index) dans « models ».")
            return
        names = [m.name for m in self.models]
        self.voice_list.setCurrentRow(names.index(cur) if cur in names else 0)
        if self.voice_list.currentRow() >= 0 and self._cur_voice is None:
            self.on_voice_changed(self.voice_list.currentRow())

    def current_model(self):
        r = self.voice_list.currentRow() if hasattr(self, "voice_list") else -1
        return self.models[r] if 0 <= r < len(self.models) else None

    def on_voice_changed(self, row):
        m = self.current_model()
        if not m or m.name == self._cur_voice:
            return
        if self.busy() and self.engine.running and self._cur_voice:
            for i,previous in enumerate(self.models):
                if previous.name==self._cur_voice:
                    self.voice_list.setCurrentRow(i)
                    return
        self.store_preset()
        self._cur_voice = m.name
        self.load_preset(m.name)
        self.studio.selected(m)
        self.voice_info.setText("Index associé" if m.index else "Sans index")
        self.voice_info.setToolTip(Path(m.index).name if m.index else "")
        if self.engine.running and not self.busy():
            self.hot_switch(m)
        self.update_overlay()

    def update_training(self, on):
        """La création d'une voix occupe la carte graphique : pas de temps réel pendant ce temps."""
        self.start_btn.setEnabled(not on)
        self.studio.training(on)
        self.boost_btn.setEnabled(not on)
        self.status.setText("Création d'une voix en cours…" if on else "Prêt.")

    def voice_created(self, name):
        self.store_preset()
        self.cfg["presets"].setdefault(name, {"pitch": 0, "index_rate": 0.5, "rms_mix_rate": 1.0,
                                              "threshold": self.s_thr.value(), "formant": 0.0})
        self._cur_voice = None
        self.refresh_models()
        names = [m.name for m in self.models]
        if name in names:
            self.voice_list.setCurrentRow(names.index(name))
            self.on_voice_changed(self.voice_list.currentRow())
        self.save_cfg()
        self.status.setText(f"Voix « {name} » créée. Clique sur DÉMARRER pour l'essayer.")

    def step_voice(self, d):
        if not self.models or self.busy():
            return
        r = (self.voice_list.currentRow() + d) % len(self.models)
        self.voice_list.setCurrentRow(r)

    def hot_switch(self, m):
        preset = self.preset_values()
        self.overlay.update_state(loading=True)
        self.status.setText(f"Changement de voix → {m.name}…")
        self.launch(lambda w: self.engine.switch_model(m, preset),
                    lambda _: (self.overlay.update_state(loading=False, voice=m.name),
                               self.status.setText(f"En marche : {m.name}")),
                    lambda msg: self.switch_failed())

    def switch_failed(self):
        self.engine.stop()
        self.set_running(False)
        self.status.setText("Changement impossible. Micro virtuel coupé.")

    # ============================================================ audio
    def refresh_devices(self, keep_api=False):
        if not keep_api:
            apis = eng.list_hostapis()
            self.api_cb.blockSignals(True)
            self.api_cb.clear()
            self.api_cb.addItems(apis)
            want = self.cfg.get("hostapi") or ("MME" if "MME" in apis else apis[0] if apis else "")
            self.api_cb.setCurrentText(want)
            self.api_cb.blockSignals(False)
        ins, outs = eng.list_devices(self.api_cb.currentText())
        self._ins, self._outs = ins, outs
        for cb, items in ((self.in_cb, ins), (self.out_cb, outs), (self.mon_cb, outs)):
            cb.blockSignals(True)
            cb.clear()
            cb.addItems([n for _, n in items])
            cb.blockSignals(False)
        cable = next((i for i, (_, n) in enumerate(outs) if "CABLE Input" in n), -1)
        if cable >= 0:
            self.out_cb.setCurrentIndex(cable)
        self._no_cable = not any("CABLE" in n for _, n in outs)
        for i, (_, n) in enumerate(outs):
            if "CABLE" not in n:
                self.mon_cb.setCurrentIndex(i)
                break
        self.check_sr()

    def check_sr(self, *_):
        if not hasattr(self, "sr_warn"):
            return
        try:
            s = eng.Settings(input_device=self._ins[self.in_cb.currentIndex()][0],
                             output_device=self._outs[self.out_cb.currentIndex()][0])
            w = self.engine.check_devices(s)
        except Exception:
            w = ""
        if getattr(self, "_no_cable", False):
            w = ("VB-Cable n'est pas installé : double-clique sur « Installer VB-Cable.bat » "
                 "dans le dossier VoxShift, puis redémarre le PC. " + w)
        self.sr_warn.setText(("⚠ " + w) if w else "")

    def gather(self):
        s = eng.Settings()
        s.model = self.current_model()
        if not s.model:
            raise RuntimeError("Aucune voix. Mets un modèle dans le dossier « models » puis Actualiser.")
        if self.in_cb.currentIndex() < 0 or self.out_cb.currentIndex() < 0:
            raise RuntimeError("Choisis un micro et une sortie.")
        s.input_device = self._ins[self.in_cb.currentIndex()][0]
        s.output_device = self._outs[self.out_cb.currentIndex()][0]
        if self.mon_cb.currentIndex() >= 0:
            s.monitor_device = self._outs[self.mon_cb.currentIndex()][0]
        s.monitor = self.c_mon.isChecked()
        for k, v in self.preset_values().items():
            setattr(s, k, v)
        s.f0method = self.f0_cb.currentText()
        s.block_time = self.s_block.value() / 100
        s.extra_time = self.s_extra.value() / 10
        s.headset_aec = self.c_aec.isChecked()
        s.noise_in = self.c_nin.isChecked()
        s.noise_out = self.c_nout.isChecked()
        s.wasapi_exclusive = self.c_excl.isChecked()
        s.sound_volume = self.s_svol.value() / 100
        s.sound_to_monitor = self.c_smon.isChecked()
        s.input_gain_db = self.s_gain.value()
        s.monitor_volume = self.s_mon.value() / 100
        return s

    # ======================================================== tâches
    def busy(self):
        return self.worker is not None and self.worker.isRunning()

    def launch(self, fn, ok, fail=None, progress=None):
        if self.busy():
            self.status.setText("Traitement déjà en cours.")
            return
        self.voice_list.setEnabled(False)
        self.worker = Worker(fn)
        self.worker.finished.connect(lambda:self.voice_list.setEnabled(True))
        self.worker.ok.connect(ok)
        self.worker.fail.connect(lambda m: (fail(m) if fail else None, self.show_error(m)))
        if progress:
            self.worker.progress.connect(progress)
        self.worker.start()

    def show_error(self, msg):
        self.status.setText("Erreur : " + msg.splitlines()[0])
        QMessageBox.critical(self, "VoxShift", msg)

    # ======================================================== actions
    def start_stop(self):
        if self.busy() or self.creator.training or self.creator.recording:
            return
        if self.engine.running:
            self.engine.stop()
            self.set_running(False)
            self.status.setText("Arrêté.")
            return
        try:
            s = self.gather()
        except Exception as e:
            QMessageBox.warning(self, "VoxShift", str(e))
            return
        self.save_cfg()
        self.start_btn.setEnabled(False)
        self.start_btn.setText("Chargement…")
        self.overlay.update_state(loading=True)
        self.status.setText(f"Chargement de « {s.model.name} »…")
        self.launch(lambda w: self.engine.start(s),
                    lambda _: (self.set_running(True), self.status.setText(f"En marche : {s.model.name}")),
                    lambda m: self.set_running(False))

    def set_running(self, on):
        self.studio.loads.clear()
        self.studio.wave.update()
        self.start_btn.setEnabled(True)
        self.start_btn.setText("■  ARRÊTER" if on else "▶︎  DÉMARRER")
        self.start_btn.setProperty("running", "true" if on else "false")
        restyle(self.start_btn)
        self.overlay.update_state(loading=False)
        if not on:
            self.lat_big.setText("—")
            self.lat_lbl.setText("Latence estimée")
            self.studio.reset_test()
        self.update_overlay()

    def toggle_effect(self):
        if self.studio.hold.isChecked():
            return
        self.engine.set_effect(not self.engine.effect_on)
        self.update_fx_btn()
        self.update_overlay()

    def update_fx_btn(self):
        on = self.engine.effect_on
        self.fx_btn.setText("Voix IA active" if on else ("Voix coupée" if self.engine.lock_raw else "Voix réelle"))
        self.fx_btn.setProperty("on", "true" if on else "false")
        restyle(self.fx_btn)

    def run_test(self):
        if not self.engine.running:
            QMessageBox.information(self, "VoxShift", "Démarre d'abord la voix, puis clique sur Test.")
            return
        if self.mon_cb.currentIndex() < 0:
            QMessageBox.information(self, "VoxShift", "Choisis ton casque dans « Casque (t'entendre) ».")
            return
        if self.busy() or self.studio.test_type or not self.engine.effect_on or self.studio.hold.isChecked():
            self.status.setText("Active la voix en mode continu pour comparer.")
            return
        self.studio.test_type = "ab"
        self.engine.record_test(5.0)
        self.test_btn.setEnabled(False)
        self.test_btn.setText("🔴  Parle… (5 s)")

    def on_test_done(self, audio, sr):
        self.studio.finish_test(audio,sr)

    def run_benchmark(self):
        if self.busy():
            return
        try:
            s = self.gather()
        except Exception as e:
            QMessageBox.warning(self, "VoxShift", str(e))
            return
        was_running = self.engine.running
        self.engine.stop()
        self.set_running(False)
        self.boost_btn.setEnabled(False)
        self.bench_bar.setVisible(True)
        self.bench_bar.setValue(0)

        def prog(i, n, txt):
            self.bench_bar.setMaximum(n)
            self.bench_bar.setValue(i)
            self.status.setText(txt)

        def done(res):
            block, extra, comp, report = res
            self.boost_btn.setEnabled(True)
            self.bench_bar.setVisible(False)
            if block is None:
                self.bench_txt.setText(report + "\n\nAucun réglage assez rapide : passe en « fcpe » "
                                                "et désactive l'anti-bruit, puis relance.")
                self.status.setText("Optimisation : trop lent.")
                return
            # Le test réserve déjà 40 % du bloc au 95e percentile.
            self.s_block.setValue(int(round(block * 100)))
            self.s_extra.setValue(int(round(extra * 10)))
            self.bench_txt.setText(report + f"\n\n→ Choisi : bloc {int(self.s_block.value() * 10)} ms "
                                            f"(bloc testé), contexte {extra} s, "
                                            f"calcul p95 ≈ {int(comp)} ms")
            self.save_cfg()
            self.status.setText("Optimisation terminée.")
            if was_running:
                QTimer.singleShot(300, self.start_stop)

        self.launch(lambda w: self.engine.benchmark(s, progress=lambda i, n, t: w.progress.emit(i, n, t)),
                    done, lambda m: (self.boost_btn.setEnabled(True), self.bench_bar.setVisible(False)), prog)

    # ======================================================== soundboard
    def refresh_sounds(self):
        eng.SOUNDS_DIR.mkdir(exist_ok=True)
        self.sounds = eng.scan_sounds()
        while self.snd_grid.count():
            it = self.snd_grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not self.sounds:
            self.snd_grid.addWidget(self.sub("Aucun son. Ajoute des fichiers dans le dossier « sounds »."), 0, 0)
        for i, p in enumerate(self.sounds):
            key = self.cfg["sound_keys"].get(p.name, "")
            b = QPushButton(p.stem[:22] + (f"\n[{key}]" if key else ""))
            b.setObjectName("snd")
            b.setToolTip(p.name)
            b.clicked.connect(lambda _=False, path=p: self.play_sound(path))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _pos, path=p: self.set_sound_key(path))
            self.snd_grid.addWidget(b, i // 3, i % 3)
        self.register_hotkeys()

    def play_sound(self, path):
        try:
            if not self.engine.play_sound(path):
                self.status.setText("Démarre la voix pour utiliser le soundboard (les sons passent dans le micro virtuel).")
        except Exception as e:
            self.status.setText(f"Son illisible : {path.name} ({e})")

    def set_sound_key(self, path):
        cur = self.cfg["sound_keys"].get(path.name, "")
        key, ok = QInputDialog.getText(self, "Raccourci", f"Raccourci pour « {path.stem} »\n"
                                       "(ex : ctrl+1, alt+f1 — vide = aucun)", text=cur)
        if not ok:
            return
        key = key.strip().lower()
        if key:
            self.cfg["sound_keys"][path.name] = key
        else:
            self.cfg["sound_keys"].pop(path.name, None)
        self.save_cfg()
        self.refresh_sounds()

    # ======================================================== raccourcis
    def register_hotkeys(self):
        if keyboard is None:
            if SELFTEST:return
            self.status.setText("Module « keyboard » absent : raccourcis désactivés.")
            return
        try:
            keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        binds = [(self.hk_fx.text(), "fx"), (self.hk_next.text(), "next"),
                 (self.hk_prev.text(), "prev"), (self.hk_stop.text(), "stop")]
        names = {p.name for p in getattr(self, "sounds", [])}
        binds += [(k, "snd:" + n) for n, k in self.cfg.get("sound_keys", {}).items() if n in names]
        bad = []
        for key, act in binds:
            key = key.strip().lower()
            if not key:
                continue
            try:
                keyboard.add_hotkey(key, self.bridge.action.emit, args=(act,))
            except Exception:
                bad.append(key)
        try:
            if self.studio.panic_key.text().strip():
                keyboard.add_hotkey(self.studio.panic_key.text().strip(),self.bridge.action.emit,args=("panic",))
            keyboard.add_hotkey("ctrl+alt+v",self.bridge.action.emit,args=("wheel",))
            if self.studio.hold.isChecked():
                key=self.studio.key.text().strip()
                keyboard.add_hotkey(key,self.bridge.action.emit,args=("down",))
                keyboard.add_hotkey(key,self.bridge.action.emit,args=("up",),trigger_on_release=True)
        except Exception:
            bad.append("Couper tout / maintien / roue")
        if bad:
            self.status.setText("Raccourci invalide : " + ", ".join(bad))

    def on_action(self, act):
        if act in ("enable","mute","down","up"):
            if act in ("down","up") and not self.studio.hold.isChecked():
                return
            if act=="enable" and self.studio.hold.isChecked():
                return
            if act=="mute":
                self.studio.safe.setChecked(True)
            self.engine.set_effect(act in ("enable","down"))
            self.update_fx_btn()
            self.update_overlay()
        elif act=="panic":
            self.studio.panic_btn.toggle()
        elif act=="wheel":
            self.studio.wheel()
        elif act == "fx":
            self.toggle_effect()
        elif act == "next":
            self.step_voice(1)
        elif act == "prev":
            self.step_voice(-1)
        elif act == "stop":
            self.engine.stop_sounds()
        elif act.startswith("snd:"):
            p = eng.SOUNDS_DIR / act[4:]
            if p.exists():
                self.play_sound(p)

    # ======================================================== divers
    def open_dir(self, p):
        p.mkdir(exist_ok=True)
        if hasattr(os, "startfile"):
            os.startfile(str(p))

    def update_overlay(self, *_):
        if not hasattr(self, "c_ov"):
            return
        m = self.current_model()
        self.overlay.lock_raw = self.engine.lock_raw
        self.overlay.panic = self.engine.panic
        self.overlay.corner = self.ov_pos.currentText()
        self.overlay.update_state(running=self.engine.running, on=self.engine.effect_on,
                                  voice=m.name if m else "")
        if self.c_ov.isChecked():
            self.overlay.place()
            self.overlay.show()
        else:
            self.overlay.hide()

    def on_stats(self, ms, load, lat):
        self.studio.stats(ms,load,lat)
        self.overlay.update_state(ms=lat)
        self.lat_big.setText(f"~{lat} ms")
        self.lat_lbl.setText(f"Calcul {ms} ms  ·  bloc {load:.0%}")

    def on_error(self, msg):
        if msg != self._last_err:
            self._last_err = msg
            print(msg)
            self.status.setText("Erreur audio : " + msg.strip().splitlines()[-1][:140])

    def closeEvent(self, e):
        if self.busy():
            self.status.setText("Attends la fin du traitement avant de fermer.")
            e.ignore()
            return
        if not self.creator.can_close():
            e.ignore()
            return
        self.studio.close()
        self.store_preset()
        self.save_cfg()
        self.engine.stop()
        self.overlay.close()
        if keyboard is not None:
            try:
                keyboard.unhook_all_hotkeys()
            except Exception:
                pass
        if self.upd_worker is not None:
            if not self.upd_worker.wait(2000):
                self.upd_worker.terminate()
                self.upd_worker.wait(1000)
        # pas d'installation pendant l'arrêt de Windows : elle serait coupée au milieu
        if self.upd_ready and not self.session_ending and (self.upd_relaunch or self.c_upd.isChecked()):
            try:
                updater.launch_apply(self.upd_relaunch)
            except Exception:
                traceback.print_exc()
        super().closeEvent(e)


def main():
    eng.MODELS_DIR.mkdir(exist_ok=True)
    eng.SOUNDS_DIR.mkdir(exist_ok=True)
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(QSS + STYLE)
    if ICON_PATH.exists():
        app.setWindowIcon(QIcon(str(ICON_PATH)))
    if SELFTEST:
        global keyboard
        keyboard = None                     # pas de raccourcis globaux pendant le test
    w = Main()
    if SELFTEST:
        print("Démarrage OK, version", VERSION)
        sys.stdout.flush()
        # sortie immédiate : décharger CUDA et Qt en plein vol fait planter Windows et fausse le résultat
        import ctypes
        k = ctypes.WinDLL("kernel32")
        k.GetCurrentProcess.restype = ctypes.c_void_p
        k.TerminateProcess(ctypes.c_void_p(k.GetCurrentProcess()), 0)

    def bring_front():
        while _server and _server.hasPendingConnections():
            _server.nextPendingConnection().deleteLater()
        w.setWindowState(w.windowState() & ~Qt.WindowMinimized)
        w.show()
        w.raise_()
        w.activateWindow()

    if _server:
        _server.newConnection.connect(bring_front)
    if _splash:
        _splash.close()
    try:
        shell.brand_window(int(w.winId()))
        if shell.EXE.exists() and not w.cfg.get("exe_shortcut"):
            shell.update_shortcuts()
            w.cfg["exe_shortcut"] = True
    except Exception:
        traceback.print_exc()               # purement visuel : ne doit jamais empêcher l'ouverture
    bring_front()
    w.start_updates()
    sys.excepthook = sys.__excepthook__
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
