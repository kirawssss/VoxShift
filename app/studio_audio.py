"""Outils hors ligne et mesures locales de VoxShift."""

import math
from pathlib import Path
import shutil
import subprocess
import tempfile

import numpy as np
import soundfile as sf
from scipy import signal


def profile(audio, sr):
    import parselmouth

    y = np.asarray(audio, dtype=np.float32).reshape(-1)
    if len(y) < sr or not np.isfinite(y).all():
        raise ValueError("Enregistre au moins une seconde de voix claire.")
    h = sr // 50
    frames = y[: len(y) // h * h].reshape(-1, h)
    level = 10 * np.log10(1e-10 + np.mean(frames**2, axis=1))
    low, high = np.percentile(level, [10, 90])
    active = level > max(-56, high - 28)
    pitch = parselmouth.Sound(y, sr).to_pitch(time_step=0.02, pitch_floor=65, pitch_ceiling=550)
    f = pitch.selected_array["frequency"]
    f = f[f > 0]
    if len(f) < 12 or high < -55:
        raise ValueError("Voix trop faible ou trop peu de sons voisés.")
    center = float(np.median(f))
    span = 12 * np.log2(np.percentile(f, 90) / np.percentile(f, 10))
    clipped = float(np.mean(np.abs(y) >= 0.995))
    # Enveloppe spectrale sur les trames actives, approximation de la couleur du timbre.
    power = np.abs(np.fft.rfft(frames[active][:1000] * np.hanning(h), axis=1)).mean(0)
    freq = np.fft.rfftfreq(h, 1 / sr)
    band = (freq > 300) & (freq < 3400)
    color = float(np.average(freq[band], weights=power[band] + 1e-8))
    return dict(
        pitch=center,
        color=color,
        span=float(span),
        low=float(low),
        high=float(high),
        clipped=clipped,
        active=float(active.mean()),
        seconds=len(y) / sr,
    )


def calibration(src, ref):
    target = ref or src
    pitch = round(12 * math.log2(target["pitch"] / src["pitch"]))
    tone = 4 * math.log2(target["color"] / src["color"])
    gate = min(src["high"] - 22, src["low"] + 6)
    return dict(
        pitch=max(-12, min(12, pitch)),
        formant=round(max(-1.5, min(1.5, tone)), 1),
        threshold=max(-58, min(-28, round(gate))),
        rms_mix_rate=0.65,
        index_rate=0.52,
    )


def read_sample(path, seconds=20):
    import librosa

    return librosa.load(str(path), sr=16000, mono=True, duration=seconds)[0]


def audit(folder):
    stats = []
    skipped = 0
    for p in sorted(folder.rglob("*")):
        if p.suffix.lower() not in {".wav", ".ogg", ".mp3", ".flac"}:
            continue
        try:
            with sf.SoundFile(p) as f:
                for block in f.blocks(blocksize=f.samplerate * 20, dtype="float32", always_2d=True):
                    try:
                        stats.append(profile(block.mean(axis=1), f.samplerate))
                    except ValueError:
                        skipped += 1
        except RuntimeError:
            skipped += 1
    if not stats:
        raise ValueError("Aucune voix mesurable dans ce dossier.")
    sec = sum(p["seconds"] * p["active"] for p in stats)
    span, contrast, clip = (
        float(np.mean(x))
        for x in (
            [p["span"] for p in stats],
            [p["high"] - p["low"] for p in stats],
            [p["clipped"] for p in stats],
        )
    )
    score = round(
        35 * min(sec / 600, 1)
        + 25 * min(contrast / 32, 1)
        + 20 * min(span / 9, 1)
        + 20 * max(0, 1 - clip * 100)
    )
    return (
        f"{score}/100  ·  {sec / 60:.1f} min actives  ·  dynamique {contrast:.0f} dB  ·  "
        f"saturation {clip:.2%}  ·  étendue {span:.1f} demi-tons  ·  {skipped} blocs écartés"
    )


def isolate(y, sr):
    """Réduction spectrale stationnaire, sans modifier la durée."""
    y = signal.sosfilt(signal.butter(3, 70, "highpass", fs=sr, output="sos"), y).astype("f")
    _, _, z = signal.stft(y, sr, nperseg=1024, noverlap=768)
    mag = abs(z)
    noise = np.percentile(mag, 12, axis=1, keepdims=True)
    mask = np.clip(1.0 - 1.4 * noise / (mag + 1e-7), 0.18, 1)
    return signal.istft(z * mask, sr, nperseg=1024, noverlap=768)[1][: len(y)].astype("f")


def merge(a, b, ratio, dest):
    import torch

    if dest.exists() or a == b:
        raise ValueError("Choisis deux voix distinctes et un nouveau nom.")
    x, y = [torch.load(p, map_location="cpu", weights_only=True) for p in (a, b)]
    if (
        any(x.get(k) != y.get(k) for k in ("config", "version", "f0", "sr"))
        or x["weight"].keys() != y["weight"].keys()
    ):
        raise ValueError("Les architectures, fréquences ou poids de ces voix ne correspondent pas.")
    for key, v in x["weight"].items():
        other = y["weight"][key]
        if v.shape != other.shape:
            raise ValueError("Dimensions incompatibles : " + key)
        if v.is_floating_point():
            x["weight"][key] = torch.lerp(v.float(), other.float(), ratio).to(v.dtype)
    x["info"] = "VoxShift • Mix"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent.parent) as tmp:
        tmp = Path(tmp)
        torch.save(x, tmp / (dest.name + ".pth"))
        dest.mkdir()
        (tmp / (dest.name + ".pth")).rename(dest / (dest.name + ".pth"))
    return dest.name


