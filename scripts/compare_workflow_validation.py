"""Compare recorded workflow results with their matching cached MP reference IDs."""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
rows = json.loads((ROOT / "docs/cif_workflow_validation.json").read_text(encoding="utf-8"))
comparisons = []
for row in rows:
    path = ROOT / row["file"]
    meta = json.loads((path.parent.parent / "meta.json").read_text(encoding="utf-8"))
    ref = next((r for r in meta.get("reference_set", []) if r["material_id"] == path.stem), {})
    predicted = row.get("properties", {}).get("ehull", {}).get("value")
    reference = ref.get("energy_above_hull")
    comparisons.append({"formula": row.get("formula"), "material_id": path.stem,
        "roundtrip_match": row.get("roundtrip_match"), "reference_sg": ref.get("sg_number"),
        "reference_ehull_eV_atom": reference, "reported_ehull_eV_atom": predicted,
        "absolute_ehull_error_eV_atom": abs(predicted-reference)
            if isinstance(predicted, (int, float)) and isinstance(reference, (int, float)) else None})
out = ROOT / "docs/cif_reference_comparison.json"
out.write_text(json.dumps(comparisons, indent=2), encoding="utf-8")
errors = [r["absolute_ehull_error_eV_atom"] for r in comparisons if r["absolute_ehull_error_eV_atom"] is not None]
counts = Counter((k, v["status"]) for row in rows for k, v in row.get("properties", {}).items())
lines = ["# CIF workflow validation", "",
    "The recorded run used 20 distinct cached Materials Project CIFs. It checked S1 input, S2 recognition, S3 classification, and CIF round-trip matching. This is a pipeline smoke test, not independent scientific validation.", "",
    f"Round-trip matches {sum(bool(r.get('roundtrip_match')) for r in rows)}/{len(rows)}.",
    f"S2 recognized {sum(bool(r.get('S2', {}).get('success')) for r in rows)}/{len(rows)}.",
    f"Matched reference E_hull comparisons {len(errors)}."]
if errors:
    lines.append(f"Mean absolute E_hull difference {sum(errors)/len(errors):.4f} eV/atom. Values may reflect different reference selection or fallback processing.")
lines += ["", "| Property | Observed status | Count |", "| --- | --- | --- |"]
lines += [f"| {k} | {status} | {n} |" for (k, status), n in sorted(counts.items())]
lines += ["", "The raw run predates the lithium-only IonCast guard. Its numerical IonCast outputs for lithium-free CIFs are out of domain and must be discarded. Native CrystalFormer checkpoints could not be executed because the model source was missing. Estimated properties are heuristics. Formation energy was unavailable. Reference values and exact IDs are in cif_reference_comparison.json.", "",
    "Re-run with python scripts/validate_workflows.py --count 20, then python scripts/compare_workflow_validation.py. The first command may query the configured Materials Project service and can take a long time."]
(ROOT / "docs/cif_workflow_validation.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
print("Compared", len(comparisons), "references. E_hull pairs:", len(errors))
