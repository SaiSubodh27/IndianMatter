"""Serializable request and candidate evidence for the CIF workflow."""
from dataclasses import dataclass
from fractions import Fraction
from hashlib import sha256
from math import isfinite
from pymatgen.core import Composition


@dataclass(frozen=True)
class ChemicalSpec:
    raw_input: str
    amounts: tuple
    substitutions: tuple

    @classmethod
    def resolve(cls, raw, formula, spec=None):
        target = Composition(formula, strict=True)
        if not target or any(v <= 0 or not isfinite(v) for v in target.values()):
            raise ValueError("A finite positive composition is required.")
        amounts = {e: Fraction(str(v)) for e, v in target.get_el_amt_dict().items()}
        operations = []
        if spec:
            host = Composition(spec.host_formula, strict=True)
            original = {e: Fraction(str(v)) for e, v in host.get_el_amt_dict().items()}
            substituted = original.copy()
            for sub in [spec, *spec.co_dopants]:
                h, d = sub.host_site_species, sub.dopant_species
                x = Fraction(str(sub.dopant_fraction))
                if h not in original or h == d or not 0 < x <= 1:
                    raise ValueError("Verify substitution species and host fraction.")
                Composition({d: 1}, strict=True)
                operations.append((h, d, str(x), sub.site_index))
                amount = original[h] * x
                substituted[h] -= amount
                substituted[d] = substituted.get(d, 0) + amount
            if any(v < 0 for v in substituted.values()):
                raise ValueError("Combined substitutions exceed available host occupancy.")
            expected = {e: v for e, v in substituted.items() if v}
            expected_comp = Composition({e: float(v) for e, v in expected.items()})
            if target.fractional_composition.almost_equals(host.fractional_composition, rtol=0, atol=1e-10):
                amounts = expected
            elif not target.fractional_composition.almost_equals(
                    expected_comp.fractional_composition, rtol=0, atol=1e-10):
                raise ValueError("Formula conflicts with the specified substitutions.")
        return cls(raw, tuple(sorted((e, str(v)) for e, v in amounts.items())), tuple(operations))

    @property
    def composition(self):
        return Composition({e: float(Fraction(v)) for e, v in self.amounts})


def charge_evidence(comp):
    """An oxidation model is conditional evidence. Preserve nominal chemistry."""
    comp = comp.element_composition
    if len(comp) == 1 or all(e.is_metal for e in comp):
        return {"status": "not_applicable", "reason": "elemental or metallic composition"}
    if len(comp) > 8:
        return {"status": "inconclusive", "reason": "oxidation search outside element budget"}
    try:
        guesses = comp.oxi_state_guesses(max_sites=-1)
        if guesses:
            guess = guesses[0]
            return {"status": "pass", "assignment": dict(guess), "alternatives": len(guesses),
                    "mixed_valence_possible": any(abs(v-round(v)) > 1e-7 for v in guess.values()),
                    "reason": "Formal average oxidation hypothesis only"}
        return {"status": "inconclusive", "reason": "Check defects, mixed valence or electronic compensation"}
    except Exception as exc:
        return {"status": "unavailable", "reason": type(exc).__name__}


def artifact_info(data, designation):
    return {"sha256": sha256(data.encode("utf-8")).hexdigest(), "designation": designation,
            "bytes": len(data.encode("utf-8"))}


def compare_energies(records, uncertainty=None):
    """Return tied candidates within each compatible calculation group."""
    groups = {}
    for item in records:
        if not item.get("converged") or not item.get("comparison_group_id"):
            continue
        if not isfinite(item["energy"]) or item["atom_count"] <= 0:
            continue
        group = (item["comparison_group_id"], item["composition"], item["method"],
                 item["checkpoint"], item["charge"], item["spin"], item["reference_set"])
        groups.setdefault(group, []).append((item["energy"] / item["atom_count"], item["candidate_id"]))
    rows = []
    for group, values in groups.items():
        ordered = sorted(values)
        rows.append({"group": list(group), "energy_per_atom_eV": ordered,
                     "unresolved": [cid for e, cid in ordered if uncertainty is None or
                                    e - ordered[0][0] <= uncertainty]})
    return rows
