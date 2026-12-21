"""Télécharge les deux modèles de base nécessaires (HuBERT + RMVPE)."""

from pathlib import Path

from huggingface_hub import hf_hub_download, snapshot_download

ROOT = Path(__file__).resolve().parent
REPO = "lj1995/VoiceConversionWebUI"

if not (ROOT / "assets" / "hubert_base" / "config.json").is_file():
    print("Téléchargement de HuBERT (environ 190 Mo)...")
    snapshot_download(REPO, allow_patterns=["hubert_base/*"], local_dir=ROOT / "assets")
else:
    print("HuBERT déjà présent.")

if not (ROOT / "assets" / "rmvpe" / "rmvpe.pt").is_file():
    print("Téléchargement de RMVPE (environ 180 Mo)...")
    hf_hub_download(REPO, "rmvpe.pt", local_dir=ROOT / "assets" / "rmvpe")
else:
    print("RMVPE déjà présent.")

print("Modèles de base OK.")