def process_media(source, dest, settings, clean, progress):
    import engine

    if dest.exists():
        raise ValueError("Choisis un nouveau fichier de destination.")
    ff = shutil.which("ffmpeg")
    video = dest.suffix.lower() == ".mp4"
    if not ff and (video or source.suffix.lower() not in {".wav", ".flac", ".ogg"}):
        raise RuntimeError("FFmpeg est requis pour ce format.")

    def run(*args):
        r = subprocess.run(
            [ff, "-nostdin", "-v", "error", "-n", *map(str, args)],
            capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if r.returncode:
            raise RuntimeError(r.stderr.decode(errors="replace")[-350:])

    with tempfile.TemporaryDirectory(dir=dest.parent) as d:
        d = Path(d)
        if ff:
            run("-i", source, "-vn", "-ac", "1", "-ar", "48000", "-c:a", "pcm_f32le", d / "in.wav")
            audio = d / "in.wav"
        else:
            audio = source
        e = engine.VoiceEngine()
        e.s = settings
        e.rvc = e._load_rvc(settings)
        e._setup_buffers(offline_rate=48000)
        e._prewarm()
        n = e.block_frame
        out = np.zeros((n, 1), "f")
        offset = e.crossfade_frame + e.sola_search_frame - e.sola_buffer_frame
        with sf.SoundFile(audio) as src, sf.SoundFile(d / "out.wav", "w", 48000, 1, subtype="PCM_24") as sink:
            if src.samplerate != 48000:
                raise RuntimeError("Utilise un WAV à 48 kHz ou installe FFmpeg.")
            total = len(src)
            if total < 1:
                raise ValueError("Aucune piste sonore.")
            for start in range(0, total + offset, n):
                block = src.read(n, dtype="float32", always_2d=True, fill_value=0).mean(axis=1)
                if clean:
                    block = isolate(block, 48000)
                e._process(block[:, None], out, mix=False)
                sink.write(np.clip(out[max(0, offset - start) : min(n, total + offset - start), 0], -1, 1))
                progress(min(total, start + n), total, "Conversion")
        result = d / "out.wav"
        if video:
            run(
                "-i",
                source,
                "-i",
                result,
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                d / "out.mp4",
            )
            result = d / "out.mp4"
        result.rename(dest)
    return str(dest)
