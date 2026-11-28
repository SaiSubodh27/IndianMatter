"""01_fetch_references.py — MP + COD references with on-disk cache.

For every CIF-comparison case (40 undoped + 12 doped):
  * query Materials Project per formula (cached JSON per formula),
  * keep energy_above_hull <= 0.10 eV/atom as the polymorph reference set,
  * pick the primary reference (target space group if given, else lowest
    E_hull among experimental entries, else lowest E_hull),
  * query COD (Hill-order formula first, element-set search as fallback),
    filter to ambient conditions, rank by R-factor then newest year, keep
    up to 5 parseable CIFs,
  * cluster MP + COD structures into polymorph groups (StructureMatcher with
    the brief's STRICT tolerances), label them and mark exactly one target,
  * write meta.json / reference_polymorphs.json / CIFs per case.

Doped cases additionally fetch the host (parent) formula and any declared
Vegard end members; COD is also searched for the parent when the doped
formula has no experimental entry.

Output layout (brief PART E.3):
  cif_validation/02_reference_mp/{case_id}/meta.json
                                        reference_polymorphs.json
                                        cif/mp-XXXX.cif
                                        parent/{meta.json, cif/*.cif}
                                        vegard/{formula}/{meta.json, cif/*.cif}
  cif_validation/03_reference_cod/{case_id}/meta.json
                                           cif/COD-XXXX.cif
                                           parent/{meta.json, cif/*.cif}
Caches (not in git):
  02_reference_mp/_cache/mp_{formula}.json
  03_reference_cod/_cache/search_{slug}.json
  03_reference_cod/_cache/cif_{id}.cif

Politeness (brief rule 6): MP via mp-api (cached per query), COD 1.1 s
between every request (searches and CIF downloads), retries logged to
cif_validation/06_logs/retries.jsonl.

Usage:
  python scripts/validation/01_fetch_references.py [--cases U01,U07,D03]
      [--families F2] [--limit N] [--resume] [--force] [--no-mp] [--no-cod]
      [--max-cod-per-case 5] [--log-level INFO]
"""
from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "cif_validation"
MP_DIR = OUT / "02_reference_mp"
COD_DIR = OUT / "03_reference_cod"
LOG_DIR = OUT / "06_logs"

STRICT = dict(ltol=0.2, stol=0.3, angle_tol=5.0)      # brief PART G (compare_lib)
E_HULL_MAX = 0.10                                      # eV/atom (brief C.2)
COD_TEMP_RANGE = (270.0, 310.0)                        # K (brief C.3)
COD_MAX_PER_CASE = 5
COD_MIN_INTERVAL_S = 1.1
COD_BASE = "https://www.crystallography.net/cod"
COD_BASE_FALLBACK = "http://www.crystallography.net/cod"

MP_FIELDS = ["material_id", "formula_pretty", "structure", "symmetry",
             "energy_above_hull", "theoretical", "formation_energy_per_atom",
             "nsites", "volume", "density", "database_IDs"]

log = logging.getLogger("fetch_refs")


# --------------------------------------------------------------------------
# small utilities
# --------------------------------------------------------------------------
def load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def normalize_mp_formula(formula: str) -> str:
    """Clear fractional stoichiometries before querying MP.

    MP's summary endpoint rejects e.g. 'LiNi1/3Mn1/3Co1/3O2' with
    "The server does not support the request". Multiplying all amounts by the
    least common multiple of the denominators gives the same composition as an
    integer formula (Li3NiMnCoO6 for that example). pymatgen cannot parse that
    fractional syntax, so the formula is tokenised here instead.
    """
    if "/" not in formula:
        return formula
    try:
        from fractions import Fraction
        from math import gcd

        tokens = re.findall(r"([A-Z][a-z]?)(\d+/\d+|\d*\.?\d+)?", formula)
        amounts = {}
        denoms = []
        for el, amt in tokens:
            if not el:
                continue
            frac = Fraction(amt) if amt else Fraction(1)
            frac = frac.limit_denominator(12)
            amounts[el] = amounts.get(el, Fraction(0)) + frac
            denoms.append(frac.denominator)
        if not amounts:
            return formula
        lcm = 1
        for d in denoms:
            lcm = lcm * d // gcd(lcm, d)
        parts = []
        for el, amt in amounts.items():
            n = int(round(float(amt) * lcm))
            parts.append(f"{el}{n if n != 1 else ''}")
        return "".join(parts)
    except Exception:                                # noqa: BLE001
        return formula


def slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(text).strip()) or "x"


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False),
                    encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class RetryLog:
    """Append-only retry log (brief rule 3: retries must be recorded)."""

    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def add(self, **kw) -> None:
        kw.setdefault("ts", datetime.now().isoformat(timespec="seconds"))
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(kw, ensure_ascii=False) + "\n")
        log.warning("retry: %s", kw)


class RateLimiter:
    def __init__(self, min_interval: float):
        self.min_interval = min_interval
        self._last = 0.0

    def wait(self) -> None:
        dt = time.monotonic() - self._last
        if dt < self.min_interval:
            time.sleep(self.min_interval - dt)
        self._last = time.monotonic()


