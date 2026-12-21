"""Anti-écho court pour diaphonie de casque. Le micro ne doit jamais attendre la sortie."""
from collections import deque
import threading
import time

import numpy as np
from scipy.signal import correlate, resample_poly
from scipy.linalg import solve_toeplitz


class Reference:
    """Historique borné de paquets mono. Aucune écriture sur disque."""
    def __init__(self):
        self.lock = threading.Lock()
        self.blocks = deque()
        self.size = self.rate = self.stamp = 0

    def push(self, x, rate, discontinuity=False):
        now = time.monotonic()
        with self.lock:
            if discontinuity or rate != self.rate or now - self.stamp > .08:
                self.blocks.clear()
                self.size = 0
            self.rate, self.stamp = rate, now
            self.blocks.append(x)
            self.size += len(x)
            while self.size > rate + len(self.blocks[0]):
                self.size -= len(self.blocks.popleft())

    def take(self, n, rate):
        with self.lock:
            if not self.blocks or time.monotonic() - self.stamp > .08:
                return None
            sr = self.rate
            need = int(np.ceil((n / rate + .27) * sr))
            blocks, size = [], 0
            for b in reversed(self.blocks):
                blocks.append(b)
                size += len(b)
                if size >= need:
                    break
        ref = np.concatenate(blocks[::-1])[-need:]
        if sr != rate:
            ref = resample_poly(ref, rate, sr)
        return ref


class EchoFilter:
    """Recherche le délai à chaque bloc et apprend un trajet court sur l'écho dominant."""
    def __init__(self, rate):
        self.rate = rate
        self.kernel = None
        self.status = "En attente de son"
        self.last = 0

    def clean(self, mic, ref):
        n = len(mic)
        self.status = "En attente du casque"
        if ref is None or len(ref) < n * .75 or not np.isfinite(ref).all():
            return mic
        if not np.isfinite(mic).all() or np.max(np.abs(ref)) < 1e-5:
            return mic
        self.status = "Casque actif · pas d’écho identifié"
        # Une partie de la fin peut ne pas être encore arrivée via WASAPI.
        # Chercher sur les 3/4 initiaux puis valider sur tout le signal disponible.
        m = n * 3 // 4
        x = mic[:m] - mic[:m].mean()
        xx = float(x @ x)
        if xx < m * 1e-11:
            return mic
        r = ref - ref.mean()
        dots = correlate(r, x, mode="valid", method="fft")
        energy = np.cumsum(np.r_[0., r * r], dtype=np.float64)
        power = energy[m:] - energy[:-m]
        score = np.abs(dots) / np.sqrt(xx * np.maximum(power, m * 1e-10))
        pos = int(score.argmax())
        peak = score[pos]
        if peak < .30:
            return mic
        used = min(n, len(ref) - pos)
        y = mic[:used]
        z = ref[pos:pos + used]
        yy, zz = float(y @ y), float(z @ z)
        if zz < used * 1e-10 or yy < used * 1e-11:
            return mic
        # Le pic peut correspondre à un câblage inversé.
        gain = float(y @ z) / zz
        coherence = abs(gain) * np.sqrt(zz / yy)
        if coherence < .27 or abs(gain) > 2:
            return mic
        taps, lead = 48, 8
        window = np.pad(ref, (taps, taps))[pos + lead + 1:pos + lead + used + taps]
        now = time.monotonic()
        candidate = None
        if coherence >= .65:
            # Moindres carrés régularisés, sans matrice de la taille du bloc.
            ac = correlate(np.pad(z, (0, taps-1)), z, mode="valid", method="direct").astype(float)
            ac[0] *= 1.002
            rhs = correlate(window, y, mode="valid", method="direct")[::-1]
            candidate = solve_toeplitz(ac, rhs, check_finite=False).astype(np.float32)
            if np.linalg.norm(candidate) > 2:
                return mic
            kernel = candidate
        elif self.kernel is not None and now - self.last < 3:
            kernel = self.kernel
        else:
            return mic
        predicted = np.convolve(window, kernel, mode="valid")
        if candidate is not None and np.linalg.norm(y - predicted) > np.linalg.norm(y - gain*z):
            kernel = np.zeros(taps, dtype=np.float32)
            kernel[lead] = gain
            predicted = gain*z
        residual = y - predicted
        remaining = float(residual @ residual)
        if not np.isfinite(remaining) or remaining >= yy * .97:
            return mic
        # Ne mémoriser le filtre que lorsque la voix locale est faible.
        if candidate is not None and remaining < .22 * yy:
            self.kernel, self.last = kernel, now
        out = mic.copy()
        out[:used] = residual
        if used < n:
            fade = min(used, self.rate // 500)
            out[used-fade:used] += predicted[-fade:] * np.linspace(0, 1, fade, dtype=np.float32)
        self.status = "Écho réduit · baisse du niveau {:.0f} dB".format(
            min(90, 10 * np.log10(yy / max(remaining, 1e-20))))
        return out
