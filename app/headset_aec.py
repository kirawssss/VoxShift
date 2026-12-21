"""Sortie multimédia Windows par défaut en WASAPI partagé, en mémoire uniquement."""
import ctypes as C
from ctypes import wintypes as W
import threading

import numpy as np

from capture import (GUID, IID_IAudioClient, IID_IAudioCaptureClient, _WaveFormat,
                     _call, _release, ole32)
from echo_filter import Reference, EchoFilter

PTR = C.c_void_p
ENUMERATOR = GUID("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_ENUM = GUID("A95664D2-9614-4F35-A746-DE8DB63617E6")


def default_client():
    enum, device, client = PTR(), PTR(), PTR()
    hr = ole32.CoCreateInstance(C.byref(ENUMERATOR), None, 23, C.byref(IID_ENUM), C.byref(enum))
    if hr < 0:
        raise OSError(f"MMDevice 0x{hr & 0xffffffff:08X}")
    try:
        # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender, eMultimedia)
        _call(enum, 4, 0, 1, C.byref(device), types=(C.c_int, C.c_int, PTR))
        _call(device, 3, C.byref(IID_IAudioClient), 23, None, C.byref(client),
              types=(PTR, W.DWORD, PTR, PTR))
        return client
    finally:
        _release(device)
        _release(enum)


def initialize(client):
    fmt = PTR()
    _call(client, 8, C.byref(fmt), types=(PTR,))
    try:
        f = C.cast(fmt, C.POINTER(_WaveFormat)).contents
        tag = f.tag
        if tag == 0xfffe and f.cb >= 22:
            tag = W.DWORD.from_address(fmt.value + 24).value
        dtype = {(3, 32): np.float32, (1, 16): np.int16, (1, 32): np.int32}.get((tag, f.bits))
        if not dtype or not 1 <= f.ch <= 32 or not 8000 <= f.sr <= 192000 or f.align != f.ch*f.bits//8:
            raise RuntimeError("Format du casque incompatible")
        # Mode partagé + AUDCLNT_STREAMFLAGS_LOOPBACK, sans sortie audio.
        _call(client, 3, 0, 0x20000, 1000000, 0, fmt, None,
              types=(C.c_int, W.DWORD, C.c_longlong, C.c_longlong, PTR, PTR))
        return f.sr, f.ch, dtype
    finally:
        ole32.CoTaskMemFree(fmt)


class HeadsetAEC:
    def __init__(self, rate):
        self.ref = Reference()
        self.filter = EchoFilter(rate)
        self.error = ""
        self.done = threading.Event()
        self.worker = threading.Thread(target=self._run, name="VoxShift-WASAPI", daemon=True)

    @property
    def status(self):
        return "Inactif · " + self.error if self.error else self.filter.status

    def start(self):
        self.worker.start()

    def stop(self):
        self.done.set()
        if self.worker.is_alive():
            self.worker.join(1)

    def process(self, mic):
        if self.error:
            return mic
        try:
            return self.filter.clean(mic, self.ref.take(len(mic), self.filter.rate))
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
            self.done.set()
            return mic

    def _run(self):
        client, cap = None, PTR()
        initialized = ole32.CoInitializeEx(None, 0) >= 0
        try:
            if not initialized:
                raise RuntimeError("Initialisation COM impossible")
            client = default_client()
            rate, channels, dtype = initialize(client)
            _call(client, 14, C.byref(IID_IAudioCaptureClient), C.byref(cap), types=(PTR, PTR))
            _call(client, 10)
            try:
                while not self.done.wait(.004):
                    self._drain(cap, rate, channels, dtype)
            finally:
                _call(client, 11)
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            _release(cap)
            _release(client)
            if initialized:
                ole32.CoUninitialize()

    def _drain(self, cap, rate, channels, dtype):
        frames, flags, data = W.UINT(), W.DWORD(), PTR()
        while not self.done.is_set():
            _call(cap, 5, C.byref(frames), types=(PTR,))
            if not frames.value:
                return
            hr = _call(cap, 3, C.byref(data), C.byref(frames), C.byref(flags),
                       None, None, types=(PTR,) * 5)
            if hr:  # AUDCLNT_S_BUFFER_EMPTY
                return
            n = frames.value
            try:
                if flags.value & 2 or not data.value:
                    mono = np.zeros(n, np.float32)
                else:
                    raw = C.string_at(data, n * channels * np.dtype(dtype).itemsize)
                    samples = np.frombuffer(raw, dtype).reshape(n, channels)
                    mono = samples[:, :2].mean(axis=1, dtype=np.float32)
                    if dtype != np.float32:
                        mono /= float(-int(np.iinfo(dtype).min))
            finally:
                _call(cap, 4, n, types=(W.UINT,))
            self.ref.push(mono, rate, bool(flags.value & 1))
