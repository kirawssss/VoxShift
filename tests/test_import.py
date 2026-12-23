"""Import de fichiers par l'interface. Usage : test_import.py DOSSIER_DE_FICHIERS [DOSSIER_2] [--shot IMAGE]"""

import os, sys, tempfile, time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path[:0] = [str(Path("app").resolve()), str(Path("training").resolve())]
import main as m, voice_creator as V, soundfile as sf
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent, QFontDatabase

args = sys.argv[1:]
shot = args[args.index("--shot") + 1] if "--shot" in args else None
sources = [Path(a) for a in args[:args.index("--shot") if shot else None]]
sys.argv.append("--selftest")
m.keyboard = None
app = m.QApplication([])
for f in ("segoeui.ttf", "segoeuib.ttf", "seguisym.ttf", "seguiemj.ttf", "segmdl2.ttf"):
    QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f)
app.setStyleSheet(m.QSS + m.STYLE)
with tempfile.TemporaryDirectory() as d:
    base = Path(d)
    m.CONFIG_PATH, m.eng.MODELS_DIR = base / "config.json", base / "models"
    V.RECORDINGS_DIR, V.CHECKPOINTS_DIR = base / "rec", base / "ck"
    m.eng.MODELS_DIR.mkdir()
    w = m.Main()
    w.c_ov.setChecked(False)
    w.show()
    c = w.creator

    def drop(paths):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
        c.dropEvent(QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))
        end, frames = time.time() + 60, 0
        while c.importing and time.time() < end:
            app.processEvents()
            frames += 1
            time.sleep(0.005)
        for _ in range(20):
            app.processEvents()
        assert not c.importing
        print("->", c.rec_info.text())
        return frames

    before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for s in sources for p in s.iterdir()}
    drop(sources[:1])
    assert "nom" in c.rec_info.text() and not c.import_btn.isEnabled()
    c.name.setText("Essai")
    assert c.import_btn.isEnabled()
    assert drop(sources[:1]) > 50, "la fenêtre doit rester vivante"
    folder = V.RECORDINGS_DIR / "Essai"
    first = sorted(f.name for f in folder.iterdir())
    print(first)
    drop(sources[:1])
    assert sorted(f.name for f in folder.iterdir()) == first, "pas de doublon au second import"
    if len(sources) > 1:
        drop(sources[1:])
        assert len(list(folder.iterdir())) == len(first) + 1, "même nom, autre contenu : les deux sont gardés"
    assert not list(folder.glob(".import*"))
    assert before == {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in before}, "originaux intacts"
    import train_voice as t
    files = t.audio_files(folder)
    for f in files:
        assert sf.info(str(f)).duration > 1
    clips = t.load_clips(folder)
    print(len(files), "fichiers lus par l'entraînement,", len(clips), "extraits")
    assert clips
    if shot:
        w.resize(1220, 900)
        w.studio.goto(4)
        app.processEvents()
        w.grab().save(shot)
    w.close()
print("Import OK")
