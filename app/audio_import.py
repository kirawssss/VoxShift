"""Import de fichiers audio ou vidéo existants comme enregistrements d'une voix."""

import os
import shutil
from pathlib import Path

import numpy as np
import soundfile as sf
from PySide6.QtCore import QEventLoop, QTimer, QUrl
from PySide6.QtMultimedia import QAudioDecoder, QAudioFormat

NATIVE = {".wav", ".flac", ".mp3", ".ogg"}                      # lus tels quels par l'entraînement
DECODED = {".m4a", ".aac", ".wma", ".opus", ".mp4", ".mkv", ".webm", ".mov", ".avi"}
SUPPORTED = NATIVE | DECODED
MIN_SECONDS = 1.0
STALL_MS = 8000                                                 # vidéo sans son : Qt ne répond jamais

TYPES = {QAudioFormat.SampleFormat.Float: ("float32", 1.0, 0.0),
         QAudioFormat.SampleFormat.Int16: ("int16", 32768.0, 0.0),
         QAudioFormat.SampleFormat.Int32: ("int32", 2147483648.0, 0.0),
         QAudioFormat.SampleFormat.UInt8: ("uint8", 128.0, 1.0)}


def collect(paths):
    """Fichiers pris en charge, dossiers déposés compris."""
    found = []
    for p in map(Path, paths):
        found += sorted(f for f in p.rglob("*") if f.is_file()) if p.is_dir() else [p]
    good = [f for f in found if f.suffix.lower() in SUPPORTED]
    return list(dict.fromkeys(good)), len(found) - len(good)


def decode(src, dest):
    """Extrait le son en FLAC mono, au fil de l'eau : un long fichier ne remplit pas la mémoire."""
    decoder, loop, stall = QAudioDecoder(), QEventLoop(), QTimer()
    state = {"out": None, "error": ""}
    stall.setSingleShot(True)
    stall.setInterval(STALL_MS)

    def stop(message=""):
        state["error"] = state["error"] or message
        loop.quit()

    def received():
        try:
            buf = decoder.read()
            fmt = buf.format()
            if not buf.isValid() or not buf.frameCount():
                return
            kind, scale, offset = TYPES[fmt.sampleFormat()]
            x = np.frombuffer(bytes(buf.constData()), dtype=kind).astype("float32") / scale - offset
            x = x.reshape(-1, fmt.channelCount()).mean(axis=1)
            if state["out"] is None:
                state["out"] = sf.SoundFile(str(dest), "w", fmt.sampleRate(), 1, format="FLAC", subtype="PCM_24")
            state["out"].write(x)
            stall.start()
        except Exception as e:                  # une erreur dans un signal Qt serait perdue
            stop(str(e) or type(e).__name__)

    decoder.bufferReady.connect(received)
    decoder.finished.connect(lambda: stop())
    decoder.error.connect(lambda *_: stop("aucun son lisible"))
    stall.timeout.connect(lambda: stop("aucun son trouvé"))
    decoder.setSource(QUrl.fromLocalFile(str(src)))
    stall.start()
    decoder.start()
    loop.exec()
    stall.stop()
    decoder.stop()
    if state["out"] is not None:
        state["out"].close()
    if state["error"] or state["out"] is None:
        raise ValueError(state["error"] or "aucun son trouvé")


def _free_name(folder, stem, suffix):
    n, name = 2, stem + suffix
    while (folder / name).exists():
        n, name = n + 1, f"{stem} ({n}){suffix}"
    return folder / name


def _signature(path):
    st = path.stat()
    return f"{path.name}|{st.st_size}|{st.st_mtime_ns}"


def import_files(paths, folder, progress=lambda done, total, text: None):
    """Copie ou convertit chaque fichier. Les originaux ne sont jamais modifiés.
    Renvoie (importés, déjà présents, [(nom, raison)], secondes ajoutées)."""
    folder.mkdir(parents=True, exist_ok=True)
    journal = folder / "imports.txt"            # évite d'importer deux fois le même fichier
    known = set(journal.read_text(encoding="utf-8").splitlines()) if journal.exists() else set()
    known = {k for k in known if (folder / k.rpartition("|")[2]).exists()}
    seen = {k.rpartition("|")[0] for k in known}
    added = again = 0
    seconds, failed = 0.0, []
    tmp = folder / ".import.tmp"
    for i, src in enumerate(paths):
        progress(i, len(paths), f"Import de {src.name}")
        try:
            sign = _signature(src)
            if sign in seen or src.parent.resolve() == folder.resolve():
                again += 1
                continue
            suffix = src.suffix.lower()
            if suffix in NATIVE:
                shutil.copyfile(src, tmp)
            else:
                decode(src, tmp)
                suffix = ".flac"
            with sf.SoundFile(str(tmp)) as f:
                length = f.frames / f.samplerate
                if length < MIN_SECONDS:
                    raise ValueError("trop court")
                if not f.read(min(f.frames, f.samplerate), dtype="float32").size:
                    raise ValueError("format illisible")
            dest = _free_name(folder, src.stem, suffix)
            os.replace(tmp, dest)
            seen.add(sign)
            known.add(f"{sign}|{dest.name}")
            added += 1
            seconds += length
        except sf.LibsndfileError:
            failed.append((src.name, "format illisible"))
        except (OSError, ValueError, KeyError) as e:
            full = getattr(e, "errno", None) == 28 or getattr(e, "winerror", None) == 112
            failed.append((src.name, "disque plein" if full else "fichier inaccessible"
                           if isinstance(e, OSError) else str(e)))
        finally:
            tmp.unlink(missing_ok=True)
    journal.write_text("\n".join(sorted(known)), encoding="utf-8")
    return added, again, failed, seconds
