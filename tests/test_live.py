"""Chemin du direct sans carte graphique : test A/B, coupure, sons et préparation d'une voix."""

import sys
import threading
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import engine as e

SR, errors = 48000, []
e._Config = lambda: type("Cpu", (), dict(device=torch.device("cpu")))()


class Voice:
    """Fausse conversion : rend le micro tel quel, pour comparer brut et converti."""
    tgt_sr, if_f0, f0_up_key, formant_shift, timings = SR, 0, 0, 0.0, None

    def __init__(self):
        self.cache_pitch = self.cache_pitchf = torch.zeros(1)

    def infer(self, wav, block, head, length, method):
        return v.input_wav[v.extra_frame:].clone()


def engine():
    v = e.VoiceEngine(on_error=errors.append)
    v.s = e.Settings(noise_in=False, threshold=-60, rms_mix_rate=1.0, block_time=0.1)
    v.rvc = Voice()
    v._setup_buffers(SR)
    v.device_latency, v.running = 0, True
    return v


def play(v, x):
    out, n = [], v.block_frame
    for i in range(0, len(x) - n + 1, n):
        o = np.ones((n, 1), "f")
        v._callback(x[i:i + n, None].copy(), o, n, None, None)
        out.append(o[:, 0])
    return np.concatenate(out)


t = np.arange(SR * 2) / SR
x = (0.3 * np.sin(2 * np.pi * 220 * t)).astype("f")

# les deux prises du test A/B commencent au même bloc, même demandé pendant le calcul d'un bloc
v = engine()
done, original = [], v._process
v.on_test_done = lambda audio, sr: done.append(audio)
calls = []


def process(*a, **k):
    calls.append(1)
    if len(calls) == 4:             # clic de l'utilisateur au milieu du bloc
        inner = v._mix_sounds
        v._sounds = [[np.zeros(10, "f"), 0]]

        def click(n):
            v.record_test(0.5)
            v._mix_sounds = inner
            return inner(n)

        v._mix_sounds = click
    return original(*a, **k)


