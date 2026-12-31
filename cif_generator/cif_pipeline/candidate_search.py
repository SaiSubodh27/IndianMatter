"""Bounded candidate search for a single substitution on a resolved orbit."""
from fractions import Fraction
from math import comb

from .representation import build_enumerate, build_sqs
from .site_preference import check_size_compatibility


def check_substitution(parent, doped, spec):
    """Verify requested occupancy changes on the parent sites."""
    if len(parent) != len(doped):
        raise ValueError("substitution changed the parent site count")
    for sub in [spec, *spec.co_dopants]:
        fraction = float(sub.dopant_fraction)
        if not 0 < fraction <= 1 or sub.host_site_species == sub.dopant_species:
            raise ValueError("invalid substitution fraction or species")
        matches = 0
        for before, after in zip(parent, doped):
            old, new = before.species.get_el_amt_dict(), after.species.get_el_amt_dict()
            gain = new.get(sub.dopant_species, 0) - old.get(sub.dopant_species, 0)
            loss = old.get(sub.host_site_species, 0) - new.get(sub.host_site_species, 0)
            if abs(gain - fraction) < 1e-5 and loss > 0:
                matches += 1
        if not matches:
            raise ValueError(f"requested occupancy for {sub.dopant_species} was not applied")


def checked_cif(structure, expected_composition, require_ordered=True):
    """Export P1 and verify the actual serialized structure before acceptance."""
    import numpy as np
    from pymatgen.core import Structure
    from pymatgen.io.cif import CifWriter
    if require_ordered and not structure.is_ordered:
        raise ValueError("ordered output requested but fractional sites remain")
    labels = [site.species_string for site in structure]
    export_structure = Structure(structure.lattice, [s.species for s in structure],
                                 structure.frac_coords, labels=labels,
                                 site_properties=structure.site_properties)
    cif = str(CifWriter(export_structure, symprec=None))
    parsed = Structure.from_str(cif, fmt="cif")
    if require_ordered and not parsed.is_ordered:
        raise ValueError("export contains fractional sites")
    if len(parsed) != len(structure) or not np.isfinite(parsed.volume) or parsed.volume <= 0:
        raise ValueError("invalid cell or changed site count after CIF export")
    if not np.isfinite(parsed.frac_coords).all():
        raise ValueError("non-finite coordinates")
    actual = parsed.composition.get_el_amt_dict()
    expected = expected_composition.get_el_amt_dict()
    if set(actual) != set(expected) or any(
        abs(actual[e] / sum(actual.values()) - expected[e] / sum(expected.values())) > 1e-5
        for e in expected
    ):
        raise ValueError("CIF composition differs from requested VCA composition")
    if any(abs(site.species.num_atoms - 1) > 1e-5 for site in parsed):
        raise ValueError("incomplete or overoccupied site")
    if any(len(neighbors) for neighbors in parsed.get_all_neighbors(r=0.5)):
        raise ValueError("interatomic distance below 0.5 Å")
    return cif


def radius_evidence(parent, host, dopant):
    """Report approximate anion-shell CN and Shannon comparison per host orbit."""
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    anions = {"O", "F", "Cl", "Br", "I", "S", "Se", "Te", "N"}
    groups = SpacegroupAnalyzer(parent).get_symmetrized_structure().equivalent_indices
    rows = []
    for group in groups:
        i = group[0]
        if host not in parent[i].species.get_el_amt_dict():
            continue
        neighbors = [n for n in parent.get_neighbors(parent[i], 4.0)
                     if n.specie.symbol in anions]
        if not neighbors:
            rows.append({"site_index": i, "cn": None, "radius": None})
            continue
        nearest = min(n.nn_distance for n in neighbors)
        cn = int(sum(n.nn_distance <= nearest * 1.2 for n in neighbors))
        rows.append({"site_index": i, "cn": cn,
                     "radius": check_size_compatibility(dopant, host, cn)})
    return rows


def select_candidate(base, host, dopant, seed=0, max_atoms=200):
    """Rank small exhaustive or seeded SQS-style searches of fractional sites."""
    if host == dopant:
        raise ValueError("host and dopant must differ")
    partial = [i for i, site in enumerate(base) if not site.is_ordered]
    if not partial:
        raise ValueError("no fractional substitution sites")
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    groups = SpacegroupAnalyzer(base).get_symmetrized_structure().equivalent_indices
    if sum(bool(set(group).intersection(partial)) for group in groups) != 1:
        raise ValueError("multiple fractional orbits require separate handling")
    for i in partial:
        amounts = base[i].species.get_el_amt_dict()
        if set(amounts) != {host, dopant} or abs(sum(amounts.values()) - 1) > 1e-6:
            raise ValueError("multiple or incomplete fractional species require separate handling")
    count = sum(base[i].species.get_el_amt_dict()[dopant] for i in partial)
    frac = Fraction(count).limit_denominator(16)
    if abs(float(frac) - count) > 1e-5:
        raise ValueError("requested occupancy exceeds the supercell precision limit")
    mult = frac.denominator
    if len(base) * mult > max_atoms:
        raise ValueError("exact composition exceeds the ordered atom limit")
    work = base.copy()
    if mult > 1:
        axis = min(range(3), key=lambda k: work.lattice.abc[k])
        scaling = [1, 1, 1]
        scaling[axis] = mult
        work.make_supercell(scaling)
    pool = [i for i, site in enumerate(work) if not site.is_ordered]
    n = round(count * mult)
    if not 0 < n < len(pool):
        raise ValueError("no mixed integer decoration is possible")
    for i in pool:
        work.replace(i, host)
    total = comb(len(pool), n)
    if len(pool) > 64:
        raise ValueError("candidate pool exceeds the bounded search limit")
    if total <= 64:
        reps = build_enumerate(work, pool, dopant, host, n, max_configs=64)
        method = "enumeration"
    else:
        reps = build_sqs(work, pool, dopant, host, n, n_seeds=8, seed=seed)
        method = "seeded_sqs"
    return reps, {"method": method, "possible_combinations": total,
                  "evaluated": len(reps), "pool_size": len(pool),
                  "dopant_count": n, "supercell_multiplier": mult,
                  "metric": "Warren-Cowley L1 (lower is more random)",
                  "scores": [float(r.score) for r in reps]}
