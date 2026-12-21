"""Séparation hors ligne des voix et de la musique. Modèle TorchAudio optionnel."""

from pathlib import Path
import tempfile
import numpy as np
import soundfile as sf
from scipy.signal import resample_poly
import torch
import torchaudio

MODEL = "hdemucs_high_trained.pt"
DIGEST = "a004b2790d73ffeaa535db458a1a79b539dfdbafbccc31f275d07e632ebd7816"
RATE = 44100


def load(device):
    path = Path(__file__).resolve().parents[1] / "assets" / MODEL
    path.parent.mkdir(exist_ok=True, parents=True)
    torchaudio.utils.download_asset("models/" + MODEL, path=path, hash=DIGEST, progress=False)
    model = torchaudio.models.hdemucs_high(sources=["drums", "bass", "other", "vocals"])
    model.load_state_dict(torch.load(path, weights_only=True, map_location="cpu"))
    return model.eval().to(device)


@torch.inference_mode()
def vocals(model, x, sr, device, progress=None):
    if sr != RATE:
        x = resample_poly(x, RATE, sr, axis=0)
    if x.ndim == 1:
        x = x[:, None]
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    if not len(x):
        raise ValueError("Aucun son dans le fichier.")
    n = RATE * 6
    overlap = RATE // 2
    fade = np.linspace(0, 1, overlap, dtype=np.float32)
    y = np.zeros(len(x), dtype=np.float32)
    for i in range(0, len(x), n - overlap):
        piece = x[i : i + n, :2]
        wave = torch.from_numpy(np.ascontiguousarray(piece.T)).float().to(device)
        bias = wave.mean()
        scale = wave.mean(0).std(unbiased=False).clamp_min(1e-5)
        wave = torch.nn.functional.pad((wave - bias) / scale, (0, n - len(piece)))
        pred = model(wave[None])[0, 3, :, : len(piece)].mean(0)
        out = (pred * scale + bias).cpu().numpy()
        if not np.isfinite(out).all():
            raise RuntimeError("Signal isolé invalide.")
        if i:
            k = min(overlap, len(piece))
            out[:k] *= fade[:k]
            y[i : i + k] *= 1 - fade[:k]
        y[i : i + len(piece)] += out
        if progress:
            progress(i + len(piece), len(x), "Isolation IA")
        if i + len(piece) >= len(x):
            break
    return y


def export(src, dst, progress):
    if dst.exists():
        raise ValueError("Choisis un nouveau nom de fichier.")
    if sf.info(src).duration > 1800:
        raise ValueError("Découpe le fichier en prises de 30 minutes maximum.")
    x, sr = sf.read(src, always_2d=True, dtype="float32")
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    y = vocals(load(device), x, sr, device, progress)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        f = Path(tmp) / "vocals.wav"
        sf.write(f, y, RATE, subtype="PCM_24")
        f.rename(dst)
    return str(dst)
