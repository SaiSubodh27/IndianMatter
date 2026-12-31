"""
Full pipeline orchestration:

  1. Classify doped vs undoped (multi-level, asks user if ambiguous)
  2. Search external databases (formula normalized per doped/undoped rule,
     polymorphs disambiguated)
  3. Search internal database (identical rules to step 2)
  4a. If undoped and not found -> CrystaLLM generate/filter/relax feedback loop
  4b. If doped and not found   -> resolve parent structure, apply doping
                                    transformation, relax
  5. Return final CIF + full diagnostics trail
"""

from __future__ import annotations
import logging
import time
from typing import Optional

from .models import CompoundQuery, PipelineResult
from .recognition import recognize_compound_formula
from .classify import classify_compound
from .matching import normalize_formula_with_trace
from .search_external import search_external_databases
from .cache import cache_get, cache_put, cache_key
from .generate import generate_with_feedback_loop
from .doping import resolve_parent_structure, apply_doping_with_validation
from .relax import relax_with_mace
from .user_interaction import AskUserFn, default_cli_ask
from .trace import Trace, ErrorCode
from .config import get_mp_api_key, get_mace_model, get_mace_device

from pymatgen.core import Structure

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("cif_pipeline.orchestrator")


def _validate_final(structure, target_formula: str, trace: Trace):
    """P4: run the single validation gate on a final structure; record an
    E1001 warn on the trace when it fails (export still happens — the report
    travels with the result, the UI decides)."""
    try:
        from .validate import validate_structure
        report = validate_structure(structure, target_composition=target_formula)
        if not report.passed:
            trace.record("S11_validation", "warn", code=ErrorCode.E1001,
                         message="; ".join(
                             f"{i.check}: {i.detail}" for i in report.items if i.status == "fail")[:300])
        return report.to_json()
    except Exception as err:
        log.warning(f"validation gate error: {err}")
        return None


def _pick_by_policy(candidates, policy: str):
    """P10: auto-pick a polymorph for explicit batch policies.

    Returns (match_or_None, default_choice_reason). "ask" → (None, None):
    no code path may auto-select when the policy is "ask".
    """
    if policy == "ask" or not candidates:
        return None, None

    def e_hull(c):
        try:
            return float((c.extra or {}).get("energy_above_hull"))
        except Exception:
            return float("inf")

    if policy == "experimental_first":
        experimental = [c for c in candidates if c.is_theoretical is False]
        if experimental:
            best = min(experimental, key=e_hull)
            return best, "experimental source, lowest e_hull among experimental entries"
        unknown = [c for c in candidates if c.is_theoretical is None]
        if unknown:
            return min(unknown, key=e_hull), "origin unknown, no confirmed experimental candidate"
        return None, None

    if policy == "lowest_ehull":
        known = [c for c in candidates if e_hull(c) != float("inf")]
        if known:
            best = min(known, key=e_hull)
            return best, f"lowest e_hull ({e_hull(best):.3f} eV/atom) among {len(known)} scored candidates"
        # nobody has an e_hull: fall back to the (already stability-sorted) first
        return candidates[0], "no e_hull available; first candidate (source stability sort)"

    return None, None


def _generation_failure_code(result) -> ErrorCode:
    """Map a failed generate_with_feedback_loop result to the doc's E-codes
    (E901 no sample passed filters / E902 diverged / E903 not converged),
    using the recorded GenerationDiagnostics history."""
    try:
        for diag in result.diagnostics_history or []:
            if getattr(diag, "n_survived", 0) > 0 and getattr(diag, "n_relax_nonconverged", 0) > 0:
                return ErrorCode.E903          # candidates survived, relaxation failed
        for diag in result.diagnostics_history or []:
            if getattr(diag, "n_generated", 0) > 0:
                return ErrorCode.E901          # generated but none passed the filters
    except Exception:
        pass
    return ErrorCode.E901


def structure_to_cif(structure: Structure, symprec: float = 0.1) -> str:
    """Format a pymatgen Structure as an IUCr-compliant CIF with proper
    space group symmetry operations, refined fractional Wyckoff coordinates,
    and unique _atom_site_label values.
    """
    try:
        from pymatgen.io.cif import CifWriter
        cw = CifWriter(structure, symprec=symprec, refine_struct=True)
        return str(cw)
    except Exception as err:
        log.warning(f"Refined CifWriter failed ({err}); falling back to standard CIF export")
        return structure.to(fmt="cif")


