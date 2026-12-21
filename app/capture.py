"""Capture le son d'une seule application (comme « Capture audio d'application » d'OBS).

Utilise le « process loopback » de Windows (Windows 10 2004 ou plus récent) : seul le son
du programme choisi et de ses sous-processus est enregistré, pas celui du reste du PC.
"""

import ctypes as C
import os
import threading
import time
from ctypes import wintypes as W
from dataclasses import dataclass

import numpy as np
import soundfile as sf

SR = 48000
CHANNELS = 2

user32 = C.WinDLL("user32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
dwmapi = C.WinDLL("dwmapi")
ole32 = C.WinDLL("ole32")

kernel32.OpenProcess.restype = W.HANDLE
kernel32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
kernel32.CloseHandle.argtypes = [W.HANDLE]
kernel32.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)]
kernel32.CreateToolhelp32Snapshot.restype = W.HANDLE
kernel32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
kernel32.CreateEventW.restype = W.HANDLE
kernel32.CreateEventW.argtypes = [C.c_void_p, W.BOOL, W.BOOL, W.LPCWSTR]
kernel32.WaitForSingleObject.argtypes = [W.HANDLE, W.DWORD]
user32.GetWindowTextLengthW.argtypes = [W.HWND]
user32.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
user32.GetWindowThreadProcessId.argtypes = [W.HWND, C.POINTER(W.DWORD)]
user32.IsWindowVisible.argtypes = [W.HWND]
dwmapi.DwmGetWindowAttribute.argtypes = [W.HWND, W.DWORD, C.c_void_p, W.DWORD]
ENUMPROC = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
user32.EnumWindows.argtypes = [ENUMPROC, W.LPARAM]
user32.EnumChildWindows.argtypes = [W.HWND, ENUMPROC, W.LPARAM]


# ------------------------------------------------------- fenêtres ouvertes
@dataclass
class AppWindow:
    title: str
    exe: str        # chemin complet
    pid: int        # processus racine de l'application

    @property
    def app(self):
        return os.path.splitext(os.path.basename(self.exe))[0] or "?"


class _PROCESSENTRY32W(C.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", C.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", W.LONG), ("dwFlags", W.DWORD),
                ("szExeFile", W.WCHAR * 260)]


kernel32.Process32FirstW.argtypes = [W.HANDLE, C.POINTER(_PROCESSENTRY32W)]
kernel32.Process32NextW.argtypes = [W.HANDLE, C.POINTER(_PROCESSENTRY32W)]


def _processes():
    """{pid: (pid parent, nom.exe)}"""
    out = {}
    snap = kernel32.CreateToolhelp32Snapshot(2, 0)
    e = _PROCESSENTRY32W(dwSize=C.sizeof(_PROCESSENTRY32W))
    ok = kernel32.Process32FirstW(snap, C.byref(e))
    while ok:
        out[e.th32ProcessID] = (e.th32ParentProcessID, e.szExeFile.lower())
        ok = kernel32.Process32NextW(snap, C.byref(e))
    kernel32.CloseHandle(snap)
    return out


def _root_pid(pid, procs):
    """Remonte au premier processus du même programme : l'audio des navigateurs sort d'un processus frère."""
    seen = {pid}
    while pid in procs:
        parent, name = procs[pid]
        if parent in seen or parent not in procs or procs[parent][1] != name:
            break
        pid = parent
        seen.add(pid)
    return pid


def _exe_path(pid):
    h = kernel32.OpenProcess(0x1000, False, pid)
    if not h:
        return ""
    buf, n = C.create_unicode_buffer(1024), W.DWORD(1024)
    ok = kernel32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n))
    kernel32.CloseHandle(h)
    return buf.value if ok else ""


def _win_pid(hwnd):
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(hwnd, C.byref(pid))
    return pid.value


def list_windows():
    """Toutes les fenêtres visibles, comme la liste d'OBS."""
    procs, found = _processes(), []

    def visit(hwnd, _):
        n = user32.GetWindowTextLengthW(hwnd)
        if not n or not user32.IsWindowVisible(hwnd):
            return True
        cloaked = W.DWORD()
        dwmapi.DwmGetWindowAttribute(hwnd, 14, C.byref(cloaked), 4)
        if cloaked.value:
            return True
        buf = C.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = _win_pid(hwnd)
        if procs.get(pid, (0, ""))[1] == "applicationframehost.exe":
            # applis du Microsoft Store : le vrai processus est dans une fenêtre enfant
            kids = []
            user32.EnumChildWindows(hwnd, ENUMPROC(lambda h, _: kids.append(_win_pid(h)) or True), 0)
            pid = next((k for k in kids if k != pid), 0)
        if not pid or pid == os.getpid() or procs.get(pid, (0, ""))[1] == "explorer.exe":
            return True
        root = _root_pid(pid, procs)
        found.append(AppWindow(buf.value, _exe_path(root) or procs.get(root, (0, "?"))[1], root))
        return True

    user32.EnumWindows(ENUMPROC(visit), 0)
    return sorted(found, key=lambda w: (w.app.lower(), w.title.lower()))


