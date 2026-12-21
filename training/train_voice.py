"""Transforme des enregistrements en voix VoxShift (modèle RVC v2, 40 kHz).

    .venv\\Scripts\\python training\\train_voice.py --audio training\\recordings\\MaVoix --name MaVoix

Lancé par l'onglet « Créer une voix » dans un processus à part. Chaque ligne commençant par « @ »
est un message JSON pour l'interface. Écrire « stop » sur l'entrée standard arrête l'entraînement
en gardant la voix obtenue jusque-là.
"""

import argparse
import json
import os
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ["RVC_CUDA_GRAPH"] = "0"      # longueurs variables : les CUDA Graphs rempliraient la mémoire
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import faiss  # noqa: E402
import librosa  # noqa: E402
import numpy as np  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
from scipy.signal import butter, sosfilt  # noqa: E402

from infer.hubert import extract_hubert_features, load_hubert_model  # noqa: E402
from infer.module import commons  # noqa: E402
from infer.module.models import MultiPeriodDiscriminatorV2, SynthesizerTrnMs768NSFsid  # noqa: E402
from infer.rmvpe import RMVPE  # noqa: E402

SR, HOP, N_FFT, N_MELS = 40000, 400, 2048, 125
SEGMENT = 12800                         # morceau audio comparé à chaque étape
MIN_VOICE_S = 60
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".ogg"}
CONFIG = [1025, 32, 192, 192, 768, 2, 6, 3, 0, "1", [3, 7, 11], [[1, 3, 5]] * 3,
          [10, 10, 2, 2], 512, [16, 16, 4, 4], 109, 256, SR]
PRETRAINED = ("pretrained_v2/f0G40k.pth", "pretrained_v2/f0D40k.pth")
REPO = "lj1995/VoiceConversionWebUI"

stop_asked = threading.Event()


def say(stage, done=0, total=0, text="", **extra):
    print("@" + json.dumps({"stage": stage, "done": done, "total": total, "text": text, **extra}), flush=True)


def listen_stop():
    for line in sys.stdin:
        if line.strip() == "stop":
            stop_asked.set()


