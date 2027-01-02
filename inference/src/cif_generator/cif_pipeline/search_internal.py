"""
Stage 2: search internal databases in family-first priority order.
Order:
  1. Local family-organized CIF stores (<LOCAL_DATASETS_ROOT>/<db>/family/<family>/):
       materials_project -> cod -> jarvis
  2. MongoDB collections (family + formula match, CIF-bearing records):
       generated_cifs -> materials_project -> cod -> jarvis ->
       lithium_materials -> obliex_dataset -> materials_catalog
"""

from __future__ import annotations
import hashlib
import json
import logging
import os
import pathlib
import re
from typing import Dict, List, Optional, Tuple

from .models import SearchMatch, DopingSpec
from .matching import normalize_formula_for_search, doped_formulas_match, disambiguate_polymorphs
from .user_interaction import AskUserFn

log = logging.getLogger("cif_pipeline.search_internal")

DEFAULT_LOCAL_DATASETS_ROOT = os.getenv(
    "INDIANMATTER_DATASETS_ROOT",
    r"C:\Users\saisu\indianmatter_datasets",
)
# Ordered priority for internal databases
DB_SEARCH_ORDER = (
    "generated_cifs",
    "materials_project",
    "cod",
    "jarvis",
    "lithium_materials",
    "obliex_dataset",
    "materials_catalog",
)


def classify_family(formula: str) -> str:
    """Classify a chemical formula into its standardized IndianMatter family name."""
    es = set(re.findall(r"[A-Z][a-z]?", str(formula or "")))
    if {"Li", "La", "Zr", "O"}.issubset(es):
        return "garnet_llzo"
    if {"Li", "P", "S"}.issubset(es) and ({"Cl", "Br", "I"} & es):
        return "argyrodite"
    if {"Li", "P", "S"}.issubset(es):
        return "sulfide_thiophosphate"
    if {"Li", "P", "O"}.issubset(es) and ({"Fe", "Mn", "Co", "Ni", "V"} & es):
        return "olivine_phosphate"
    if {"Li", "Ti", "P", "O"}.issubset(es) or {"Li", "Zr", "P", "O"}.issubset(es) or {"Li", "Ge", "P", "O"}.issubset(es):
        return "nasicon"
    if {"Li", "P", "O"}.issubset(es):
        return "phosphate_other"
    if {"Li", "O"}.issubset(es) and ({"Co", "Ni", "Mn"} & es) and len(es) <= 4:
        return "layered_spinel_oxide"
    if {"Li", "B", "O"}.issubset(es) or {"Li", "C", "O"}.issubset(es):
        return "borate_carbonate"
    if {"Li", "Si", "O"}.issubset(es) or {"Li", "Ge", "O"}.issubset(es):
        return "silicate_germanate"
    if "Li" in es and ({"F", "Cl", "Br", "I"} & es) and "O" not in es:
        return "halide"
    if {"Li", "S"}.issubset(es) or {"Li", "Se"}.issubset(es):
        return "chalcogenide"
    if "Li" in es and "N" in es:
        return "nitride"
    if "Li" in es and "O" in es:
        return "oxide_other"
    if "Li" in es and not ({"O", "S", "Se", "F", "Cl", "Br", "I", "N", "P"} & es):
        return "intermetallic_alloy"
    return "other"