def _num(value: Any) -> Optional[float]:
    """COD returns numbers as strings; parse best effort."""
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Materials Project
# --------------------------------------------------------------------------
class MPFetcher:
    def __init__(self, cache_dir: Path, retry_log: RetryLog):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.retry_log = retry_log
        self._mpr = None

    def _rester(self):
        if self._mpr is None:
            from mp_api.client import MPRester
            key = os.environ.get("MP_API_KEY")
            if not key:
                raise SystemExit("MP_API_KEY is not set (check .env)")
            self._mpr = MPRester(key)
        return self._mpr

    def close(self) -> None:
        if self._mpr is not None:
            try:
                self._mpr.__exit__(None, None, None)
            except Exception:
                pass
            self._mpr = None

    @staticmethod
    def _doc_to_dict(doc) -> Dict[str, Any]:
        sym = getattr(doc, "symmetry", None)
        return {
            "material_id": str(doc.material_id),
            "formula_pretty": doc.formula_pretty,
            "symmetry": {
                "number": getattr(sym, "number", None),
                "symbol": getattr(sym, "symbol", None),
                "hall": getattr(sym, "hall", None),
                "crystal_system": str(getattr(sym, "crystal_system", "") or ""),
                "point_group": getattr(sym, "point_group", None),
                "symprec": getattr(sym, "symprec", None),
            } if sym is not None else None,
            "energy_above_hull": doc.energy_above_hull,
            "theoretical": doc.theoretical,
            "formation_energy_per_atom": doc.formation_energy_per_atom,
            "nsites": doc.nsites,
            "volume": doc.volume,
            "density": doc.density,
            "database_IDs": doc.database_IDs,
            "structure_cif": doc.structure.to(fmt="cif"),
            # [VERIFY] resolved empirically: SummaryDoc carries no calculation
            # type (GGA/GGA+U/r2SCAN) field; all 79 fields were checked.
            "calc_type": None,
            "calc_type_note": "not exposed in MP SummaryDoc (79 fields checked)",
        }

    def fetch(self, formula: str, force: bool = False) -> Dict[str, Any]:
        cache = self.cache_dir / f"mp_{slug(formula)}.json"
        if cache.exists() and not force:
            data = read_json(cache)
            data["from_cache"] = True
            return data

        # The MP summary endpoint rejects fractional formulas such as
        # 'LiNi1/3Mn1/3Co1/3O2' (MPRestError: server does not support the
        # request). The same composition is queried with denominators cleared.
        query_formula = normalize_mp_formula(formula)
        last_err: Optional[Exception] = None
        for attempt in range(3):
            try:
                docs = self._rester().materials.summary.search(
                    formula=query_formula, fields=MP_FIELDS)
                entries = [self._doc_to_dict(d) for d in docs]
                data = {
                    "formula_requested": formula,
                    "formula_query": query_formula,
                    "query": {"formula": query_formula, "fields": MP_FIELDS},
                    "fetched_at": datetime.now().isoformat(timespec="seconds"),
                    "n_entries": len(entries),
                    "entries": entries,
                }
                write_json(cache, data)
                data["from_cache"] = False
                return data
            except Exception as exc:                    # noqa: BLE001
                last_err = exc
                self.retry_log.add(service="mp", formula=query_formula,
                                   attempt=attempt + 1,
                                   error=f"{type(exc).__name__}: {exc}"[:400])
                time.sleep(2 + 3 * attempt)
        raise RuntimeError(f"MP query failed for {query_formula}: {last_err}")


def mp_select_primary(entries: List[Dict[str, Any]],
                      target_sg: Optional[int]) -> Tuple[Optional[Dict], str]:
    """Brief C.2 primary-reference rule; returns (entry, selection_reason)."""
    ref = [e for e in entries
           if e.get("energy_above_hull") is not None
           and e["energy_above_hull"] <= E_HULL_MAX]
    if not ref:
        return None, "no entry with energy_above_hull <= 0.10 eV/atom"

    def key(e):
        return (e["energy_above_hull"],
                1 if e.get("theoretical") else 0)

    if target_sg is not None:
        sg_hits = [e for e in ref
                   if (e.get("symmetry") or {}).get("number") == target_sg]
        if sg_hits:
            e = sorted(sg_hits, key=key)[0]
            return e, f"target_sg={target_sg} (lowest E_hull among matches)"
    expo = [e for e in ref if not e.get("theoretical")]
    if expo:
        e = sorted(expo, key=key)[0]
        return e, "lowest E_hull among theoretical=False entries"
    e = sorted(ref, key=key)[0]
    return e, "lowest E_hull among all entries (all theoretical)"


# --------------------------------------------------------------------------
# COD
# --------------------------------------------------------------------------
class CODFetcher:
    def __init__(self, cache_dir: Path, retry_log: RetryLog):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.retry_log = retry_log
        self.limiter = RateLimiter(COD_MIN_INTERVAL_S)

    def _get(self, path: str, params: Dict[str, Any], timeout: int = 45):
        import requests
        last_err = None
        for base in (COD_BASE, COD_BASE_FALLBACK):
            for attempt in range(2):
                self.limiter.wait()
                try:
                    resp = requests.get(f"{base}{path}", params=params,
                                        timeout=(15, timeout))
                    resp.raise_for_status()
                    return resp
                except Exception as exc:                # noqa: BLE001
                    last_err = exc
                    self.retry_log.add(service="cod", url=f"{base}{path}",
                                       params=params, attempt=attempt + 1,
                                       error=f"{type(exc).__name__}: {exc}"[:300])
                    time.sleep(2 + 2 * attempt)
        raise RuntimeError(f"COD request failed: {path} {params}: {last_err}")

    def search(self, params: Dict[str, Any], key: str,
               force: bool = False) -> Dict[str, Any]:
        cache = self.cache_dir / f"search_{slug(key)}.json"
        if cache.exists() and not force:
            data = read_json(cache)
            data["from_cache"] = True
            return data
        resp = self._get("/result", params)
        rows = resp.json()
        data = {
            "params": params,
            "url": resp.url,
            "fetched_at": datetime.now().isoformat(timespec="seconds"),
            "n_rows": len(rows),
            "rows": rows,
        }
        write_json(cache, data)
        data["from_cache"] = False
        return data

    def download_cif(self, cod_id: str, force: bool = False) -> str:
        cache = self.cache_dir / f"cif_{cod_id}.cif"
        if cache.exists() and not force:
            return cache.read_text(encoding="utf-8", errors="ignore")
        resp = self._get(f"/{cod_id}.cif", {}, timeout=60)
        text = resp.text
        cache.write_text(text, encoding="utf-8")
        return text


