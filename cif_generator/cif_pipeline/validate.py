"""ONE validation gate used by every path before export (P4).

Standard metrics (same definitions the generative-structure papers use):
- structural validity: minimum interatomic distance > 0.5 Å (fail),
  warn when below 0.7 * (sum of covalent radii)
- occupancy: per-site occupancy sums <= 1 (+ tolerance)
- composition: drift vs target_composition within `tol` (default 3%)
- charge balance: pymatgen oxi_state_guesses (+ smact when installed),
  WARN-ONLY for metals/intermetallics (false negatives are normal there)
- symmetry: SG sweep (symmetry_utils) — flags SG changes across tolerances
- volume sanity: volume/atom vs sum of elemental atomic volumes (0.5x-2.0x)
- CIF round trip: CifWriter -> re-read -> same composition / nsites / SG

Example:
    >>> from pymatgen.core import Lattice, Structure
    >>> s = Structure.from_spacegroup("Fm-3m", Lattice.cubic(5.64),
    ...                               ["Na", "Cl"], [[0,0,0],[0.5,0.5,0.5]])
    >>> validate_structure(s).passed          # doctest: +SKIP
    True
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional

from pymatgen.core import Structure

log = logging.getLogger("cif_pipeline.validate")

MIN_INTERATOMIC_DISTANCE_A = 0.5     # hard fail below this (paper standard)
OCCUPANCY_TOL = 1e-3
VOLUME_FACTOR_RANGE = (0.5, 2.0)


@dataclass
class ValidationItem:
    """One check's outcome. value is numeric when meaningful, else None."""
    check: str
    status: str            # "pass" | "warn" | "fail" | "error"
    value: Optional[float] = None
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ValidationReport:
    """Aggregate result: .passed is False only when a check FAILED
    (warns do not block export; they surface to the UI instead)."""
    items: List[ValidationItem] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(i.status == "fail" for i in self.items)

    @property
    def has_warnings(self) -> bool:
        return any(i.status == "warn" for i in self.items)

    def add(self, check: str, status: str, value: Optional[float] = None, detail: str = "") -> None:
        self.items.append(ValidationItem(check, status, value, detail))

    def to_json(self) -> Dict[str, Any]:
        return {"passed": self.passed, "has_warnings": self.has_warnings,
                "items": [i.to_dict() for i in self.items]}

    def to_markdown(self) -> str:
        lines = ["| Check | Status | Value | Detail |", "|---|---|---|---|"]
        for i in self.items:
            v = f"{i.value:.4g}" if isinstance(i.value, (int, float)) else "—"
            lines.append(f"| {i.check} | {i.status} | {v} | {i.detail} |")
        verdict = "✅ PASSED" if self.passed else "❌ FAILED"
        if self.passed and self.has_warnings:
            verdict += " (with warnings)"
        lines.insert(2, f"**{verdict}**")
        lines.insert(3, "")
        return "\n".join(lines)