def _extract_cif_text(doc: Dict) -> Optional[str]:
    extra = doc.get("extra_properties") or {}
    for val in (doc.get("cif_text"), doc.get("cif"), extra.get("cif_text"), extra.get("cif")):
        if isinstance(val, str) and val.strip():
            return val
    local_path = doc.get("cif_local_path")
    if isinstance(local_path, str) and local_path.strip() and os.path.isfile(local_path):
        try:
            return pathlib.Path(local_path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return None
    return None


def _append_match(
    results: List[SearchMatch],
    seen_hashes: set,
    source: str,
    record_id: str,
    cif_text: str,
    formula: str,
    family: str,
    space_group: Optional[str] = None,
    source_url: Optional[str] = None,
) -> None:
    chash = hashlib.sha256(cif_text.encode("utf-8", errors="ignore")).hexdigest()
    if chash in seen_hashes:
        return
    try:
        from pymatgen.core import Structure
        struct = Structure.from_str(cif_text, fmt="cif")
    except Exception as parse_err:
        log.debug(f"[internal] pymatgen parse error for {source}:{record_id}: {parse_err}")
        return
    seen_hashes.add(chash)
    results.append(SearchMatch(
        source=source,
        record_id=record_id,
        structure=struct,
        space_group=space_group,
        formula=formula,
        match_confidence=1.0,
        source_url=source_url or f"/compounds/{record_id}",
        is_theoretical=(source in {"generated_cifs", "materials_project", "jarvis"}),
        extra={"cif_text": cif_text, "family": family, "source_db": source},
    ))


def _query_local_family_stores(clean_formula: str, family: str, seen_hashes: set) -> List[SearchMatch]:
    """Check local <root>/<db>/family/<family>/ stores first (fastest, zero DB quota)."""
    root = pathlib.Path(DEFAULT_LOCAL_DATASETS_ROOT)
    if not root.exists():
        return []
    matches: List[SearchMatch] = []

    # 1. Materials Project local family manifest -> direct real .cif file path
    mp_manifest = root / "materials_project" / "mp_li_all.jsonl"
    if mp_manifest.exists():
        try:
            with mp_manifest.open("r", encoding="utf-8") as fh:
                for line in fh:
                    if clean_formula not in line:
                        continue
                    row = json.loads(line)
                    if row.get("family") != family:
                        continue
                    rf = (row.get("formula") or "").replace(" ", "").strip()
                    if rf != clean_formula:
                        continue
                    cif_path = row.get("cif_local_path") or ""
                    if cif_path and os.path.isfile(cif_path):
                        cif_text = pathlib.Path(cif_path).read_text(encoding="utf-8", errors="ignore")
                        _append_match(
                            matches, seen_hashes, "materials_project",
                            str(row.get("material_id")), cif_text, rf, family,
                            space_group=row.get("space_group"),
                            source_url=f"/materials/{row.get('material_id')}",
                        )
                    if len(matches) >= 8:
                        return matches
        except Exception as err:
            log.debug(f"[internal] local MP manifest lookup failed: {err}")

    return matches


def _query_internal_db(formula: str) -> List[SearchMatch]:
    """Query local family stores first, then MongoDB in strict DB_SEARCH_ORDER."""
    clean_f = formula.replace(" ", "").strip()
    family = classify_family(clean_f)
    log.info(f"[internal] querying formula='{clean_f}' family='{family}' (family-first order)")

    seen_hashes: set = set()
    results = _query_local_family_stores(clean_f, family, seen_hashes)
    if len(results) >= 6:
        return results

    try:
        from pymongo import MongoClient
        mongo_url = os.getenv("MONGO_URL", "mongodb://localhost:27017/IndianMaterialsAI")
        db_name = os.getenv("MONGO_DB_NAME", "IndianMaterialsAI")
        timeout_ms = int(os.getenv("MONGO_SERVER_SELECTION_TIMEOUT_MS", "5000"))
        client = MongoClient(mongo_url, serverSelectionTimeoutMS=timeout_ms)
        client.admin.command("ping")
        db = client[db_name]
    except Exception as err:
        log.debug(f"[internal] MongoDB unavailable: {err}")
        return results

    existing_cols = set(db.list_collection_names())
    formula_q = {"$or": [{"formula": clean_f}, {"reduced_formula": clean_f}]}
    family_formula_q = {"$and": [{"family": family}, formula_q]}

    for col_name in DB_SEARCH_ORDER:
        if col_name not in existing_cols:
            continue
        col = db[col_name]
        # Prefer family-scoped query first to avoid scanning unrelated families
        docs = list(col.find(family_formula_q).limit(8))
        if not docs:
            docs = list(col.find(formula_q).limit(8))
        for doc in docs:
            cif_text = _extract_cif_text(doc)
            if not cif_text:
                continue
            rid = str(doc.get("material_id") or doc.get("cif_id") or doc.get("_id"))
            _append_match(
                results, seen_hashes, col_name, rid, cif_text,
                doc.get("formula", clean_f), doc.get("family") or family,
                space_group=doc.get("space_group"),
                source_url=f"/materials/{rid}",
            )
            if len(results) >= 12:
                return results

    return results


def search_internal_database(
    raw_formula: str,
    is_doped: bool,
    doping_spec: Optional[DopingSpec],
    requested_space_group: Optional[str],
    ask_user: AskUserFn,
) -> Tuple[Optional[SearchMatch], List[SearchMatch]]:
    """Returns (chosen_match_or_None, all_candidate_matches_found) - same shape
    as search_external.search_external_databases, for the same reason.
    """

    search_key = normalize_formula_for_search(raw_formula, is_doped)
    log.info(f"Searching internal DB with normalized key='{search_key}' (doped={is_doped})")

    matches = _query_internal_db(search_key)

    if is_doped and doping_spec is not None:
        matches = [
            m for m in matches
            if m.formula and doped_formulas_match(m.formula, doping_spec)
        ]

    if not matches:
        return None, []

    return disambiguate_polymorphs(matches, requested_space_group, ask_user)