# ---------------------------------------------------------- préparation audio
def load_clips(folder):
    """Nettoie, retire les silences et découpe en extraits de 1 à 4 s."""
    files = sorted(p for p in folder.rglob("*") if p.suffix.lower() in AUDIO_EXTS)
    if not files:
        raise RuntimeError("Aucun enregistrement trouvé pour cette voix.")
    sos = butter(5, 48, "highpass", fs=SR, output="sos")
    clips, size = [], 4 * SR
    for i, path in enumerate(files):
        say("prepare", i, len(files), f"Nettoyage de {path.name}")
        y, _ = librosa.load(str(path), sr=SR, mono=True)
        if y.size < SR:
            continue
        y = sosfilt(sos, y).astype("float32")
        spans = []
        for a, b in librosa.effects.split(y, top_db=38, frame_length=2048, hop_length=512):
            if spans and a - spans[-1][1] < 0.4 * SR:      # petite pause : même phrase
                spans[-1][1] = b
            else:
                spans.append([a, b])
        for a, b in spans:
            a, b = max(0, a - SR // 20), min(y.size, b + SR // 20)
            parts = max(1, round((b - a) / size))
            step = int(np.ceil((b - a) / parts))
            for s in range(a, b, step):
                c = y[s:min(b, s + step)]
                peak = float(np.max(np.abs(c)))
                if c.size < SR or peak < 0.01:
                    continue
                clips.append((0.75 * 0.9 * c / peak + 0.25 * c).clip(-1, 1).astype("float32"))
    return clips


def extract(clips, device, half):
    """Contenu parlé (HuBERT) + hauteur (RMVPE), à 100 images par seconde."""
    hubert = load_hubert_model(device, half)
    rmvpe = RMVPE(str(ROOT / "assets" / "rmvpe" / "rmvpe.pt"), is_half=half, device=device)
    mel_lo, mel_hi = (1127 * np.log(1 + f / 700) for f in (50, 1100))
    items, index_feats = [], []
    for i, wav in enumerate(clips):
        if i % 10 == 0:
            say("features", i, len(clips), "Analyse de la voix")
        w16 = torch.from_numpy(librosa.resample(wav, orig_sr=SR, target_sr=16000)).to(device)
        with torch.no_grad():
            src = (w16.half() if half else w16)[None]
            feats = extract_hubert_features(hubert, src, "v2")[0].float().cpu().numpy()
        f0 = np.asarray(rmvpe.infer_from_audio(w16, thred=0.03), dtype="float32")
        voiced = f0 > 0
        if not np.isfinite(feats).all() or voiced.mean() < 0.15:
            continue                                    # bruit, souffle ou musique sans voix
        # même traitement de la hauteur que infer/rtrvc.py, pour coller au temps réel
        f0[~voiced] = np.interp(np.where(~voiced)[0], np.where(voiced)[0], f0[voiced])
        m = 1127 * np.log(1 + f0 / 700)
        coarse = np.rint(np.clip((m - mel_lo) * 254 / (mel_hi - mel_lo) + 1, 1, 255)).astype("int64")
        phone = np.repeat(feats, 2, axis=0)
        n = min(len(phone), len(f0), wav.size // HOP)
        if n <= SEGMENT // HOP:
            continue
        index_feats.append(feats)
        items.append((torch.from_numpy(phone[:n]), torch.from_numpy(coarse[:n]),
                      torch.from_numpy(f0[:n]), torch.from_numpy(wav[:n * HOP])))
    return items, index_feats


# -------------------------------------------------------------- entraînement
class Spectral:
    def __init__(self, device):
        self.window = torch.hann_window(N_FFT, device=device)
        self.mel = torch.from_numpy(librosa.filters.mel(sr=SR, n_fft=N_FFT, n_mels=N_MELS)).float().to(device)

    def spec(self, y):
        pad = (N_FFT - HOP) // 2
        y = F.pad(y[:, None].float(), (pad, pad), mode="reflect")[:, 0]
        s = torch.stft(y, N_FFT, HOP, N_FFT, self.window, center=False, return_complex=True)
        return torch.sqrt(s.real ** 2 + s.imag ** 2 + 1e-6)

    def log_mel(self, spec):
        return torch.log(torch.clamp(self.mel @ spec, min=1e-5))


def make_batch(items, device):
    lens = [len(it[0]) for it in items]
    n = max(lens)
    phone = torch.zeros(len(items), n, 768)
    pitch = torch.zeros(len(items), n, dtype=torch.long)
    pitchf = torch.zeros(len(items), n)
    wav = torch.zeros(len(items), n * HOP)
    for i, (ph, co, f0, w) in enumerate(items):
        phone[i, :lens[i]], pitch[i, :lens[i]], pitchf[i, :lens[i]] = ph, co, f0
        wav[i, :w.numel()] = w
    return [t.to(device) for t in (phone, pitch, pitchf, wav, torch.tensor(lens))]


def load_pretrained(net_g, net_d):
    from huggingface_hub import hf_hub_download

    base = ROOT / "assets"
    for name, net, what in ((PRETRAINED[0], net_g, "1/2"), (PRETRAINED[1], net_d, "2/2")):
        path = base / name
        if not path.is_file():
            say("download", 0, 0, f"Téléchargement du modèle de départ {what} (une seule fois)")
            hf_hub_download(REPO, name, local_dir=base)
        net.load_state_dict(torch.load(path, map_location="cpu", weights_only=True)["model"])


def train(items, steps, batch, device, pretrained=True):
    torch.manual_seed(1234)
    net_g = SynthesizerTrnMs768NSFsid(*CONFIG, is_half=False)
    net_d = MultiPeriodDiscriminatorV2()
    if pretrained:
        load_pretrained(net_g, net_d)
    net_g, net_d = net_g.to(device).train(), net_d.to(device).train()
    opts = [torch.optim.AdamW(n.parameters(), 1e-4, betas=(0.8, 0.99), eps=1e-9) for n in (net_g, net_d)]
    cuda = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=cuda)
    sp, sid = Spectral(device), None
    rng = np.random.default_rng(0)
    order, avg, step, t0 = [], None, 0, time.time()
    say("train", 0, steps, "Entraînement")
    while step < steps and not stop_asked.is_set():
        if len(order) < batch:
            order = list(rng.permutation(len(items))) + order
        picked, order = order[:batch], order[batch:]
        try:
            phone, pitch, pitchf, wav, lens = make_batch([items[i] for i in picked], device)
            sid = torch.zeros(len(picked), dtype=torch.long, device=device)
            spec = sp.spec(wav)
            with torch.autocast("cuda", dtype=torch.float16, enabled=cuda):
                fake, ids, _, mask, (_, z_p, m_p, logs_p, _, logs_q) = net_g(
                    phone, lens, pitch, pitchf, spec, lens, sid)
                real = commons.slice_segments(wav[:, None], ids * HOP, SEGMENT)
                d_r, d_f, _, _ = net_d(real, fake.detach())
            loss_d = sum(((1 - r.float()) ** 2).mean() + (f.float() ** 2).mean() for r, f in zip(d_r, d_f))
            opts[1].zero_grad(set_to_none=True)
            scaler.scale(loss_d).backward()
            scaler.unscale_(opts[1])
            torch.nn.utils.clip_grad_norm_(net_d.parameters(), 1000.0)
            scaler.step(opts[1])

            with torch.autocast("cuda", dtype=torch.float16, enabled=cuda):
                _, d_f, fm_r, fm_f = net_d(real, fake)
            mel_r = commons.slice_segments(sp.log_mel(spec), ids, SEGMENT // HOP)
            mel_f = sp.log_mel(sp.spec(fake[:, 0]))
            loss_mel = F.l1_loss(mel_f, mel_r) * 45
            z_p, m_p, logs_p, logs_q = (t.float() for t in (z_p, m_p, logs_p, logs_q))
            kl = logs_p - logs_q - 0.5 + 0.5 * (z_p - m_p) ** 2 * torch.exp(-2 * logs_p)
            loss_kl = (kl * mask).sum() / mask.sum()
            loss_fm = 2 * sum((a.detach().float() - b.float()).abs().mean()
                              for r, f in zip(fm_r, fm_f) for a, b in zip(r, f))
            loss_adv = sum(((1 - f.float()) ** 2).mean() for f in d_f)
            loss_g = loss_mel + loss_kl + loss_fm + loss_adv
            opts[0].zero_grad(set_to_none=True)
            scaler.scale(loss_g).backward()
            scaler.unscale_(opts[0])
            torch.nn.utils.clip_grad_norm_(net_g.parameters(), 1000.0)
            scaler.step(opts[0])
            scaler.update()
        except torch.cuda.OutOfMemoryError:
            if batch <= 2:
                raise RuntimeError("Pas assez de mémoire sur la carte graphique. Ferme les jeux et réessaie.")
            batch = max(2, batch // 2)
            phone = wav = spec = fake = real = None
            for o in opts:
                o.zero_grad(set_to_none=True)
            torch.cuda.empty_cache()
            scaler = torch.amp.GradScaler("cuda", enabled=cuda)
            print(f"Mémoire pleine : lots de {batch}", flush=True)
            continue
        step += 1
        if step == 10:
            t0 = time.time()                    # les premières étapes sont lentes, on ne les compte pas
        if step % 10 == 0 or step == steps:
            mel = float(loss_mel) / 45
            if not np.isfinite(mel):
                raise RuntimeError("L'entraînement a divergé. Vérifie que l'enregistrement contient une voix claire.")
            avg = mel if avg is None else 0.9 * avg + 0.1 * mel
            left = int((time.time() - t0) / (step - 10) * (steps - step)) if step >= 30 else None
            say("train", step, steps, "Entraînement", eta=left, quality=round(avg, 3))
    if step < 10:
        raise RuntimeError("Entraînement arrêté trop tôt : rien à garder.")
    return net_g, step, batch


# -------------------------------------------------------------- sauvegarde
def save_voice(net_g, index_feats, name, steps, models_dir):
    say("save", 0, 0, "Création de la voix")
    tmp = models_dir.parent / f".{name}.tmp"      # hors de models/ : jamais listé à moitié fini
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    weight = {k: v.detach().cpu().half() for k, v in net_g.state_dict().items() if not k.startswith("enc_q.")}
    torch.save({"weight": weight, "config": list(CONFIG), "info": f"{steps} étapes (VoxShift)",
                "sr": "40k", "f0": 1, "version": "v2"}, tmp / f"{name}.pth")

    feats = np.concatenate(index_feats).astype("float32")
    np.random.default_rng(0).shuffle(feats)
    cells = max(1, min(int(16 * np.sqrt(len(feats))), len(feats) // 39))
    index = faiss.index_factory(feats.shape[1], f"IVF{cells},Flat")
    index.train(feats)
    index.add(feats)
    # plusieurs cellules : il y a toujours les 8 voisins demandés par rtrvc.py
    faiss.extract_index_ivf(index).nprobe = min(cells, 4)
    faiss.write_index(index, str(tmp / f"added_IVF{cells}_Flat_{name}_v2.index"))

    # remplace l'ancienne version seulement quand la nouvelle est complète
    dst = models_dir / name
    dst.mkdir(parents=True, exist_ok=True)
    for old in [*dst.glob("*.pth"), *dst.glob("*.index")]:
        old.unlink()
    for f in tmp.iterdir():
        f.replace(dst / f.name)
    tmp.rmdir()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--audio", required=True, type=Path)
    p.add_argument("--name", required=True)
    p.add_argument("--steps", type=int, default=3000)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--models", type=Path, default=ROOT / "models")
    p.add_argument("--from-scratch", action="store_true", help="sans modèle de départ (tests techniques)")
    p.add_argument("--min-seconds", type=float, default=MIN_VOICE_S)
    a = p.parse_args()
    threading.Thread(target=listen_stop, daemon=True).start()
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    if device.type == "cpu" and not a.from_scratch:
        raise RuntimeError("Il faut une carte graphique NVIDIA pour créer une voix.")
    torch.backends.cudnn.benchmark = False      # longueurs variables

    items, index_feats = extract(load_clips(a.audio), device, device.type == "cuda")
    voice_s = sum(len(it[0]) for it in items) / 100
    print(f"{len(items)} extraits, {voice_s:.0f} s de voix", flush=True)
    if voice_s < a.min_seconds:
        raise RuntimeError(f"Seulement {voice_s:.0f} s de voix utilisable. Il en faut au moins "
                           f"{a.min_seconds:.0f} s, et 10 min pour un bon résultat.")
    torch.cuda.empty_cache()
    net_g, steps, batch = train(items, a.steps, a.batch, device, not a.from_scratch)
    if device.type == "cuda":
        print(f"Mémoire GPU max : {torch.cuda.max_memory_allocated() / 2**30:.1f} Go, lots de {batch}", flush=True)
    save_voice(net_g, index_feats, a.name, steps, a.models)
    say("done", 1, 1, "Voix prête", name=a.name)


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8")
    try:
        main()
    except Exception as e:
        traceback.print_exc()
        say("error", text=str(e) or type(e).__name__)
        sys.exit(1)