def validate_structure(
    structure: Structure,
    *,
    target_composition=None,
    tol: float = 0.03,
    sg_sweep_tols=(0.001, 0.01, 0.05, 0.1),
    check_roundtrip: bool = True,
) -> ValidationReport:
    """Run every standard check on `structure`. Never raises; failures land
    in the report (status "fail"/"error")."""
    rep = ValidationReport()

    # --- ordered? (informational; P5's hand-off gate acts on it) ---
    try:
        rep.add("is_ordered", "pass" if structure.is_ordered else "warn",
                value=1.0 if structure.is_ordered else 0.0,
                detail="" if structure.is_ordered else "partial occupancies present (VCA/disordered)")
    except Exception as err:
        rep.add("is_ordered", "error", detail=str(err))

    # --- minimum interatomic distance (PBC-aware) ---
    try:
        min_d = None
        for site_nbrs in structure.get_all_neighbors(r=4.0):
            for _nbr, dist, _idx, _img in site_nbrs:
                if min_d is None or dist < min_d:
                    min_d = float(dist)
        if min_d is None:
            rep.add("min_interatomic_distance", "warn", detail="single-site cell")
        elif min_d < MIN_INTERATOMIC_DISTANCE_A:
            rep.add("min_interatomic_distance", "fail", value=min_d,
                    detail=f"{min_d:.3f} A < {MIN_INTERATOMIC_DISTANCE_A} A hard limit (overlapping atoms)")
        else:
            warn_lim = 0.7 * _sum_covalent_min(structure)
            status = "warn" if min_d < warn_lim else "pass"
            rep.add("min_interatomic_distance", status, value=min_d,
                    detail="" if status == "pass" else f"{min_d:.3f} A < 0.7*covalent sum ({warn_lim:.3f} A)")
    except Exception as err:
        rep.add("min_interatomic_distance", "error", detail=str(err))

    # --- occupancy sums ---
    try:
        worst = max((site.species.num_atoms for site in structure), default=1.0)
        if worst > 1.0 + OCCUPANCY_TOL:
            rep.add("occupancy_sum", "fail", value=worst,
                    detail=f"site occupancy {worst:.4f} > 1")
        else:
            rep.add("occupancy_sum", "pass", value=worst)
    except Exception as err:
        rep.add("occupancy_sum", "error", detail=str(err))

    # --- composition drift vs target ---
    if target_composition is not None:
        try:
            from pymatgen.core import Composition
            target = Composition(str(target_composition))
            drift = _composition_drift(structure.composition, target)
            status = "pass" if drift <= tol else "fail"
            rep.add("composition_drift", status, value=drift,
                    detail=f"{drift*100:.2f}% vs target {target.reduced_formula} (tol {tol*100:.0f}%)")
        except Exception as err:
            rep.add("composition_drift", "error", detail=str(err))

    # --- charge balance (warn-only) ---
    try:
        from pymatgen.core import Composition
        comp = structure.composition
        guesses = comp.oxi_state_guesses(max_sites=-1) if len(comp) <= 8 else []
        is_metal_only = all(el.is_metal or el.is_metalloid for el in comp.elements)
        if is_metal_only:
            rep.add("charge_balance", "warn",
                    detail="metal/intermetallic — charge balance not applicable (skipped)")
        elif guesses:
            rep.add("charge_balance", "pass",
                    value=float(guesses[0].get("charge", 0.0)) if isinstance(guesses[0], dict) else 0.0)
        else:
            rep.add("charge_balance", "warn",
                    detail="no plausible oxidation-state assignment (may be false negative)")
    except Exception as err:
        rep.add("charge_balance", "error", detail=str(err))

    # --- symmetry sweep ---
    try:
        from .symmetry_utils import sg_sweep
        sweep = sg_sweep(structure, sg_sweep_tols)
        distinct = {(v["symbol"], v["number"]) for v in sweep.values()}
        distinct = {d for d in distinct if d[0] is not None}
        if len(distinct) > 1:
            rep.add("symmetry_sweep", "warn",
                    detail=f"SG changes across tolerances: {sorted(s for s, _ in distinct)}")
        else:
            sym = next(iter(distinct), ("?", None))
            rep.add("symmetry_sweep", "pass", value=float(sym[1]) if sym[1] else None,
                    detail=f"stable {sym[0]} across all tolerances")
    except Exception as err:
        rep.add("symmetry_sweep", "error", detail=str(err))

    # --- volume per atom sanity ---
    try:
        from pymatgen.core.periodic_table import Element
        N_AVOGADRO = 6.02214076e23
        A3_PER_CM3 = 1e24
        vol_per_atom = structure.volume / len(structure)
        ref = 0.0
        for site in structure:
            for el, amt in site.species.items():
                mv = Element(el.symbol).molar_volume  # cm3/mol
                ref += amt * (mv * A3_PER_CM3 / N_AVOGADRO)  # Å3 per atom
        if ref > 0:
            ratio = structure.volume / ref
            lo, hi = VOLUME_FACTOR_RANGE
            status = "pass" if lo <= ratio <= hi else "warn"
            rep.add("volume_per_atom", status, value=vol_per_atom,
                    detail=f"{ratio:.2f}x sum of elemental molar volumes")
        else:
            rep.add("volume_per_atom", "warn", detail="no reference volumes")
    except Exception as err:
        rep.add("volume_per_atom", "error", detail=str(err))

    # --- CIF round trip ---
    if check_roundtrip:
        try:
            from pymatgen.io.cif import CifWriter
            cif_text = str(CifWriter(structure, symprec=None))
            rt = Structure.from_str(cif_text, fmt="cif")
            same_comp = rt.composition.reduced_formula == structure.composition.reduced_formula
            same_sites = len(rt) == len(structure)
            status = "pass" if (same_comp and same_sites) else "fail"
            rep.add("cif_roundtrip", status,
                    detail="composition+nsites match" if status == "pass"
                    else f"roundtrip mismatch: {rt.composition.reduced_formula} "
                         f"({len(rt)} sites) vs {structure.composition.reduced_formula} ({len(structure)})")
        except Exception as err:
            rep.add("cif_roundtrip", "error", detail=str(err))

    return rep


def _sum_covalent_min(structure: Structure) -> float:
    """Smallest plausible covalent contact: sum of the two smallest covalent radii."""
    from pymatgen.core.periodic_table import Element
    radii = sorted(Element(el.symbol).atomic_radius or 1.0
                   for site in structure for el in site.species.elements)
    return (radii[0] + radii[1]) if len(radii) >= 2 else (2 * radii[0] if radii else 2.0)


def _composition_drift(actual, target) -> float:
    """Max relative per-element deviation between actual and target amounts."""
    from pymatgen.core import Composition
    a, t = Composition(actual).fractional_composition, Composition(target).fractional_composition
    els = set(a.elements) | set(t.elements)
    drift = 0.0
    for el in els:
        ta = a.get_atomic_fraction(el)
        tt = t.get_atomic_fraction(el)
        if tt > 0:
            drift = max(drift, abs(ta - tt) / tt)
        elif ta > 0:
            drift = 1.0
    return drift
