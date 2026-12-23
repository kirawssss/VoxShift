"""Étage de sortie : pas de clic, pas de dépassement, continuité entre blocs."""

import sys, time
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from master import Master, Limiter, CEILING, HARD

SR = 48000


def run(x, n, prepare=None):
    m, out = Master(SR), []
    for i in range(0, len(x) - n + 1, n):
        if prepare:
            prepare(m, i // n)
        out.append(m.output(m.voice(x[i:i + n].copy())))
    return np.concatenate(out), m


t = np.arange(SR * 2) / SR
quiet = (0.5 * np.sin(2 * np.pi * 200 * t)).astype("f")
for n in (2880, 3840, 9600):
    y, _ = run(quiet, n)
    assert np.array_equal(y, quiet[:len(y)]), "un signal normal ne doit pas être touché"
    for start in (3 * n + n // 3, 3 * n, 4 * n - 40):       # cri au milieu, au début, à la fin d'un bloc
        x = quiet.copy()
        x[start:start + SR // 2] *= 4
        y, _ = run(x, n)
        assert np.abs(y).max() <= HARD
        k = np.abs(x[:len(y)]) > 0.2
        g = y[k] / x[:len(y)][k]
        pos = np.flatnonzero(k)
        jump = np.abs(np.diff(g))[np.diff(pos) == 1].max()
        print(f"bloc {n} cri à {start % n}: saut de gain max {jump:.4f}, crête {np.abs(y).max():.3f}")
        if start % n:       # au tout début du bloc, seul l'arrondi de sécurité agit
            assert jump < 0.03 or start % n > n - 100
        # même résultat quelle que soit la découpe, loin de l'attaque
        assert abs(np.abs(y[start + SR // 4:start + SR // 4 + 4800]).max() - CEILING) < 0.01
        assert np.allclose(y[-2000:], x[:len(y)][-2000:], atol=0.02), "le volume doit revenir"

# volume et coupure : jamais de palier
x = np.ones(SR, dtype="f") * 0.3
y, _ = run(x, 3840, lambda m, i: setattr(m, "trim_db", 6 if i >= 3 else 0))
assert np.abs(np.diff(y)).max() < 0.001 and abs(y[-1] - 0.3 * 10 ** (6 / 20)) < 1e-3
y, _ = run(x, 3840, lambda m, i: setattr(m, "mute", 3 <= i < 6))
assert np.abs(np.diff(y)).max() < 0.002 and y[4 * 3840] == 0 and abs(y[-1] - 0.3) < 1e-6

# égalisation : une voix faible et une voix forte arrivent au même niveau
levels = []
for a in (0.05, 0.25):
    _, m = run(quiet * 2 * a, 3840)
    levels.append(20 * np.log10(a / np.sqrt(2)) + m.suggested_trim())
print("niveaux après égalisation", np.round(levels, 1))
assert abs(levels[0] - levels[1]) <= 1.01 and Master(SR).suggested_trim() is None

lim, loud = Limiter(SR), (quiet * 4)[:3840]
t0 = time.perf_counter()
for _ in range(200):
    lim.process(loud)
print(f"coût {(time.perf_counter() - t0) * 5:.2f} ms par bloc de 80 ms")
print("Étage de sortie OK")
