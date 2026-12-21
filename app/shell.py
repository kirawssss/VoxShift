"""Intégration à Windows : icône de la barre des tâches et raccourcis vers VoxShift.exe."""

import ctypes as C
import subprocess
from pathlib import Path

from capture import GUID, _call, _release

ROOT = Path(__file__).resolve().parent.parent
EXE = ROOT / "VoxShift.exe"
APP_ID = "kirawssss.VoxShift"


class _Key(C.Structure):
    _fields_ = [("fmtid", GUID), ("pid", C.c_ulong)]


class _Variant(C.Structure):
    _fields_ = [("vt", C.c_ushort), ("r", C.c_ushort * 3), ("text", C.c_wchar_p), ("pad", C.c_void_p)]


def brand_window(hwnd):
    """Épingler la fenêtre à la barre des tâches épingle VoxShift.exe, et pas Python."""
    if not EXE.exists():
        return
    get = C.WinDLL("shell32").SHGetPropertyStoreForWindow
    get.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p]
    store = C.c_void_p()
    if get(hwnd, C.byref(GUID("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99")), C.byref(store)) < 0:
        return
    try:
        fmt = GUID("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")
        # commande, icône, nom affiché, identifiant de l'application
        for pid, text in ((2, f'"{EXE}"'), (3, f"{EXE},0"), (4, "VoxShift"), (5, APP_ID)):
            _call(store, 6, C.byref(_Key(fmt, pid)), C.byref(_Variant(vt=31, text=text)),
                  types=(C.c_void_p, C.c_void_p))
        _call(store, 7)
    finally:
        _release(store)


def update_shortcuts():
    """Fait pointer les raccourcis déjà présents vers VoxShift.exe (n'en crée pas de nouveaux)."""
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                      str(ROOT / "tools" / "setup" / "make_shortcuts.ps1"), "-ExistingOnly"],
                     creationflags=0x08000000, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
