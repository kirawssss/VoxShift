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
    "SegUIVar.ttf",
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
    # réglages de l'accueil reliés, volume mémorisé par voix
    w.s_vol.setValue(4)
    w.voice_list.setCurrentRow(1)
    assert w.s_vol.value() == 0
    w.voice_list.setCurrentRow(3)
    assert w.s_vol.value() == 4 and w.preset_values()["trim_db"] == 4
    for on in (True, False):
        w.studio.hear.click() if w.studio.hear.isChecked() != on else None
        assert w.c_mon.isChecked() == on and w.engine.s.monitor == on
    w.s_mon.setValue(40)
    assert w.engine.s.monitor_volume == 0.4
    w.save_cfg()
    w.s_mon.setValue(100)
    w.cfg = w.load_cfg()
    w.apply_cfg()
    assert w.s_mon.value() == 40, "volume du retour gardé"
    w.on_action("panic")
    assert w.engine.panic and w.overlay.panic
    w.on_action("panic")
    assert not w.engine.panic
    if "--shots" in sys.argv:
        import math, numpy as np
        folder = Path(sys.argv[sys.argv.index("--shots") + 1])
        w.resize(1220, 800)
        w.studio.goto(0)
        w.engine.history.extend((abs(math.sin(i / 9)) * (0.5 + 0.3 * math.sin(i)), abs(math.sin(i / 9 - 1)) * 0.6)
                                for i in range(320))
        for name, run in (("veille", False), ("direct", True)):
            w.engine.running = run
            app.processEvents()
            w.studio.tick()
            app.processEvents()
            w.grab().save(str(folder / f"{name}.png"))
        w.resize(960, 640)
        app.processEvents()
        w.studio.tick()
        app.processEvents()
        w.grab().save(str(folder / "petit.png"))
        w.engine.running = False
        w.resize(1220, 800)
        for theme, pages in ((0, range(1, 8)), (1, (0,)), (2, (0,))):
            w.studio.theme.setCurrentIndex(theme)
            for page in pages:
                w.studio.goto(page)
                w.studio.fade.anim.stop() if w.studio.fade.anim else None
                w.studio.fade.hide()
                w.studio.rail.anim.stop() if w.studio.rail.anim else None
                w.studio.rail.t = 1.0
                app.processEvents()
                w.studio.tick()
                app.processEvents()
                w.grab().save(str(folder / f"t{theme}_p{page}.png"))
        w.studio.theme.setCurrentIndex(0)
        w.studio.goto(0)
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