# ------------------------------------------------------------- COM minimal
class GUID(C.Structure):
    _fields_ = [("d1", W.DWORD), ("d2", W.WORD), ("d3", W.WORD), ("d4", C.c_ubyte * 8)]

    def __init__(self, s):
        super().__init__()
        ole32.CLSIDFromString(C.c_wchar_p("{" + s + "}"), C.byref(self))


IID_IUnknown = GUID("00000000-0000-0000-C000-000000000046")
IID_IAgileObject = GUID("94EA2B94-E9CC-49E0-C0FF-EE64CA8F5B90")
IID_Handler = GUID("41D949AB-9862-444A-80F6-C261334DA5EB")
IID_IAudioClient = GUID("1CB9AD4C-DBFA-4C32-B178-C2F568A703B2")
IID_IAudioCaptureClient = GUID("C8ADBD64-E71E-48A0-A4DE-185C395CD317")


class _ActivationParams(C.Structure):
    _fields_ = [("type", C.c_int), ("pid", W.DWORD), ("mode", C.c_int)]


class _PropVariantBlob(C.Structure):
    _fields_ = [("vt", W.WORD), ("r1", W.WORD), ("r2", W.WORD), ("r3", W.WORD),
                ("cbSize", W.ULONG), ("pData", C.c_void_p)]


class _WaveFormat(C.Structure):
    _pack_ = 1
    _fields_ = [("tag", W.WORD), ("ch", W.WORD), ("sr", W.DWORD), ("bps", W.DWORD),
                ("align", W.WORD), ("bits", W.WORD), ("cb", W.WORD)]


def _call(obj, idx, *args, types=()):
    """Appelle la méthode n° idx d'un objet COM et lève une erreur si elle échoue."""
    vt = C.cast(C.cast(obj, C.POINTER(C.c_void_p))[0], C.POINTER(C.c_void_p))
    hr = C.WINFUNCTYPE(C.c_long, C.c_void_p, *types)(vt[idx])(obj, *args)
    if hr < 0:
        raise OSError(f"erreur audio Windows 0x{hr & 0xFFFFFFFF:08X}")
    return hr


def _release(obj):
    if obj:
        vt = C.cast(C.cast(obj, C.POINTER(C.c_void_p))[0], C.POINTER(C.c_void_p))
        C.WINFUNCTYPE(C.c_ulong, C.c_void_p)(vt[2])(obj)


_QI = C.WINFUNCTYPE(C.c_long, C.c_void_p, C.POINTER(GUID), C.POINTER(C.c_void_p))
_REF = C.WINFUNCTYPE(C.c_ulong, C.c_void_p)
_DONE = C.WINFUNCTYPE(C.c_long, C.c_void_p, C.c_void_p)


class _Handler:
    """IActivateAudioInterfaceCompletionHandler écrit à la main (évite une dépendance)."""

    def __init__(self):
        self.event = threading.Event()
        ok = {bytes(i) for i in (IID_IUnknown, IID_IAgileObject, IID_Handler)}

        def qi(this, iid, out):
            if bytes(iid.contents) in ok:
                out[0] = this
                return 0
            out[0] = None
            return -2147467262          # E_NOINTERFACE

        def done(this, op):
            self.event.set()
            return 0

        self._fns = (_QI(qi), _REF(lambda t: 2), _REF(lambda t: 1), _DONE(done))
        self._vt = (C.c_void_p * 4)(*[C.cast(f, C.c_void_p) for f in self._fns])
        self._obj = C.c_void_p(C.addressof(self._vt))
        self.ptr = C.c_void_p(C.addressof(self._obj))


_keep = []      # Windows peut encore toucher un handler après coup : on ne les libère jamais