FORMULA_RE = re.compile(r"[A-Z][a-z]?(?:\d+(?:\.\d+)?)?")


def cod_formula_candidates(formula: str) -> List[str]:
    """COD wants a spaced Hill formula ('Ce O2')."""
    from pymatgen.core import Composition
    try:
        comp = Composition(formula)
    except Exception:
        return [formula]
    return [comp.hill_formula, comp.reduced_formula]


def cod_element_params(formula: str) -> Dict[str, Any]:
    from pymatgen.core import Composition
    try:
        els = sorted(el.symbol for el in Composition(formula).elements)
    except Exception:
        return {}
    if not els or len(els) > 8:
        return {}
    return {f"el{i + 1}": el for i, el in enumerate(els)}


def parse_cod_formula(raw: Any) -> Optional[str]:
    text = str(raw or "").replace("-", " ").strip()
    if not text:
        return None
    # drop trailing charge or solvate fragments COD occasionally appends
    m = re.match(r"^([A-Z][A-Za-z0-9.()\[\] ]*)$", text)
    text = m.group(1) if m else text
    try:
        from pymatgen.core import Composition
        return Composition(text).reduced_formula
    except Exception:
        return None


def element_set(formula: str) -> Optional[set]:
    try:
        from pymatgen.core import Composition
        return {el.symbol for el in Composition(formula).elements}
    except Exception:
        return None


def cod_row_elements(row: Dict[str, Any]) -> Optional[set]:
    return element_set(str(row.get("formula") or "").replace("-", " "))


def pressure_is_ambient(raw: Any) -> Tuple[bool, Optional[float], str]:
    """Return (ambient?, value_in_MPa?, note).

    COD stores pressures as strings with unit suffixes; unknown units are
    recorded and not filtered (honest: cannot judge).
    """
    text = str(raw or "").strip()
    if not text:
        return True, None, "missing"
    m = re.match(r"^([0-9.]+)\s*([A-Za-z/²^0-9]*)?", text)
    if not m:
        return True, None, f"unparsed: {text!r}"
    value = float(m.group(1))
    unit = (m.group(2) or "").lower()
    if "gpa" in unit:
        mpa = value * 1000.0
    elif "mpa" in unit:
        mpa = value
    elif "kpa" in unit:
        mpa = value / 1000.0
    elif "bar" in unit:
        mpa = value * 0.1
    elif "atm" in unit:
        mpa = value * 0.101325
    else:
        return True, None, f"unknown unit: {text!r}"
    return mpa <= 1.0, mpa, text


def composition_fractions(formula: str) -> Optional[Dict[str, float]]:
    try:
        from pymatgen.core import Composition
        comp = Composition(formula)
        amounts = comp.get_el_amt_dict()
        total = sum(amounts.values())
        return {el: amt / total for el, amt in amounts.items()} if total else None
    except Exception:
        return None


def composition_deviation(row_formula: Any, target: Optional[Dict[str, float]]
                          ) -> Optional[float]:
    """Max absolute element-fraction difference vs the requested composition."""
    if not target:
        return None
    els = composition_fractions(str(row_formula or "").replace("-", " "))
    if not els:
        return None
    keys = set(els) | set(target)
    return round(max(abs(els.get(k, 0.0) - target.get(k, 0.0)) for k in keys), 4)


def cod_filter_and_rank(rows: List[Dict[str, Any]], formula: str,
                        request_id: str) -> Tuple[List[Dict], List[Dict]]:
    """Apply the brief C.3 filters and rank. Returns (kept, excluded)."""
    target_els = element_set(formula)
    target_fracs = composition_fractions(formula)
    kept: List[Dict[str, Any]] = []
    excluded: List[Dict[str, Any]] = []

    def drop(row, reason):
        excluded.append({
            "cod_id": str(row.get("file")),
            "formula": row.get("formula"),
            "reason": reason,
            "status": row.get("status"),
            "onhold": row.get("onhold"),
            "duplicateof": row.get("duplicateof"),
        })

    for row in rows:
        status = str(row.get("status") or "").lower()
        if row.get("onhold") or row.get("duplicateof") or row.get("duplicate"):
            drop(row, "flagged onhold/duplicate")
            continue
        if status and status not in ("done", "published", "accepted", ""):
            drop(row, f"status={status}")
            continue
        els = cod_row_elements(row)
        if target_els and els and els != target_els:
            drop(row, "element set differs from the requested formula")
            continue
        temp = _num(row.get("celltemp"))
        if temp is None:
            temp = _num(row.get("diffrtemp"))
        if temp is not None and not (COD_TEMP_RANGE[0] <= temp <= COD_TEMP_RANGE[1]):
            drop(row, f"non-ambient temperature {temp}")
            continue
        pressure_raw = row.get("cellpressure") or row.get("diffrpressure")
        ambient, _mpa, pnote = pressure_is_ambient(pressure_raw)
        if not ambient:
            drop(row, f"non-ambient pressure {pnote}")
            continue
        r_obs = _num(row.get("Robs"))
        r_all = _num(row.get("Rall"))
        year = _num(row.get("year")) or 0.0
        comp = parse_cod_formula(row.get("formula"))
        exact = 0 if (comp and comp == parse_cod_formula(formula)) else 1
        dev = composition_deviation(row.get("formula"), target_fracs)
        # composition bucket only disambiguates element-set fallback results;
        # for exact-formula queries every row is bucket 0 anyway
        dev_bucket = 0 if dev is None or dev <= 0.05 else (
            1 if dev <= 0.15 else (2 if dev <= 0.30 else 3))
        kept.append({
            "cod_id": str(row.get("file")),
            "formula": row.get("formula"),
            "reduced_formula": comp,
            "max_frac_deviation": dev,
            "sg": row.get("sg"),
            "sg_number": _num(row.get("sgNumber")),
            "celltemp": temp,
            "diffrtemp": _num(row.get("diffrtemp")),
            "pressure": pnote,
            "year": int(year) if year else None,
            "journal": row.get("journal"),
            "title": row.get("title"),
            "doi": row.get("doi"),
            "Robs": r_obs,
            "Rall": r_all,
            "method": row.get("method"),
            "radiation": row.get("radiation"),
            "_sort": (exact, dev_bucket,
                      r_obs if r_obs is not None else (r_all if r_all is not None else 9.99),
                      dev if dev is not None else 9.99,
                      -year),
        })

    kept.sort(key=lambda r: r["_sort"])
    return kept, excluded


