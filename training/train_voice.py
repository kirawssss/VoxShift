"""Transforme des enregistrements en voix VoxShift (modèle RVC v2, 40 kHz).

    .venv\\Scripts\\python training\\train_voice.py --audio training\\recordings\\MaVoix --name MaVoix

Lancé par l'onglet « Créer une voix » dans un processus à part. Chaque ligne commençant par « @ »
est un message JSON pour l'interface. Sur l'entrée standard, « stop » arrête l'entraînement et garde
la voix obtenue, « pause » s'arrête sans créer la voix. Dans les deux cas, relancer la même commande
reprend au même point (sauvegarde dans training/checkpoints, --fresh pour repartir de zéro).
"""

import argparse
import hashlib
import json
import os
import tempfile
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ["RVC_CUDA_GRAPH"] = "0"      # longueurs variables : les CUDA Graphs rempliraient la mémoire
ROOT = Path(__file__).resolve().parent.parent
# Le dossier des dépendances peut être en lecture seule.
os.environ.setdefault("NUMBA_CACHE_DIR", str(ROOT / ".cache" / "numba"))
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
CHECKPOINT = "etat.pt"
AUTOSAVE_S = 600                        # sauvegarde automatique, en cas de coupure
AUDIO_EXTS = {".wav", ".flac", ".mp3", ".ogg"}
CONFIG = [1025, 32, 192, 192, 768, 2, 6, 3, 0, "1", [3, 7, 11], [[1, 3, 5]] * 3,
          [10, 10, 2, 2], 512, [16, 16, 4, 4], 109, 256, SR]
PRETRAINED = ("pretrained_v2/f0G40k.pth", "pretrained_v2/f0D40k.pth")
REPO = "lj1995/VoiceConversionWebUI"

stop_asked = threading.Event()
pause_asked = threading.Event()


def say(stage, done=0, total=0, text="", **extra):
    print("@" + json.dumps({"stage": stage, "done": done, "total": total, "text": text, **extra}), flush=True)


def listen_stop():
    for line in sys.stdin:
        if line.strip() == "pause":
            pause_asked.set()
        if line.strip() in ("stop", "pause"):
            stop_asked.set()


# ---------------------------------------------------------- préparation audio
def audio_files(folder):
    return sorted(p for p in folder.rglob("*") if p.suffix.lower() in AUDIO_EXTS)


