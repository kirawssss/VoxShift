"""Tests de traitement et de pilotage hors ligne, sans périphérique."""

import sys
import tempfile
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import engine as e
import studio_audio as a
import torch
import soundfile as sf
from unittest.mock import patch
import remote, http.client, socket


def check():
    sr = 48000
    t = np.arange(sr * 2) / sr
    x = (0.3 * np.sin(t * np.pi * 300)).astype("f")
    target = (0.3 * np.sin(t * np.pi * 450)).astype("f")
    c = a.calibration(a.profile(x, sr), a.profile(target, sr))
    assert c["pitch"] == 7, c
    assert len(a.isolate(x, sr)) == len(x)
    with tempfile.TemporaryDirectory() as d:
        folder = Path(d)
        sf.write(folder / "take.wav", x, sr)
        print(a.audit(folder))
        for i in [0, 1]:
            torch.save(dict(weight={"a": torch.tensor([float(i)])}, config=[1]), folder / f"{i}.pth")
        a.merge(folder / "0.pth", folder / "1.pth", 0.25, folder / "models" / "mix")
        assert torch.load(folder / "models/mix/mix.pth", weights_only=True)["weight"]["a"].item() == 0.25
    e._Config = lambda: type("Test", (), dict(device=torch.device("cpu")))()
    v = e.VoiceEngine()
    v.rvc = type("R", (), dict(tgt_sr=48000, cache_pitch=torch.zeros(1), cache_pitchf=torch.zeros(1)))()
    v.s.noise_in = False
    v.s.threshold = -60
    v._setup_buffers(48000)
    v.set_effect(False)
    v.lock_raw = True
    v.eco = True
    out = np.ones((v.block_frame, 1), dtype="f")
    for _ in range(3):
        v._process(x[: v.block_frame, None], out)
    assert not out.any()
    v.lock_raw = False
    v._process(x[: v.block_frame, None], out)
    assert out.any()
    v._process = lambda *args: (_ for _ in ()).throw(RuntimeError("test"))
    v.on_error = lambda msg: None
    v._callback(x, out, 0, None, None)
    assert not out.any()
    print("Audio et sécurité OK")


def remote_test():
    actions = []
    original = remote.HTTPServer
    with (
        patch.object(socket, "getaddrinfo", return_value=[(None, None, None, None, ("192.168.10.5", 0))]),
        patch.object(remote, "HTTPServer", lambda addr, h: original(("127.0.0.1", 0), h)),
    ):
        server, url, pin = remote.start(actions.append, lambda: ("Test", ["demo.wav"]))
    try:
        for code, cmd, status in [
            ("bad", "next", 403),
            (pin, "next", 200),
            (pin, "clip0", 200),
            (pin, "other", 400),
        ]:
            conn = http.client.HTTPConnection(*server.server_address, timeout=3)
            conn.request("POST", "/", cmd, {"X-Vox": code, "Host": url[7:], "Origin": url})
            assert conn.getresponse().status == status
            conn.close()
        assert actions == ["next", "snd:demo.wav"]
    finally:
        server.shutdown()
        server.server_close()
    print("Télécommande locale OK")


if __name__ == "__main__":
    check()
    remote_test()
