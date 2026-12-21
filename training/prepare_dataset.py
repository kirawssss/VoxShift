"""Prépare un dataset propre pour entraîner une voix (avec Applio).

Utilisation (depuis le dossier VoxShift) :
    .venv\\Scripts\\python training\\prepare_dataset.py "C:\\chemin\\vers\\mes_audios" MaVoix

Ce que ça fait :
  - lit tous les .wav / .flac / .mp3 / .ogg du dossier
  - mono, filtre les graves parasites (< 60 Hz), normalise le volume
  - enlève les longs silences et découpe en extraits de 3 à 10 s
  - écrit le tout dans training/dataset/<MaVoix>/ et affiche la durée totale
"""

import sys
from pathlib import Path

import librosa
import numpy as np
import soundfile as sf
from scipy.signal import butter, sosfilt

SR = 40000
MIN_S, MAX_S = 3.0, 10.0
EXTS = {".wav", ".flac", ".mp3", ".ogg"}


def clean(y):
    y = sosfilt(butter(5, 60, "highpass", fs=SR, output="sos"), y)
    peak = np.max(np.abs(y)) + 1e-9
    return (y / peak * 0.9).astype("float32")


def chunks(y):
    """Coupe sur les silences puis regroupe en morceaux de 3 à 10 s."""
    parts = librosa.effects.split(y, top_db=40, frame_length=2048, hop_length=512)
    cur, out = [], []
    cur_len = 0
    for a, b in parts:
        seg = y[a:b]
        while len(seg) > MAX_S * SR:
            out.append(seg[: int(MAX_S * SR)])
            seg = seg[int(MAX_S * SR):]
        if cur_len + len(seg) > MAX_S * SR:
            if cur_len >= MIN_S * SR:
                out.append(np.concatenate(cur))
            cur, cur_len = [], 0
        cur.append(seg)
        cur.append(np.zeros(int(0.15 * SR), dtype="float32"))
        cur_len += len(seg) + int(0.15 * SR)
    if cur_len >= MIN_S * SR:
        out.append(np.concatenate(cur))
    return out


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    src, name = Path(sys.argv[1]), sys.argv[2]
    dst = Path(__file__).resolve().parent / "dataset" / name
    dst.mkdir(parents=True, exist_ok=True)
    files = sorted(p for p in src.rglob("*") if p.suffix.lower() in EXTS)
    if not files:
        print(f"Aucun fichier audio trouvé dans {src}")
        sys.exit(1)
    total, n = 0.0, 0
    for f in files:
        try:
            y, _ = librosa.load(str(f), sr=SR, mono=True)
        except Exception as e:
            print(f"  [ignoré] {f.name} : {e}")
            continue
        for c in chunks(clean(y)):
            n += 1
            sf.write(dst / f"{name}_{n:04d}.wav", c, SR, subtype="PCM_16")
            total += len(c) / SR
        print(f"  {f.name} OK")
    m = total / 60
    print(f"\n{n} extraits, {m:.1f} min de voix -> {dst}")
    if m < 8:
        print("⚠ Moins de 8 min : le modèle risque d'être moyen. Vise 10 à 30 min.")
    elif m > 60:
        print("Plus d'une heure : c'est bien, mais l'entraînement sera long.")
    else:
        print("Durée parfaite. Prochaine étape : Applio (voir README).")


if __name__ == "__main__":
    main()
