"""Result cache for the CIF pipeline (P2, adapted: internal DB removed).

Two layers:
- L1: in-process cachetools.TTLCache (512 entries, 1 h TTL) — zero network.
- L2: MongoDB collection `cif_cache` in the IndianMaterialsAI database
      (unique index on `key`). Mongo outages degrade gracefully to L1-only.

A cache key binds EVERYTHING that can change the answer:
    sha256(canonical_formula + doping_spec_json + options_json +
           PIPELINE_VERSION + crystallm_checkpoint_signature +
           mace_model_name + seed_policy)

Rules enforced here:
- results with source=="failed" or a missing cif_string are NEVER stored
- `is_reliable=False` IS stored, with the flag alongside — never laundered
- a hit must be served with its stored reliability flag intact

CLI:
    python -m cif_pipeline.cache stats
    python -m cif_pipeline.cache purge

Example:
    >>> key = cache_key("Fe2O3", None, {"sg": None})          # doctest: +SKIP
    >>> entry = cache_get(key)                                 # doctest: +SKIP
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from dataclasses import asdict
from typing import Any, Dict, Optional

from .models import PipelineResult, PIPELINE_VERSION

log = logging.getLogger("cif_pipeline.cache")

CACHE_ENABLED_ENV = "CIF_CACHE"
_L1_MAXSIZE = 512
_L1_TTL_SECONDS = 3600

_L1: Optional[Any] = None  # lazily created TTLCache


def _cache_enabled() -> bool:
    return (os.getenv(CACHE_ENABLED_ENV, "on").strip().lower() != "off")


def _l1():
    global _L1
    if _L1 is None:
        from cachetools import TTLCache
        _L1 = TTLCache(maxsize=_L1_MAXSIZE, ttl=_L1_TTL_SECONDS)
    return _L1


def _mongo_collection():
    """Return the cif_cache Mongo collection, or None when Mongo is down.

    A short server-selection timeout keeps pipeline latency bounded: with an
    unreachable Mongo this costs ~0.5 s once, then callers fall back to L1.
    """
    try:
        from pymongo import MongoClient
        client = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017/"),
                             serverSelectionTimeoutMS=500)
        db = client["IndianMaterialsAI"]
        col = db["cif_cache"]
        col.create_index("key", unique=True)
        return col
    except Exception as err:  # network down, no Mongo, bad URI — never fatal
        log.debug(f"[cache] Mongo unavailable, L1-only mode: {err}")
        return None


def _ckpt_signature() -> str:
    """Cheap fingerprint of the CrystaLLM checkpoint: path + size + mtime
    (hashing a 300 MB ckpt.pt on every request would dominate latency)."""
    from .config import get_crystallm_checkpoint
    path = get_crystallm_checkpoint() or "none"
    try:
        if os.path.isfile(path):
            st = os.stat(path)
            return f"{path}|{st.st_size}|{int(st.st_mtime)}"
    except Exception:
        pass
    return f"{path}|none"


def _mace_signature() -> str:
    from .config import get_mace_model
    return f"{get_mace_model()}|{os.environ.get('MACE_DEVICE', 'cpu')}"


def cache_key(
    canonical_formula: str,
    doping_spec: Optional[Any],
    options: Optional[Dict[str, Any]] = None,
    seed_policy: str = "none",
) -> str:
    """Deterministic cache key binding formula + spec + options + versions."""
    spec_json = "none"
    if doping_spec is not None:
        try:
            spec_json = json.dumps(asdict(doping_spec), sort_keys=True)
        except Exception:
            spec_json = repr(doping_spec)
    payload = json.dumps({
        "formula": canonical_formula,
        "spec": spec_json,
        "options": json.dumps(options or {}, sort_keys=True, default=str),
        "pipeline_version": PIPELINE_VERSION,
        "crystallm_ckpt": _ckpt_signature(),
        "mace": _mace_signature(),
        "seed_policy": seed_policy,
    }, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def cache_get(key: str) -> Optional[Dict[str, Any]]:
    """L1 hit, else L2 (Mongo) hit, else None. Never raises."""
    if not _cache_enabled():
        return None
    try:
        hit = _l1().get(key)
        if hit:
            return hit
    except Exception:
        pass
    col = _mongo_collection()
    if col is not None:
        try:
            doc = col.find_one({"key": key})
            if doc:
                entry = {k: v for k, v in doc.items() if k not in ("_id", "key")}
                try:
                    _l1()[key] = entry  # promote to L1
                except Exception:
                    pass
                return entry
        except Exception as err:
            log.debug(f"[cache] L2 read failed: {err}")
    return None


def cache_put(key: str, result: PipelineResult) -> bool:
    """Store a SUCCESSFUL result (never source=='failed'/no CIF).

    is_reliable=False is stored but always with its flag — the reader must
    re-apply it. Returns True when stored.
    """
    if not _cache_enabled():
        return False
    if not getattr(result, "cif_string", None):
        return False
    if getattr(result, "source", "") == "failed" or (result.validation_report and not result.validation_report.get("passed")):
        return False
    entry: Dict[str, Any] = {
        "cif_string": result.cif_string,
        "raw_cif_string": getattr(result, "raw_cif_string", None),
        "source": result.source,
        "final_space_group": getattr(result, "final_space_group", None),
        "energy": getattr(result, "energy", None),
        "max_force": getattr(result, "max_force", None),
        "is_reliable": bool(getattr(result, "is_reliable", True)),
        "relaxation_skipped": bool(getattr(result, "relaxation_skipped", False)),
        "relaxation_status": result.relaxation_status,
        "is_ordered": result.is_ordered,
        "representation": result.representation,
        "vca_cif_string": result.vca_cif_string,
        "evidence": getattr(result, "evidence", {}),
        "enumerated_configs": result.enumerated_configs,
        "validation_report": result.validation_report,
        "default_choice_reason": result.default_choice_reason,
        "notes": (result.notes or "")[:500],
        "pipeline_version": PIPELINE_VERSION,
        "created_at": time.time(),
    }
    stored = False
    try:
        _l1()[key] = entry
        stored = True
    except Exception:
        pass
    col = _mongo_collection()
    if col is not None:
        try:
            col.update_one({"key": key}, {"$set": {**entry, "key": key}}, upsert=True)
            stored = True
        except Exception as err:
            log.debug(f"[cache] L2 write failed: {err}")
    return stored


def stats() -> Dict[str, Any]:
    """Counts for the CLI / admin UI."""
    out: Dict[str, Any] = {
        "cache_enabled": _cache_enabled(),
        "l1_entries": len(_l1()),
        "l1_maxsize": _L1_MAXSIZE,
        "l1_ttl_seconds": _L1_TTL_SECONDS,
        "pipeline_version": PIPELINE_VERSION,
    }
    col = _mongo_collection()
    if col is not None:
        try:
            out["l2_entries"] = col.count_documents({})
            out["l2_stale"] = col.count_documents(
                {"pipeline_version": {"$ne": PIPELINE_VERSION}})
        except Exception as err:
            out["l2_error"] = str(err)
    else:
        out["l2_entries"] = None  # Mongo unreachable
    return out


def purge(stale_only: bool = False) -> Dict[str, Any]:
    """Drop L1 entirely; on L2 remove everything or just stale-version rows."""
    removed = {"l1": 0, "l2": 0}
    try:
        removed["l1"] = len(_l1())
        _l1().clear()
    except Exception:
        pass
    col = _mongo_collection()
    if col is not None:
        try:
            query = {} if not stale_only else {"pipeline_version": {"$ne": PIPELINE_VERSION}}
            removed["l2"] = col.delete_many(query).deleted_count
        except Exception as err:
            log.debug(f"[cache] purge L2 failed: {err}")
    return removed


if __name__ == "__main__":  # pragma: no cover
    import sys
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "stats").lower()
    if cmd == "purge":
        print(purge(stale_only="--stale" in sys.argv))
    else:
        print(json.dumps(stats(), indent=2, default=str))