v._process = process
play(v, x)
assert done and len(done[0]) == len(v.raw_test) == SR // 2
assert np.isfinite(done[0]).all() and np.array_equal(v.raw_test, x[4 * v.block_frame:4 * v.block_frame + SR // 2])

# un cri et un son fort ensemble : ni clic, ni dépassement
v = engine()
v._sounds = [[np.full(SR, 0.9, "f"), 0]]
y = play(v, x * 3)
assert np.abs(y).max() < 0.981 and not errors

# couper tout : silence en fondu, y compris les sons, puis retour
v = engine()
a = play(v, x[:SR // 2])
v.panic = True
b = play(v, x[SR // 2:SR // 2 + v.block_frame])
v._sounds = [[np.full(SR, 0.5, "f"), 0]]
b = np.concatenate((b, play(v, x[SR // 2 + v.block_frame:SR])))
v.stop_sounds()
v.panic = False
c = play(v, x[SR:])
joined = np.concatenate((a, b, c))
assert not b[v.block_frame:].any() and np.abs(c).max() > 0.2
assert np.abs(np.diff(joined[v.block_frame:])).max() < 0.05, "la coupure ne doit pas claquer"

# son occupé par la préparation d'une voix : fondu des deux côtés, puis reprise
v = engine()
a = play(v, x[:SR // 2])
v._gpu.acquire()
b = play(v, x[SR // 2:SR // 2 + 2 * v.block_frame])
v._gpu.release()
c = play(v, x[SR // 2 + 2 * v.block_frame:])
assert not b[v.block_frame:].any() and np.abs(c).max() > 0.2
assert np.abs(np.diff(np.concatenate((a, b, c))[v.block_frame:])).max() < 0.05

# couper tout pendant le calcul d'un bloc : ce bloc-là est déjà fermé
v = engine()
play(v, x[:SR // 2])
infer = v.rvc.infer
v.rvc.infer = lambda *a: (setattr(v, "panic", True), infer(*a))[1]
b = play(v, x[SR // 2:SR // 2 + v.block_frame])
assert not b[v.block_frame // 4:].any()

# préparation d'une autre voix : jamais pendant la parole, et la première voix est déjà prête
v = engine()
warmed = []
v._warm = lambda r: warmed.append(r)
v.in_level_db = -10
assert not v._warm_in_silence(Voice(), 0.5) and not warmed
v.in_level_db = -80
assert v._warm_in_silence(Voice(), 2) and warmed
v = engine()
v._prewarm()
assert v._is_warm(v.rvc)

# une voix à 40 kHz garde le rééchantillonneur préparé pour elle
other = Voice()
other.tgt_sr = 40000
v.resampler2 = None
assert v._output_resampler(other) is v._output_resampler(other)

# curseurs bougés pendant le chargement : la nouvelle voix en tient compte
v = engine()
model = e.VoiceModel(*[None] * len(e.VoiceModel.__dataclass_fields__))
Voice.change_key = lambda self, k: setattr(self, "f0_up_key", k)
Voice.change_formant = lambda self, f: None
Voice.change_index_rate = lambda self, r: None


def load(s, last=None):
    v.set_trim(5)
    v.set_threshold(-40)
    return Voice()


v._load_rvc = load
v.switch_model(model, {"pitch": 3, "trim_db": 0, "threshold": -55})
assert (v.s.pitch, v.s.trim_db, v.s.threshold, v.rvc.f0_up_key) == (3, 5, -40, 3)

# la vraie voix ne fausse pas « Égaliser », et le casque ne sature pas
v = engine()
v.lock_raw = v.effect_on = False
play(v, x)
assert v.master.suggested_trim(5) is None
assert np.abs(v.master.headphones(np.full(4800, 2.5, "f"))).max() < 0.981

# volume du retour : le casque seulement, sans saut, sortie identique
results = []
for gain in (1.0, 0.25, 0.0, 2.0):
    v = engine()
    v.monitor_stream, v.s.monitor, heard = object(), True, []
    v._monitor_push = heard.append
    v.set_monitor_volume(gain)
    results.append((play(v, 0.3 * x), np.concatenate(heard)))
n = v.block_frame
assert all(np.array_equal(sent, results[0][0]) for sent, _ in results)
assert np.allclose(results[1][1][n * 2:], results[0][1][n * 2:] * 0.25, atol=1e-3)
assert not results[2][1][n * 2:].any() and np.abs(results[3][1]).max() < 0.981
v = engine()
v._mon_gain, v.s.monitor_volume = 1.0, 0.0
ramp = v._own_voice(np.ones(4800, "f"))
assert ramp[0] == 1 and ramp[-1] == 0 and np.abs(np.diff(ramp)).max() < 0.001

# anti-bruit : une voyelle tenue garde un volume stable, le bruit seul ne sort pas
rng = np.random.default_rng(0)
t = np.arange(6 * SR) / SR
hum = rng.normal(0, 0.002, t.size)
held = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 20)) * 0.08 * ((t > 1.5) & (t < 5))
v = engine()
v.s.noise_in, v.eco = True, False
v.rvc.infer = lambda *a: v.input_wav_denoise[v.extra_frame:].clone()
b = play(v, (held + hum).astype("f"))
level = 20 * np.log10(np.sqrt(np.mean(b[2 * SR:int(4.8 * SR)].reshape(-1, SR // 50) ** 2, axis=1)))
assert np.ptp(level) < 1.4, "le volume tremble"
assert np.abs(b[int(5.4 * SR):]).max() < 1e-4, "du bruit seul est transformé en voix"
assert e.NoiseProfile(SR).get() is None
loud = e.NoiseProfile(SR)
loud.add(np.full(2 * SR, 0.1, "f"))
assert loud.get() is None, "de la voix ne sert jamais de modèle de bruit"
loud.add(np.full(2 * SR, 0.001, "f"))
assert loud.get() is not None and loud.level > 0
loud.chunks.clear()
assert loud.get() is None and loud.level == 0, "un ancien niveau de bruit ne ferme plus la voix"
for ms in (60, 80, 150, 200):                # blocs qui ne tombent pas juste sur 100 ms
    p, size = e.NoiseProfile(SR), SR * ms // 1000
    quiet = hum[:3 * SR].astype("f")
    for i in range(0, len(quiet) - size + 1, size):
        p.add(quiet[i:i + size])
    used = len(quiet) // size * size // p.n
    assert p.get() is not None and np.array_equal(np.concatenate([c for _, c in p.chunks]), quiet[:used * p.n]), ms

# couper tout : le casque se tait aussi, sans finir les blocs en attente
v = engine()
v.mon_ch = 2
v._monitor_push(np.ones(v.block_frame, "f"))
out = np.ones((480, 2), "f")
v._monitor_callback(out, 480, None, None)
assert out.any()
v.panic = True
v._monitor_callback(out, 480, None, None)
assert not out.any() and not len(v._mon_buf)

# voix coupée : le volume propre à la voix ne touche pas la vraie voix
v = engine()
v.lock_raw = False
v.effect_on = False
v.s.trim_db = 9
assert abs(np.abs(play(v, x)[SR:]).max() - 0.3) < 0.02
assert not errors, errors
print("Direct OK")
