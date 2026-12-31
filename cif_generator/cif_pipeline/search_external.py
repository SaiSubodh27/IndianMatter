"""
Stage 1: search external open-source databases.

Applies the SAME normalization/matching rules as Stage 2 (internal DB), via
matching.py, so "does this compound already exist" means the same thing in
both places. Returns ALL matches (not just the first hit) so polymorphs can
be disambiguated rather than silently collapsed.

Each individual database query is wrapped in a try/except so that one
failing source (network error, API outage, bad data) never crashes the
pipeline — it just logs the error and returns no results from that source,
while the other sources continue normally.
"""

from __future__ import annotations
import csv
import io
import os
import sys
import time
import socket
import logging
import threading
import concurrent.futures
from pathlib import Path
from typing import List, Optional, Tuple

import requests
from pymatgen.core import Structure as PmgStructure, Composition

from .models import SearchMatch, DopingSpec
from .matching import normalize_formula_for_search, doped_formulas_match, disambiguate_polymorphs
from .user_interaction import AskUserFn

log = logging.getLogger("cif_pipeline.search_external")

# ---------------------------------------------------------------------------
# NETWORK SAFETY
#
# Every external source can, in principle, block forever. The explicit
# `requests.get(..., timeout=...)` calls are bounded, but the Materials Project
# client (mp_api) is a library that manages its own httpx session and exposes no
# timeout argument, so a wedged TCP connection or a slow server will hang the
# caller indefinitely. That is not hypothetical: a full audit run once stalled
# for thousands of CPU-seconds inside exactly this call.
#
# Two independent guards:
#   1. A socket-level default timeout, applied once at import. Every socket
#      operation — including httpx's — inherits it, so a stalled connection
#      raises socket.timeout instead of blocking.
#   2. A thread deadline around the library call that cannot be interrupted.
#      Python cannot kill a running thread, so on timeout the worker is
#      abandoned (it leaks, but it can no longer stall the pipeline) and the
#      search reports "no results from this source", which is the correct
#      outcome for a source that did not answer in time.
# ---------------------------------------------------------------------------

# Socket-level timeout, in seconds, applied to all outbound connections.
SOCKET_TIMEOUT_SECONDS = 20

# Wall-clock budget for a single Materials Project query.
MP_QUERY_TIMEOUT_SECONDS = 90

try:
    # Only lower an existing default; never extend a stricter user setting.
    if getattr(socket.getdefaulttimeout(), "__class__", None) is type(None) or \
       (socket.getdefaulttimeout() or 0) > SOCKET_TIMEOUT_SECONDS:
        socket.setdefaulttimeout(SOCKET_TIMEOUT_SECONDS)
except Exception:      # pragma: no cover - platform dependent
    pass


from contextvars import ContextVar
from time import perf_counter

_search_status = ContextVar("search_status", default=None)


def _mark(status):
    outcome = _search_status.get()
    if outcome is not None:
        outcome["status"] = status


def query_provider(name, fn, *args):
    """Keep each provider's outcome request-local even during concurrent jobs."""
    outcome = {"provider": name, "status": "NO_MATCH"}
    token = _search_status.set(outcome)
    start = perf_counter()
    try:
        matches = fn(*args)
        if matches:
            outcome["status"] = "FOUND"
    except Exception as exc:
        matches = []
        outcome["status"] = "UNAVAILABLE"
        outcome["error"] = type(exc).__name__
    finally:
        _search_status.reset(token)
    outcome.update(count=len(matches), ms=round((perf_counter() - start) * 1000, 2))
    return matches, outcome


def group_records(records):
    """Merge equivalent cells while retaining every database identity."""
    from pymatgen.analysis.structure_matcher import StructureMatcher
    matcher = StructureMatcher(ltol=0.01, stol=0.03, angle_tol=0.5, scale=False)
    groups = []
    for record in records:
        for primary in groups:
            if primary.structure.composition.fractional_composition != record.structure.composition.fractional_composition:
                continue
            if any(k in st.site_properties for st in (primary.structure, record.structure)
                   for k in ("magmom", "spin")):
                continue
            if any((primary.extra or {}).get(k) != (record.extra or {}).get(k)
                   for k in ("pressure", "temperature", "magnetic_order")):
                continue
            try:
                if matcher.fit(primary.structure, record.structure):
                    primary.extra = dict(primary.extra or {})
                    primary.extra.setdefault("equivalent_records", []).append(
                        {"source": record.source, "id": record.record_id, "url": record.source_url,
                         "theoretical": record.is_theoretical, "formula": record.formula})
                    break
            except Exception:
                continue
        else:
            groups.append(record)
    return groups


