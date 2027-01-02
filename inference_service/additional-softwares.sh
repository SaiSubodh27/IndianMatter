#!/usr/bin/env bash
set -euo pipefail

# Hard-to-install CUDA / GNN / ordering dependencies for IndianMatter inference.
# Python 3.11 is strictly required (3.12 breaks CuPy / PyG wheels).

echo "[setup] Installing PyTorch Geometric & CuPy (adjust CUDA tag to match host driver)..."
pip install --no-cache-dir torch_geometric || true
# Example for CUDA 12.1:
# pip install --no-cache-dir cupy-cuda12x

echo "[setup] Creating isolated offline conda environment for icet (SQS lattice ordering)..."
if command -v conda >/dev/null 2>&1; then
  if ! conda env list | grep -q "^sqs_icet "; then
    conda create -y -n sqs_icet -c conda-forge python=3.11 icet ase pymatgen || true
  fi
fi

echo "[setup] Checking checkpoints in src/checkpoints/ (downloads from Hugging Face if HF_TOKEN is set)..."
if [[ -n "${HF_TOKEN:-}" ]]; then
  python src/download_checkpoints.py || true
else
  echo "[setup] HF_TOKEN not set at build time — run 'python src/download_checkpoints.py' with HF_TOKEN at container startup if src/checkpoints/ is empty."
fi