# --------------------------------------------------------------------------
# structure helpers / polymorph clustering
# --------------------------------------------------------------------------
def structure_from_cif_text(text: str, retry_overoccupancy: bool = True):
    """Parse a CIF, keeping disorder and returning (structure, tol_used, note).

    pymatgen 2025.10.7 defaults to occupancy_tolerance=1.0 (older versions
    used 1e-8). Some COD CIFs encode solid solutions by stacking two species
    at the same coordinates with occupancy 1.0 each; the default rejects them.
    Those are retried with occupancy_tolerance=2.0, which pymatgen normalises
    to fractional occupancies (Ba0.5/Sr0.5). The retry is recorded per entry.
    """
    from io import StringIO
    from pymatgen.io.cif import CifParser

    last_err: Optional[Exception] = None
    for tol, note in ((1.0, "default"), (2.0, "retry: stacked-occupancy CIF "
                                         "accepted with occupancy_tolerance=2.0")):
        try:
            parser = CifParser(StringIO(text), occupancy_tolerance=tol)
            structs = parser.parse_structures(primitive=False)
            if not structs:
                raise ValueError("no structures parsed from CIF")
            return structs[0], tol, note
        except Exception as exc:                    # noqa: BLE001
            last_err = exc
            if not retry_overoccupancy:
                break
    raise ValueError(f"unparseable CIF: {type(last_err).__name__}: {last_err}")


def analyse_structure(struct) -> Dict[str, Any]:
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    out: Dict[str, Any] = {
        "is_ordered": bool(struct.is_ordered),
        "nsites": len(struct),
        "formula": struct.composition.reduced_formula,
        "vol_per_atom": round(struct.volume / len(struct), 5),
        "lattice": {
            "a": round(struct.lattice.a, 5),
            "b": round(struct.lattice.b, 5),
            "c": round(struct.lattice.c, 5),
            "alpha": round(struct.lattice.alpha, 5),
            "beta": round(struct.lattice.beta, 5),
            "gamma": round(struct.lattice.gamma, 5),
        },
        "sg_number": None,
        "sg_symbol": None,
        "aflow_prototype": None,
    }
    try:
        sga = SpacegroupAnalyzer(struct, symprec=0.01)
        out["sg_number"] = sga.get_space_group_number()
        out["sg_symbol"] = sga.get_space_group_symbol()
    except Exception as exc:                       # noqa: BLE001
        out["sg_error"] = f"{type(exc).__name__}: {exc}"[:200]
    try:
        if len(struct) <= 60:
            from pymatgen.analysis.prototypes import AflowPrototypeMatcher
            out["aflow_prototype"] = AflowPrototypeMatcher().get_prototype(struct)
        else:
            # AflowPrototypeMatcher is very slow on large supercells; the space
            # group already identifies the structure type well enough.
            out["aflow_prototype"] = None
            out["aflow_note"] = f"skipped: {len(struct)}-site cell"
    except Exception as exc:                       # noqa: BLE001
        out["aflow_error"] = f"{type(exc).__name__}: {exc}"[:200]
    return out


def strip_oxidation(struct):
    """Return a plain-element copy (COD CIFs sometimes carry oxidation states,
    which make StructureMatcher comparisons asymmetric)."""
    try:
        plain = struct.copy()
        if hasattr(plain, "remove_oxidation_states"):
            plain.remove_oxidation_states()
        else:                                       # older pymatgen API
            plain.remove_oxidation_state_by_element(
                [el.symbol for el in plain.composition.elements])
        return plain
    except Exception:                               # noqa: BLE001
        return struct


def has_oxidation_states(struct) -> bool:
    return any(getattr(sp, "oxi_state", None) is not None
               for site in struct for sp in site.species.keys())