def _run_with_deadline(func, timeout: float, label: str, default):
    """Run `func` with a wall-clock deadline; return `default` if it overruns.

    Used only for third-party library calls that accept no timeout.

    A plain **daemon** thread is used deliberately. ThreadPoolExecutor threads
    are non-daemon, and Python's atexit handling joins them, so abandoning a
    pool worker would still block interpreter shutdown — which would move the
    stall from "during the run" to "after the run", the same bug in a worse
    place. A daemon thread is killed when the process exits.

    The thread cannot be cancelled once started; on overrun it is abandoned and
    the caller continues. A leaked daemon thread is a far smaller problem than a
    stalled pipeline.
    """
    box = {}

    def _runner():
        try:
            box["value"] = func()
        except BaseException as err:      # noqa: BLE001 - must not escape the thread
            box["error"] = err

    worker = threading.Thread(target=_runner, name=f"{label}-deadline", daemon=True)
    worker.start()
    worker.join(timeout)

    if worker.is_alive():
        log.warning(f"[{label}] exceeded {timeout:.0f}s budget — treating as no results")
        _mark("UNAVAILABLE")
        return default
    if "error" in box:
        log.error(f"[{label}] failed: {box['error']}")
        _mark("UNAVAILABLE")
        return default
    return box.get("value", default)

# ---------------------------------------------------------------------------
# JARVIS dataset cache — loaded once on first use, then reused across calls.
# The raw dataset is ~1.5 GB on first download; jarvis-tools caches it locally
# after that, but iterating the full list per query is still O(N), so we build
# a formula→entries index on first load.
# ---------------------------------------------------------------------------
_JARVIS_INDEX: Optional[dict] = None  # formula -> list[dict]


def _get_jarvis_index() -> dict:
    """Lazily load and index the JARVIS DFT-3D dataset.

    First-time use downloads ~1.5 GB from figshare. If the download fails
    (network timeout, corrupted file), we set the index to empty and log a
    clear message — the pipeline continues without JARVIS results rather
    than blocking.
    """
    global _JARVIS_INDEX
    if _JARVIS_INDEX is not None:
        return _JARVIS_INDEX

    try:
        from jarvis.db.figshare import data as jarvis_data
        log.info("[JARVIS] Loading DFT-3D dataset (first time downloads ~1.5 GB from figshare)...")
        dft_3d = jarvis_data("dft_3d")
        if not dft_3d:
            log.warning("[JARVIS] Dataset loaded but empty — check your jarvis-tools installation")
            _JARVIS_INDEX = {}
            return _JARVIS_INDEX
        _JARVIS_INDEX = {}
        for entry in dft_3d:
            formula = entry.get("formula", "")
            _JARVIS_INDEX.setdefault(formula, []).append(entry)
        log.info(f"[JARVIS] Indexed {len(dft_3d)} entries across {len(_JARVIS_INDEX)} unique formulas")
    except Exception as e:
        log.warning(
            f"[JARVIS] Could not load DFT-3D dataset: {e}. "
            f"This usually means the ~1.5 GB download from figshare failed "
            f"(network timeout or corrupted file). JARVIS searches will be "
            f"skipped. To retry, restart the pipeline — the download will be "
            f"attempted again automatically."
        )
        _JARVIS_INDEX = {}

    return _JARVIS_INDEX


# ---------------------------------------------------------------------------
# Individual database query implementations
# ---------------------------------------------------------------------------