def _activate(pid):
    params = _ActivationParams(1, pid, 0)       # process loopback, processus + enfants
    pv = _PropVariantBlob(vt=65, cbSize=C.sizeof(params), pData=C.addressof(params))
    handler, op = _Handler(), C.c_void_p()
    _keep.append((handler, params, pv))
    try:
        fn = C.WinDLL("mmdevapi").ActivateAudioInterfaceAsync
    except (OSError, AttributeError):
        raise RuntimeError("Ta version de Windows ne sait pas capturer une seule application.")
    fn.restype = C.c_long
    fn.argtypes = [W.LPCWSTR, C.POINTER(GUID), C.c_void_p, C.c_void_p, C.POINTER(C.c_void_p)]
    hr = fn("VAD\\Process_Loopback", C.byref(IID_IAudioClient), C.byref(pv), handler.ptr, C.byref(op))
    if hr < 0:
        raise OSError(f"capture refusée par Windows (0x{hr & 0xFFFFFFFF:08X})")
    try:
        if not handler.event.wait(5):
            raise TimeoutError("Windows n'a pas répondu à la demande de capture.")
        res, client = C.c_long(), C.c_void_p()
        _call(op, 3, C.byref(res), C.byref(client), types=(C.c_void_p, C.c_void_p))
        if res.value < 0:
            raise OSError(f"capture refusée par Windows (0x{res.value & 0xFFFFFFFF:08X})")
        return client
    finally:
        _release(op)


# ----------------------------------------------------------- enregistreur
class AppRecorder:
    """Enregistre le son d'une application dans un .wav mono, écrit au fur et à mesure."""

    def __init__(self, pid, path):
        self.pid, self.path = pid, path
        self.level_db = -90.0
        self.seconds = 0.0              # durée totale enregistrée
        self.voice_seconds = 0.0        # durée où il y a vraiment du son
        self.error = ""
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait(8)
        if self.error:
            raise RuntimeError(self.error)
        if not self._ready.is_set():
            self._stop.set()
            raise RuntimeError("La capture n'a pas démarré.")

    def stop(self):
        self._stop.set()
        self._thread.join(5)

    def _run(self):
        client = cap = event = None
        ole32.CoInitializeEx(None, 0)
        try:
            client = _activate(self.pid)
            fmt = _WaveFormat(3, CHANNELS, SR, SR * CHANNELS * 4, CHANNELS * 4, 32, 0)   # float 32 bits
            # partagé, LOOPBACK | EVENTCALLBACK | AUTOCONVERTPCM | SRC_DEFAULT_QUALITY
            _call(client, 3, 0, 0x20000 | 0x40000 | 0x80000000 | 0x08000000, 2000000, 0, C.byref(fmt), None,
                  types=(C.c_int, W.DWORD, C.c_longlong, C.c_longlong, C.c_void_p, C.c_void_p))
            event = kernel32.CreateEventW(None, False, False, None)
            _call(client, 13, event, types=(W.HANDLE,))
            cap = C.c_void_p()
            _call(client, 14, C.byref(IID_IAudioCaptureClient), C.byref(cap), types=(C.c_void_p, C.c_void_p))
            with sf.SoundFile(self.path, "w", SR, 1, "PCM_16") as f:
                _call(client, 10)
                self._ready.set()
                while not self._stop.is_set():
                    kernel32.WaitForSingleObject(event, 100)
                    self._drain(cap, f)
                    self.level_db = max(-90.0, self.level_db - 1.5)
                _call(client, 11)
        except Exception as e:
            self.error = str(e) or type(e).__name__
            self._ready.set()
        finally:
            _release(cap)
            _release(client)
            if event:
                kernel32.CloseHandle(event)
            ole32.CoUninitialize()

    def _drain(self, cap, f):
        n = W.UINT()
        while True:
            _call(cap, 5, C.byref(n), types=(C.c_void_p,))
            if not n.value:
                return
            data, flags = C.c_void_p(), W.DWORD()
            _call(cap, 3, C.byref(data), C.byref(n), C.byref(flags), None, None, types=(C.c_void_p,) * 5)
            count = n.value
            if flags.value & 2 or not data.value:       # paquet silencieux
                mono = np.zeros(count, dtype="float32")
            else:
                raw = np.ctypeslib.as_array(C.cast(data, C.POINTER(C.c_float)), (count * CHANNELS,))
                mono = raw.reshape(-1, CHANNELS).mean(axis=1)
            _call(cap, 4, count, types=(W.UINT,))
            f.write(np.clip(mono, -1, 1))
            db = 20 * np.log10(float(np.max(np.abs(mono))) + 1e-6) if count else -90
            self.level_db = max(self.level_db, db)
            self.seconds += count / SR
            if db > -45:
                self.voice_seconds += count / SR


if __name__ == "__main__":
    for w in list_windows():
        print(f"{w.pid:>7}  {w.app:<20} {w.title}")
