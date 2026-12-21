"""Mises à jour de VoxShift depuis les versions publiées sur GitHub.

1. L'appli regarde la dernière version, télécharge le .zip et contrôle son empreinte SHA-256.
2. Quand l'appli se ferme, ce fichier est relancé à part (--apply) : il remplace les fichiers,
   vérifie que la nouvelle version démarre, et remet l'ancienne si ce n'est pas le cas.

Les voix, les sons, les enregistrements et config.json ne sont jamais touchés.
Partie « --apply » : bibliothèque standard uniquement.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

REPO = "kirawssss/VoxShift"
API = f"https://api.github.com/repos/{REPO}/releases/latest"
DOWNLOAD = f"https://github.com/{REPO}/releases/download/"
ROOT = Path(__file__).resolve().parent.parent
NO_WINDOW = 0x08000000
# jamais écrasés, même si un zip en contenait
PRIVATE = {"voice_backups", "models", "sounds", ".venv", ".update", ".git", "config.json", "voxshift.log"}
PRIVATE_SUB = {("training", "recordings"), ("training", "dataset"), ("training", "checkpoints")}


def parse(v):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", v.strip())
    return tuple(map(int, m.groups())) if m else None


def read_version(root):
    text = (Path(root) / "app" / "version.py").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "([^"]+)"', text, re.M).group(1)


def is_dev(root=ROOT):
    """Dossier de développement (dépôt git) : on ne l'écrase pas."""
    return (Path(root) / ".git").exists()


def _open(url):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": "VoxShift-Updater"}), timeout=20)


def check(current):
    """Renvoie {version, url, sha256, size} si une version plus récente existe, sinon None."""
    with _open(API) as r:
        rel = json.load(r)
    new = parse(rel["tag_name"])
    if not new or new <= parse(current):
        return None
    version = ".".join(map(str, new))
    for a in rel["assets"]:
        if a["name"] == f"VoxShift-v{version}.zip":
            digest = a.get("digest") or ""
            if not digest.startswith("sha256:") or not a["browser_download_url"].startswith(DOWNLOAD):
                raise RuntimeError("Mise à jour ignorée : empreinte ou adresse inattendue.")
            return {"version": version, "url": a["browser_download_url"], "sha256": digest[7:], "size": a["size"]}
    return None         # version publiée sans son fichier : on réessaiera plus tard


def staged_version(root=ROOT):
    try:
        return read_version(root / ".update" / "new" / "VoxShift")
    except (OSError, AttributeError):
        return None


def download(info, root=ROOT):
    """Télécharge, contrôle et décompresse dans .update/new (rien n'est encore remplacé)."""
    work = root / ".update"
    work.mkdir(exist_ok=True)
    part, sha, size = work / "download.part", hashlib.sha256(), 0
    try:
        with _open(info["url"]) as r, open(part, "wb") as f:
            while chunk := r.read(1 << 16):
                size += len(chunk)
                if size > info["size"]:
                    break
                sha.update(chunk)
                f.write(chunk)
        if size != info["size"] or sha.hexdigest() != info["sha256"]:
            raise RuntimeError("Mise à jour abîmée pendant le téléchargement, elle a été supprimée.")
        unpack(part, info["version"], root)
    finally:
        part.unlink(missing_ok=True)


def unpack(archive, version, root=ROOT):
    tmp, new = root / ".update" / "tmp", root / ".update" / "new"
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(new, ignore_errors=True)
    with zipfile.ZipFile(archive) as z:
        for name in z.namelist():
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name or p.parts[0] != "VoxShift":
                raise RuntimeError("Mise à jour refusée : contenu inattendu.")
        z.extractall(tmp)
    if read_version(tmp / "VoxShift") != version:
        raise RuntimeError("Mise à jour refusée : numéro de version incohérent.")
    tmp.replace(new)


def applying(root=ROOT):
    """Vrai pendant le remplacement des fichiers (un vieux témoin de plus de 15 min est ignoré)."""
    try:
        return time.time() - (root / ".update" / "applying").stat().st_mtime < 900
    except OSError:
        return False


