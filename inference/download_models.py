"""Download checkpoints from the IndianMatter Hugging Face repository into src/checkpoints/."""
import argparse
import os
from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parent
MANIFEST = {
    "repo_id": "SaiSubodh/indianmatter-models",
    "profiles": {
        "ioncast": [
            "ioncast/v5_base_models.pkl",
            "ioncast/v5_model2_A.pkl",
            "ioncast/v5_meta_model.pkl",
            "ioncast/v5_mlp_models.pkl",
            "ioncast/v5_quantile_transformer.pkl",
            "ioncast/v6_corrector_model.pkl",
            "ioncast/a_cols.pkl",
            "ioncast/base_cols.pkl",
        ],
        "ioncast_research": [
            "ioncast_4models/03_model_v6_obliex_corrector/artifacts/v6_corrector_model.pkl",
            "ioncast_4models/03_model_v6_obliex_corrector/artifacts/v6_features.json",
            "ioncast_4models/04_model_v8_pure_ml/artifacts/v8_ea_model.pkl",
            "ioncast_4models/04_model_v8_pure_ml/artifacts/v8_features.json",
        ],
        "crystalformer": [
            "crystalformer/mp_e_form.ckpt",
            "crystalformer/mp_bandgap.ckpt",
            "crystalformer/mp_bulk_modulus.ckpt",
            "crystalformer/mp_shear_modulus.ckpt",
            "crystalformer/jarvis_ehull.ckpt",
            "crystalformer/jarvis_formation_energy.ckpt",
            "crystalformer/jarvis_mbj_bandgap.ckpt",
            "crystalformer/jarvis_opt_bandgap.ckpt",
            "crystalformer/jarvis_total_energy.ckpt",
        ],
        "chgnet": [
            "chgnet/chgnet_model.pt",
        ],
        "m3gnet": [
            "m3gnet/model.json",
            "m3gnet/model.pt",
            "m3gnet/state.pt",
        ],
        "bfsy": [
            "prediction/bfsy_pipeline.pkl",
        ],
        "crystallm": [
            "crystallm/crystallm_v1_small/ckpt.pt",
        ],
    },
}


def main():
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", action="append", choices=[*MANIFEST["profiles"], "all"])
    parser.add_argument("--output", type=Path, default=ROOT / "src" / "checkpoints")
    parser.add_argument("--revision", default=os.getenv("HF_MODEL_REVISION") or None)
    args = parser.parse_args()
    profiles = args.profile or ["ioncast", "crystalformer"]
    if "all" in profiles:
        profiles = list(MANIFEST["profiles"])
    token = os.getenv("HF_TOKEN") or os.getenv("HUGGINGFACE_HUB_TOKEN") or None
    for profile in dict.fromkeys(profiles):
        for filename in MANIFEST["profiles"][profile]:
            path = hf_hub_download(
                repo_id=MANIFEST["repo_id"],
                revision=args.revision,
                filename=filename,
                local_dir=args.output,
                token=token,
            )
            print(path)


if __name__ == "__main__":
    main()
