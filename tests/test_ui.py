from pathlib import Path
import sys, os, tempfile

os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, str(Path("app").resolve()))
sys.argv.append("--selftest")
import main as m

m.keyboard = None
app = m.QApplication([])
from PySide6.QtGui import QFontDatabase

for f in (
    "segoeui.ttf",
    "segoeuib.ttf",
    "segmdl2.ttf",
    "seguisb.ttf",
    "seguisym.ttf",
    "seguiemj.ttf",
    "arial.ttf",
):
    print(f, QFontDatabase.addApplicationFont("C:/Windows/Fonts/" + f))
app.setStyleSheet(m.QSS + m.STYLE)
with tempfile.TemporaryDirectory() as d:
    base = Path(d)
    m.CONFIG_PATH = base / "config.json"
    m.eng.MODELS_DIR = base / "models"
    for j, name in enumerate(["Lyra", "Orion", "Sora", "Kane", "Ember", "Atlas", "Mika", "Nox"]):
        p = m.eng.MODELS_DIR / name
        p.mkdir(parents=True)
        (p / (name + ".pth")).touch()
        if j % 3 != 1:
            (p / "added_demo.index").touch()
    w = m.Main()
    w.c_ov.setChecked(False)
    w.show()
    for page in [0, 1, 2, 3, 4, 5, 6, 7]:
        w.studio.goto(page)
        app.processEvents()
        w.studio.tick()
        app.processEvents()
        print(page, w.width(), w.height(), w.studio.stack.currentWidget().width())
    w.studio.goto(0)
    w.resize(960, 640)
    app.processEvents()
    w.studio.tick()
    app.processEvents()
    assert len(w.models) == 8
    w.studio.favorite()
    w.studio.only.setChecked(True)
    assert w.voice_list.isRowHidden(1)
    w.studio.only.setChecked(False)
    w.voice_list.setCurrentRow(3)
    assert w.current_model().name == w.models[3].name
    w.studio.hold.setChecked(True)
    w.on_action("down")
    assert w.engine.effect_on
    w.on_action("up")
    assert not w.engine.effect_on
    w.studio.theme.setCurrentIndex(1)
    w.studio.wheel()
    w.studio.popup.close()
    w.studio.goto(0)
    w.studio.hold.setChecked(False)
    w.studio.only.setChecked(False)
    w.studio.theme.setCurrentIndex(0)
    w.resize(1220, 800)

    def finish():
        w.studio.tick()
        app.processEvents()
        print("closing")
        w.close()

    m.QTimer.singleShot(500, finish)
    print("Qt exit", app.exec())
    assert m.CONFIG_PATH.exists()
    print("UI OK")