def _query_materials_project(formula: str, api_key: str) -> List[SearchMatch]:
    """Query the Materials Project via mp-api.

    Requires a valid API key from https://materialsproject.org.
    Supports either chemical formula or direct mp-id (e.g. mp-1234).

    The whole mp-api interaction runs inside a wall-clock deadline, because the
    client exposes no timeout argument and can otherwise block indefinitely.
    """
    if not api_key:
        _mark("ACCESS_RESTRICTED")
        log.info("[MP] skipping — no API key provided")
        return []

    stripped = formula.strip()

    def _do_query() -> List[SearchMatch]:
        """Perform the actual network round-trip. Runs in the guarded thread."""
        from mp_api.client import MPRester

        matches: List[SearchMatch] = []
        with MPRester(api_key) as mpr:
            summary_api = getattr(getattr(mpr, "materials", None), "summary",
                                  getattr(mpr, "summary", None))
            fields = ["material_id", "structure", "symmetry", "formula_pretty",
                      "formation_energy_per_atom", "energy_above_hull"]
            if stripped.lower().startswith("mp-") or stripped.lower().startswith("mvc-"):
                docs = summary_api.search(material_ids=[stripped], fields=fields)
            else:
                docs = summary_api.search(formula=stripped, fields=fields)

            for doc in docs:
                sg = None
                if getattr(doc, "symmetry", None):
                    symmetry = doc.symmetry
                    sg = symmetry.symbol if hasattr(symmetry, "symbol") else str(symmetry)

                formula_pretty = getattr(doc, "formula_pretty", None) or formula

                extra = {}
                if getattr(doc, "formation_energy_per_atom", None) is not None:
                    extra["formation_energy_per_atom"] = doc.formation_energy_per_atom
                if getattr(doc, "energy_above_hull", None) is not None:
                    extra["energy_above_hull"] = doc.energy_above_hull

                matches.append(SearchMatch(
                    source="MP",
                    record_id=str(doc.material_id),
                    structure=doc.structure,
                    space_group=sg,
                    formula=formula_pretty,
                    source_url=f"https://materialsproject.org/materials/{doc.material_id}",
                    extra=extra,
                ))
            log.info(f"[MP] found {len(matches)} result(s) for '{stripped}'")
        return matches

    results = _run_with_deadline(
        _do_query, MP_QUERY_TIMEOUT_SECONDS, "MP", default=[])
    return results or []


def _query_oqmd(formula: str) -> List[SearchMatch]:
    """Query OQMD via its public REST API.
    No authentication needed.
    Endpoint: http://oqmd.org/oqmdapi/formationenergy
    """
    try:
        try:
            # OQMD API: ',' means AND (must contain all), '-' means OR (per official OQMD docs).
            comp = Composition(formula)
            elements = sorted(str(el) for el in comp.elements)
            element_filter = f"element_set={','.join(elements)}"
        except Exception:
            elements = []
            element_filter = f"composition={formula}"

        completed = False
        entries = []
        for attempt in range(2):
            try:
                resp = requests.get(
                    "http://oqmd.org/oqmdapi/formationenergy",
                    params={"filter": element_filter, "fields": "name,entry_id,spacegroup,unit_cell,sites,formationenergy"},
                    timeout=8,
                )
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                        entries = data["data"]
                        completed = True
                        break
                    except Exception:
                        pass
            except Exception:
                if attempt == 0:
                    time.sleep(0.5)

        if not completed:
            _mark("UNAVAILABLE")
        if not entries:
            log.info(f"[OQMD] no results for '{formula}'")
            return []

        matches = []
        for entry in entries:
            # OQMD filter is "must contain", not "exact": verify client-side exact element set
            if elements:
                try:
                    entry_name = entry.get("name", "")
                    if entry_name and {str(el) for el in Composition(entry_name).elements} != set(elements):
                        continue
                except Exception:
                    continue

            entry_id = entry.get("entry_id", "")
            sg = entry.get("spacegroup", None)

            # OQMD provides unit_cell and sites; try to reconstruct a Structure
            unit_cell = entry.get("unit_cell")
            sites = entry.get("sites")
            if unit_cell and sites:
                try:
                    # Parse OQMD site format: each site is "Element @ x,y,z"
                    species_list = []
                    coords_list = []
                    for site_str in sites:
                        parts = site_str.split("@")
                        sp = parts[0].strip()
                        coords = [float(c.strip()) for c in parts[1].strip().split(",")]
                        species_list.append(sp)
                        coords_list.append(coords)
                    struct = PmgStructure(
                        lattice=unit_cell,
                        species=species_list,
                        coords=coords_list,
                        coords_are_cartesian=True,
                    )
                except Exception as parse_err:
                    log.debug(f"[OQMD] could not parse structure for entry {entry_id}: {parse_err}")
                    continue
            else:
                continue  # can't build a structure without cell/sites

            extra = {}
            fe = entry.get("formationenergy")
            if fe is not None:
                extra["formation_energy"] = fe

            matches.append(SearchMatch(
                source="OQMD",
                record_id=str(entry_id),
                structure=struct,
                space_group=str(sg) if sg else None,
                formula=entry.get("name", formula),
                source_url=f"http://oqmd.org/materials/entry/{entry_id}",
                extra=extra,
            ))

        log.info(f"[OQMD] found {len(matches)} result(s) for '{formula}'")
        return matches

    except Exception as e:
        _mark("ACCESS_RESTRICTED" if getattr(getattr(e, "response", None), "status_code", None) in (401, 403) else "UNAVAILABLE")
        log.error(f"[OQMD] query failed for '{formula}': {e}")
        return []


