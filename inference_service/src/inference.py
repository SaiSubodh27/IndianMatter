"""
Main inference entrypoint called by api.py (drugparadigm/sample-project contract).
Zero-mock policy: raises clear errors if checkpoints or required inputs are unavailable.
"""

from __future__ import annotations
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

SERVICE_ROOT = Path(__file__).resolve().parent.parent
REPO_ROOT = SERVICE_ROOT.parent
CHECKPOINTS_DIR = Path(os.getenv("INDIANMATTER_CHECKPOINTS_DIR", str(Path(__file__).resolve().parent / "checkpoints")))

for p in (REPO_ROOT, REPO_ROOT / "backend", REPO_ROOT / "cif_generator", REPO_ROOT / "property_prediction_models"):
    p_str = str(p)
    if p.exists() and p_str not in sys.path:
        sys.path.insert(0, p_str)


def _check_ordered_structure(struct) -> None:
    for site in struct:
        if not site.is_ordered:
            raise ValueError(
                "E1101: Disordered crystal structure detected (partial site occupancies). "
                "Order the cell (SQS / enumeration / Ewald MC) before ML property prediction."
            )


def _load_structure(cif_path: Optional[str], formula: Optional[str]):
    from pymatgen.core import Structure

    if cif_path:
        path = Path(cif_path)
        if not path.is_file():
            raise FileNotFoundError(f"Input CIF file not found: {cif_path}")
        cif_text = path.read_text(encoding="utf-8", errors="ignore")
        if not cif_text.strip():
            raise ValueError("Uploaded CIF file is empty.")
        try:
            struct = Structure.from_str(cif_text, fmt="cif")
        except Exception as err:
            raise ValueError(f"Could not parse uploaded CIF file: {err}") from err
        return struct, cif_text, struct.composition.reduced_formula

    if formula:
        try:
            from cif_pipeline.orchestrator import run_pipeline
        except Exception as err:
            raise RuntimeError(f"CIF generation pipeline unavailable: {err}") from err
        result = run_pipeline(formula)
        cif_text = getattr(result, "cif_text", None) or (result.get("cif_text") if isinstance(result, dict) else None)
        if not cif_text:
            raise RuntimeError(f"Could not generate a validated CIF for formula '{formula}'.")
        struct = Structure.from_str(cif_text, fmt="cif")
        return struct, cif_text, formula

    raise ValueError("Provide either 'formula' or 'cif_file'.")


def run_inference(
    req_id: str,
    formula: Optional[str] = None,
    cif_path: Optional[str] = None,
    temperature_k: float = 300.0,
    properties: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Run ordered structure loading + CrystalFormer / IonCast inference."""
    if not CHECKPOINTS_DIR.exists():
        raise FileNotFoundError(
            f"Checkpoints directory not found at {CHECKPOINTS_DIR}. "
            "Run 'python src/download_checkpoints.py' with HF_TOKEN to populate it."
        )

    struct, _cif_text, resolved_formula = _load_structure(cif_path=cif_path, formula=formula)
    _check_ordered_structure(struct)

    output: Dict[str, Any] = {
        "reqId": req_id,
        "formula": resolved_formula,
        "temperature_k": temperature_k,
        "nsites": len(struct),
        "checkpoints_dir": str(CHECKPOINTS_DIR),
        "properties": {},
        "warnings": [],
    }

    # Tier 2: CrystalFormer property prediction (K, G, Ef, Eg + derived)
    try:
        from property_prediction_models.crystalformer_service import CrystalFormerService
        cf_service = CrystalFormerService()
        output["properties"]["crystalformer"] = cf_service.predict(struct)
    except Exception as err:
        output["properties"]["crystalformer"] = {"status": "unavailable", "note": str(err)}
        output["warnings"].append(f"CrystalFormer unavailable: {err}")

    # Tier 4: IonCast ionic conductivity & activation energy (Li-ion electrolytes only)
    try:
        from predict_ionic_conductivity import calculate_ionic_transport_for_structure
        output["properties"]["ionic_transport"] = calculate_ionic_transport_for_structure(
            struct, temperature_k=temperature_k
        )
    except Exception as err:
        output["properties"]["ionic_transport"] = {"status": "unavailable", "note": str(err)}
        output["warnings"].append(f"IonCast unavailable: {err}")

    return output
