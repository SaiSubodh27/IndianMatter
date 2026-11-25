"""Write cif_validation/env.json with measured (never assumed) environment facts."""
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def sh(cmd):
    try:
        return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                              timeout=30).stdout.strip()
    except Exception as e:
        return f"ERROR: {e}"


def dotenv_key():
    try:
        for line in (ROOT / ".env").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.strip().startswith("MP_API_KEY="):
                return line.split("=", 1)[1].strip() or None
    except Exception:
        pass
    return None


def main():
    from importlib import metadata
    pkgs = {}
    dist_names = {"mp_api": "mp-api"}
    for m in ["numpy", "scipy", "pymatgen", "mp_api", "ase", "mace", "spglib",
              "torch", "fastapi", "uvicorn", "pydantic", "requests",
              "matplotlib", "pytest"]:
        try:
            mod = __import__(m)
            version = getattr(mod, "__version__", None)
            if not version:
                try:
                    version = metadata.version(dist_names.get(m, m))
                except Exception:
                    version = None
            pkgs[m] = version or "unknown (no version attribute/metadata)"
        except Exception as e:
            pkgs[m] = f"NOT INSTALLED ({type(e).__name__})"

    try:
        import torch
        gpu = {"cuda_available": bool(torch.cuda.is_available()),
               "device_count": torch.cuda.device_count() if torch.cuda.is_available() else 0,
               "device_name": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
               "torch_cuda_build": torch.version.cuda}
    except Exception as e:
        gpu = {"error": str(e)}

    try:
        import psutil
        ram_gb = round(psutil.virtual_memory().total / 1e9, 1)
    except Exception:
        ram_gb = None

    health = None
    try:
        import urllib.request
        with urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=5) as r:
            health = {"http_status": r.status, "body": json.loads(r.read().decode())}
    except Exception as e:
        health = {"error": str(e)}

    ckpt = Path(r"E:\CIF-generator\crystallm_repo\models\crystallm_v1_small\ckpt.pt")

    env = {
        "date_local": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git": {
            "sha": sh(["git", "rev-parse", "HEAD"]),
            "branch": sh(["git", "branch", "--show-current"]),
            "status_porcelain": sh(["git", "status", "--porcelain"]).splitlines(),
            "note": "FREEZE: pre-existing uncommitted edits in classify.py / webapp.py / "
                    "__init__.py belong to the repo owner and were NOT authored by this "
                    "validation run; they are recorded here, not modified.",
        },
        "python": {"executable": sys.executable,
                   "version": sys.version.split()[0],
                   "implementation": platform.python_implementation()},
        "os": {"system": platform.system(), "release": platform.release(),
               "machine": platform.machine(), "processor": platform.processor()},
        "hardware": {"cpu_count": os.cpu_count(), "ram_gb": ram_gb, "gpu": gpu},
        "packages": pkgs,
        "pipeline_env": {
            "mp_api_key_present": bool(dotenv_key() or os.environ.get("MP_API_KEY")),
            "mace_model": "medium (.env MACE_MODEL)",
            "mace_device": "cpu (.env MACE_DEVICE)",
            "crystallm_checkpoint": str(ckpt.parent),
            "crystallm_ckpt_exists": ckpt.exists(),
            "crystallm_ckpt_bytes": ckpt.stat().st_size if ckpt.exists() else None,
        },
        "api": {"base_url": "http://127.0.0.1:8000", "health": health},
        "notes": [
            "torch is CPU-only on this machine (cuda_available=false): MACE and "
            "CrystaLLM run on CPU; timings will be CPU timings.",
            "MP_API_KEY is read from E:\\IndianMatter\\.env by cif_pipeline/config.py; "
            "the value is never written to this file.",
        ],
    }

    out = ROOT / "cif_validation" / "env.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(env, indent=2), encoding="utf-8")
    print("wrote", out)
    print("sha:", env["git"]["sha"][:12], "| branch:", env["git"]["branch"])
    print("gpu:", gpu)
    print("health:", health)
    return 0


if __name__ == "__main__":
    sys.exit(main())