def quiet_parts(y):
    """Coupes sur des creux de 20 ms, sans chevauchement ni fin tronquée."""
    start = 0
    while len(y) - start > 4 * SR:
        count = (len(y) - start + 4 * SR - 1) // (4 * SR)
        ideal = start + (len(y) - start) // count
        lo = max(start + SR, ideal - SR // 3, len(y) - (count - 1) * 4 * SR)
        hi = min(start + 4 * SR, ideal + SR // 3, len(y) - (count - 1) * SR)
        points = np.arange(lo, hi + 1, SR // 200)
        half = SR // 100
        power = np.cumsum(np.r_[0., y[lo-half:hi+half] ** 2], dtype=np.float64)
        energy = power[points - lo + 2 * half] - power[points - lo]
        cut = int(points[np.argmin(energy)])
        yield y[start:cut]
        start = cut
    yield y[start:]


def load_clips(folder):
    """Nettoie, retire les silences et découpe en extraits de 1 à 4 s."""
    files = audio_files(folder)
    if not files:
        raise RuntimeError("Aucun enregistrement trouvé pour cette voix.")
    sos = butter(5, 48, "highpass", fs=SR, output="sos")
    clips, seen = [], set()
    invalid = duplicate = saturated = 0
    for i, path in enumerate(files):
        say("prepare", i, len(files), f"Nettoyage de {path.name}")
        y, _ = librosa.load(str(path), sr=SR, mono=True)
        if not np.isfinite(y).all():
            invalid += 1
            continue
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
            for c in quiet_parts(y[a:b]):
                peak = float(np.max(np.abs(c)))
                if c.size < SR or peak < 0.01:
                    continue
                fingerprint = hashlib.blake2b(c, digest_size=16).digest()
                if fingerprint in seen:
                    duplicate += 1
                    continue
                seen.add(fingerprint)
                if np.mean(np.abs(c) >= .995) > .005:
                    saturated += 1
                clips.append((0.75 * 0.9 * c / peak + 0.25 * c).clip(-1, 1).astype("float32"))
    print(f"Préparation : {len(clips)} extraits, {duplicate} doublons ignorés, "
          f"{invalid} fichiers avec valeurs invalides ignorés, {saturated} extraits potentiellement saturés conservés.",
          flush=True)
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
        if (not len(f0) or not np.isfinite(f0).all() or not np.isfinite(feats).all()
                or voiced.mean() < 0.15):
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


def epoch_order(items, batch, rng, carry=0):
    """Chaque extrait apparaît une fois. Mélanger aussi les lots pour éviter un ordre croissant."""
    order = [int(i) for i in rng.permutation(len(items))]
    if len(order) <= batch:
        return order
    # Compléter le lot en attente avant de former les lots de durées proches.
    prefix = (-carry) % batch
    first, order = order[:prefix], order[prefix:]
    tail = len(order) % batch
    limit = len(order) - tail
    groups = []
    for i in range(0, limit, batch * 12):
        block = order[i:min(limit, i + batch * 12)]
        block.sort(key=lambda j: (len(items[j][0]) + 49) // 50)
        groups.extend(block[k:k + batch] for k in range(0, len(block), batch))
    rng.shuffle(groups)
    return first + [idx for group in groups for idx in group] + order[limit:]


def make_batch(items, device):
    lens = [len(it[0]) for it in items]
    n = -(-max(lens) // 50) * 50        # peu de tailles différentes : cuDNN garde ses réglages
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


def discriminate(net_d, x):
    """Avis de chaque discriminateur + ses couches internes."""
    return zip(*(d(x) for d in net_d.discriminators))


class Trainer:
    """Tout ce qu'il faut garder pour reprendre exactement où on s'était arrêté."""

    def __init__(self, device, batch):
        self.device, self.batch = device, batch
        self.cuda = device.type == "cuda"
        self.net_g = SynthesizerTrnMs768NSFsid(*CONFIG, is_half=False)
        self.net_d = MultiPeriodDiscriminatorV2()
        self.step, self.avg, self.order = 0, None, []
        self.rng = np.random.default_rng(0)
        self.spectral = Spectral(device)

    def ready(self):
        """Envoie les réseaux sur la carte et crée les optimiseurs (après le chargement des poids)."""
        self.net_g.to(self.device).train()
        self.net_d.to(self.device).train()
        self.opt_g, self.opt_d = (
            torch.optim.AdamW(n.parameters(), 1e-4, betas=(0.8, 0.99), eps=1e-9, fused=self.cuda)
            for n in (self.net_g, self.net_d))
        self.new_scaler()

    def new_scaler(self):
        self.scaler = torch.amp.GradScaler("cuda", enabled=self.cuda)

    # ------------------------------------------------------------ reprise
    def save(self, folder, data, target):
        """Écrit à côté puis remplace : une coupure ne peut pas abîmer la sauvegarde précédente."""
        folder.mkdir(parents=True, exist_ok=True)
        state = {"format": 1, "step": self.step, "avg": self.avg, "batch": self.batch, "data": data,
                 "order": [int(i) for i in self.order], "rng": self.rng.bit_generator.state,
                 "torch_rng": torch.get_rng_state(),
                 "cuda_rng": torch.cuda.get_rng_state(self.device) if self.cuda else None,
                 "net_g": self.net_g.state_dict(), "net_d": self.net_d.state_dict(),
                 "opt_g": self.opt_g.state_dict(), "opt_d": self.opt_d.state_dict(),
                 "scaler": self.scaler.state_dict()}
        tmp = folder / "etat.tmp"
        torch.save(state, tmp)
        os.replace(tmp, folder / CHECKPOINT)
        info = folder / "etat.json.tmp"
        info.write_text(json.dumps({"step": self.step, "target": target}), encoding="utf-8")
        os.replace(info, folder / "etat.json")

    def load(self, folder, data):
        try:
            state = torch.load(folder / CHECKPOINT, map_location="cpu", weights_only=True)
            if state["format"] != 1:
                raise ValueError("format inconnu")
            self.net_g.load_state_dict(state["net_g"])
            self.net_d.load_state_dict(state["net_d"])
            self.ready()
            self.opt_g.load_state_dict(state["opt_g"])
            self.opt_d.load_state_dict(state["opt_d"])
            self.scaler.load_state_dict(state["scaler"])
        except Exception as e:
            traceback.print_exc()
            raise RuntimeError("La sauvegarde de cet entraînement est illisible. "
                               "Clique sur « Repartir de zéro ».") from e
        self.step, self.avg = state["step"], state["avg"]
        self.batch = min(self.batch, state["batch"])
        torch.set_rng_state(state["torch_rng"])
        if self.cuda and state["cuda_rng"] is not None:
            torch.cuda.set_rng_state(state["cuda_rng"], self.device)
        if state["data"] == data:       # mêmes enregistrements : on reprend au même extrait
            self.order, self.rng.bit_generator.state = state["order"], state["rng"]
        else:
            print("Découpage ou données modifiés : poids conservés, ordre des extraits réinitialisé.", flush=True)

    # --------------------------------------------------------- une étape
    def train_step(self, items):
        """Renvoie l'écart spectral (tenseur, pour ne pas faire attendre la carte à chaque étape)."""
        sp, scaler = self.spectral, self.scaler
        amp = {"device_type": "cuda", "dtype": torch.float16, "enabled": self.cuda}
        phone, pitch, pitchf, wav, lens = make_batch(items, self.device)
        sid = torch.zeros(len(items), dtype=torch.long, device=self.device)
        spec = sp.spec(wav)

        # 1. discriminateurs : vraie et fausse voix dans le même passage
        with torch.autocast(**amp):
            fake, ids, _, mask, (_, z_p, m_p, logs_p, _, logs_q) = self.net_g(
                phone, lens, pitch, pitchf, spec, lens, sid)
            real = commons.slice_segments(wav[:, None], ids * HOP, SEGMENT)
            out, unused_maps = discriminate(self.net_d, torch.cat((real, fake.detach().to(real))))
            del unused_maps
        loss_d = 0
        for o in out:
            r, f = o.float().chunk(2)
            loss_d = loss_d + ((1 - r) ** 2).mean() + (f ** 2).mean()
        self.opt_d.zero_grad(set_to_none=True)
        scaler.scale(loss_d).backward()
        scaler.unscale_(self.opt_d)
        torch.nn.utils.clip_grad_norm_(self.net_d.parameters(), 1000.0)
        scaler.step(self.opt_d)
        self.opt_d.zero_grad(set_to_none=True)

        # 2. générateur : les discriminateurs servent de juges, leurs gradients seraient jetés
        self.net_d.requires_grad_(False)
        try:
            with torch.autocast(**amp):
                with torch.no_grad():
                    _, fm_r = discriminate(self.net_d, real)
                out, fm_f = discriminate(self.net_d, fake)
            # La projection mel agit indépendamment sur chaque trame.
            mel_r = sp.log_mel(commons.slice_segments(spec, ids, SEGMENT // HOP))
            loss_mel = F.l1_loss(sp.log_mel(sp.spec(fake[:, 0])), mel_r)
            z_p, m_p, logs_p, logs_q = (t.float() for t in (z_p, m_p, logs_p, logs_q))
            kl = logs_p - logs_q - 0.5 + 0.5 * (z_p - m_p) ** 2 * torch.exp(-2 * logs_p)
            loss_kl = (kl * mask).sum() / mask.sum()
            loss_fm = 2 * sum((a.float() - b.float()).abs().mean()
                              for r, f in zip(fm_r, fm_f) for a, b in zip(r, f))
            loss_adv = sum(((1 - f.float()) ** 2).mean() for f in out)
            self.opt_g.zero_grad(set_to_none=True)
            scaler.scale(45 * loss_mel + loss_kl + loss_fm + loss_adv).backward()
        finally:
            self.net_d.requires_grad_(True)
        scaler.unscale_(self.opt_g)
        torch.nn.utils.clip_grad_norm_(self.net_g.parameters(), 1000.0)
        scaler.step(self.opt_g)
        self.opt_g.zero_grad(set_to_none=True)
        scaler.update()
        return loss_mel.detach()

    # ------------------------------------------------------------- boucle
    def run(self, items, steps, autosave=None):
        first, t0, saved = self.step, time.time(), time.time()
        say("train", self.step, steps, "Entraînement")
        while self.step < steps and not stop_asked.is_set():
            if len(self.order) < self.batch:
                # Ne jamais repousser indéfiniment la fin d'une époque.
                self.order.extend(epoch_order(items, self.batch, self.rng, len(self.order)))
            picked, self.order = self.order[:self.batch], self.order[self.batch:]
            try:
                mel = self.train_step([items[i] for i in picked])
            except torch.cuda.OutOfMemoryError:
                if self.batch <= 2:
                    raise RuntimeError("Pas assez de mémoire sur la carte graphique. Ferme les jeux et réessaie.")
                self.order = picked + self.order
                self.batch = max(2, self.batch // 2)
                for o in (self.opt_g, self.opt_d):
                    o.zero_grad(set_to_none=True)
                self.new_scaler()
                print(f"Mémoire pleine : lots de {self.batch}", flush=True)
                mel = None
            if mel is None:             # hors du « except », qui garde les tenseurs en mémoire
                torch.cuda.empty_cache()
                continue
            self.step += 1
            done = self.step - first
            if done == 10:
                t0 = time.time()        # les premières étapes sont lentes, on ne les compte pas
            if self.step % 10 == 0 or self.step == steps:
                mel = float(mel)
                if not np.isfinite(mel):
                    raise RuntimeError("L'entraînement a divergé. Vérifie que l'enregistrement contient une voix claire.")
                self.avg = mel if self.avg is None else 0.9 * self.avg + 0.1 * mel
                left = int((time.time() - t0) / (done - 10) * (steps - self.step)) if done >= 30 else None
                say("train", self.step, steps, "Entraînement", eta=left, quality=round(self.avg, 3))
                if autosave and time.time() - saved > AUTOSAVE_S:
                    autosave()
                    saved = time.time()


# -------------------------------------------------------------- sauvegarde
def save_voice(net_g, index_feats, name, steps, models_dir):
    say("save", 0, 0, "Création de la voix")
    if not name or Path(name).name != name or name in (".", "..") or ":" in name:
        raise ValueError("Nom de voix invalide")
    models_dir.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".export-", dir=models_dir.parent))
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

    publish_voice(tmp, models_dir / name)


def publish_voice(tmp, dst):
    """Mettre l'ancienne voix à l'abri avant le remplacement, même sous Windows."""
    if not dst.exists():
        tmp.rename(dst)
        return
    backups = dst.parent.parent / "voice_backups" / dst.name
    backups.mkdir(parents=True, exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix=time.strftime("%Y%m%d-%H%M%S-"), dir=backups))
    moved, installed = [], []
    try:
        for old in [*dst.glob("*.pth"), *dst.glob("*.index")]:
            moved.append(old.rename(backup / old.name))
        for f in list(tmp.iterdir()):
            installed.append(f.rename(dst / f.name))
    except OSError:
        for f in installed:
            f.rename(tmp / f.name)
        for f in moved:
            f.rename(dst / f.name)
        raise
    tmp.rmdir()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--audio", required=True, type=Path)
    p.add_argument("--name", required=True)
    p.add_argument("--steps", type=int, default=3000)
    p.add_argument("--batch", type=int, default=8)
    p.add_argument("--models", type=Path, default=ROOT / "models")
    p.add_argument("--checkpoints", type=Path, default=ROOT / "training" / "checkpoints")
    p.add_argument("--fresh", action="store_true", help="ignorer l'entraînement sauvegardé")
    p.add_argument("--from-scratch", action="store_true", help="sans modèle de départ (tests techniques)")
    p.add_argument("--min-seconds", type=float, default=MIN_VOICE_S)
    a = p.parse_args()
    threading.Thread(target=listen_stop, daemon=True).start()
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    if device.type == "cpu" and not a.from_scratch:
        raise RuntimeError("Il faut une carte graphique NVIDIA pour créer une voix.")
    torch.backends.cudnn.benchmark = True

    items, index_feats = extract(load_clips(a.audio), device, device.type == "cuda")
    voice_s = sum(len(it[0]) for it in items) / 100
    print(f"{len(items)} extraits, {voice_s:.0f} s de voix", flush=True)
    if voice_s < a.min_seconds:
        raise RuntimeError(f"Seulement {voice_s:.0f} s de voix utilisable. Il en faut au moins "
                           f"{a.min_seconds:.0f} s, et 10 min pour un bon résultat.")
    torch.cuda.empty_cache()
    folder = a.checkpoints / a.name
    # Invalider les anciens indices après un changement de découpage ou de données.
    data = [["quiet-v1", len(items)]] + [
        [f.relative_to(a.audio).as_posix(), f.stat().st_size, f.stat().st_mtime_ns]
        for f in audio_files(a.audio)]
    torch.manual_seed(1234)
    if a.batch < 1 or not items:
        raise RuntimeError("Il faut un lot positif et au moins un extrait exploitable.")
    trainer = Trainer(device, min(a.batch, len(items)))
    if not a.fresh and (folder / CHECKPOINT).is_file():
        trainer.load(folder, data)
        print(f"Reprise à l'étape {trainer.step}", flush=True)
    else:
        if not a.from_scratch:
            load_pretrained(trainer.net_g, trainer.net_d)
        trainer.ready()

    def save():
        """Un disque plein ne doit pas faire perdre l'entraînement en cours."""
        try:
            trainer.save(folder, data, a.steps)
            return True
        except (OSError, RuntimeError) as e:
            (folder / "etat.tmp").unlink(missing_ok=True)
            print(f"Sauvegarde impossible : {e}", flush=True)
            return False
    first = trainer.step
    trainer.run(items, a.steps, save)
    if trainer.step < 10:
        raise RuntimeError("Entraînement arrêté trop tôt : rien à garder.")
    if trainer.step > first:
        say("save", 0, 0, "Sauvegarde de l'entraînement")
        if not save() and pause_asked.is_set():
            raise RuntimeError("Impossible de sauvegarder l'entraînement. Libère 3 Go sur le disque.")
    if device.type == "cuda":
        print(f"Mémoire GPU max : {torch.cuda.max_memory_allocated() / 2**30:.1f} Go, lots de {trainer.batch}", flush=True)
    if pause_asked.is_set():
        say("paused", trainer.step, a.steps, "En pause")
        return
    save_voice(trainer.net_g, index_feats, a.name, trainer.step, a.models)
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
