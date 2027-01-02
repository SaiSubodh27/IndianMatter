"""Per-user property cache plus read-only public catalog reuse."""
import hashlib
import json
import math
import os
from datetime import datetime, timezone

VERSION = os.getenv("PROPERTY_CACHE_VERSION", "v1")
CATALOG_FIELDS = {
    "band_gap": ("band_gap", "eV"),
    "formation_energy": ("formation_energy", "eV/atom"),
    "ehull": ("e_hull", "eV/atom"),
    "bulk_modulus": ("extra_properties.bulk_modulus", "GPa"),
    "shear_modulus": ("extra_properties.shear_modulus", "GPa"),
}


def identity(cif, temperature):
    normalized = cif.replace("\r\n", "\n").replace("\r", "\n")
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest(), float(temperature)


def cache_id(owner, cif, temperature, key):
    digest, temp = identity(cif, temperature)
    return hashlib.sha256(json.dumps([str(owner), digest, temp, key, VERSION],
                                     separators=(",", ":")).encode()).hexdigest()


def read_properties(db, owner, cif, temperature, keys):
    if db is None or not owner:
        return {}
    found = {}
    try:
        ids = {cache_id(owner, cif, temperature, k): k for k in keys}
        for doc in db["user_property_cache"].find({"_id": {"$in": list(ids)}, "owner": str(owner)}):
            prop = doc.get("property")
            if doc["_id"] in ids and isinstance(prop, dict) and prop.get("status") == "calculated" and prop.get("value") is not None:
                found[ids[doc["_id"]]] = {**prop, "cache_source": "user_property_cache"}
    except Exception:
        return found
    return found


def write_properties(db, owner, cif, temperature, properties):
    if db is None or not owner:
        return
    digest, temp = identity(cif, temperature)
    for key, prop in properties.items():
        if prop.get("status") != "calculated" or prop.get("value") is None:
            continue
        try:
            db["user_property_cache"].replace_one(
                {"_id": cache_id(owner, cif, temp, key)},
                {"_id": cache_id(owner, cif, temp, key), "owner": str(owner), "cif_hash": digest,
                 "temperature_k": temp, "version": VERSION, "key": key,
                 "property": {k: v for k, v in prop.items() if k != "cache_source"},
                 "updated_at": datetime.now(timezone.utc)}, upsert=True)
        except Exception:
            pass


def catalog_properties(db, structure, keys):
    """Reuse only catalog values attached to a matching crystal structure."""
    wanted = set(keys) & CATALOG_FIELDS.keys()
    if db is None or not wanted:
        return {}
    from pymatgen.core import Structure
    try:
        from pymatgen.core.structure_matcher import StructureMatcher
    except ImportError:
        from pymatgen.analysis.structure_matcher import StructureMatcher
    matcher = StructureMatcher(ltol=0.05, stol=0.1, angle_tol=2, scale=False)
    elements = sorted(e.symbol for e in structure.composition.elements)
    query = {"elements": {"$all": elements, "$size": len(elements)}}
    candidates = {}
    try:
        for index, doc in enumerate(db["materials_catalog"].find(query).limit(201)):
            if index >= 200:
                return {}
            extra = doc.get("extra_properties") or {}
            text = extra.get("cif_text") or doc.get("cif_text")
            if not text:
                continue
            try:
                other = Structure.from_str(text, fmt="cif")
                if not matcher.fit(structure, other):
                    continue
            except Exception:
                continue
            for key in wanted:
                field, unit = CATALOG_FIELDS[key]
                value = extra.get(field.split(".")[1]) if field.startswith("extra_properties.") else doc.get(field)
                if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value):
                    continue
                candidates.setdefault(key, []).append({
                    "property_key": key, "value": value, "unit": unit, "status": "stored",
                    "source_model": doc.get("database", "materials_catalog"),
                    "material_id": doc.get("material_id"), "cache_source": "materials_catalog"})
    except Exception:
        return {}
    # Ambiguous catalog records need explicit selection.
    return {key: vals[0] for key, vals in candidates.items() if len(vals) == 1}