def run_pipeline(
    query: CompoundQuery,
    mp_api_key: Optional[str] = None,
    ask_user: AskUserFn = default_cli_ask,
    max_iterations: int = 5,
    samples_per_iteration: int = 25,
    mace_model_path: Optional[str] = None,
    ordered_output: bool = True,
    polymorph_policy: str = "ask",
    disable_db_search: bool = False,
    seed: Optional[int] = None,
    n_configs: int = 0,
    representation: Optional[str] = None,
) -> PipelineResult:

    # --- Input guard: reject empty / whitespace-only / None inputs ---
    # (QA §1.6) — this must happen before classification so downstream stages
    # never receive an unparseable formula string.
    trace = Trace()

    # --- Reproducibility (validation Modes A/B/E) --------------------------------
    # An explicit seed arms every global RNG the pipeline can draw from:
    # Python's `random`, NumPy's global RNG (spinel_build site permutations use
    # np.random.permutation) and Torch's RNG (CrystaLLM sampling). Locally-seeded
    # RNGs (RandomState(seed)/default_rng(seed)) keep their own request params.
    # seed=None preserves the legacy unseeded behaviour exactly.
    if seed is not None:
        import random as _random
        import numpy as _np
        _random.seed(seed)
        _np.random.seed(seed % (2 ** 32))
        try:
            import torch as _torch
            _torch.manual_seed(seed)
        except Exception:                       # torch optional at this stage
            pass
        trace.record("S0_seed", "ok", data={"seed": seed},
                     message=f"python/numpy/torch RNGs seeded with {seed}")

    evidence_bundle = {}

    def _result(**kwargs):
        """Local PipelineResult factory that always carries the per-step trace."""
        if kwargs.get("cif_string"):
            evidence_bundle["selected"] = artifact_info(kwargs["cif_string"], kwargs.get("relaxation_status") or kwargs["source"])
        else:
            kwargs["is_reliable"] = False
        kwargs["evidence"] = dict(evidence_bundle)
        kwargs["trace"] = trace.to_json()
        return PipelineResult(**kwargs)

    raw = getattr(query, "raw_input", None) or ""
    user_fields = {name: getattr(query, name, None) for name in
                   ("is_doped_hint", "host_formula", "dopant_element", "dopant_fraction",
                    "host_site_species", "space_group", "co_dopants")
                   if getattr(query, name, None) is not None}
    _t = time.perf_counter()
    if not raw.strip():
        trace.fail("S1_input_guard", ErrorCode.E101, "empty or blank input",
                   ms=(time.perf_counter() - _t) * 1000)
        return _result(
            cif_string=None,
            source="failed",
            notes=(
                "Empty or blank formula provided. "
                "Please enter a valid chemical formula (e.g. 'Fe2O3', 'LaMnO3', 'TiO2')."
            ),
        )
    trace.record("S1_input_guard", "ok", ms=(time.perf_counter() - _t) * 1000)

    # --- representation flag: validate the value before any further work -----
    # An unknown value must fail instantly, before recognition/classification
    # (a doped formula can trigger a site-disambiguation ask, which over HTTP
    # would otherwise block on a UI answer for a request that is invalid anyway).
    if representation and representation not in ("vca", "enumeration", "sqs", "ewald_mc"):
        trace.fail(
            "S9_representation", ErrorCode.E101,
            f"unknown representation '{representation}'",
        )
        return _result(
            cif_string=None,
            source="failed",
            notes=(f"unknown representation '{representation}'; choose from "
                   f"vca, enumeration, sqs, ewald_mc"),
        )

    # --- Stage 0: Compound Recognition ---
    # Normalize noise, extract formula from conversational text, resolve algebraic notation,
    # or expand abbreviations before classification or database searches touch it.
    _t = time.perf_counter()
    recognition = recognize_compound_formula(raw, ask_user)
    from .recognition_llm import review_recognition
    _review_start = time.perf_counter()
    recognition_review = review_recognition(raw, recognition.resolved_formula, user_fields)
    if recognition_review is not None:
        trace.record("S2_gemini_recognition", "ok" if recognition_review["status"] == "reviewed" else "warn",
                     ms=(time.perf_counter() - _review_start) * 1000, data=recognition_review)
    if not recognition.success:
        trace.fail(
            "S2_recognition", ErrorCode.E201,
            f"could not recognize '{raw}': {'; '.join(recognition.warnings[-2:])}",
            ms=(time.perf_counter() - _t) * 1000,
        )
        return _result(
            cif_string=None,
            source="failed",
            notes=(
                f"Could not recognize '{raw}' as a chemical formula: "
                f"{'; '.join(recognition.warnings)}"
            ),
            recognition_result=recognition,
        )
    trace.record(
        "S2_recognition", "ok",
        ms=(time.perf_counter() - _t) * 1000,
        data={"method": recognition.method, "formula": recognition.resolved_formula},
    )
    if getattr(recognition, "needs_confirmation", False):
        # P3: an LLM suggestion must NEVER flow onward silently — the user
        # confirms (web UI) before we spend DB/network/generation effort.
        trace.record("S2_recognition", "warn", code=ErrorCode.E203,
                     message="LLM suggestion needs user confirmation before proceeding")
        return _result(
            cif_string=None,
            source="llm_needs_confirmation",
            notes=f"LLM suggested '{recognition.resolved_formula}' for '{raw}'. "
                  f"Confirm in the UI to continue (nothing was searched or generated).",
            recognition_result=recognition,
        )
    recognized_formula = recognition.resolved_formula
    log.info(f"[Stage 0 Recognition] '{raw}' -> '{recognized_formula}' (method={recognition.method})")

    # Auto-load from .env if not explicitly provided
    if mp_api_key is None:
        mp_api_key = get_mp_api_key()
    if mace_model_path is None:
        mace_model_path = get_mace_model()

    # --- Stage 3 done first conceptually, since it decides how normalization/
    #     search in stages 1-2 should even behave (doped formulas are matched
    #     differently from undoped ones) ---
    _t = time.perf_counter()
    try:
        is_doped, doping_spec = classify_compound(query, ask_user, recognized_formula=recognized_formula)
    except Exception as cls_err:
        trace.fail("S3_classification", ErrorCode.E301, str(cls_err)[:200],
                   ms=(time.perf_counter() - _t) * 1000)
        return _result(
            cif_string=None,
            source="failed",
            notes=f"Classification failed: {cls_err}",
            normalization_trace=None,
            recognition_result=recognition,
        )
    trace.record(
        "S3_classification", "ok",
        ms=(time.perf_counter() - _t) * 1000,
        data={"is_doped": is_doped},
    )
    from .recognition_llm import review_classification
    _review_start = time.perf_counter()
    classification_review = review_classification(raw, recognized_formula, is_doped, user_fields)
    if classification_review is not None:
        review_status = classification_review["status"]
        trace.record("S3_gemini_classification", "ok" if review_status == "agree" else "warn",
                     ms=(time.perf_counter() - _review_start) * 1000, data=classification_review)
        if review_status in ("conflict", "ambiguous") and query.is_doped_hint is None:
            return _result(cif_string=None, source="classification_needs_confirmation",
                           notes="Gemini and the local classifier need clarification. Confirm whether the material is doped or undoped and provide any missing substitution details.",
                           recognition_result=recognition)
    classification_reasoning = (
        f"is_doped_hint={query.is_doped_hint}" if query.is_doped_hint is not None else
        "resolved via phrasing/formula-shape heuristics (see classify.py)"
    )
    log.info(f"Classification: doped={is_doped}, spec={doping_spec}")

    # Build the normalization trace up front - this is what the UI should
    # display so the user can see exactly what search key was used and why,
    # rather than normalization being an invisible step.
    _t = time.perf_counter()
    search_key, normalization_trace = normalize_formula_with_trace(
        recognized_formula, is_doped, classification_reasoning,
    )
    trace.record(
        "S4_normalization", "ok",
        ms=(time.perf_counter() - _t) * 1000,
        data={"search_key": search_key},
    )

    # --- representation sweep flag (validation Mode C2): fail fast -----------
    # The sweep re-decorates a DOPED structure; the value was already checked
    # before recognition, so here only the input kind remains to verify.
    if representation:
        if not is_doped:
            trace.fail(
                "S9_representation", ErrorCode.E101,
                f"representation='{representation}' on an undoped input",
            )
            return _result(
                cif_string=None,
                source="failed",
                notes=(f"representation='{representation}' applies to doped formulas "
                       f"only, but the input was classified as undoped."),
                normalization_trace=normalization_trace,
                recognition_result=recognition,
            )

    # --- Stage 1b: result cache (P2) — checked BEFORE any network call ---
    from .evidence import ChemicalSpec, charge_evidence, artifact_info
    try:
        spec = ChemicalSpec.resolve(raw, recognized_formula, doping_spec if is_doped else None)
        requested_target = spec.composition
    except (TypeError, ValueError, ArithmeticError) as err:
        trace.fail("S4_specification", ErrorCode.E101, str(err)[:200])
        return _result(cif_string=None, source="failed", notes=f"Verify the target chemistry: {err}",
                       recognition_result=recognition, is_reliable=False)
    trace.record("S4_specification", "ok", data={"amounts": dict(spec.amounts),
                 "substitutions": list(spec.substitutions)})
    chemistry = charge_evidence(requested_target)
    evidence_bundle.update({"requested": dict(spec.amounts), "substitutions": list(spec.substitutions),
                            "chemistry": chemistry, "seed": seed, "route": "retrieval"})
    trace.record("S4_chemistry", "warn" if chemistry["status"] in ("inconclusive", "unavailable") else "ok",
                 data=chemistry)
    _key = cache_key(
        search_key,
        doping_spec if is_doped else None,
        options={
            "requested_target": spec.amounts,
            "sg": query.space_group,
            "max_iter": max_iterations,
            "samples": samples_per_iteration,
            "ordered_output": ordered_output,
            "n_configs": n_configs,
            "polymorph_policy": polymorph_policy,
            "mace_model_path": str(mace_model_path) if mace_model_path else None,
            **({"seed": seed} if seed is not None else {}),
        },
    )
    _t = time.perf_counter()
    if disable_db_search:
        # Leave-out mode: the result cache can hold DB-sourced results from an
        # earlier DB-ON run of the same input, so it must be bypassed too —
        # otherwise "DB off" would silently serve a database structure.
        cached = None
        trace.skipped("S5_cache", "result cache bypassed (disable_db_search=true)")
    elif representation:
        # A representation sweep must see the real pipeline, not an earlier
        # run's cached output; sweep results return before cache_put, so they
        # can never be served to a later non-sweep request either.
        cached = None
        trace.skipped("S5_cache",
                      f"result cache bypassed (representation='{representation}' sweep)")
    else:
        cached = cache_get(_key)
    # Recheck stored bytes against the current request before exposing a cache hit.
    if cached:
        try:
            restored = Structure.from_str(cached["cif_string"], fmt="cif")
            if is_doped and ordered_output and not restored.is_ordered:
                raise ValueError("cached structure is fractional")
            from .candidate_search import checked_cif
            checked_cif(restored, requested_target, require_ordered=False, allow_vacancies=True)
            cached = dict(cached)
            old_evidence = cached.get("evidence") or {}
            if old_evidence.get("selected", {}).get("sha256") != artifact_info(cached["cif_string"], "")["sha256"]:
                raise ValueError("cached file checksum mismatch")
            cached["validation_report"] = _validate_final(restored, requested_target.formula, trace)
            if not (cached["validation_report"] or {}).get("passed"):
                raise ValueError("cached validation failed")
        except Exception as err:
            trace.record("S5_cache", "warn", message=f"Discarded invalid cached CIF ({type(err).__name__})")
            cached = None
    if cached:
        trace.record(
            "S5_cache", "ok",
            ms=(time.perf_counter() - _t) * 1000,
            data={"hit": True},
            message=f"cache hit (key {_key[:12]}…, version {cached.get('pipeline_version')})",
        )
        evidence_bundle.update(old_evidence)
        evidence_bundle["cache_hit"] = True
        return _result(
            cif_string=cached.get("cif_string"),
            raw_cif_string=cached.get("raw_cif_string"),
            source=cached.get("source", "cached"),
            notes=f"Served from result cache (created {time.strftime('%Y-%m-%d %H:%M', time.localtime(cached.get('created_at', 0)))}). "
                  f"{cached.get('notes', '')}",
            normalization_trace=normalization_trace,
            recognition_result=recognition,
            is_reliable=bool(cached.get("is_reliable", True)),
            relaxation_skipped=bool(cached.get("relaxation_skipped", False)),
            final_space_group=cached.get("final_space_group"),
            energy=cached.get("energy"),
            max_force=cached.get("max_force"),
            relaxation_status=cached.get("relaxation_status"),
            is_ordered=cached.get("is_ordered"),
            representation=cached.get("representation"),
            vca_cif_string=cached.get("vca_cif_string"),
            enumerated_configs=cached.get("enumerated_configs"),
            validation_report=cached.get("validation_report"),
            default_choice_reason=cached.get("default_choice_reason"),
        )
    if not disable_db_search and not representation:
        trace.record(
            "S5_cache", "ok",
            ms=(time.perf_counter() - _t) * 1000,
            data={"hit": False},
            message="cache miss",
        )

    # --- Stage 1: external databases ---
    _t = time.perf_counter()
    if disable_db_search:
        ext_match, ext_candidates = None, []
        trace.record(
            "S5_external_search", "ok",
            ms=(time.perf_counter() - _t) * 1000,
            data={"n_candidates": 0, "matched": False, "disabled": True},
            message="external database search skipped (disable_db_search=true)",
        )
    else:
        try:
            coverage = []
            ext_match, ext_candidates = search_external_databases(
                recognized_formula, is_doped, doping_spec, mp_api_key,
                query.space_group, ask_user, coverage=coverage,
            )
        except Exception as ext_err:
            code = ErrorCode.E602 if "API_KEY" in str(ext_err).upper() or "api key" in str(ext_err).lower() else ErrorCode.E601
            trace.fail("S5_external_search", code, str(ext_err)[:200],
                       ms=(time.perf_counter() - _t) * 1000)
            return _result(
                cif_string=None,
                source="failed",
                notes=f"External database search failed: {ext_err}",
                normalization_trace=normalization_trace,
                recognition_result=recognition,
            )
        trace.record(
            "S5_external_search", "ok",
            ms=(time.perf_counter() - _t) * 1000,
            data={"n_candidates": len(ext_candidates), "matched": ext_match is not None, "providers": coverage},
        )
    def accept_structure(st, ordered=False):
        from .candidate_search import checked_cif
        data = checked_cif(st, requested_target, require_ordered=ordered, allow_vacancies=not ordered)
        report = _validate_final(st, requested_target.formula, trace)
        if not report or not report["passed"]:
            raise ValueError("structural validation failed")
        return data, report

    def rejected(err):
        trace.fail("S11_export_gate", ErrorCode.E1001, str(err)[:250])
        return _result(cif_string=None, source="failed", is_reliable=False,
                       notes=f"Structure failed verification: {err}",
                       normalization_trace=normalization_trace, recognition_result=recognition)

    evidence_bundle["providers"] = coverage if not disable_db_search and not representation else []
    evidence_bundle["records"] = [{"source": m.source, "id": m.record_id, "url": m.source_url,
                                   "theoretical": m.is_theoretical,
                                   "equivalent_records": (m.extra or {}).get("equivalent_records", [])}
                                  for m in ext_candidates]
    if is_doped and ordered_output:
        ext_candidates = [m for m in ext_candidates if m.structure.is_ordered]

    if ext_match and is_doped and ordered_output and not ext_match.structure.is_ordered:
        trace.record("S5_external_search", "warn", message="Average reference retained. Ordered generation required.")
        ext_match = ext_candidates[0] if len(ext_candidates) == 1 else None
    if ext_match:
        try:
            export, checks = accept_structure(ext_match.structure, is_doped and ordered_output)
        except Exception as err:
            return rejected(err)
        ext_result = _result(
            validation_report=checks,
            is_ordered=ext_match.structure.is_ordered,
            relaxation_status="DATABASE (computed)" if ext_match.is_theoretical else
                              "DATABASE (experimental)" if ext_match.is_theoretical is False else "DATABASE (origin unknown)",
            relaxation_skipped=True,
            cif_string=export,
            raw_cif_string=(ext_match.extra or {}).get("raw_cif"),
            source=f"existing_{ext_match.source}",
            notes=f"matched record {ext_match.record_id} ({ext_match.source_url or 'no URL available'})",
            normalization_trace=normalization_trace,
            matched_record=ext_match,
            candidate_matches=ext_candidates,
            recognition_result=recognition,
            final_space_group=ext_match.space_group,
            diagnostics_history=[],
            is_reliable=True,
            representation=None,
        )
        cache_put(_key, ext_result)
        return ext_result
    if len(ext_candidates) > 1:
        # P10: explicit batch policies may auto-pick; "ask" NEVER does.
        auto, reason = _pick_by_policy(ext_candidates, polymorph_policy)
        if auto is not None:
            trace.record("S5_external_search", "ok",
                         message=f"polymorph auto-picked by policy '{polymorph_policy}': {reason}")
            try:
                export, checks = accept_structure(auto.structure, is_doped and ordered_output)
            except Exception as err:
                return rejected(err)
            ext_result = _result(
                validation_report=checks,
                is_ordered=auto.structure.is_ordered,
                relaxation_status="DATABASE (computed)" if auto.is_theoretical else
                                  "DATABASE (experimental)" if auto.is_theoretical is False else "DATABASE (origin unknown)",
                relaxation_skipped=True,
                cif_string=export,
                raw_cif_string=(auto.extra or {}).get("raw_cif"),
                source=f"existing_{auto.source}",
                notes=f"polymorph '{auto.record_id}' auto-picked ({reason})",
                normalization_trace=normalization_trace,
                matched_record=auto,
                candidate_matches=ext_candidates,
                recognition_result=recognition,
                final_space_group=auto.space_group,
                diagnostics_history=[],
                is_reliable=True,
                default_choice_reason=reason,
            )
            cache_put(_key, ext_result)
            return ext_result
        # Ambiguous polymorphs were found but no choice was resolved (e.g. the
        # user declined to pick, or ask_user is a non-blocking web callback
        # that hasn't returned yet). Surface everything found so the UI can
        # render its own picker rather than the pipeline silently giving up.
        trace.record("S5_external_search", "warn", code=ErrorCode.E701,
                     message=f"{len(ext_candidates)} polymorphs need a user choice")
        return _result(
            cif_string=None,
            source="ambiguous_polymorphs",
            notes=f"found {len(ext_candidates)} external candidates but none was selected",
            normalization_trace=normalization_trace,
            candidate_matches=ext_candidates,
            recognition_result=recognition,
        )

    # --- Stage 2: internal database — REMOVED 2026-11-12 (user decision:
    #     "internal database no need"). The stub `_query_internal_db` always
    #     returned [] anyway; the result cache (S5_cache) now provides the
    #     local-first behaviour. Step kept in the trace for continuity.
    trace.skipped("S6_internal_search", "internal database disabled by user decision")

    log.info("Confirmed: not found in any external or internal database. Proceeding to generation.")
    trace.record("S8_generation_route", "ok", data={
        "route": "doped_parent_substitution" if is_doped else "undoped_structure_generation",
        "reason": "Resolved classification after database search",
    })

    # --- Stage 4a: undoped generation ---
    evidence_bundle["route"] = "parent_substitution" if is_doped else "structure_prediction"
    if not is_doped:
        _t = time.perf_counter()
        result = generate_with_feedback_loop(
            search_key,  # use the normalized/reduced formula, not the raw input
            max_iterations=max_iterations,
            samples_per_iteration=samples_per_iteration,
            mace_model_path=mace_model_path,
            target_space_group=query.space_group,
            ask_user=ask_user,
        )
        trace.record(
            "S7_generation", "ok" if result.cif_string else "fail",
            ms=(time.perf_counter() - _t) * 1000,
            code=None if result.cif_string else _generation_failure_code(result),
            message=result.notes[:200],
        )
        if result.cif_string:
            try:
                generated = Structure.from_str(result.cif_string, fmt="cif")
                result.cif_string, result.validation_report = accept_structure(generated, ordered_output)
                result.is_ordered = bool(generated.is_ordered)
            except Exception as err:
                return rejected(err)
        result.evidence = dict(evidence_bundle)
        if result.cif_string:
            result.evidence["selected"] = artifact_info(result.cif_string, result.source)
        if not disable_db_search:
            cache_put(_key, result)  # no-op unless a CIF was produced
        result.trace = trace.to_json()
        result.normalization_trace = normalization_trace
        result.recognition_result = recognition
        return result

    # --- Stage 4b: doped generation ---
    if doping_spec is None:
        trace.fail("S8_doping", ErrorCode.E912, "doping spec could not be fully resolved")
        return _result(
            cif_string=None,
            source="failed",
            notes="compound classified as doped but DopingSpec could not be fully resolved "
                  "(missing host formula / site / dopant / fraction).",
            normalization_trace=normalization_trace,
            recognition_result=recognition,
        )

    _t = time.perf_counter()
    parent_structure = resolve_parent_structure(
        doping_spec, mp_api_key, ask_user,
        max_iterations=max_iterations,
        samples_per_iteration=samples_per_iteration,
        mace_model_path=mace_model_path,
        disable_db_search=disable_db_search,
    )
    if parent_structure is None:
        trace.fail(
            "S8_parent_resolve", ErrorCode.E911,
            f"could not find or generate parent '{doping_spec.host_formula}'",
            ms=(time.perf_counter() - _t) * 1000,
        )
        return _result(
            cif_string=None,
            source="failed",
            notes=f"could not find or generate parent structure '{doping_spec.host_formula}'",
            normalization_trace=normalization_trace,
            recognition_result=recognition,
        )
    trace.record(
        "S8_parent_resolve", "ok",
        ms=(time.perf_counter() - _t) * 1000,
        data={"host_formula": doping_spec.host_formula},
    )
    evidence = []
    try:
        from .candidate_search import radius_evidence
        evidence = radius_evidence(parent_structure, doping_spec.host_site_species,
                                   doping_spec.dopant_species)
        trace.record("S8_site_evidence", "ok", data={
            "requested_host": doping_spec.host_site_species,
            "dopant": doping_spec.dopant_species, "orbits": evidence,
            "decisions": list(doping_spec.provenance),
            "note": "Approximate anion-shell coordination; oxidation states use defaults.",
        })
    except Exception as err:
        trace.record("S8_site_evidence", "warn", message=f"Site evidence unavailable: {type(err).__name__}")

    # QA §6.1 (regression guard): wrap apply_doping_with_validation in try/except
    # so that invalid host_site_species values or other ValueError from doping.py
    # are always converted to a clean PipelineResult(source="failed") instead of
    # raising an unhandled exception to the web framework.
    try:
        _t = time.perf_counter()
        doped_structure, doped_validation = apply_doping_with_validation(parent_structure, doping_spec, ask_user)
        from pymatgen.transformations.advanced_transformations import OrderDisorderedStructureTransformation  # noqa: F401 (import guard)
    except ValueError as doping_err:
        log.error(f"Doping application failed: {doping_err}")
        trace.fail("S9_doping", ErrorCode.E912, str(doping_err)[:200], ms=(time.perf_counter() - _t) * 1000)
        return _result(
            cif_string=None,
            source="failed",
            notes=f"Doping could not be applied: {doping_err}",
            normalization_trace=normalization_trace,
            recognition_result=recognition,
        )
    except Exception as doping_err:
        log.error(f"Unexpected error in doping stage: {doping_err}")
        trace.fail("S9_doping", ErrorCode.E912, f"{type(doping_err).__name__}: {doping_err}"[:200], ms=(time.perf_counter() - _t) * 1000)
        return _result(
            cif_string=None,
            source="failed",
            notes=f"Unexpected error applying doping: {type(doping_err).__name__}: {doping_err}",
            normalization_trace=normalization_trace,
            recognition_result=recognition,
        )
    trace.record(
        "S9_doping", "ok" if doped_validation.is_valid else "warn",
        ms=(time.perf_counter() - _t) * 1000,
        code=None if doped_validation.is_valid else ErrorCode.E1001,
        message="" if doped_validation.is_valid else doped_validation.notes[:200],
        data={"occupancy_sum": doped_validation.occupancy_sum},
    )
    from .candidate_search import checked_cif, check_substitution
    expected_doped_comp = doped_structure.composition
    evidence_bundle["parent"] = artifact_info(parent_structure.to(fmt="cif"), "working parent")
    evidence_bundle["host"] = doping_spec.host_formula
    evidence_bundle["realized_average"] = expected_doped_comp.get_el_amt_dict()
    if not doped_validation.is_valid:
        trace.fail("S9_cif_gate", ErrorCode.E1001, doped_validation.notes)
        return _result(cif_string=None, source="failed", notes="Doped structure failed validation: " + doped_validation.notes,
                       normalization_trace=normalization_trace, recognition_result=recognition,
                       doped_validation=doped_validation, is_reliable=False)
    try:
        check_substitution(parent_structure, doped_structure, doping_spec)
        if not expected_doped_comp.element_composition.fractional_composition.almost_equals(
                requested_target.fractional_composition, rtol=0, atol=1e-6):
            raise ValueError(f"Realized {expected_doped_comp.formula} differs from target {requested_target.formula}. Check site multiplicity and fraction basis.")
        checked_cif(doped_structure, expected_doped_comp, require_ordered=False)
        trace.record("S9_cif_gate", "ok", data={"representation": "ordered" if doped_structure.is_ordered else "VCA"})
    except Exception as err:
        trace.fail("S9_cif_gate", ErrorCode.E1001, str(err))
        return _result(cif_string=None, source="failed", notes=f"Doped CIF failed export checks: {err}",
                       normalization_trace=normalization_trace, recognition_result=recognition, is_reliable=False)

    # --- representation sweep (validation Mode C2) ---------------------------
    # The flag re-decorates the doped structure into vca / enumeration / sqs /
    # ewald_mc (the same engines the doped-cif route uses) and returns those
    # configurations instead of the default order→relax flow. The sweep's own
    # configurations are the deliverable; the caller relaxes/energises them
    # when needed (recorded as relaxation_skipped).
    if representation:
        if doping_spec.co_dopants and representation != "vca":
            return rejected("A discrete sweep needs an explicit joint co-dopant model.")
        _vca_pre = (None if doped_structure.is_ordered
                    else checked_cif(doped_structure, expected_doped_comp, require_ordered=False))
        if not doped_validation.is_valid:
            # Mirror the default invalid-structure gate: never sweep a base the
            # pipeline's own validation already flagged.
            trace.record("S9_representation", "warn", code=ErrorCode.E1001,
                         message=doped_validation.notes[:200])
            return _result(
                cif_string=structure_to_cif(doped_structure),
                source="generated_doped",
                notes=f"WARNING: doped-structure validation failed ({doped_validation.notes}). "
                      f"Returning the structure anyway for inspection - do not treat as final.",
                normalization_trace=normalization_trace,
                doped_validation=doped_validation,
                recognition_result=recognition,
                is_reliable=False,
                doping_spec=doping_spec,
                is_ordered=bool(doped_structure.is_ordered),
                representation=representation,
                vca_cif_string=_vca_pre,
                enumerated_configs=None,
            )
        _t_rep = time.perf_counter()
        _host_el = doping_spec.host_site_species
        _dopant_el = doping_spec.dopant_species
        try:
            from .dopant_pipeline import _formal_charge_map
            from .representation import sweep_representations
            outs = sweep_representations(
                doped_structure, _host_el, _dopant_el, representation,
                seed=int(seed or 0), k=3, requested_fraction=doping_spec.dopant_fraction,
                oxi_map=_formal_charge_map(doped_structure, _host_el, _dopant_el),
            )
        except Exception as sweep_err:
            trace.fail("S9_representation", ErrorCode.E912,
                       f"{type(sweep_err).__name__}: {sweep_err}"[:200],
                       ms=(time.perf_counter() - _t_rep) * 1000)
            return _result(
                cif_string=None,
                source="failed",
                notes=(f"representation '{representation}' could not be built: "
                       f"{type(sweep_err).__name__}: {sweep_err}"),
                normalization_trace=normalization_trace,
                doped_validation=doped_validation,
                recognition_result=recognition,
                doping_spec=doping_spec,
            )
        try:
            _cifs = []
            for st, meta in outs:
                try:
                    candidate_cif, candidate_checks = accept_structure(st, representation != "vca")
                    _cifs.append(candidate_cif)
                    meta["validation"] = candidate_checks
                except Exception as err:
                    trace.record("S9_candidate_rejection", "warn", message=str(err)[:200])
            outs = [(st, meta) for st, meta in outs if "validation" in meta]
            if not _cifs:
                raise ValueError("no candidates returned")
        except Exception as err:
            trace.fail("S9_cif_gate", ErrorCode.E1001, str(err))
            return _result(cif_string=None, source="failed", notes=f"Candidate CIF failed export checks: {err}",
                           normalization_trace=normalization_trace, recognition_result=recognition, is_reliable=False)
        _cfgs = [
            {"rank": (_meta.get("rank") or i + 1),
             "score": _meta.get("score"),
             "ewald_energy": _meta.get("ewald_energy"),
             "cif_string": _cifs[i]}
            for i, (_st, _meta) in enumerate(outs)
        ]
        trace.record(
            "S9_representation", "ok",
            ms=(time.perf_counter() - _t_rep) * 1000,
            message=(f"representation '{representation}': {len(_cifs)} config(s) "
                     f"from {len(doped_structure)}-atom doped base"),
            data={"representation": representation, "n_configs": len(_cifs)},
        )
        sweep_report = outs[0][1]["validation"]
        if sweep_report is None or not sweep_report["passed"]:
            trace.fail("S11_export_gate", ErrorCode.E1001, "Representation validation failed")
            return _result(cif_string=None, source="failed", notes="Representation validation failed.",
                           normalization_trace=normalization_trace, recognition_result=recognition,
                           validation_report=sweep_report, is_reliable=False)
        return _result(
            cif_string=_cifs[0],
            source="generated_doped",
            notes=(f"representation sweep '{representation}': {len(_cifs)} "
                   f"configuration(s) returned unrelaxed (the flag replaces the "
                   f"default order→relax flow); base = the doped build "
                   f"({doped_validation.notes[:80]})"),
            normalization_trace=normalization_trace,
            doped_validation=doped_validation,
            recognition_result=recognition,
            is_reliable=False,
            relaxation_skipped=True,
            relaxation_status="SKIPPED (representation sweep)",
            doping_spec=doping_spec,
            is_ordered=bool(outs[0][0].is_ordered),
            representation=representation,
            vca_cif_string=_vca_pre,
            enumerated_configs=_cfgs,
            validation_report=sweep_report,
        )

    # --- P5: order disordered output BEFORE relaxation when requested ---
    doped_representation = "ordered" if doped_structure.is_ordered else "VCA"
    x_real_note = ""
    # Mode C (validation): keep the pre-ordering VCA/average CIF so callers can
    # compare the average structure against disordered (COD) references.
    vca_cif_string = None if doped_structure.is_ordered else checked_cif(doped_structure, expected_doped_comp, require_ordered=False)
    enumerated_configs = None
    if ordered_output and not doped_structure.is_ordered and doping_spec.co_dopants:
        return rejected("Joint ordered co-dopant search is unavailable. Request the average structure or resolve a single substitution.")
    if ordered_output and not doped_structure.is_ordered and doped_validation.is_valid:
        if doping_spec.co_dopants:
            trace.skipped("S9_candidate_search", "Co-doping requires the existing ordering path.")
        else:
            _search_start = time.perf_counter()
            try:
                from .candidate_search import select_candidate
                _reps, _search_info = select_candidate(
                    doped_structure, doping_spec.host_site_species,
                    doping_spec.dopant_species, seed=int(seed or 0),
                    requested_fraction=doping_spec.dopant_fraction)
                evidence_bundle["search"] = _search_info
                evidence_bundle["alternatives"] = [
                    dict(artifact_info(checked_cif(r.structure, expected_doped_comp), "unrelaxed"),
                         rank=i+1, score=float(r.score), seed=r.seed)
                    for i, r in enumerate(_reps)]
                doped_structure = _reps[0].structure
                doped_representation = _search_info["method"]
                if n_configs and n_configs > 1:
                    enumerated_configs = [
                        {"rank": i + 1, "score": r.score, "cif_string": checked_cif(r.structure, expected_doped_comp)}
                        for i, r in enumerate(_reps[:int(n_configs)])
                    ]
                trace.record("S9_candidate_search", "ok",
                             ms=(time.perf_counter() - _search_start) * 1000,
                             data=_search_info)
                from .recognition_llm import review_candidates
                _review_start = time.perf_counter()
                _review = review_candidates(_reps, _search_info, doping_spec.dopant_species, evidence)
                if _review is not None:
                    trace.record("S9_candidate_review", "ok" if _review["status"] == "advisory" else "warn",
                                 ms=(time.perf_counter() - _review_start) * 1000, data=_review)
            except Exception as err:
                trace.record("S9_candidate_search", "warn",
                             ms=(time.perf_counter() - _search_start) * 1000,
                             message=f"Candidate search unavailable ({type(err).__name__}: {err}); using existing ordering.")
    if not doped_structure.is_ordered and ordered_output and not doping_spec.co_dopants:
        return rejected("Exact ordering unavailable. Review the recorded search limits or explicitly request an average CIF.")
    if not doped_structure.is_ordered and ordered_output:
        _t_order = time.perf_counter()
        try:
            from pymatgen.transformations.advanced_transformations import OrderDisorderedStructureTransformation
            if len(doped_structure) <= 200:  # supercell atom cap (P5)
                transformer = OrderDisorderedStructureTransformation()
                ordered_s = None
                if n_configs and n_configs > 1:
                    # n_configs (validation Mode C): ask pymatgen for up to K
                    # configurations ranked by Ewald energy instead of a single
                    # one; the lowest-energy configuration stays the output and
                    # all K are returned for ensemble comparisons.
                    try:
                        ranked = transformer.apply_transformation(
                            doped_structure, return_ranked_list=int(n_configs))
                        pairs = []
                        for entry in ranked or []:
                            st = entry.get("structure") if isinstance(entry, dict) else entry
                            if st is None:
                                continue
                            energy = entry.get("energy") if isinstance(entry, dict) else None
                            pairs.append((st, energy))
                        if pairs:
                            ordered_s = pairs[0][0]
                            enumerated_configs = [
                                {"rank": i + 1, "ewald_energy": e,
                                 "cif_string": structure_to_cif(st)}
                                for i, (st, e) in enumerate(pairs)
                            ]
                    except Exception as rank_err:
                        trace.record("S9_ordering", "warn",
                                     message=(f"ranked enumeration unavailable "
                                              f"({type(rank_err).__name__}: {rank_err}); "
                                              f"falling back to a single ordered config"),
                                     ms=(time.perf_counter() - _t_order) * 1000)
                        enumerated_configs = None
                if ordered_s is None:
                    ordered_s = transformer.apply_transformation(doped_structure)
                doped_structure = ordered_s
                doped_representation = "ordered"
                if enumerated_configs:
                    trace.record(
                        "S9_ordering", "ok",
                        ms=(time.perf_counter() - _t_order) * 1000,
                        message=(f"disordered output ordered via Ewald enum ({len(ordered_s)} atoms); "
                                 f"{len(enumerated_configs)} config(s) enumerated (K={int(n_configs)})"),
                        data={"n_configs_enumerated": len(enumerated_configs)},
                    )
                else:
                    trace.record(
                        "S9_ordering", "ok",
                        ms=(time.perf_counter() - _t_order) * 1000,
                        message=f"disordered output ordered via Ewald enum ({len(ordered_s)} atoms)",
                    )
            else:
                x_real_note = "ordered-output cap (200 atoms) reached; returning the VCA average"
                trace.record("S9_ordering", "warn", code=ErrorCode.E914,
                             message=x_real_note, ms=(time.perf_counter() - _t_order) * 1000)
        except Exception as order_err:
            x_real_note = f"ordering failed ({order_err}); returning the VCA average"
            trace.record("S9_ordering", "warn", code=ErrorCode.E914,
                         message=x_real_note, ms=(time.perf_counter() - _t_order) * 1000)

    if not doped_validation.is_valid:
        return _result(
            cif_string=structure_to_cif(doped_structure),
            source="generated_doped",
            notes=f"WARNING: doped-structure validation failed ({doped_validation.notes}). "
                  f"Returning the structure anyway for inspection - do not treat as final.",
            normalization_trace=normalization_trace,
            doped_validation=doped_validation,
            recognition_result=recognition,
            is_reliable=False,
            doping_spec=doping_spec,
            is_ordered=bool(doped_structure.is_ordered),
            representation=doped_representation,
            vca_cif_string=vca_cif_string,
            enumerated_configs=enumerated_configs,
        )

    try:
        checked_cif(doped_structure, expected_doped_comp, require_ordered=ordered_output)
    except Exception as err:
        trace.fail("S9_ordered_gate", ErrorCode.E914, str(err))
        return _result(cif_string=None, source="failed", notes=f"Requested CIF representation could not be produced: {err}",
                       normalization_trace=normalization_trace, recognition_result=recognition, is_reliable=False)
    trace.record("S9_ordered_gate", "ok", data={"ordered": bool(doped_structure.is_ordered)})
    _t = time.perf_counter()
    relax_result = relax_with_mace(doped_structure, mace_model_path)

    evidence_bundle["relaxation"] = {"method": "MACE", "converged": bool(relax_result.converged),
                                      "skipped": bool(getattr(relax_result, "relaxation_skipped", False))}
    if not relax_result.converged:
        trace.record("S10_model_availability", "warn", message=getattr(relax_result, "notes", "Relaxation unavailable")[:300],
                     data={"skipped": bool(getattr(relax_result, "relaxation_skipped", False))})
        trace.record(
            "S10_relaxation", "fail",
            ms=(time.perf_counter() - _t) * 1000,
            code=ErrorCode.E903,
            message=f"did not converge (max force {relax_result.max_force:.3f} eV/A)",
        )
        return _result(
            cif_string=None,
            source="failed",
            notes=f"WARNING: relaxation did not converge (max force {relax_result.max_force:.3f} eV/A). "
            f"No accepted CIF was exported.",
            normalization_trace=normalization_trace,
            doped_validation=doped_validation,
            recognition_result=recognition,
            is_reliable=False,
            doping_spec=doping_spec,
            is_ordered=bool(doped_structure.is_ordered),
            representation=doped_representation,
            vca_cif_string=vca_cif_string,
            enumerated_configs=enumerated_configs,
        )
    trace.record(
        "S10_relaxation", "ok" if not getattr(relax_result, "relaxation_skipped", False) else "skipped",
        ms=(time.perf_counter() - _t) * 1000,
        message=f"converged={relax_result.converged}, max_force={relax_result.max_force:.4f}",
        data={"energy": getattr(relax_result, "energy", None)},
    )

    is_skipped = getattr(relax_result, "relaxation_skipped", False)
    if is_skipped:
        notes_str = "doped structure validated; MACE relaxation was skipped (disordered occupancy preserved)"
        rel_status = "UNKNOWN (disordered solid solution preserved)"
        is_rel = False
    else:
        notes_str = f"doped structure validated and relaxed successfully (energy={relax_result.energy:.4f} eV)"
        rel_status = "CONVERGED" if relax_result.converged else "ACTIVE / UNCONVERGED"
        is_rel = relax_result.converged
    if x_real_note:
        notes_str = f"{notes_str} — {x_real_note}"

    # P8: SG sweep for the final (relaxed) structure — never trust one tolerance
    final_sg = getattr(relax_result, "final_space_group", None)
    sym_sweep = None
    try:
        from .symmetry_utils import stable_sg
        final_sg, _sgn, sym_amb = stable_sg(relax_result.structure)
        sym_sweep = {"stable_sg": final_sg, "symmetry_ambiguous": sym_amb}
        if sym_amb:
            trace.record("S10_symmetry", "warn",
                         message="SG changes across symprec sweep — see validation_report")
    except Exception:
        if not final_sg or final_sg == "P1":
            try:
                from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
                final_sg = SpacegroupAnalyzer(relax_result.structure, symprec=0.1).get_space_group_symbol()
            except Exception:
                final_sg = "P1"

    try:
        final_cif = checked_cif(relax_result.structure, expected_doped_comp, require_ordered=ordered_output)
    except Exception as err:
        trace.fail("S11_export_gate", ErrorCode.E1001, str(err))
        return _result(cif_string=None, source="failed", notes=f"Final CIF failed export checks: {err}",
                       normalization_trace=normalization_trace, recognition_result=recognition, is_reliable=False)
    report = _validate_final(relax_result.structure, requested_target.formula, trace)
    critical = {"occupancy_sum", "min_interatomic_distance", "composition_drift", "cif_roundtrip"}
    critical_error = report and any(i["check"] in critical and i["status"] in ("fail", "error")
                                    for i in report["items"])
    if report is None or not report["passed"] or critical_error:
        trace.fail("S11_export_gate", ErrorCode.E1001, "Final structural validation failed")
        return _result(cif_string=None, source="failed", notes="Final structural validation failed.",
                       normalization_trace=normalization_trace, recognition_result=recognition,
                       validation_report=report, is_reliable=False)
    trace.record("S11_export_gate", "ok", data={"roundtrip": True, "composition": True})
    doped_final = _result(
        cif_string=final_cif,
        source="generated_doped",
        notes=notes_str,
        normalization_trace=normalization_trace,
        doped_validation=doped_validation,
        recognition_result=recognition,
        is_reliable=is_rel,
        relaxation_skipped=is_skipped,
        relaxation_status=rel_status,
        final_space_group=final_sg,
        energy=getattr(relax_result, "energy", None) if not is_skipped else None,
        max_force=getattr(relax_result, "max_force", None) if not is_skipped else None,
        doping_spec=doping_spec,
        is_ordered=bool(relax_result.structure.is_ordered),
        representation=doped_representation,
        vca_cif_string=vca_cif_string,
        enumerated_configs=enumerated_configs,
        validation_report=report,
    )
    if not disable_db_search:
        cache_put(_key, doped_final)
    return doped_final
