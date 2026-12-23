"""Onglet « Créer une voix » : enregistre le son d'une application puis en fait un modèle."""

import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import soundfile as sf
import torch
from PySide6.QtCore import QFileInfo, QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import (
    QComboBox, QFileDialog, QFileIconProvider, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QVBoxLayout, QWidget,
)

import audio_import
import capture
import engine as eng
from glass import Switch

RECORDINGS_DIR = eng.ROOT / "training" / "recordings"
CHECKPOINTS_DIR = eng.ROOT / "training" / "checkpoints"
TRAINER = eng.ROOT / "training" / "train_voice.py"
QUALITIES = [("Rapide (pour essayer)", 1500), ("Normale", 4000), ("Poussée (plus long)", 8000)]
RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{i}" for p in ("com", "lpt") for i in range(1, 10))}


def clean_name(text):
    """Nom utilisable comme dossier Windows, ou chaîne vide. Sans accents : faiss ne sait pas les ouvrir."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", text).strip(" .")[:40].strip(" .")
    return "" if name.lower() in RESERVED else name


def duration(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {s:02d} s"


def recorded_seconds(name):
    total = 0.0
    if name:
        for f in (RECORDINGS_DIR / name).glob("*.*"):
            try:
                total += sf.info(str(f)).duration
            except Exception:
                pass
    return total


def saved_steps(name):
    """Étapes déjà faites pour cette voix, 0 s'il n'y a rien à reprendre."""
    d = CHECKPOINTS_DIR / name
    try:
        if name and (d / "etat.pt").is_file():
            return int(json.loads((d / "etat.json").read_text(encoding="utf-8"))["step"])
    except (OSError, ValueError, KeyError):
        pass
    return 0


class VoiceCreator(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.windows = []
        self.recorder = None
        self.proc = None
        self._buf = b""
        self._error = ""
        self._finished_name = ""
        self._cancelled = self._paused = False
        self.importing = False
        self.setAcceptDrops(True)
        self.build()
        self.refresh_windows()
        self.update_state()
        self.timer = QTimer(self, interval=80, timeout=self.tick)

    # ================================================================ UI
    def build(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 8, 0, 0)
        lay.setSpacing(12)
        main = self.main

        rc, rl = main.card("1. Enregistrer ou importer la voix")
        g = QGridLayout()
        g.setColumnStretch(1, 1)
        g.addWidget(QLabel("Nom de la voix"), 0, 0)
        self.name = QLineEdit()
        self.name.setPlaceholderText("ex : MaVoix")
        self.name.textChanged.connect(self.update_state)
        g.addWidget(self.name, 0, 1, 1, 2)
        g.addWidget(QLabel("Application"), 1, 0)
        self.app_cb = QComboBox()
        self.app_cb.setMinimumContentsLength(20)
        self.app_cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        g.addWidget(self.app_cb, 1, 1)
        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setToolTip("Actualiser la liste des fenêtres")
        self.refresh_btn.clicked.connect(self.refresh_windows)
        g.addWidget(self.refresh_btn, 1, 2)
        g.addWidget(QLabel("Niveau"), 2, 0)
        self.level = QProgressBar()
        self.level.setRange(-60, 0)
        self.level.setValue(-60)
        self.level.setTextVisible(False)
        self.level.setFixedHeight(12)
        g.addWidget(self.level, 2, 1, 1, 2)
        rl.addLayout(g)
        row = QHBoxLayout()
        self.rec_btn = QPushButton("⏺  Enregistrer")
        self.rec_btn.clicked.connect(self.toggle_record)
        row.addWidget(self.rec_btn, 1)
        self.import_btn = QPushButton("📥  Importer des fichiers")
        self.import_btn.setToolTip("Un ou plusieurs fichiers audio ou vidéo que tu as déjà. "
                                   "Tu peux aussi les glisser ici. Les originaux ne sont pas modifiés.")
        self.import_btn.clicked.connect(self.choose_files)
        row.addWidget(self.import_btn, 1)
        self.dir_btn = QPushButton("📂 Enregistrements")
        self.dir_btn.clicked.connect(self.open_recordings)
        row.addWidget(self.dir_btn)
        rl.addLayout(row)
        self.rec_info = main.sub("")
        rl.addWidget(self.rec_info)
        rl.addWidget(main.sub("Tu as déjà des fichiers (mp3, wav, m4a, vidéo…) ? Importe-les, ou glisse-les sur cette page : "
                              "pas besoin de refaire un enregistrement."))
        rl.addWidget(main.sub("Dans un navigateur, tous les onglets sont captés : garde un seul onglet avec du son. "
                              "Il faut une seule personne qui parle, sans musique. Vise 10 min ou plus, "
                              "en une ou plusieurs prises."))
        lay.addWidget(rc)

        tc, tl = main.card("2. Créer le modèle")
        q = QHBoxLayout()
        q.addWidget(QLabel("Qualité"))
        self.quality = QComboBox()
        self.quality.addItems([n for n, _ in QUALITIES])
        self.quality.setCurrentIndex(1)
        self.quality.currentIndexChanged.connect(self.update_state)
        q.addWidget(self.quality, 1)
        tl.addLayout(q)
        self.smart = Switch("Validation tous les 500 pas · meilleur modèle et arrêt anticipé")
        self.smart.setChecked(True)
        self.clean = Switch("Réduire le bruit de fond avant analyse")
        self.cache = Switch("Réutiliser les analyses HuBERT et RMVPE sur ce PC")
        self.cache.setChecked(True)
        for option in (self.smart,self.clean,self.cache):
            tl.addWidget(option)
        self.consent = Switch("C'est ma voix, ou la personne est d'accord")
        self.name.textChanged.connect(lambda _:self.consent.setChecked(False))
        self.consent.toggled.connect(self.update_state)
        tl.addWidget(self.consent)
        row2 = QHBoxLayout()
        self.train_btn = QPushButton("✨  Créer la voix")
        self.train_btn.setObjectName("boost")
        self.train_btn.clicked.connect(lambda: self.start_training())
        row2.addWidget(self.train_btn, 1)
        self.fresh_btn = QPushButton("Repartir de zéro")
        self.fresh_btn.setToolTip("Oublie l'entraînement sauvegardé et recommence avec les enregistrements actuels")
        self.fresh_btn.clicked.connect(lambda: self.start_training(fresh=True))
        row2.addWidget(self.fresh_btn)
        self.stop_btn = QPushButton("⏸  Arrêter et garder")
        self.stop_btn.setToolTip("Crée la voix avec ce qui est déjà appris. Tu pourras reprendre l'entraînement plus tard.")
        self.stop_btn.clicked.connect(self.stop_training)
        row2.addWidget(self.stop_btn)
        self.cancel_btn = QPushButton("Annuler")
        self.cancel_btn.clicked.connect(self.cancel_training)
        row2.addWidget(self.cancel_btn)
        tl.addLayout(row2)
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        tl.addWidget(self.bar)
        self.train_info = main.sub("")
        tl.addWidget(self.train_info)
        lay.addWidget(tc)
        lay.addStretch()

    @property
    def training(self):
        return self.proc is not None

    @property
    def recording(self):
        return self.recorder is not None

    def update_state(self, *_):
        name = clean_name(self.name.text())
        secs = recorded_seconds(name) if not self.recording else 0
        free = not self.recording and not self.training and not self.importing
        self.name.setEnabled(free)
        self.app_cb.setEnabled(not self.recording)
        self.refresh_btn.setEnabled(not self.recording)
        self.rec_btn.setEnabled(self.recording or (bool(name) and free))
        self.import_btn.setEnabled(free and bool(name) and not self.importing)
        self.rec_btn.setText("■  Arrêter l'enregistrement" if self.recording else "⏺  Enregistrer")
        self.quality.setEnabled(free)
        for option in (self.smart,self.clean,self.cache):
            option.setEnabled(free)
        self.consent.setEnabled(free)
        done, goal = saved_steps(name), QUALITIES[self.quality.currentIndex()][1]
        ready = free and secs > 0 and self.consent.isChecked()
        exists = any(m.name.lower() == name.lower() for m in getattr(self.main, "models", []))
        self.train_btn.setEnabled(ready and (done < goal or not exists))
        self.train_btn.setText(f"▶  Reprendre à {100 * done // goal} %" if 0 < done < goal else "✨  Créer la voix")
        self.fresh_btn.setVisible(done > 0 and not self.training)
        self.fresh_btn.setEnabled(ready)
        if not self.training:
            if done >= goal and exists:
                self.train_info.setText(f"Entraînement déjà fait ({done} étapes). Choisis une qualité plus haute pour le "
                                        "continuer, ou repars de zéro.")
            elif done >= goal:
                self.train_info.setText("Entraînement terminé, il reste à créer la voix.")
            elif done:
                self.train_info.setText(f"Entraînement en pause : {done} étapes sur {goal}. Les enregistrements ajoutés "
                                        "depuis seront pris en compte.")
            else:
                self.train_info.setText("")
        self.stop_btn.setVisible(self.training)
        self.cancel_btn.setVisible(self.training)
        self.bar.setVisible(self.training)
        if not self.recording:
            self.level.setValue(-60)
            if not name:
                self.rec_info.setText("Donne un nom à la voix pour commencer.")
            elif secs:
                self.rec_info.setText(f"Déjà enregistré pour « {name} » : {duration(secs)}.")
            else:
                self.rec_info.setText("Lance la vidéo ou l'appel, puis clique sur Enregistrer.")

    def refresh_windows(self):
        cur = self.app_cb.currentData()
        self.windows = capture.list_windows()
        icons = QFileIconProvider()
        self.app_cb.clear()
        for w in self.windows:
            self.app_cb.addItem(icons.icon(QFileInfo(w.exe)), f"[{w.app}] {w.title}", (w.pid, w.title))
        i = next((i for i, w in enumerate(self.windows) if (w.pid, w.title) == cur), -1)
        if i < 0 and cur:       # le titre d'un onglet change souvent : même application
            i = next((i for i, w in enumerate(self.windows) if w.pid == cur[0]), -1)
        if i >= 0:
            self.app_cb.setCurrentIndex(i)

    def open_recordings(self):
        d = RECORDINGS_DIR / clean_name(self.name.text())
        d.mkdir(parents=True, exist_ok=True)
        self.main.open_dir(d)

    # ============================================================ import
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        e.acceptProposedAction()
        self.import_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def choose_files(self):
        kinds = " ".join(f"*{x}" for x in sorted(audio_import.SUPPORTED))
        files, _ = QFileDialog.getOpenFileNames(self, "Choisis un ou plusieurs fichiers", "",
                                                f"Audio et vidéo ({kinds})")
        self.import_files(files)

    def import_files(self, paths):
        name, main = clean_name(self.name.text()), self.main
        if not paths:
            return
        if not name:
            self.rec_info.setText("Donne d'abord un nom à la voix, puis importe tes fichiers.")
            self.name.setFocus()
            return
        if self.recording or self.training or self.importing or main.busy():
            self.rec_info.setText("Attends la fin de l'opération en cours, puis réessaie.")
            return
        files, ignored = audio_import.collect(paths)
        if not files:
            self.rec_info.setText("Aucun fichier audio ou vidéo reconnu.")
            return
        self.importing = True
        self.update_state()

        def finish(text):
            self.importing = False
            self.update_state()
            self.rec_info.setText(text)

        def done(result):
            added, again, failed, seconds = result
            parts = [f"✓ {added} fichier{'s' * (added > 1)} importé{'s' * (added > 1)} ({duration(seconds)})."] \
                if added else ["Aucun nouveau fichier importé."]
            if again:
                parts.append(f"{again} déjà présent{'s' * (again > 1)}.")
            if ignored:
                parts.append(f"{ignored} ignoré{'s' * (ignored > 1)} (pas de l'audio).")
            if failed:
                parts.append("Refusé : " + ", ".join(f"{n} ({why})" for n, why in failed[:3])
                             + (f" et {len(failed) - 3} autres" if len(failed) > 3 else "") + ".")
            parts.append(f"Total pour « {name} » : {duration(recorded_seconds(name))}.")
            finish(" ".join(parts))

        main.launch(lambda w: audio_import.import_files(files, RECORDINGS_DIR / name, w.progress.emit),
                    done, lambda _: finish("L'import a échoué."),
                    lambda i, n, text: self.rec_info.setText(f"{text} ({i + 1}/{n})…"))

    # ==================================================== enregistrement
    def toggle_record(self):
        if self.recording:
            self.stop_record()
            return
        name, i = clean_name(self.name.text()), self.app_cb.currentIndex()
        if not name or i < 0:
            return
        d = RECORDINGS_DIR / name
        d.mkdir(parents=True, exist_ok=True)
        path = d / time.strftime("prise_%Y%m%d_%H%M%S.wav")
        rec = capture.AppRecorder(self.windows[i].pid, str(path))
        try:
            rec.start()
        except Exception as e:
            path.unlink(missing_ok=True)
            self.main.show_error(f"Impossible d'enregistrer cette application : {e}")
            return
        self.recorder = rec
        self.timer.start()
        self.update_state()

    def stop_record(self):
        rec, self.recorder = self.recorder, None
        self.timer.stop()
        rec.stop()
        if rec.voice_seconds < 0.5:         # prise vide : on ne garde pas un fichier muet
            Path(rec.path).unlink(missing_ok=True)
        self.update_state()
        if rec.error:
            self.main.show_error(f"L'enregistrement s'est arrêté : {rec.error}")
        elif rec.voice_seconds < 0.5:
            self.rec_info.setText("Aucun son reçu de cette application, prise non gardée. "
                                  "Vérifie qu'elle joue bien du son.")

    def tick(self):
        r = self.recorder
        if r is None:
            return
        if r.error:
            self.stop_record()
            return
        self.level.setValue(int(max(-60, min(0, r.level_db))))
        txt = f"🔴 {duration(r.seconds)} enregistrées, dont {duration(r.voice_seconds)} avec du son."
        if r.seconds > 4 and r.voice_seconds < 0.5 or r.seconds == 0:
            txt += " Aucun son reçu pour l'instant."
        self.rec_info.setText(txt)

    # ====================================================== entraînement
    def start_training(self, fresh=False):
        name = clean_name(self.name.text())
        main = self.main
        if not name or self.training or self.recording or main.busy() or not self.consent.isChecked():
            return
        resume = not fresh and saved_steps(name) > 0
        if fresh:
            ask = f"Oublier l'entraînement sauvegardé de « {name} » et recommencer ? La voix actuelle reste " \
                  "utilisable jusqu'à la fin du nouvel entraînement."
        elif not resume and any(m.name.lower() == name.lower() for m in main.models):
            ask = f"La voix « {name} » existe déjà. La remplacer ?"
        else:
            ask = ""
        if ask and QMessageBox.question(self, "VoxShift", ask) != QMessageBox.Yes:
            return
        if main.engine.running:
            main.engine.stop()
            main.set_running(False)
        main.engine.spare = None
        main.engine.rvc = None              # libère la mémoire de la carte graphique
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        self._buf, self._error, self._finished_name = b"", "", ""
        self.manual_stop = False
        self._cancelled = self._paused = False
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONWARNINGS", "ignore")
        p = QProcess(self)
        p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.MergedChannels)
        p.setWorkingDirectory(str(eng.ROOT))
        p.readyReadStandardOutput.connect(self.read_output)
        p.finished.connect(self.training_finished)
        p.errorOccurred.connect(self.training_failed_to_start)
        self.proc = p
        self.bar.setRange(0, 0)
        self.train_info.setText("Démarrage…")
        self.update_state()
        main.update_training(True)
        p.start(str(Path(sys.executable).with_name("python.exe")),
                [str(TRAINER), "--audio", str(RECORDINGS_DIR / name), "--name", name,
                 "--steps", str(QUALITIES[self.quality.currentIndex()][1])] + (["--fresh"] if fresh else [])
                + (["--smart"] if self.smart.isChecked() else [])
                + (["--clean"] if self.clean.isChecked() else [])
                + ([] if self.cache.isChecked() else ["--no-cache"]))

    def read_output(self):
        self._buf += bytes(self.proc.readAllStandardOutput())
        *lines, self._buf = self._buf.split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", "replace").rstrip()
            if not line.startswith("@{"):
                if line:
                    print("[création]", line)
                continue
            m = json.loads(line[1:])
            if m["stage"] == "error":
                self._error = m["text"]
            elif m["stage"] == "done":
                self._finished_name = m["name"]
            elif m["stage"] == "paused":
                self._paused = True
            else:
                self.bar.setRange(0, m["total"])
                self.bar.setValue(m["done"])
                txt = m["text"]
                if m["total"]:
                    txt += f" : {100 * m['done'] // m['total']} %"
                if m.get("eta") is not None:
                    txt += f", encore {duration(m['eta'])} environ"
                self.train_info.setText(txt + ("" if m["stage"] == "train" else "…"))

    def stop_training(self):
        self.manual_stop = True
        if self.training:
            self.proc.write(b"stop\n")
            self.stop_btn.setEnabled(False)
            self.train_info.setText("Arrêt en cours, la voix va être sauvegardée…")

    def cancel_training(self):
        if self.training and QMessageBox.question(
                self, "VoxShift", "Annuler ? Ce qui a été appris depuis la dernière sauvegarde (10 min au plus) "
                                  "sera perdu. Pour tout garder, utilise plutôt « Arrêter et garder ».") == QMessageBox.Yes:
            self.kill()

    def kill(self):
        if self.training:
            self._cancelled = True
            self.proc.kill()

    def training_failed_to_start(self, err):
        if err == QProcess.FailedToStart:
            self._error = "Impossible de lancer Python pour l'entraînement."
            self.training_finished()

    def training_finished(self, *_):
        if self.proc is None:
            return
        self.read_output()
        self.proc.deleteLater()
        self.proc = None
        self.stop_btn.setEnabled(True)
        self.update_state()
        self.main.update_training(False)
        if not self._finished_name or self.manual_stop:
            self.chain=False
        if self._cancelled:
            self.train_info.setText("Création annulée. " + self.train_info.text())
        elif self._paused:
            pass                                # update_state affiche déjà où on en est
        elif self._finished_name:
            self.main.voice_created(self._finished_name)
            if getattr(self,"chain",False) and not getattr(self,"manual_stop",False):
                QTimer.singleShot(500,lambda:self.main.studio.next_job() if self.chain else None)
            self.update_state()                 # la voix est maintenant dans la liste
            self.train_info.setText(f"✓ « {self._finished_name} » est dans ta liste de voix.")
        else:
            self.train_info.setText("La création a échoué.")
            self.main.show_error(self._error or "La création de la voix a échoué (détails dans voxshift.log).")

    # ========================================================= fermeture
    def can_close(self):
        if self.training and QMessageBox.question(
                self, "VoxShift", "Une voix est en cours de création. Mettre l'entraînement en pause et quitter ? "
                                  "Tu pourras le reprendre plus tard.") != QMessageBox.Yes:
            return False
        if self.recording:
            self.stop_record()
        if self.training:
            self.proc.blockSignals(True)
            self.train_info.setText("Sauvegarde de l'entraînement…")
            self.train_info.repaint()
            self.proc.write(b"pause\n")
            if not self.proc.waitForFinished(25000):    # encore en préparation : rien de nouveau à garder
                self.proc.kill()
                self.proc.waitForFinished(3000)
        return True
