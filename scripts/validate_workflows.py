"""Run offline S1-S3, CIF round-trip and property checks on local MP references."""
import argparse
import asyncio
import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for path in (ROOT, ROOT / "backend", ROOT / "cif_generator", ROOT / "property_prediction_models"):
    sys.path.insert(0, str(path))
os.environ.setdefault("HF_HUB_OFFLINE", "1")

from pymatgen.core import Structure
from pymatgen.analysis.structure_matcher import StructureMatcher
from starlette.datastructures import UploadFile
from cif_pipeline.models import CompoundQuery
from cif_pipeline.recognition import recognize_compound_formula
from cif_pipeline.classify import classify_compound
from api.calculator_router import predict_properties

KEYS = ["num_sites", "volume", "density", "formation_energy", "band_gap",
        "bulk_modulus", "shear_modulus", "youngs_modulus", "poisson_ratio",
        "compressibility", "ehull", "is_stable", "ionic_conductivity",
        "activation_energy", "fracture_toughness"]


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--output", default="docs/cif_workflow_validation.json")
    args = parser.parse_args()
    records = []
    seen = set()
    for path in sorted((ROOT / "cif_validation/02_reference_mp").glob("U*/cif/*.cif")):
        if len(records) >= args.count:
            break
        try:
            structure = Structure.from_file(path)
            formula = structure.composition.reduced_formula
            if formula in seen:
                continue
            seen.add(formula)
            start = time.perf_counter()
            recognition = recognize_compound_formula(formula)
            def no_prompt(*_):
                return None
            doped, _ = classify_compound(CompoundQuery(raw_input=formula), no_prompt,
                                          recognized_formula=recognition.resolved_formula)
            roundtrip = Structure.from_str(structure.to(fmt="cif"), fmt="cif")
            match = StructureMatcher().fit(structure, roundtrip)
            content = path.read_bytes()
            result = await predict_properties(
                file=UploadFile(io.BytesIO(content), filename=path.name),
                properties=",".join(KEYS), temperature=298.15, bypass_cache=True)
            props = result["properties"]
            row = {"file": str(path.relative_to(ROOT)), "formula": formula,
                   "S1": "ok", "S2": {"success": recognition.success, "method": recognition.method},
                   "S3": {"is_doped": doped}, "roundtrip_match": bool(match),
                   "properties": props, "seconds": round(time.perf_counter() - start, 2)}
        except Exception as exc:
            row = {"file": str(path.relative_to(ROOT)), "error": str(exc)}
        records.append(row)
        print(len(records), row.get("formula", "error"),
              {k: v.get("status") for k, v in row.get("properties", {}).items()}, flush=True)
        output = ROOT / args.output
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(records, indent=2, default=str), encoding="utf-8")
    print("Processed", len(records), "unique formulas.", flush=True)


if __name__ == "__main__":
    asyncio.run(main())