def _query_jarvis(formula: str) -> List[SearchMatch]:
    """Query the JARVIS DFT-3D dataset.
    No authentication needed — data is public, downloaded via jarvis-tools.
    Uses a cached index so the full dataset isn't re-iterated per call.
    """
    try:
        from jarvis.core.atoms import Atoms as JarvisAtoms

        index = _get_jarvis_index()
        if not index:
            _mark("UNAVAILABLE")
        entries = index.get(formula, [])
        if not entries:
            log.info(f"[JARVIS] no results for '{formula}'")
            return []

        matches = []
        for d in entries:
            try:
                atoms = JarvisAtoms.from_dict(d["atoms"])
                struct = atoms.pymatgen_converter()
                matches.append(SearchMatch(
                    source="JARVIS",
                    record_id=d.get("jid", ""),
                    structure=struct,
                    space_group=d.get("spg_symbol"),
                    formula=d.get("formula", formula),
                    source_url=f"https://www.ctcms.nist.gov/~knc6/static/JARVIS-DFT/{d.get('jid', '')}.xml",
                    extra={k: d[k] for k in ("optb88vdw_total_energy", "ehull", "mbj_bandgap") if k in d and d[k] is not None},
                ))
            except Exception as entry_err:
                log.debug(f"[JARVIS] could not convert entry {d.get('jid')}: {entry_err}")
                continue

        log.info(f"[JARVIS] found {len(matches)} result(s) for '{formula}'")
        return matches

    except Exception as e:
        _mark("ACCESS_RESTRICTED" if getattr(getattr(e, "response", None), "status_code", None) in (401, 403) else "UNAVAILABLE")
        log.error(f"[JARVIS] query failed for '{formula}': {e}")
        return []


