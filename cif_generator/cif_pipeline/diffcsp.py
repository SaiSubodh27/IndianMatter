"""Optional isolated upstream DiffCSP arbitrary-composition sampling adapter."""
import os
import subprocess
import tempfile
from pathlib import Path
from fractions import Fraction
from math import lcm, gcd
from functools import reduce
from pymatgen.core import Composition, Structure


def integer_formula(formula, max_atoms=52):
    comp = Composition(formula, strict=True).element_composition
    amounts = {e.symbol: Fraction(str(v)) for e,v in comp.items()}
    if not amounts or any(v <= 0 for v in amounts.values()):
        raise ValueError("invalid composition")
    scale = lcm(*(v.denominator for v in amounts.values()))
    counts = {e: int(v*scale) for e,v in amounts.items()}
    divisor = reduce(gcd, counts.values())
    counts = {e:n//divisor for e,n in counts.items()}
    if sum(counts.values()) > max_atoms:
        raise ValueError("integer formula exceeds configured DiffCSP atom budget")
    return "".join(e + (str(n) if n != 1 else "") for e,n in counts.items())


def generate_diffcsp(formula, n=3):
    repo = os.getenv("DIFFCSP_REPO_DIR", "")
    model = os.getenv("DIFFCSP_MODEL_PATH", "")
    python = os.getenv("DIFFCSP_PYTHON", "")
    if not repo or not model or not python:
        return [], {"status": "unavailable", "reason": "configure isolated DiffCSP runtime"}
    try:
        root = Path(repo).resolve()
        checkpoint = Path(model).resolve()
        if not (root/"scripts"/"sample.py").is_file() or not checkpoint.exists():
            raise ValueError("missing upstream script or checkpoint")
        clean = integer_formula(formula)
        n = max(1, min(int(n), 16))
        with tempfile.TemporaryDirectory(prefix="indianmatter-diffcsp-") as tmp:
            cmd = [python, str(root/"scripts"/"sample.py"), "--model_path", str(checkpoint),
                   "--save_path", tmp, "--formula", clean, "--num_evals", str(n), "--batch_size", "1"]
            proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True,
                                  timeout=int(os.getenv("DIFFCSP_TIMEOUT_SECONDS", "300")), check=False)
            if proc.returncode:
                return [], {"status": "unavailable", "reason": "upstream process failed",
                            "exit_code": proc.returncode}
            outputs = []
            target = Composition(formula).fractional_composition
            for file in sorted((Path(tmp)/clean).glob("*.cif"))[:n]:
                try:
                    st = Structure.from_file(file)
                    if st.is_ordered and st.composition.element_composition.fractional_composition.almost_equals(
                            target, rtol=0, atol=1e-6):
                        outputs.append(file.read_text(encoding="utf-8"))
                except Exception:
                    continue
            return outputs, {"status": "generated" if outputs else "no_valid_candidates",
                             "count": len(outputs), "formula": clean}
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return [], {"status": "unavailable", "reason": type(exc).__name__}