def cluster_polymorphs(members: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cluster into polymorph groups (scalable version).

    MP returns many supercells of the same phase (ZnS: 146 entries, up to 128
    atoms). Comparing every pair with StructureMatcher is quadratic and very
    slow on large cells, so:
      * ordered structures are reduced to their primitive cell before matching
        (a polymorph is defined by its primitive structure),
      * obviously identical entries (same space group, volume/atom within 0.5 %)
        are attached to the group already holding that fingerprint,
      * the matcher is only tried against groups with the same reduced formula
        and a volume/atom within 20 %.
    Disordered COD structures cannot be compared structurally; they join a
    group with the same space-group number and volume/atom within 5 %
    (documented approximation — disorder patterns are not compared).
    """
    from pymatgen.analysis.structure_matcher import StructureMatcher
    matcher = StructureMatcher(**STRICT)
    groups: List[Dict[str, Any]] = []
    fingerprint: Dict[Tuple, Dict[str, Any]] = {}

    for m in members:
        st = strip_oxidation(m["structure"])
        if st.is_ordered:
            try:
                prim = st.get_primitive_structure()
            except Exception:                        # noqa: BLE001
                prim = st
            formula = prim.composition.reduced_formula
            vpa = prim.volume / len(prim)
            fp = (formula, m.get("sg_number"), round(vpa, 2))
            if fp in fingerprint:
                fingerprint[fp]["members"].append(m)
                continue
            placed = False
            target = None
            for g in groups:
                g_vol = g.get("_vpa")
                if (g["_ordered"] and g.get("_formula") == formula
                        and g_vol and abs(vpa - g_vol) / min(vpa, g_vol) <= 0.20
                        and matcher.fit(g["_rep"], prim)):
                    g["members"].append(m)
                    placed = True
                    target = g
                    break
            if not placed:
                target = {"_ordered": True, "_rep": prim, "_formula": formula,
                          "_vpa": vpa, "_sg": m.get("sg_number"),
                          "_vol": m.get("vol_per_atom"), "members": [m]}
                groups.append(target)
            fingerprint[fp] = target
        else:
            placed = False
            for g in groups:
                g_vol, m_vol = g.get("_vol"), m.get("vol_per_atom")
                if (m.get("sg_number") is not None
                        and m.get("sg_number") == g.get("_sg")
                        and g_vol and m_vol
                        and abs(m_vol - g_vol) / min(g_vol, m_vol) <= 0.05):
                    g["members"].append(m)
                    placed = True
                    break
            if not placed:
                groups.append({
                    "_ordered": False, "_rep": None,
                    "_formula": strip_oxidation(st).composition.reduced_formula,
                    "_vpa": None, "_sg": m.get("sg_number"),
                    "_vol": m.get("vol_per_atom"), "members": [m],
                })
    return groups


def label_groups(groups: List[Dict[str, Any]], target_sg: Optional[int],
                 target_fracs: Optional[Dict[str, float]] = None
                 ) -> List[Dict[str, Any]]:
    labelled: List[Dict[str, Any]] = []
    for idx, g in enumerate(groups):
        ms = g["members"]
        sg_numbers = [m.get("sg_number") for m in ms if m.get("sg_number")]
        sg_number = max(set(sg_numbers), key=sg_numbers.count) if sg_numbers else None
        ehulls = [m["energy_above_hull"] for m in ms
                  if m.get("energy_above_hull") is not None]
        best_r = [m["Robs"] for m in ms if m.get("Robs") is not None] + \
                 [m["Rall"] for m in ms if m.get("Rall") is not None]
        devs = [m["max_frac_deviation"] for m in ms
                if m.get("max_frac_deviation") is not None]
        sample = next((m.get("aflow_prototype") for m in ms
                       if m.get("aflow_prototype")), None)
        has_experimental = any(
            (m["source"] == "COD") or (m["source"] == "MP" and not m.get("theoretical"))
            for m in ms)
        labelled.append({
            "label": f"G{idx + 1}",
            "sg_number": sg_number,
            "sg_symbol": next((m.get("sg_symbol") for m in ms if m.get("sg_symbol")), None),
            "aflow_prototype": sample,
            "vol_per_atom": round(sum(m.get("vol_per_atom") or 0 for m in ms) / len(ms), 5),
            "min_ehull": min(ehulls) if ehulls else None,
            "has_experimental": bool(has_experimental),
            "best_r_factor": min(best_r) if best_r else None,
            "min_frac_deviation": min(devs) if devs else None,
            "n_members": len(ms),
            "members": [{
                "source": m["source"], "id": m["id"],
                "is_ordered": m.get("is_ordered"),
                "sg_number": m.get("sg_number"),
                "energy_above_hull": m.get("energy_above_hull"),
                "theoretical": m.get("theoretical"),
                "Robs": m.get("Robs"), "Rall": m.get("Rall"),
                "year": m.get("year"),
                "max_frac_deviation": m.get("max_frac_deviation"),
            } for m in ms],
            "is_target": False,
            "is_target_reason": None,
        })

    # target rule (brief C.4.3; composition closeness breaks ties when no MP
    # entry exists, because a different stoichiometry is a weaker reference)
    close = [g for g in labelled
             if g["min_frac_deviation"] is not None and g["min_frac_deviation"] <= 0.02]
    target = None
    reason = None
    if target_sg is not None:
        hits = [g for g in labelled if g["sg_number"] == target_sg]
        if hits:
            target = sorted(hits, key=lambda g: (
                g["min_ehull"] if g["min_ehull"] is not None else 9.99))[0]
            reason = f"target_sg={target_sg}"
    if target is None:
        with_mp = [g for g in labelled if g["min_ehull"] is not None]
        pool = ([g for g in with_mp if g["has_experimental"]]
                or with_mp)
        if pool:
            pref = [g for g in pool if g in close] or pool
            target = sorted(pref, key=lambda g: g["min_ehull"])[0]
            reason = ("lowest E_hull among composition-matching experimental "
                      "MP groups" if pref is not pool else
                      "lowest E_hull among MP groups (no composition match)")
        elif labelled:
            pref = close or labelled
            target = sorted(pref, key=lambda g: (
                g["best_r_factor"] if g["best_r_factor"] is not None else 9.99))[0]
            reason = ("best R-factor among composition-matching experimental "
                      "groups (no MP entries)" if pref is close else
                      "best R-factor among experimental groups (no MP entries)")
    if target is not None:
        target["is_target"] = True
        target["is_target_reason"] = reason
    return labelled


# --------------------------------------------------------------------------
# per-case pipeline
# --------------------------------------------------------------------------
def mp_case_refs(mpf: MPFetcher, case_id: str, formula: str,
                 target_sg: Optional[int], out_dir: Path,
                 role: str, force: bool) -> Dict[str, Any]:
    """Fetch MP for one formula and write cif/ + meta.json under out_dir."""
    data = mpf.fetch(formula, force=force)
    entries = data["entries"]
    primary, reason = mp_select_primary(entries, target_sg)
    ref_set = [e for e in entries
               if e.get("energy_above_hull") is not None
               and e["energy_above_hull"] <= E_HULL_MAX]

    cif_dir = out_dir / "cif"
    cif_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for e in ref_set:
        path = cif_dir / f"{e['material_id']}.cif"
        if not path.exists():
            path.write_text(e["structure_cif"], encoding="utf-8")
        written.append(e["material_id"])
    if primary and primary["material_id"] not in written:
        path = cif_dir / f"{primary['material_id']}.cif"
        path.write_text(primary["structure_cif"], encoding="utf-8")
        written.append(primary["material_id"])

    meta = {
        "role": role,
        "formula": formula,
        "target_sg_hint": target_sg,
        "query": data["query"],
        "fetched_at": data["fetched_at"],
        "from_cache": data.get("from_cache"),
        "n_entries": len(entries),
        "n_reference_set": len(ref_set),
        "e_hull_max": E_HULL_MAX,
        "primary": None if primary is None else {
            "material_id": primary["material_id"],
            "formula_pretty": primary["formula_pretty"],
            "sg_number": (primary.get("symmetry") or {}).get("number"),
            "sg_symbol": (primary.get("symmetry") or {}).get("symbol"),
            "energy_above_hull": primary["energy_above_hull"],
            "theoretical": primary["theoretical"],
            "nsites": primary["nsites"],
            "selection_reason": reason,
            "calc_type": primary["calc_type"],
            "calc_type_note": primary["calc_type_note"],
            "database_IDs": primary["database_IDs"],
        },
        "status": "ok" if primary is not None else "no_mp_reference",
        "reference_set": [{
            "material_id": e["material_id"],
            "formula_pretty": e["formula_pretty"],
            "sg_number": (e.get("symmetry") or {}).get("number"),
            "sg_symbol": (e.get("symmetry") or {}).get("symbol"),
            "energy_above_hull": e["energy_above_hull"],
            "theoretical": e["theoretical"],
            "nsites": e["nsites"],
        } for e in sorted(ref_set, key=lambda e: e["energy_above_hull"])],
        "cif_files": sorted(set(written)),
    }
    write_json(out_dir / "meta.json", meta)
    return {"meta": meta, "entries": entries, "reference_set": ref_set,
            "primary": primary}


def cod_case_refs(codf: CODFetcher, case_id: str, formula: str,
                  out_dir: Path, role: str, max_keep: int,
                  force: bool) -> Dict[str, Any]:
    queries = []
    rows: List[Dict[str, Any]] = []
    for q_formula in cod_formula_candidates(formula):
        key = f"{role}_{q_formula}"
        search = codf.search({"formula": q_formula, "format": "json"}, key, force=force)
        queries.append({"kind": "formula", "params": search["params"],
                        "n_rows": search["n_rows"],
                        "from_cache": search.get("from_cache")})
        if search["n_rows"]:
            rows = search["rows"]
            break
    if not rows:
        el_params = cod_element_params(formula)
        if el_params:
            key = f"{role}_els_{'_'.join(sorted(el_params.values()))}"
            search = codf.search({**el_params, "format": "json"}, key, force=force)
            queries.append({"kind": "element_set", "params": search["params"],
                            "n_rows": search["n_rows"],
                            "from_cache": search.get("from_cache")})
            rows = search["rows"]

    kept, excluded = cod_filter_and_rank(rows, formula, role)

    cif_dir = out_dir / "cif"
    cif_dir.mkdir(parents=True, exist_ok=True)
    entries: List[Dict[str, Any]] = []
    downloaded = 0
    for cand in kept:
        if len(entries) >= max_keep or downloaded >= max_keep + 3:
            break
        cod_id = cand["cod_id"]
        downloaded += 1
        try:
            text = codf.download_cif(cod_id, force=force)
            struct, tol_used, tol_note = structure_from_cif_text(text)
            info = analyse_structure(struct)
            (cif_dir / f"COD-{cod_id}.cif").write_text(text, encoding="utf-8")
            entry = {**{k: v for k, v in cand.items() if not k.startswith("_")},
                     **info,
                     "cif_file": f"cif/COD-{cod_id}.cif",
                     "occupancy_tolerance": tol_used,
                     "parse_note": tol_note,
                     "parse_ok": True}
            entries.append(entry)
        except Exception as exc:                    # noqa: BLE001
            codf.retry_log.add(service="cod", cod_id=cod_id,
                               error=f"parse/download: {type(exc).__name__}: {exc}"[:300])
            entries.append({**{k: v for k, v in cand.items() if not k.startswith("_")},
                            "cif_file": None, "parse_ok": False,
                            "parse_error": f"{type(exc).__name__}: {exc}"[:300]})

    meta = {
        "role": role,
        "formula": formula,
        "queries": queries,
        "filters": {
            "temperature_K": list(COD_TEMP_RANGE),
            "pressure": "ambient only (<= 1 MPa) when a unit-bearing value exists",
            "excluded_error_entries": "server-side default of COD (error entries "
                                      "are not returned unless include_errors is set)",
            "occupancy_tolerance": "pymatgen 2025.10.7 default 1.0; retried at 2.0 "
                                   "only when the default rejects a stacked-"
                                   "occupancy solid-solution CIF (recorded per entry)",
            "ranking": "Robs (else Rall) ascending, then year descending",
            "max_kept": max_keep,
        },
        "n_rows_raw": len(rows),
        "n_after_filters": len(kept),
        "n_downloaded": downloaded,
        "n_kept": sum(1 for e in entries if e.get("parse_ok")),
        "status": "ok" if any(e.get("parse_ok") for e in entries) else "no_cod_reference",
        "entries": entries,
        "excluded_sample": excluded[:40],
        "n_excluded": len(excluded),
    }
    write_json(out_dir / "meta.json", meta)
    return {"meta": meta, "entries": [e for e in entries if e.get("parse_ok")],
            "cif_dir": cif_dir}


def build_polymorphs(mp_res: Dict[str, Any], cod_res: Optional[Dict[str, Any]],
                     case_id: str, formula: str, target_sg: Optional[int],
                     extra_notes: List[str]) -> Dict[str, Any]:
    import warnings
    members: List[Dict[str, Any]] = []
    n_oxidised = 0
    ref_sorted = sorted(mp_res["reference_set"],
                        key=lambda e: (e.get("energy_above_hull")
                                       if e.get("energy_above_hull") is not None
                                       else 9.99))
    if len(ref_sorted) > 150:
        extra_notes.append(
            f"MP reference set truncated from {len(ref_sorted)} to 150 entries "
            f"(lowest E_hull first) to keep polymorph clustering tractable")
        ref_sorted = ref_sorted[:150]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for e in ref_sorted:
            try:
                st, _tol, _note = structure_from_cif_text(e["structure_cif"])
            except Exception as exc:                # noqa: BLE001
                extra_notes.append(f"MP {e['material_id']} unparseable: {exc}")
                continue
            if has_oxidation_states(st):
                n_oxidised += 1
            plain = strip_oxidation(st)
            info = analyse_structure(plain)
            members.append({
                "source": "MP", "id": e["material_id"], "structure": plain,
                "energy_above_hull": e["energy_above_hull"],
                "theoretical": e["theoretical"],
                "max_frac_deviation": composition_deviation(
                    e.get("formula_pretty"), composition_fractions(formula)),
                **{k: info.get(k) for k in ("is_ordered", "sg_number", "sg_symbol",
                                            "vol_per_atom", "aflow_prototype")},
                "Robs": None, "Rall": None, "year": None,
            })
        if cod_res is not None:
            for e in cod_res["entries"]:
                path = Path(cod_res["cif_dir"]).parent / e["cif_file"]
                try:
                    st, _tol, _note = structure_from_cif_text(
                        path.read_text(encoding="utf-8"))
                except Exception as exc:            # noqa: BLE001
                    extra_notes.append(f"COD {e['cod_id']} unparseable: {exc}")
                    continue
                if has_oxidation_states(st):
                    n_oxidised += 1
                plain = strip_oxidation(st)
                info = analyse_structure(plain)
                members.append({
                    "source": "COD", "id": f"COD-{e['cod_id']}", "structure": plain,
                    "energy_above_hull": None, "theoretical": False,
                    "max_frac_deviation": e.get("max_frac_deviation"),
                    **{k: info.get(k) for k in ("is_ordered", "sg_number", "sg_symbol",
                                                "vol_per_atom", "aflow_prototype")},
                    "Robs": e.get("Robs"), "Rall": e.get("Rall"),
                    "year": e.get("year"),
                })

    if n_oxidised:
        extra_notes.append(
            f"{n_oxidised} structure(s) carried oxidation-state decorations; "
            f"comparisons use plain elements")
    groups = label_groups(cluster_polymorphs(members), target_sg,
                          composition_fractions(formula))
    return {
        "case_id": case_id,
        "formula": formula,
        "target_sg_hint": target_sg,
        "n_mp_members": sum(1 for m in members if m["source"] == "MP"),
        "n_cod_members": sum(1 for m in members if m["source"] == "COD"),
        "n_groups": len(groups),
        "groups": groups,
        "target_group": next((g["label"] for g in groups if g["is_target"]), None),
        "clustering": {
            "matcher": STRICT,
            "ordered": "StructureMatcher(**STRICT) on primitive, plain-element "
                       "cells; identical fingerprints (same space group and "
                       "volume/atom within 0.5 %) merged first",
            "disordered": "grouped by space-group number and volume/atom within 5 % "
                          "(disorder patterns are not compared)",
            "aflow_prototype": "skipped for cells larger than 60 sites",
        },
        "notes": extra_notes,
    }


def case_done(case_dir_mp: Path, case_dir_cod: Path, require_cod: bool) -> bool:
    if not (case_dir_mp / "meta.json").exists():
        return False
    if not (case_dir_mp / "reference_polymorphs.json").exists():
        return False
    if require_cod and not (case_dir_cod / "meta.json").exists():
        return False
    return True


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cases", default="", help="comma-separated case ids (U01,D03)")
    ap.add_argument("--all", action="store_true",
                    help="process every case (the default; accepted for the "
                         "brief's command form)")
    ap.add_argument("--families", default="", help="comma-separated families (F1,F7,D)")
    ap.add_argument("--limit", type=int, default=0, help="max cases to process")
    ap.add_argument("--resume", action="store_true",
                    help="skip cases whose outputs already exist")
    ap.add_argument("--force", action="store_true",
                    help="ignore both case outputs and query caches")
    ap.add_argument("--no-mp", action="store_true")
    ap.add_argument("--no-cod", action="store_true")
    ap.add_argument("--max-cod-per-case", type=int, default=COD_MAX_PER_CASE)
    ap.add_argument("--log-level", default="INFO")
    args = ap.parse_args(argv)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    import warnings
    warnings.filterwarnings("ignore")
    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(LOG_DIR / f"01_fetch_references_"
                                f"{datetime.now():%Y%m%d_%H%M%S}.log",
                                encoding="utf-8"),
        ],
    )
    load_env()

    # --- load case tables ---------------------------------------------------
    with (OUT / "config" / "cases_undoped_40.csv").open(encoding="utf-8") as fh:
        undoped = list(csv.DictReader(fh))
    with (OUT / "config" / "cases_doped_12.csv").open(encoding="utf-8") as fh:
        doped = list(csv.DictReader(fh))

    want_cases = {c.strip() for c in args.cases.split(",") if c.strip()}
    want_fams = {f.strip() for f in args.families.split(",") if f.strip()}

    plan: List[Dict[str, Any]] = []
    for row in undoped:
        if want_cases and row["case_id"] not in want_cases:
            continue
        if want_fams and row["family"] not in want_fams:
            continue
        plan.append({"kind": "undoped", **row})
    for row in doped:
        if want_cases and row["case_id"] not in want_cases:
            continue
        if want_fams and "D" not in want_fams:
            continue
        plan.append({"kind": "doped", "family": "D", **row})
    if args.limit:
        plan = plan[:args.limit]
    if not plan:
        log.error("no cases selected")
        return 2

    retry_log = RetryLog(LOG_DIR / "retries.jsonl")
    mpf = None if args.no_mp else MPFetcher(MP_DIR / "_cache", retry_log)
    codf = None if args.no_cod else CODFetcher(COD_DIR / "_cache", retry_log)

    log.info("fetching references for %d case(s): %s", len(plan),
             ", ".join(p["case_id"] for p in plan))

    summary: List[Dict[str, Any]] = []
    infra_failures = 0
    try:
        for i, case in enumerate(plan, 1):
            cid = case["case_id"]
            case_mp = MP_DIR / cid
            case_cod = COD_DIR / cid
            if args.resume and case_done(case_mp, case_cod, codf is not None):
                log.info("[%d/%d] %s: already done (--resume)", i, len(plan), cid)
                summary.append({"case_id": cid, "status": "skipped(resume)"})
                continue

            t0 = time.perf_counter()
            notes: List[str] = []
            try:
                if case["kind"] == "undoped":
                    formula = case["formula"]
                    target_sg = int(case["target_sg_hint"]) if case["target_sg_hint"] else None
                    mp_res = cod_res = None
                    if mpf is not None:
                        mp_res = mp_case_refs(mpf, cid, formula, target_sg,
                                              case_mp, "primary", args.force)
                    if codf is not None:
                        cod_res = cod_case_refs(codf, cid, formula, case_cod,
                                                "primary", args.max_cod_per_case,
                                                args.force)
                    if mp_res is not None:
                        poly = build_polymorphs(mp_res, cod_res, cid, formula,
                                                target_sg, notes)
                        write_json(case_mp / "reference_polymorphs.json", poly)
                    row = {
                        "case_id": cid, "kind": "undoped", "formula": formula,
                        "mp_status": (mp_res["meta"]["status"] if mp_res else "skipped"),
                        "mp_primary": (mp_res["meta"]["primary"] or {}).get("material_id") if mp_res else None,
                        "mp_n_ref": (mp_res["meta"]["n_reference_set"] if mp_res else None),
                        "cod_status": (cod_res["meta"]["status"] if cod_res else "skipped"),
                        "cod_n_kept": (cod_res["meta"]["n_kept"] if cod_res else None),
                        "n_polymorph_groups": (poly["n_groups"] if mp_res else None),
                    }
                else:
                    formula = case["request_formula"]
                    parent = case["parent_formula"]
                    mp_res = cod_res = None
                    if mpf is not None:
                        mp_res = mp_case_refs(mpf, cid, formula, None,
                                              case_mp, "doped_request", args.force)
                        p_mp = mp_case_refs(mpf, cid, parent, None,
                                            case_mp / "parent", "doped_parent",
                                            args.force)
                        ends = [x.strip() for x in case["vegard_end_members"].split("|") if x.strip()]
                        for end in ends:
                            mp_case_refs(mpf, cid, end, None,
                                         case_mp / "vegard" / slug(end),
                                         "vegard_end", args.force)
                        notes.append(f"parent_mp_status={p_mp['meta']['status']}")
                        notes.append(f"vegard_ends={ends or 'not applicable'}")
                    if codf is not None:
                        cod_res = cod_case_refs(codf, cid, formula, case_cod,
                                                "doped_request", args.max_cod_per_case,
                                                args.force)
                        if cod_res["meta"]["status"] == "no_cod_reference":
                            p_cod = cod_case_refs(codf, cid, parent,
                                                  case_cod / "parent", "doped_parent",
                                                  args.max_cod_per_case, args.force)
                            notes.append(f"cod_parent_fallback={p_cod['meta']['status']}")
                    if mp_res is not None:
                        poly = build_polymorphs(mp_res, cod_res, cid, formula,
                                                None, notes)
                        poly["doped_note"] = (
                            "doped formula: MP/COD references are the doped "
                            "composition if present; parent references are stored "
                            "under parent/ for Vegard and contextual comparison")
                        write_json(case_mp / "reference_polymorphs.json", poly)
                    row = {
                        "case_id": cid, "kind": "doped", "formula": formula,
                        "parent": parent,
                        "mp_status": (mp_res["meta"]["status"] if mp_res else "skipped"),
                        "mp_primary": None,
                        "cod_status": (cod_res["meta"]["status"] if cod_res else "skipped"),
                        "cod_n_kept": (cod_res["meta"]["n_kept"] if cod_res else None),
                        "n_polymorph_groups": (poly["n_groups"] if mp_res else None),
                    }
                row["wall_s"] = round(time.perf_counter() - t0, 1)
                row["notes"] = notes
                summary.append(row)
                log.info("[%d/%d] %s %s: MP=%s COD=%s (%.1fs)",
                         i, len(plan), cid, formula, row["mp_status"],
                         row["cod_status"], row["wall_s"])
            except (RuntimeError, SystemExit) as exc:
                infra_failures += 1
                log.error("[%d/%d] %s infrastructure failure: %s", i, len(plan),
                          cid, exc)
                summary.append({"case_id": cid, "status": "infra_failure",
                                "error": str(exc)[:400]})
    finally:
        if mpf is not None:
            mpf.close()
        write_json(LOG_DIR / "01_fetch_summary.json", {
            "date": datetime.now().isoformat(timespec="seconds"),
            "n_cases": len(plan),
            "infra_failures": infra_failures,
            "cases": summary,
        })

    ok = sum(1 for r in summary if r.get("mp_status") in ("ok", "no_mp_reference")
             or r.get("status") == "skipped(resume)")
    log.info("done: %d/%d cases processed, %d infrastructure failure(s)",
             ok, len(plan), infra_failures)
    return 1 if infra_failures else 0


if __name__ == "__main__":
    sys.exit(main())