def _query_cod(formula: str) -> List[SearchMatch]:
    """Crystallography Open Database (COD) — free, open, public-domain.

    Supports:
    1. Direct COD ID lookup (e.g. "1546384", "COD 1546384", "COD:1546384") via id= param.
    2. Precise chemical formula search using Hill system notation (formula= param)
       which COD indexes (e.g. 'C12 H8 B F3 K N3 O2' for KBH8C12N3O2F3).
    3. Text search fallback (text= param).
    4. Mandatory formula verification against each fetched CIF.

    Only fetches up to MAX_COD_CANDIDATES CIFs per query to avoid hammering
    COD's server or blocking the pipeline on a high-hit-count text match.
    """
    MAX_COD_CANDIDATES = 6  # cap CIF fetches per query for rate-limiting sanity

    try:
        stripped = formula.strip()
        direct_cod_id = None
        if stripped.isdigit():
            direct_cod_id = stripped
        elif stripped.upper().startswith("COD"):
            parts = stripped.replace(":", " ").replace("-", " ").replace("_", " ").split()
            if len(parts) >= 2 and parts[1].isdigit():
                direct_cod_id = parts[1]

        completed = False
        rows = []
        target_comp = None
        target_reduced = stripped

        if direct_cod_id:
            log.info(f"[COD] Direct ID search for '{direct_cod_id}'")
            resp = requests.get(
                "https://www.crystallography.net/cod/result",
                params={"id": direct_cod_id, "format": "csv"},
                timeout=6,
            )
            resp.raise_for_status()
            clean_lines = [line for line in resp.text.splitlines() if not line.strip().startswith("#")]
            if clean_lines:
                rows = list(csv.DictReader(clean_lines))
        else:
            try:
                target_comp = Composition(formula).reduced_composition
                target_reduced = target_comp.reduced_formula
            except Exception:
                target_comp = None
                target_reduced = formula

            seen_files = set()

            # Query 1: Formula search using Hill notation (COD stores formula_sum in Hill system)
            if target_comp is not None:
                hill_str = target_comp.hill_formula
                try:
                    resp_hill = requests.get(
                        "https://www.crystallography.net/cod/result",
                        params={"formula": hill_str, "format": "csv"},
                        timeout=6,
                    )
                    if resp_hill.status_code == 200:
                        completed = True
                        clean_lines = [line for line in resp_hill.text.splitlines() if not line.strip().startswith("#")]
                        if clean_lines:
                            for r in csv.DictReader(clean_lines):
                                fid = r.get("file")
                                if fid and fid not in seen_files:
                                    seen_files.add(fid)
                                    rows.append(r)
                except Exception as e_hill:
                    log.debug(f"[COD] Hill formula query failed: {e_hill}")

            # Query 2: Text search fallback
            try:
                resp_text = requests.get(
                    "https://www.crystallography.net/cod/result",
                    params={"text": formula, "format": "csv"},
                    timeout=6,
                )
                if resp_text.status_code == 200:
                    completed = True
                    clean_lines = [line for line in resp_text.text.splitlines() if not line.strip().startswith("#")]
                    if clean_lines:
                        for r in csv.DictReader(clean_lines):
                            fid = r.get("file")
                            if fid and fid not in seen_files:
                                seen_files.add(fid)
                                rows.append(r)
            except Exception as e_text:
                log.debug(f"[COD] text search query failed: {e_text}")

        if not rows and not direct_cod_id and not completed:
            _mark("UNAVAILABLE")
        if not rows:
            log.info(f"[COD] no results for '{formula}'")
            return []

        # Filter candidate rows: prioritize entries whose formula matches target
        candidate_rows = []
        for row in rows:
            if direct_cod_id:
                candidate_rows.append(row)
                continue
            row_formula = (row.get("formula") or row.get("calcformula") or "").strip("- ")
            if row_formula and target_comp is not None:
                try:
                    c = Composition(row_formula).reduced_composition
                    if c != target_comp:
                        continue  # Skip obvious false positives from text search
                except Exception:
                    pass  # Keep if parsing failed so CIF can be checked
            candidate_rows.append(row)

        log.info(
            f"[COD] search returned {len(rows)} raw candidate(s), "
            f"{len(candidate_rows)} filtered candidate(s) for '{formula}', "
            f"verifying up to {MAX_COD_CANDIDATES}..."
        )

        # Step 2: fetch CIFs and verify formula match
        matches = []
        for row in candidate_rows[:MAX_COD_CANDIDATES]:
            cod_id = row.get("file")
            if not cod_id:
                continue

            try:
                cif_resp = requests.get(
                    f"https://www.crystallography.net/cod/{cod_id}.cif",
                    timeout=6,
                )
                if cif_resp.status_code != 200:
                    _mark("UNAVAILABLE")
                    continue

                struct = PmgStructure.from_str(cif_resp.text, fmt="cif")

                # MANDATORY verification if formula was queried
                if not direct_cod_id and target_comp is not None:
                    cif_reduced = struct.composition.reduced_composition
                    if cif_reduced != target_comp:
                        log.debug(
                            f"[COD] {cod_id} candidate formula mismatch: "
                            f"{cif_reduced.reduced_formula} != {target_reduced} — rejected"
                        )
                        continue

                # Determine theoretical flag from the row metadata
                is_theoretical = None
                flags = row.get("flags", "")
                if "has theoretical" in flags.lower() or "theoretical" in str(row.get("method", "")).lower():
                    is_theoretical = True
                elif flags:
                    is_theoretical = False

                matches.append(SearchMatch(
                    source="COD",
                    record_id=str(cod_id),
                    structure=struct,
                    space_group=row.get("sg"),
                    formula=row.get("formula", formula),
                    source_url=f"https://www.crystallography.net/cod/{cod_id}.html",
                    is_theoretical=is_theoretical,
                    extra={"raw_cif": cif_resp.text},
                ))
            except Exception as cif_err:
                log.debug(f"[COD] could not process entry {cod_id}: {cif_err}")
                continue

        log.info(f"[COD] {len(matches)} verified match(es) for '{formula}' (out of {min(len(candidate_rows), MAX_COD_CANDIDATES)} candidates checked)")
        return matches

    except Exception as e:
        _mark("ACCESS_RESTRICTED" if getattr(getattr(e, "response", None), "status_code", None) in (401, 403) else "UNAVAILABLE")
        log.error(f"[COD] query failed for '{formula}': {e}")
        return []


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------

