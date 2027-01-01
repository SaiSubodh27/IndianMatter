"""Download pinned checkpoints from the IndianMatter Hugging Face repository."""
import argparse
from pathlib import Path

from huggingface_hub import hf_hub_download

ROOT = Path(__file__).resolve().parent
MANIFEST = {'repo_id': 'SaiSubodh/indianmatter-models',
 'revision': 'dc79b04bc3dbb800d278908cda70d710fdbad30f',
 'profiles': {'ioncast': ['ioncast/v5_base_models.pkl',
                          'ioncast/v5_model2_A.pkl',
                          'ioncast/v5_meta_model.pkl',
                          'ioncast/v5_mlp_models.pkl',
                          'ioncast/v5_quantile_transformer.pkl',
                          'ioncast/v6_corrector_model.pkl'],
              'crystalformer': ['crystalformer/mp_e_form.ckpt',
                                'crystalformer/mp_bandgap.ckpt',
                                'crystalformer/mp_bulk_modulus.ckpt',
                                'crystalformer/mp_shear_modulus.ckpt'],
              'chgnet': ['chgnet/chgnet_model.pt',
                         'chgnet/chgnet_0.3.0_e29f68s314m37.pth.tar'],
              'm3gnet': ['m3gnet/model.json', 'm3gnet/model.pt', 'm3gnet/state.pt'],
              'mace': ['mace/20231203mace128L1_epoch199model'],
              'crystallm': ['crystallm/crystallm_v1_small/ckpt.pt']}}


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
