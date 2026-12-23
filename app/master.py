"""Étage de sortie : volume de la voix, limiteur sans clic, coupure en fondu et mesures.

Aucun délai ajouté : la baisse de volume est anticipée à l'intérieur du bloc déjà calculé."""

from collections import deque

import numpy as np
from scipy.ndimage import maximum_filter1d

CEILING = 0.89          # -1 dBFS
HARD = 0.98             # jamais dépassé, même si le pic tombe au tout début du bloc
ATTACK_S = 0.002
RELEASE_S = 0.15
FADE_S = 0.008
TARGET_DB = -20.0       # niveau de parole visé par « Égaliser »


def ramp(old, new, n):
    """Passe de old à new en douceur, sans palier entre deux blocs."""
    return np.linspace(old, new, n + 1, dtype=np.float32)[1:]


class Limiter:
    def __init__(self, sr):
        self.hold = max(2, int(ATTACK_S * sr))
        self.decay = 1.0 / (RELEASE_S * sr)
        self.reset()

    def reset(self):
        self.past = np.zeros(self.hold - 1)     # réduction des derniers échantillons du bloc précédent
        self.reduction_db = 0.0

    def process(self, x):
        level = np.abs(x)
        peak = float(level.max()) if x.size else 0.0
        if peak <= CEILING and not self.past.any():
            self.reduction_db = 0.0
            return x
        # réduction nécessaire, avancée de 2 ms, puis relâchée lentement
        need = 1.0 - CEILING / np.maximum(level, CEILING)
        need = maximum_filter1d(need, self.hold, origin=-(self.hold // 2), mode="constant")
        need[0] = max(need[0], self.past[-1] * np.exp(-self.decay))
        i = np.arange(x.size) * self.decay
        need = np.exp(np.maximum.accumulate(np.log(need + 1e-12) + i) - i)
        need[need < 1e-4] = 0.0
        # moyenne glissante : la pente remplace le saut, y compris entre deux blocs
        full = np.concatenate((self.past, need))
        total = np.concatenate(([0.0], np.cumsum(full)))
        smooth = (total[self.hold:] - total[:-self.hold]) / self.hold
        self.past = full[-(self.hold - 1):].copy()
        self.reduction_db = float(-20 * np.log10(1 - min(0.999, smooth.max())))
        y = x * (1.0 - smooth)
        over = np.abs(y) > CEILING
        if over.any():      # pic imprévisible au début du bloc : arrondi au lieu d'être coupé net
            extra = (np.abs(y[over]) - CEILING) / (HARD - CEILING)
            y[over] = np.sign(y[over]) * (CEILING + (HARD - CEILING) * np.tanh(extra))
        return y.astype(np.float32)


class Master:
    def __init__(self, sr):
        self.sr = sr
        self.limiter = Limiter(sr)
        self._phones = Limiter(sr)
        self.trim_db = 0.0
        self.mute = False
        self.reopen = False      # reprendre en fondu après une interruption
        self._gain = None
        self._open = 1.0
        self._speech = deque(maxlen=400)

    def headphones(self, x):
        """Retour casque séparé de la sortie : même protection contre la saturation."""
        return self._phones.process(x)

    def voice(self, x, measure=True):
        """Volume propre à la voix choisie. Mesure aussi le niveau de la voix transformée."""
        rms = float(np.sqrt(np.mean(np.square(x)))) if x.size else 0.0
        if measure and rms > 0.003:
            self._speech.append(rms * rms)
        goal = float(10 ** (self.trim_db / 20))
        old, self._gain = goal if self._gain is None else self._gain, goal
        if old == goal:
            return x if goal == 1.0 else x * np.float32(goal)
        return x * ramp(old, goal, x.size)

    def output(self, x):
        """Dernière étape avant le micro virtuel : limiteur puis coupure éventuelle."""
        y = self.limiter.process(x)
        goal = 0.0 if self.mute else 1.0
        if self.reopen:
            self.reopen, self._open = False, 0.0
        if self._open != goal:
            n = min(y.size, int(FADE_S * self.sr))
            env = np.full(y.size, goal, dtype=np.float32)
            env[:n] = ramp(self._open, goal, n)
            self._open = goal
            return y * env
        return y if goal else np.zeros_like(y)

    def new_voice(self):
        self._speech.clear()

    def suggested_trim(self, blocks=20):
        """Volume conseillé pour que toutes les voix aient le même niveau, ou None sans assez de parole."""
        if len(self._speech) < blocks:
            return None
        db = 10 * np.log10(np.mean(self._speech))
        return int(np.clip(round(TARGET_DB - db), -18, 9))
