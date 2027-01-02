"""
Downloads IndianMatter inference checkpoints from Hugging Face into src/checkpoints/.
Requires HF_TOKEN (or public access) and HF_MODEL_REPO_ID (default: SaiSubodh/indianmatter-models).
"""

import os
from pathlib import Path
from dotenv import load_dotenv
from huggingface_hub import snapshot_download

load_dotenv()

REPO_ID = os.getenv("HF_MODEL_REPO_ID", "SaiSubodh/indianmatter-models")
TOKEN = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN")
CHECKPOINTS_DIR = Path(__file__).resolve().parent / "checkpoints"

ALLOW_PATTERNS = [
    "crystalformer/*",
    "chgnet/*",
    "m3gnet/*",
    "crystallm/*",
    "ioncast/*",
    "ioncast_4models/03_model_v6_obliex_corrector/*",
    "ioncast_4models/04_model_v8_pure_ml/*",
    "prediction/*",
    "model_index.json",
]


def main() -> None:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    CHECKPOINTS_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[checkpoints] Downloading from https://huggingface.co/{REPO_ID} -> {CHECKPOINTS_DIR}")
    snapshot_download(
        repo_id=REPO_ID,
        repo_type="model",
        local_dir=str(CHECKPOINTS_DIR),
        allow_patterns=ALLOW_PATTERNS,
        token=TOKEN,
    )
    print(f"[checkpoints] Done -> {CHECKPOINTS_DIR}")


if __name__ == "__main__":
    main()
