"""Moteur audio temps réel : micro -> voix IA (RVC) -> micro virtuel (+ soundboard).

Le traitement (buffers, resampling, SOLA) reprend la logique de
realtime_gui.py du projet RVC (licence MIT, voir LICENSE_RVC.txt).
"""

import copy
from collections import deque
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import librosa  # noqa: E402
import sounddevice as sd  # noqa: E402
import torch  # noqa: E402
import torch.nn.functional as F  # noqa: E402
import torchaudio.transforms as tat  # noqa: E402

from infer import rtrvc  # noqa: E402
from master import Master  # noqa: E402
from tools.cuda_graph import configure_cuda_graph, run_cuda_graph  # noqa: E402
from tools.torchgate import TorchGate  # noqa: E402

MODELS_DIR = ROOT / "models"
SOUNDS_DIR = ROOT / "sounds"
SOUND_EXTS = {".wav", ".mp3", ".ogg", ".flac"}


# ---------------------------------------------------------------- modèles
@dataclass
class VoiceModel:
    name: str
    pth: str
    index: str = ""


def scan_models():
    """Chaque sous-dossier de models/ = une voix (.pth + .index optionnel)."""
    found = []
    if not MODELS_DIR.exists():
        return found
    for pth in sorted(MODELS_DIR.glob("*.pth")):
        idx = next(iter(sorted(MODELS_DIR.glob(pth.stem + "*.index"))), None)
        found.append(VoiceModel(pth.stem, str(pth), str(idx) if idx else ""))
    for d in sorted(p for p in MODELS_DIR.iterdir() if p.is_dir()):
        pths = sorted(d.glob("*.pth"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not pths:
            continue
        idxs = sorted(d.glob("added_*.index")) or sorted(d.glob("*.index"))
        idxs = [i for i in idxs if not i.name.startswith("trained_")]
        found.append(VoiceModel(d.name, str(pths[0]), str(idxs[0]) if idxs else ""))
    return found


def scan_sounds():
    if not SOUNDS_DIR.exists():
        return []
    return sorted(p for p in SOUNDS_DIR.iterdir() if p.suffix.lower() in SOUND_EXTS)


# --------------------------------------------------------------- appareils
def list_hostapis():
    return [h["name"] for h in sd.query_hostapis()]


def list_devices(hostapi_name):
    ins, outs = [], []
    for i, d in enumerate(sd.query_devices()):
        if sd.query_hostapis(d["hostapi"])["name"] != hostapi_name:
            continue
        if d["max_input_channels"] > 0:
            ins.append((i, d["name"]))
        if d["max_output_channels"] > 0:
            outs.append((i, d["name"]))
    return ins, outs


# ----------------------------------------------------------------- réglages
@dataclass
class Settings:
    model: VoiceModel = None
    input_device: int = None
    output_device: int = None
    monitor_device: int = None
    monitor: bool = False
    monitor_volume: float = 1.0            # ta voix dans ton casque seulement
    pitch: int = 0
    formant: float = 0.0
    index_rate: float = 0.5
    rms_mix_rate: float = 0.3
    threshold: int = -50
    trim_db: int = 0                       # volume propre à la voix
    f0method: str = "rmvpe"
    block_time: float = 0.20
    crossfade_time: float = 0.05
    extra_time: float = 2.5
    headset_aec: bool = False
    noise_in: bool = True
    noise_out: bool = False
    wasapi_exclusive: bool = False
    sound_volume: float = 0.7
    sound_to_monitor: bool = True
    input_gain_db: float = 0.0         # gain micro logiciel (dB)


class _Config:
    def __init__(self):
        if torch.cuda.is_available():
            self.device = torch.device("cuda:0")
            self.is_half = True
            torch.backends.cudnn.benchmark = True
        else:
            self.device = torch.device("cpu")
            self.is_half = False
        # CUDA Graphs : rejoue les calculs du GPU d'un bloc sans les relancer un par un
        self.cuda_graph = configure_cuda_graph(self.device)


def gpu_name():
    if torch.cuda.is_available():
        return torch.cuda.get_device_name(0)
    return "CPU (pas de GPU CUDA détecté)"


# ------------------------------------------------------------------- moteur
class NoiseProfile:
    """Bruit de fond appris dans les silences : la voix n'est jamais prise pour du bruit."""
    CHUNKS, HISTORY = 10, 150                # 1 s de bruit choisie parmi les 15 dernières secondes
    LOUDEST = 0.01                           # -40 dB : au-delà, c'est sûrement encore de la voix

    def __init__(self, sr):
        self.n = sr // 10
        self.level = 0.0
        self.chunks = deque(maxlen=self.HISTORY)
        self.rest = np.zeros(0, dtype="float32")     # un bloc peut durer moins de 100 ms

    def add(self, x):
        x = np.concatenate((self.rest, x))
        self.rest = x[len(x) // self.n * self.n:].copy()
        for i in range(0, len(x) - self.n + 1, self.n):
            c = x[i:i + self.n]
            self.chunks.append((float(np.sqrt(np.mean(c * c))), c.copy()))

    def get(self):
        """Une seconde de bruit seul, ou None tant qu'il n'y a pas eu assez de silence."""
        self.level = 0.0
        if len(self.chunks) < self.CHUNKS:
            return None
        quiet = sorted(self.chunks, key=lambda c: c[0])[:self.CHUNKS]
        if quiet[-1][0] >= self.LOUDEST:
            return None
        self.level = quiet[self.CHUNKS // 2][0]
        return np.concatenate([c for _, c in quiet])


def soft_gate(audio, history, hop, threshold):
    """Fenêtres de 40 ms, transition de 6 dB et fondu de 10 ms entre mesures."""
    x = np.concatenate((history, audio))
    history[:] = x[-4 * hop:]
    frames = np.lib.stride_tricks.sliding_window_view(x, 4 * hop)[::hop]
    level = np.sqrt(np.mean(frames * frames, axis=1))
    ratio = level / (10 ** (threshold / 20))
    gain = np.clip(2 * ratio - 1, 0, 1)
    gain = gain * gain * (3 - 2 * gain)
    # Même recouvrement que le rééchantillonneur, aucun bloc de délai ajouté.
    y = x[2 * hop:]
    y *= np.interp(np.arange(y.size), np.arange(gain.size) * hop, gain).astype(np.float32)
    return y


def rms_envelope(x, hop, length):
    """Même centrage que librosa.feature.rms, sur le périphérique du signal."""
    frames = F.pad(x, (2 * hop, 2 * hop)).unfold(0, 4 * hop, hop)
    rms = frames.square().mean(dim=-1).sqrt()
    return F.interpolate(rms[None, None], size=length + 1,
                         mode="linear", align_corners=True)[0, 0, :-1]


def peaks(x, n=96):
    """Crêtes du bloc, pour dessiner la vraie forme du son."""
    if len(x) < n:
        return np.zeros(n)
    return np.abs(x[:len(x) // n * n]).reshape(n, -1).max(axis=1)


class VoiceEngine:
    def __init__(self, on_stats=None, on_error=None, on_warn=None, on_test_done=None):
        self.config = _Config()
        self.rvc = None
        self.aec = None
        self.aec_error = ''
        self.stream = None
        self.monitor_stream = None
        self.running = False
        self.switching = False
        self.effect_on = True
        self.s = Settings()
        self.on_stats = on_stats or (lambda ms, load, lat: None)
        self.on_error = on_error or print
        self.on_warn = on_warn or print
        self.on_test_done = on_test_done or (lambda audio, sr: None)
        self._mon_buf = np.zeros(0, dtype="float32")
        self._mon_lock = threading.Lock()
        self._gpu = threading.Lock()          # empêche le flux audio de toucher le GPU pendant un chargement
        self._sounds = []                     # [audio, position]
        self._snd_lock = threading.Lock()
        self._snd_cache = {}
        self._rec = None
        self._rec_wanted = False
        self.master = Master(48000)
        self.panic = False                    # coupe voix et sons, quoi que fasse le moteur
        self.late = deque(maxlen=64)          # instants des blocs calculés trop tard
        self.gaps = deque(maxlen=64)          # instants des interruptions signalées par Windows
        self._last = 0.0
        self._mon_gain = 1.0
        self.lock_raw = True
        self.eco = False
        self.sleeping = False
        self.quiet_s = 0.
        self.protect = True
        self.scope = np.zeros(96)
        self.scope_out = np.zeros(96)
        self.history = deque(maxlen=320)      # crêtes récentes (micro, sortie) pour l'affichage
        self.clip_count = self.drop_count = 0
        self.sound_pitch = 0
        self.sound_echo = False
        self.spare = None
        self.spare_chosen = False             # préchargée par l'utilisateur : ne pas la remplacer
        self._ema = 0.0
        self.in_level_db = -90.0           # niveau du micro après gain (pour le vumètre)

    # ---------------------------------------------- réglages en direct
    def set_effect(self, on):
        if on and not self.effect_on and hasattr(self, "sola_buffer"):
            with self._gpu:
                self.sola_buffer.zero_()
                self.effect_on = True
            return
        self.effect_on = on

    def set_pitch(self, v):
        self.s.pitch = int(v)
        if self.rvc:
            self.rvc.change_key(self.s.pitch)

    def set_formant(self, v):
        self.s.formant = float(v)
        if self.rvc:
            self.rvc.change_formant(self.s.formant)

    def set_index_rate(self, v):
        self.s.index_rate = float(v) if self.switching or (self.s.model and self.s.model.index) else 0.0
        if self.rvc and not self.switching:
            self.rvc.change_index_rate(self.s.index_rate)

    def set_trim(self, v):
        self.s.trim_db = int(v)

    def set_threshold(self, v):
        self.s.threshold = int(v)

    def set_rms_mix(self, v):
        self.s.rms_mix_rate = float(v)

    def set_monitor(self, on):
        self.s.monitor = on

    def set_monitor_volume(self, v):
        self.s.monitor_volume = float(v)

    def _own_voice(self, voice):
        """Ta voix pour le casque. Le volume glisse sur un bloc : pas de clic en bougeant le curseur."""
        old, self._mon_gain = self._mon_gain, self.s.monitor_volume
        return voice * np.linspace(old, self._mon_gain, len(voice), dtype="float32")

    def set_input_gain(self, db):
        self.s.input_gain_db = float(db)

    def set_sound_volume(self, v):
        self.s.sound_volume = float(v)

    # --------------------------------------------------- démarrage / arrêt
    def _load_rvc(self, s, last=None):
        if not s.model.index:
            s.index_rate = 0.0
        rvc = rtrvc.RVC(s.pitch, s.formant, s.model.pth, s.model.index,
                        s.index_rate, self.config, last)
        if getattr(rvc, "net_g", None) is None:
            raise RuntimeError(
                f"Impossible de charger « {s.model.name} ». Le modèle est peut-être "
                "abîmé ou fait avec un autre vocoder que HiFi-GAN (détails dans voxshift.log).")
        return rvc

    def check_devices(self, s):
        """Renvoie un avertissement si micro et sortie n'ont pas la même fréquence."""
        din, dout = sd.query_devices(s.input_device), sd.query_devices(s.output_device)
        a, b = int(din["default_samplerate"]), int(dout["default_samplerate"])
        if a != b:
            return (f"Ton micro est à {a} Hz et la sortie à {b} Hz. Mets les deux à 48000 Hz "
                    "(Panneau de configuration → Son → Propriétés → Avancé), sinon ça peut craquer.")
        return ""

    def start(self, settings: Settings):
        self.stop()
        self.s = settings
        if not settings.model:
            raise RuntimeError("Aucune voix sélectionnée (mets un modèle dans le dossier models).")
        if not settings.model.index:
            settings.index_rate = 0.0
        warn = self.check_devices(settings)
        if warn:
            self.on_warn(warn)
        if self.config.device.type == "cuda":
            torch.cuda.empty_cache()
        self.rvc = self._load_rvc(settings, self.rvc)
        self._setup_buffers()
        self._prewarm()
        try:
            self._open_streams()
        except Exception as e:
            self.stop()
            msg = f"Impossible d'ouvrir le son : {e}"
            if warn:
                msg += "\n\n" + warn
            else:
                msg += "\n\nEssaie une autre « API audio » (MME ou Windows WASAPI)."
            raise RuntimeError(msg)
        self.running = True

    def stop(self):
        self.running = False
        for name in ("stream", "monitor_stream"):
            st = getattr(self, name)
            if st is not None:
                try:
                    st.abort()
                    st.close()
                except Exception:
                    pass
                setattr(self, name, None)

        if self.aec is not None:
            self.aec.stop()
            self.aec = None
        self.aec_error = ""
        self._rec = None
        self._raw_take = []
        self._rec_wanted = False
        self.late.clear()
        self.gaps.clear()
        self.history.clear()
        self._last = 0.0
        self._ema = self.quiet_s = 0.
        self.sleeping = False
        self.stop_sounds()
        self._mon_buf = np.zeros(0,dtype="float32")

    def preload(self, model, preset):
        s = copy.copy(self.s)
        s.model = model
        for key in ("pitch","formant","index_rate"):
            if key in preset:
                setattr(s,key,preset[key])
        self.spare = None
        if not self.rvc or self.s.model == model:
            raise RuntimeError("Démarre la voix et choisis une seconde voix.")
        if not self._room():
            raise RuntimeError("Moins de 900 Mo de mémoire graphique libre.")
        new = self._load_rvc(s, self.rvc)
        if self.running:
            self._warm_in_silence(new, 6.0)
        self.spare, self.spare_chosen = (model, new), True

    def _room(self):
        """Assez de mémoire graphique pour garder une seconde voix sans gêner le jeu."""
        return self.config.device.type != "cuda" or torch.cuda.mem_get_info()[0] >= 900 * 1024 ** 2

    def _is_quiet(self):
        return self.in_level_db < max(-50, self.s.threshold)

    def _warm_in_silence(self, rvc, limit):
        """La préparation coupe le son un instant : seulement entre deux phrases.
        Sans silence, la voix reste en mémoire et sera préparée au moment du changement."""
        end, quiet = time.monotonic() + limit, 0
        while self.running and time.monotonic() < end:
            quiet = quiet + 1 if self._is_quiet() else 0
            if quiet >= 3:
                with self._gpu:
                    if self.running and self._is_quiet():       # la parole a pu reprendre entre-temps
                        self._warm(rvc)
                        return True
                quiet = 0
            time.sleep(self.s.block_time)
        return False

    def _output_resampler(self, rvc):
        """Gardé avec sa voix : les CUDA Graphs déjà préparés restent valables."""
        if rvc.tgt_sr == self.samplerate:
            return None
        for rs in (getattr(rvc, "out_resampler", None), self.resampler2):
            if rs is not None and (rs.orig_freq, rs.new_freq) == (rvc.tgt_sr, self.samplerate):
                break
        else:
            rs = tat.Resample(orig_freq=rvc.tgt_sr, new_freq=self.samplerate,
                              dtype=torch.float32).to(self.config.device)
        rvc.out_resampler = rs
        return rs

    def _warm_state(self, rvc):
        return (self.input_wav_res.shape[0], self.block_frame_16k, self.return_length,
                rvc.formant_shift, self.s.f0method, self.samplerate)

    def _warm(self, rvc):
        """Prépare un modèle avec le contexte en cours, sans toucher aux tampons du direct.
        À appeler sous self._gpu : HuBERT et RMVPE sont partagés avec la voix active."""
        rvc.protect = self.protect
        y = rvc.infer(self.input_wav_res, self.block_frame_16k, self.skip_head,
                      self.return_length, self.s.f0method)
        rs = self._output_resampler(rvc)
        if rs is not None:
            run_cuda_graph(rs, "realtime-output-resample", lambda a: rs(a), y)
        if self.config.device.type == "cuda":
            torch.cuda.synchronize(self.config.device)
        rvc.warm_key = self._warm_state(rvc)
        return rs

    def _is_warm(self, rvc):
        return getattr(rvc, "warm_key", None) == self._warm_state(rvc)

    @staticmethod
    def _inherit_pitch(new, old):
        """Reprend la mélodie récente de l'ancienne voix, transposée pour la nouvelle."""
        if new.if_f0 != 1 or old.if_f0 != 1:
            return
        shift = (new.f0_up_key - new.formant_shift) - (old.f0_up_key - old.formant_shift)
        coarse, f0 = new.get_f0_post(old.cache_pitchf * 2 ** (shift / 12))
        new.cache_pitch[:] = coarse
        new.cache_pitchf[:] = f0

    def _carry_changes(self, before, s, rvc):
        """Reprend les curseurs bougés pendant le chargement de la nouvelle voix."""
        for k in ("monitor", "monitor_volume", "input_gain_db", "sound_volume", "sound_to_monitor",
                  "threshold", "rms_mix_rate", "trim_db",
                  "pitch", "formant", "index_rate"):
            if getattr(self.s, k) != getattr(before, k):
                setattr(s, k, getattr(self.s, k))
        if not s.model.index:
            s.index_rate = 0.0
        rvc.change_key(s.pitch)
        rvc.change_formant(s.formant)
        rvc.change_index_rate(s.index_rate)

    def switch_model(self, model: VoiceModel, preset=None):
        """Change de voix en gardant le contexte : le début de la nouvelle voix se fond
        dans la fin de l'ancienne. Seul un modèle jamais préparé coupe le son un court instant."""
        before, s = copy.copy(self.s), copy.copy(self.s)
        s.model = model
        if preset:
            for k, v in preset.items():
                if hasattr(s, k):
                    setattr(s, k, v)
        if not model.index:
            s.index_rate = 0.0
        self.switching = True
        try:
            if self.spare and self.spare[0] == model:
                new = self.spare[1]
                new.change_key(s.pitch)
                new.change_formant(s.formant)
                new.change_index_rate(s.index_rate)
                self.spare = (self.s.model,self.rvc)
            else:
                new = self._load_rvc(s, self.rvc)
            with self._gpu:
                self._carry_changes(before, s, new)
                old = self.rvc
                if self.running:
                    rs = self._output_resampler(new) if self._is_warm(new) else self._warm(new)
                    if old is not None and old is not new:
                        self._inherit_pitch(new, old)
                    self.resampler2 = rs
                    self.master.new_voice()
                previous = (self.s.model, old)
                self.rvc = new
                self.s = s
            # la voix quittée reste prête : y revenir est immédiat
            if (self.running and old is not None and previous[0] != model
                    and not (self.spare and self.spare_chosen) and self._room()):
                self.spare, self.spare_chosen = previous, False
        finally:
            self.switching = False

    # ------------------------------------------- préparation des buffers
    def _setup_buffers(self, offline_rate=None):
        s, dev = self.s, self.config.device
        din = (dict(default_samplerate=offline_rate, max_input_channels=1)
               if offline_rate else sd.query_devices(s.input_device))
        dout = dict(max_output_channels=1) if offline_rate else sd.query_devices(s.output_device)
        self.samplerate = int(din["default_samplerate"])
        self.in_ch = min(2, din["max_input_channels"])
        self.out_ch = min(2, dout["max_output_channels"])
        self.zc = self.samplerate // 100

        def frames(t):
            return int(np.round(t * self.samplerate / self.zc)) * self.zc

        self.block_frame = frames(s.block_time)
        self.block_frame_16k = 160 * self.block_frame // self.zc
        self.crossfade_frame = frames(s.crossfade_time)
        self.sola_buffer_frame = min(self.crossfade_frame, 4 * self.zc)
        self.sola_search_frame = self.zc
        self.extra_frame = frames(s.extra_time)
        self.input_wav = torch.zeros(
            self.extra_frame + self.crossfade_frame + self.sola_search_frame + self.block_frame,
            device=dev, dtype=torch.float32)
        self.input_wav_denoise = self.input_wav.clone()
        self.input_wav_res = torch.zeros(160 * self.input_wav.shape[0] // self.zc,
                                         device=dev, dtype=torch.float32)
        self.rms_buffer = np.zeros(4 * self.zc, dtype="float32")
        self.sola_buffer = torch.zeros(self.sola_buffer_frame, device=dev, dtype=torch.float32)
        self.sola_den_kernel = torch.ones(1, 1, self.sola_buffer_frame, device=dev, dtype=torch.float32)
        self.nr_buffer = self.sola_buffer.clone()
        self.output_buffer = self.input_wav.clone()
        self.skip_head = self.extra_frame // self.zc
        self.return_length = (self.block_frame + self.sola_buffer_frame + self.sola_search_frame) // self.zc
        self.fade_in_window = torch.sin(0.5 * np.pi * torch.linspace(
            0.0, 1.0, steps=self.sola_buffer_frame, device=dev, dtype=torch.float32)) ** 2
        self.fade_out_window = 1 - self.fade_in_window
        self.resampler = tat.Resample(orig_freq=self.samplerate, new_freq=16000,
                                      dtype=torch.float32).to(dev)
        if self.rvc.tgt_sr != self.samplerate:
            self.resampler2 = tat.Resample(orig_freq=self.rvc.tgt_sr, new_freq=self.samplerate,
                                           dtype=torch.float32).to(dev)
        else:
            self.resampler2 = None
        self.master = Master(self.samplerate)
        self.noise = NoiseProfile(self.samplerate)
        self.tg = TorchGate(sr=self.samplerate, n_fft=4 * self.zc, prop_decrease=0.9).to(dev)
        self._snd_cache.clear()

    def _prewarm(self):
        """Fait un passage complet à vide : capture les CUDA Graphs avant le premier mot."""
        try:
            t = np.arange(self.block_frame) / self.samplerate
            fake = np.repeat((0.05 * np.sin(2 * np.pi * 220 * t)).astype("float32")[:, None],
                             self.in_ch, axis=1)
            out = np.zeros((self.block_frame, self.out_ch), dtype="float32")
            for _ in range(2):
                self._process(fake, out, mix=False)
            if self.config.device.type == "cuda":
                torch.cuda.synchronize(self.config.device)
            self.rvc.out_resampler = self.resampler2
            self.rvc.warm_key = self._warm_state(self.rvc)
        except Exception:
            traceback.print_exc()
        finally:
            for b in (self.input_wav, self.input_wav_denoise, self.input_wav_res,
                      self.output_buffer, self.sola_buffer, self.nr_buffer,
                      self.rvc.cache_pitch, self.rvc.cache_pitchf):
                b.zero_()
            self.rms_buffer[:] = 0

    def _open_streams(self):
        s = self.s
        hostapi = sd.query_hostapis(sd.query_devices(s.input_device)["hostapi"])["name"]
        extra = None
        if "WASAPI" in hostapi and s.wasapi_exclusive:
            extra = sd.WasapiSettings(exclusive=True)
        self.stream = sd.Stream(
            callback=self._callback, blocksize=self.block_frame, latency="low",
            samplerate=self.samplerate, channels=(self.in_ch, self.out_ch),
            device=(s.input_device, s.output_device), dtype="float32",
            extra_settings=extra,
        )
        if s.headset_aec:
            try:
                from headset_aec import HeadsetAEC
                self.aec = HeadsetAEC(self.samplerate)
                self.aec.start()
            except Exception as exc:
                self.aec = None
                self.aec_error = str(exc) or type(exc).__name__
        self.stream.start()
        self.device_latency = sum(self.stream.latency) if isinstance(self.stream.latency, tuple) \
            else float(self.stream.latency)
        if s.monitor_device is not None:
            try:
                mdev = sd.query_devices(s.monitor_device)
                self.mon_ch = min(2, mdev["max_output_channels"])
                self.monitor_stream = sd.OutputStream(
                    callback=self._monitor_callback, samplerate=self.samplerate,
                    channels=self.mon_ch, device=s.monitor_device, dtype="float32",
                    blocksize=self.block_frame, latency="low",
                )
                self.monitor_stream.start()
            except Exception as e:
                self.monitor_stream = None
                self.on_warn(f"Retour casque indisponible : {e}")

    # ------------------------------------------------------- soundboard
    def play_sound(self, path):
        if not self.running:
            return False
        key = (str(path), self.sound_pitch, self.sound_echo)
        if key not in self._snd_cache:
            y, _ = librosa.load(key[0], sr=self.samplerate, mono=True)
            if self.sound_pitch:
                y = librosa.effects.pitch_shift(y,sr=self.samplerate,n_steps=self.sound_pitch)
            if self.sound_echo:
                delay = int(self.samplerate*.18)
                y = np.pad(y,(0,delay)) + .35*np.pad(y,(delay,0))
            if len(self._snd_cache) >= 24:
                self._snd_cache.pop(next(iter(self._snd_cache)))
            peak = np.max(np.abs(y)) + 1e-9
            self._snd_cache[key] = (y / max(peak, 1.0)).astype("float32")
        with self._snd_lock:
            self._sounds.append([self._snd_cache[key], 0])
        return True

    def stop_sounds(self):
        with self._snd_lock:
            self._sounds.clear()

    def _mix_sounds(self, n):
        mix = np.zeros(n, dtype="float32")
        with self._snd_lock:
            keep = []
            for snd in self._sounds:
                a, pos = snd
                part = a[pos:pos + n]
                mix[:part.shape[0]] += part
                snd[1] = pos + n
                if snd[1] < a.shape[0]:
                    keep.append(snd)
            self._sounds = keep
        return mix * self.s.sound_volume

    # ---------------------------------------------------- test 5 secondes
    def record_test(self, seconds=5.0):
        if not self.running:
            return False
        self._rec_target = int(seconds * self.samplerate)
        self._rec_wanted = True               # le flux audio démarre lui-même les deux prises, au même bloc
        return True

    def cancel_test(self):
        self._rec_wanted = False
        self._rec = None
        self._raw_take = []
        self.raw_test = None

    # --------------------------------------------------- retour casque
    def _monitor_push(self, mono):
        with self._mon_lock:
            self._mon_buf = np.concatenate([self._mon_buf, mono])[-self.block_frame * 3:]

    def _monitor_callback(self, outdata, frames, t, status):
        with self._mon_lock:
            if self.panic:
                self._mon_buf = self._mon_buf[:0]
            n = min(frames, self._mon_buf.shape[0])
            chunk = self._mon_buf[:n]
            self._mon_buf = self._mon_buf[n:]
        out = np.zeros(frames, dtype="float32")
        out[:n] = chunk * 0.8
        outdata[:] = np.repeat(out[:, None], self.mon_ch, axis=1)

    # ------------------------------------------------------ boucle audio
    def _callback(self, indata, outdata, frames, times, status):
        if status:
            self.drop_count += 1
            self.gaps.append(time.monotonic())
        if not self._gpu.acquire(blocking=False):
            outdata[:] = 0                       # préparation d'une voix en cours
            n = min(frames, self.samplerate // 100)
            if self._last and n:                 # referme en fondu au lieu de couper net
                outdata[:n] = (self._last * np.linspace(1, 0, n, dtype=np.float32))[:, None]
            self._last, self.master.reopen = 0.0, True
            return
        t0 = time.perf_counter()
        try:
            self._process(indata, outdata)
            if not np.isfinite(outdata).all():
                raise RuntimeError("Signal audio invalide, sortie coupée.")
            self._last = float(outdata[-1, 0])
            self.scope_out = peaks(outdata[:, 0])
            self.history.extend(zip(self.scope.reshape(8, -1).max(1), self.scope_out.reshape(8, -1).max(1)))
        except Exception:
            outdata[:] = 0
            self._last = 0.0
            self.on_error(traceback.format_exc())
            return
        finally:
            self._gpu.release()
        dt = time.perf_counter() - t0
        if dt > self.s.block_time:
            self.late.append(time.monotonic())
        self._ema = dt if self._ema == 0 else 0.85 * self._ema + 0.15 * dt
        lat = self.device_latency + self.s.block_time + self._ema + self.s.crossfade_time
        self.on_stats(int(dt * 1000), dt / self.s.block_time, int(lat * 1000))

    def _process(self, indata, outdata, mix=True):
        s, dev = self.s, self.config.device
        vc = self.effect_on if mix else True  # calibrer avec IA même en mode direct
        indata = indata[:, 0].copy() if indata.shape[1] == 1 else indata.mean(axis=1, dtype=np.float32)
        if mix and self._rec_wanted:
            self._rec_wanted, self._raw_take, self._rec = False, [], []
        if mix and self.aec is not None:
            indata = self.aec.process(indata)
        if mix:
            self.scope = peaks(indata)
            if np.max(np.abs(indata)) > .995:
                self.clip_count += 1
        if s.input_gain_db:
            # gain + limiteur doux (tanh) : monte les sons faibles sans saturer les cris
            indata = np.tanh(indata * np.float32(10 ** (s.input_gain_db / 20))).astype("float32")
        if mix:
            peak = float(np.max(np.abs(indata))) if indata.size else 0.0
            self.in_level_db = 20 * np.log10(peak + 1e-6)
            if s.noise_in:
                self.noise.add(indata)
        if mix and self._rec is not None:
            self._raw_take.append(indata.copy())
        if mix and self.eco and vc and self._rec is None:
            self.quiet_s = self.quiet_s+s.block_time if peak < 10**(min(-50,s.threshold)/20) else 0
            if self.quiet_s > .65:
                if not self.sleeping:
                    for buf in (self.input_wav,self.input_wav_res,self.input_wav_denoise,
                                self.sola_buffer,self.nr_buffer,self.output_buffer,self.rvc.cache_pitch,self.rvc.cache_pitchf):
                        buf.zero_()
                    self.rms_buffer.fill(0)
                self.sleeping = True
                effects = self._mix_sounds(len(indata)) if self._sounds else None
                self.master.mute = self.panic
                outdata[:] = self.master.output(np.zeros(len(indata), dtype="float32")
                                                if effects is None else effects)[:, None]
                if effects is not None and self.monitor_stream and s.sound_to_monitor and not self.panic:
                    self._monitor_push(self.master.headphones(effects))
                return
        self.sleeping = False
        if s.threshold > -60:
            indata = soft_gate(indata, self.rms_buffer, self.zc, s.threshold)
        else:
            self.rms_buffer[:] = indata[-4 * self.zc:]
        self.input_wav[:-self.block_frame] = self.input_wav[self.block_frame:].clone()
        self.input_wav[-indata.shape[0]:] = torch.from_numpy(indata).to(dev)
        self.input_wav_res[:-self.block_frame_16k] = self.input_wav_res[self.block_frame_16k:].clone()

        if s.noise_in:
            self.input_wav_denoise[:-self.block_frame] = self.input_wav_denoise[self.block_frame:].clone()
            before = 10 * self.zc             # ce qui précède : le début du bloc est traité comme le milieu
            iw = self.input_wav[-self.sola_buffer_frame - self.block_frame - before:]
            noise = self.noise.get() if mix else np.zeros(self.samplerate, dtype="float32")
            if noise is not None:
                size = iw.shape[0]
                iw = torch.cat((iw, iw[-before:].flip(0)))       # suite en miroir : la fin aussi
                iw = self.tg(iw.unsqueeze(0), torch.from_numpy(noise).to(dev).unsqueeze(0)).squeeze(0)[:size]
            iw = iw[before:].clone()
            iw[:self.sola_buffer_frame] *= self.fade_in_window
            iw[:self.sola_buffer_frame] += self.nr_buffer * self.fade_out_window
            self.input_wav_denoise[-self.block_frame:] = iw[:self.block_frame]
            self.nr_buffer[:] = iw[self.block_frame:]
            src = self.input_wav_denoise[-self.block_frame - 2 * self.zc:]
            self.input_wav_res[-self.block_frame_16k - 160:] = run_cuda_graph(
                self.resampler, "realtime-input-resample", lambda a: self.resampler(a), src)[160:]
        else:
            src = self.input_wav[-indata.shape[0] - 2 * self.zc:]
            self.input_wav_res[-160 * (indata.shape[0] // self.zc + 1):] = run_cuda_graph(
                self.resampler, "realtime-input-resample", lambda a: self.resampler(a), src)[160:]

        base = self.input_wav_denoise if s.noise_in else self.input_wav
        if vc:
            self.rvc.protect = self.protect
            infer_wav = self.rvc.infer(self.input_wav_res, self.block_frame_16k, self.skip_head,
                                       self.return_length, s.f0method)
            if self.resampler2 is not None:
                infer_wav = run_cuda_graph(self.resampler2, "realtime-output-resample",
                                           lambda a: self.resampler2(a), infer_wav)
        else:
            infer_wav = base[self.extra_frame:].clone()

        if s.noise_out and vc:
            self.output_buffer[:-self.block_frame] = self.output_buffer[self.block_frame:].clone()
            self.output_buffer[-self.block_frame:] = infer_wav[-self.block_frame:]
            infer_wav = self.tg(infer_wav.unsqueeze(0), self.output_buffer.unsqueeze(0)).squeeze(0)

        if s.rms_mix_rate < 1 and vc:
            iw = base[self.extra_frame:]
            n = infer_wav.shape[0]
            rms1 = rms_envelope(iw[:n], self.zc, n)
            rms2 = rms_envelope(infer_wav, self.zc, n).clamp_min(1e-3)
            infer_wav *= torch.pow(rms1 / rms2, 1.0 - s.rms_mix_rate)

        if vc and s.noise_in and mix and self.noise.level > 1e-5:
            # l'IA « parle » aussi sur le bruit : on ferme quand il ne reste rien après l'anti-bruit
            n = infer_wav.shape[0]
            left = rms_envelope(base[self.extra_frame:][:n], self.zc, n) / self.noise.level
            left = F.max_pool1d(left[None, None], 12 * self.zc + 1, 1, 6 * self.zc)[0, 0]   # garde les fins de mots
            gate = ((left - 0.35) / 0.45).clamp(0, 1)
            infer_wav = infer_wav * (gate * gate * (3 - 2 * gate))

        conv_input = infer_wav[None, None, :self.sola_buffer_frame + self.sola_search_frame]
        cor_nom = F.conv1d(conv_input, self.sola_buffer[None, None, :])
        cor_den = torch.sqrt(F.conv1d(conv_input ** 2, self.sola_den_kernel) + 1e-8)
        off = int(torch.argmax(cor_nom[0, 0] / cor_den[0, 0]))
        infer_wav = infer_wav[off:]
        infer_wav[:self.sola_buffer_frame] *= self.fade_in_window
        infer_wav[:self.sola_buffer_frame] += self.sola_buffer * self.fade_out_window
        self.sola_buffer[:] = infer_wav[self.block_frame:self.block_frame + self.sola_buffer_frame]

        voice = infer_wav[:self.block_frame].cpu().numpy()
        if mix and not vc and self.lock_raw:
            voice = np.zeros_like(voice)
            self.sola_buffer.zero_()
        if not mix:
            outdata[:] = voice[:, None]
            return
        sounds = self._mix_sounds(voice.shape[0]) if self._sounds else None
        self.master.trim_db = s.trim_db if vc else 0
        voice = self.master.voice(voice, measure=vc)
        self.master.mute = self.panic         # relu au dernier moment : le calcul a pu durer
        out = self.master.output(voice if sounds is None else voice + sounds)
        outdata[:] = out[:, None]

        if self.monitor_stream is not None:
            mon = None
            if s.monitor:
                mon = self._own_voice(voice)
                if sounds is not None and s.sound_to_monitor:
                    mon = mon + sounds
                mon = self.master.headphones(mon)
            elif sounds is not None and s.sound_to_monitor:
                mon = self.master.headphones(sounds)
            if mon is not None and not self.panic:
                self._monitor_push(mon)

        if self._rec is not None:
            self._rec.append(np.clip(voice, -.98, .98))
            if sum(c.shape[0] for c in self._rec) >= self._rec_target:
                self.raw_test = np.concatenate(self._raw_take)[:self._rec_target]
                audio = np.concatenate(self._rec)[:self._rec_target]
                self._rec = None
                self.on_test_done(audio, self.samplerate)

    # ------------------------------------------------ réglage automatique
    def benchmark(self, settings: Settings, progress=None,
                  blocks=(0.06, 0.08, 0.10, 0.12, 0.15, 0.18, 0.20, 0.25, 0.30, 0.35),
                  extras=(2.0, 1.5, 1.0), target=0.6):
        """Mesure le temps de calcul réel et choisit la plus petite latence sans craquement.
        Renvoie (block_time, extra_time, compute_ms, rapport texte)."""
        self.stop()
        s = copy.copy(settings)
        if not s.model.index:
            s.index_rate = 0.0
        self.s = s
        self.rvc = self._load_rvc(s, self.rvc)
        best, lines = None, []
        total = len(blocks) * len(extras)
        step = 0
        for extra in extras:
            for block in blocks:
                step += 1
                if progress:
                    progress(step, total, f"Test bloc {int(block * 1000)} ms, contexte {extra} s…")
                s.block_time, s.extra_time = block, extra
                self._setup_buffers()
                self._prewarm()
                t = np.arange(self.block_frame) / self.samplerate
                fake = np.repeat((0.1 * np.sin(2 * np.pi * 180 * t)).astype("float32")[:, None],
                                 self.in_ch, axis=1)
                out = np.zeros((self.block_frame, self.out_ch), dtype="float32")
                for _ in range(2):
                    self._process(fake, out, mix=False)
                times = []
                for _ in range(12):
                    t0 = time.perf_counter()
                    self._process(fake, out, mix=False)
                    if self.config.device.type == "cuda":
                        torch.cuda.synchronize()
                    times.append(time.perf_counter() - t0)
                c = float(np.percentile(times, 95))
                ok = c < target * block and max(times) < block
                lines.append(f"bloc {int(block*1000):>3} ms · contexte {extra} s → p95 "
                             f"{int(c*1000)} ms {'✓' if ok else '✗'}")
                if ok:
                    lat = block + c
                    if best is None or lat < best[3] - 0.02:
                        best = (block, extra, c, lat)
                    break      # pour ce contexte, les blocs plus grands seront forcément OK
        for b in (self.input_wav, self.input_wav_res):
            b.zero_()
        if best is None:
            return None, None, None, "\n".join(lines)
        return best[0], best[1], best[2] * 1000, "\n".join(lines)
