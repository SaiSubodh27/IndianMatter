#!/usr/bin/env bash
set -euo pipefail

# Hard-to-install CUDA / GNN / SQS ordering dependencies for IndianMatter inference.
# Python 3.11 is strictly required (3.12 breaks CuPy / PyG wheel builds).

echo "[setup] Optional CUDA / PyG setup (match CUDA tag to your GPU driver):"
echo "  pip install --no-cache-dir torch_geometric"
echo "  pip install --no-cache-dir cupy-cuda12x  # for CUDA 12.x"

echo "[setup] Optional isolated offline conda env for icet (SQS lattice ordering):"
if command -v conda >/dev/null 2>&1; then
  if ! conda env list | grep -q "^sqs_icet "; then
    conda create -y -n sqs_icet -c conda-forge python=3.11 icet ase pymatgen || true
  fi
fi

echo "[setup] Checkpoint download (only if HF_DOWNLOAD=1 is explicitly set):"
if [[ "${HF_DOWNLOAD:-0}" == "1" ]]; then
  python inference/download_models.py --profile ioncast --profile crystalformer
fi
