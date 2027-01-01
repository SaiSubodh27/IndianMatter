"""Read-only lookup of explicitly verified public ionic conductivity measurements."""
import math


def lookup_from_app(cif_text, temperature_k):
    try:
        try:
            from database import db
        except ImportError:
            from backend.database import db
        return lookup_conductivity(db, cif_text, temperature_k)
    except Exception:
        return {"status": "unavailable"}


def lookup_conductivity(db, cif_text, temperature_k, max_candidates=200):
    from pymatgen.core import Structure
    from pymatgen.analysis.structure_matcher import StructureMatcher

    if db is None or not cif_text or not math.isfinite(temperature_k) or temperature_k <= 0:
        return {"status": "unavailable"}
    try:
        target = Structure.from_str(cif_text, fmt="cif")
        elements = sorted(e.symbol for e in target.composition.elements)
        if "Li" not in elements:
            return {"status": "outside_scope"}
        query = {"elements": {"$all": elements, "$size": len(elements)}}
        projection = {"_id": 0, "material_id": 1, "database": 1, "formula": 1,
                      "cif_text": 1, "extra_properties.cif_text": 1,
                      "ionic_conductivity": 1, "properties.ionic_conductivity": 1}
        matcher = StructureMatcher(ltol=0.05, stol=0.1, angle_tol=2,
                                   primitive_cell=True, scale=False)
        hits = []
        scanned = 0
        for name in ("materials_catalog", "obliex_dataset"):
            for doc in db[name].find(query, projection).limit(max_candidates + 1):
                scanned += 1
                if scanned > max_candidates:
                    return {"status": "candidate_limit"}
                measurement = doc.get("ionic_conductivity") or (doc.get("properties") or {}).get("ionic_conductivity")
                if not isinstance(measurement, dict):
                    continue
                # Explicit provenance and public review are required for reuse.
                if (measurement.get("visibility") != "public" or
                    measurement.get("review_status") != "verified" or
                    measurement.get("kind") != "experimental" or
                    not measurement.get("doi")):
                    continue
                try:
                    temp = float(measurement["temperature_k"])
                    value = float(measurement["value"])
                    unit = measurement["unit"]
                    if unit not in ("S/cm", "mS/cm") or not math.isfinite(value) or value <= 0:
                        continue
                    if not math.isfinite(temp) or abs(temp - temperature_k) > 0.1:
                        continue
                    text = doc.get("cif_text") or (doc.get("extra_properties") or {}).get("cif_text")
                    if not text:
                        continue
                    stored = Structure.from_str(text, fmt="cif")
                    if not target.composition.fractional_composition.almost_equals(
                            stored.composition.fractional_composition, rtol=1e-5, atol=1e-8):
                        continue
                    if not matcher.fit(target, stored):
                        continue
                    hits.append({"status": "matched", "source": "database_measurement",
                                 "material_id": doc.get("material_id"), "database": doc.get("database", name),
                                 "formula": target.composition.reduced_formula,
                                 "conductivity": value / 1000 if unit == "mS/cm" else value,
                                 "unit": "S/cm", "temp": temp, "doi": measurement["doi"],
                                 "match": "structure_and_temperature"})
                except (ValueError, TypeError, KeyError):
                    continue
        if not hits:
            return {"status": "no_verified_match"}
        # Multiple measurements can disagree. Avoid silently selecting one.
        if len(hits) != 1:
            return {"status": "ambiguous_measurements", "count": len(hits)}
        return hits[0]
    except Exception:
        # Database or parsing failures must never be presented as a match.
        return {"status": "unavailable"}
