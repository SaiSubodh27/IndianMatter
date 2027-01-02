"""Authenticated API helper returning an allowlist of catalog fields only."""
import math
import re

FIELDS = {
    "band_gap": ("band_gap", "eV"),
    "formation_energy": ("formation_energy", "eV/atom"),
    "ehull": ("e_hull", "eV/atom"),
    "density": ("density", "g/cm³"),
    "bulk_modulus": ("extra_properties.bulk_modulus", "GPa"),
    "shear_modulus": ("extra_properties.shear_modulus", "GPa"),
    "volume": ("extra_properties.volume", "Å³"),
    "num_sites": ("extra_properties.nsites", ""),
}


def safe_label(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_ .+()/-]{1,100}", value):
        return None
    return value


def lookup_public_materials(db, query, limit=20):
    query = str(query or "").strip()
    if db is None or not query or len(query) > 100:
        return {"found": False, "candidates": [], "status": "unavailable" if db is None else "invalid_query"}
    names = {query}
    try:
        from pymatgen.core import Composition
        names.add(Composition(query).reduced_formula)
    except (ValueError, TypeError, KeyError):
        pass
    limit = max(1, min(int(limit), 20))
    projection = {"_id": 0, "material_id": 1, "formula": 1, "reduced_formula": 1,
                  "database": 1, "space_group": 1}
    projection.update({path: 1 for path, _ in FIELDS.values()})
    # No CIF fields or unrestricted nested documents are requested.
    selector = {"$or": [{field: {"$in": list(names)}} for field in
                        ("material_id", "formula", "reduced_formula")]}
    projection.update({"density_g_cm3": 1, "volume_A3": 1, "num_sites": 1})
    results = []
    seen = set()
    try:
        for collection in ("materials_catalog", "obliex_dataset"):
            for doc in db[collection].find(selector, projection).limit(limit + 1):
                mid = safe_label(doc.get("material_id"))
                if mid and mid in seen:
                    continue
                if mid:
                    seen.add(mid)
                properties = {}
                fallbacks = {"density": "density_g_cm3", "volume": "volume_A3", "num_sites": "num_sites"}
                for key, (path, unit) in FIELDS.items():
                    value = ((doc.get("extra_properties") or {}).get(path.split(".")[1])
                             if path.startswith("extra_properties.") else doc.get(path))
                    if value is None and key in fallbacks:
                        value = doc.get(fallbacks[key])
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
                        properties[key] = {"value": value, "unit": unit, "status": "stored"}
                results.append({"material_id": mid,
                                "formula": safe_label(doc.get("reduced_formula") or doc.get("formula")),
                                "source": safe_label(doc.get("database")) or collection,
                                "space_group": safe_label(doc.get("space_group")),
                                "properties": properties})
                if len(results) > limit:
                    break
            if len(results) > limit:
                break
    except Exception:
        return {"found": False, "candidates": [], "status": "unavailable"}
    response = {"found": bool(results), "ambiguous": len(results) > 1,
                "truncated": len(results) > limit, "candidates": results[:limit], "status": "ok"}
    if len(results) == 1:
        item = results[0]
        labels = {"band_gap": "band_gap_eV", "formation_energy": "formation_energy_eV_atom",
                  "ehull": "ehull_eV_per_atom", "bulk_modulus": "bulk_modulus_GPa",
                  "shear_modulus": "shear_modulus_GPa"}
        response.update(item)
        response["metrics"] = {labels.get(k, k): p["value"] for k, p in item["properties"].items()}
    return response