def launch_apply(relaunch, root=ROOT):
    """À appeler juste avant de quitter : un processus à part prend le relais."""
    helper = root / ".update" / "apply.py"
    shutil.copy2(root / "app" / "updater.py", helper)
    (root / ".update" / "applying").touch()
    cmd = [str(Path(sys.executable).with_name("python.exe")), str(helper), "--apply", str(root), str(os.getpid())]
    subprocess.Popen(cmd + (["--relaunch"] if relaunch else []), cwd=root, creationflags=NO_WINDOW,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ------------------------------------------------- processus à part (--apply)
def _wait_exit(pid, seconds):
    import ctypes
    k = ctypes.WinDLL("kernel32")
    k.OpenProcess.restype = ctypes.c_void_p
    k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k.OpenProcess(0x00100000, False, pid)
    if not h:
        return True
    done = k.WaitForSingleObject(h, int(seconds * 1000)) == 0
    k.CloseHandle(h)
    return done


def _run(args, root, log, timeout):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONIOENCODING="utf-8")
    try:
        return subprocess.run(args, cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                              timeout=timeout, creationflags=NO_WINDOW).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def apply(root, python, log):
    """Remplace les fichiers. Renvoie True si la nouvelle version est en place et démarre."""
    new, backup = root / ".update" / "new" / "VoxShift", root / ".update" / "backup"
    files = [p.relative_to(new) for p in sorted(new.rglob("*")) if p.is_file()]
    files = [f for f in files if f.parts[0] not in PRIVATE and f.parts[:2] not in PRIVATE_SUB]
    shutil.rmtree(backup, ignore_errors=True)
    old_req = (root / "requirements.txt").read_bytes() if (root / "requirements.txt").exists() else b""
    added, done = [], []

    def norm(b):
        return b.replace(b"\r\n", b"\n")
    try:
        for f in files:
            if (root / f).exists():
                (backup / f).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / f, backup / f)
            else:
                added.append(f)
        for f in files:
            (root / f).parent.mkdir(parents=True, exist_ok=True)
            done.append(f)
            shutil.copy2(new / f, root / f)
        if norm((root / "requirements.txt").read_bytes()) != norm(old_req):
            if not _run([python, "-m", "pip", "install", "-r", "requirements.txt"], root, log, 1800):
                raise RuntimeError("installation des dépendances impossible")
        if not _run([python, "app/main.py", "--selftest"], root, log, 180):
            raise RuntimeError("la nouvelle version ne démarre pas")
        return True
    except Exception as e:
        print(f"Échec : {e}. Retour à l'ancienne version.", file=log, flush=True)
        for f in done:
            if f in added:
                (root / f).unlink(missing_ok=True)
            else:
                shutil.copy2(backup / f, root / f)
        return False


def main_apply(argv):
    root, pid, relaunch = Path(argv[0]), int(argv[1]), "--relaunch" in argv
    work = root / ".update"
    with open(work / "update.log", "a", encoding="utf-8", buffering=1) as log:
        version = staged_version(root)
        print(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} vers {version}", file=log, flush=True)
        ok = False
        try:
            if _wait_exit(pid, 60):
                time.sleep(0.5)
                ok = apply(root, sys.executable, log)
            else:
                print("VoxShift ne s'est pas fermé, mise à jour reportée.", file=log)
        except Exception as e:
            print(f"Erreur : {e}", file=log)
        print("Réussie." if ok else "Non installée.", file=log)
        if not ok and version:
            (work / "failed").write_text(version, encoding="utf-8")     # ne pas réessayer en boucle
        shutil.rmtree(work / "new", ignore_errors=True)
        (work / "applying").unlink(missing_ok=True)
    if relaunch:
        subprocess.Popen([str(Path(sys.executable).with_name("pythonw.exe")), str(root / "app" / "main.py"),
                          "--updated" if ok else "--update-failed"], cwd=root)


def failed_version(root=ROOT):
    try:
        return (root / ".update" / "failed").read_text(encoding="utf-8").strip()
    except OSError:
        return ""


if __name__ == "__main__" and len(sys.argv) > 3 and sys.argv[1] == "--apply":
    main_apply(sys.argv[2:])
