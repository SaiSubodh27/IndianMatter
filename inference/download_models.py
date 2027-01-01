"""Download pinned checkpoints from the IndianMatter Hugging Face repository."""
import argparse
import json
from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parent
MANIFEST = json.loads((ROOT / "model_manifest.json").read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", action="append", choices=[*MANIFEST["profiles"], "all"])
    parser.add_argument("--output", type=Path, default=ROOT / "src" / "checkpoints")
    args = parser.parse_args()
    profiles = args.profile or ["ioncast", "crystalformer"]
    if "all" in profiles:
        profiles = list(MANIFEST["profiles"])
    for profile in dict.fromkeys(profiles):
        for filename in MANIFEST["profiles"][profile]:
            path = hf_hub_download(repo_id=MANIFEST["repo_id"],
                                   revision=MANIFEST["revision"],
                                   filename=filename, local_dir=args.output)
            print(path)


if __name__ == "__main__":
    main()