def search_external_databases(
    raw_formula: str,
    is_doped: bool,
    doping_spec: Optional[DopingSpec],
    mp_api_key: str,
    requested_space_group: Optional[str],
    ask_user: AskUserFn,
    coverage=None,
) -> Tuple[Optional[SearchMatch], List[SearchMatch]]:
    """Returns (chosen_match_or_None, all_candidate_matches_found).
    The second element is always the complete list of everything found across
    all four databases, for the UI's benefit - see matching.disambiguate_polymorphs.
    """

    search_key = normalize_formula_for_search(raw_formula, is_doped)
    log.info(f"Searching external DBs with normalized key='{search_key}' (doped={is_doped})")

    all_matches: List[SearchMatch] = []

    # P9: local SQLite mirror first — zero HTTP when env CIF_LOCAL_MIRROR
    # points at a mirror built by scripts/build_local_mirror.py.
    mirror_path = os.environ.get("CIF_LOCAL_MIRROR", "")
    if mirror_path and Path(mirror_path).exists():
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
            from search_local import query as mirror_query
            for row in mirror_query(search_key, mirror_path):
                try:
                    struct = PmgStructure.from_str(row["cif_text"], fmt="cif")
                    all_matches.append(SearchMatch(
                        source=f"mirror_{row['source']}", record_id=row["source_id"],
                        structure=struct, space_group=row["space_group"],
                        formula=row["reduced_formula"], match_confidence=1.0,
                        is_theoretical=(not row["is_experimental"]) if row["is_experimental"] is not None else None,
                        extra={"e_hull": row["e_hull"], "from_mirror": True}))
                except Exception as parse_err:
                    log.debug(f"[mirror] bad CIF for {row['source_id']}: {parse_err}")
            if all_matches:
                log.info(f"[mirror] {len(all_matches)} local hit(s); skipping remote APIs")
                if is_doped and doping_spec is not None:
                    all_matches = [m for m in all_matches
                                   if m.formula and doped_formulas_match(m.formula, doping_spec)]
                return disambiguate_polymorphs(group_records(all_matches), requested_space_group, ask_user)
        except Exception as mirror_err:
            log.debug(f"[mirror] unavailable, falling back to remote: {mirror_err}")

    for name, fn, args in [
        ("MP", _query_materials_project, (search_key, mp_api_key)),
        ("OQMD", _query_oqmd, (search_key,)),
        ("JARVIS", _query_jarvis, (search_key,)),
        ("COD", _query_cod, (search_key,)),
    ]:
        hits, outcome = query_provider(name, fn, *args)
        if coverage is not None:
            coverage.append(outcome)
        all_matches.extend(hits)

    from .optimade import providers, search_provider, discover_providers
    discovered, discovery_outcomes = discover_providers()
    if coverage is not None:
        coverage.extend(discovery_outcomes)
    for base in dict.fromkeys((*providers(), *discovered)):
        try:
            hits, outcome = search_provider(base, search_key)
            all_matches.extend(hits)
        except (ValueError, TypeError) as exc:
            outcome = {"provider": base, "status": "UNAVAILABLE", "error": type(exc).__name__}
        if coverage is not None:
            coverage.append(outcome)

    if is_doped and doping_spec is not None:
        # For doped compounds, filter hits by tolerance-based composition match
        # rather than trusting exact formula string equality.
        all_matches = [
            m for m in all_matches
            if m.formula and doped_formulas_match(m.formula, doping_spec)
        ]

    if not all_matches:
        return None, []

    return disambiguate_polymorphs(group_records(all_matches), requested_space_group, ask_user)
