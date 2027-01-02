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


def checked_cif(structure, expected_composition, require_ordered=True, allow_vacancies=False):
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
    from pymatgen.core import Composition
    expected_composition = Composition(expected_composition)
    actual = parsed.composition.get_el_amt_dict()
    expected = expected_composition.get_el_amt_dict()
    if set(actual) != set(expected) or any(
        abs(actual[e] / sum(actual.values()) - expected[e] / sum(expected.values())) > 1e-5
        for e in expected
    ):
        raise ValueError("CIF composition differs from requested VCA composition")
    if any(site.species.num_atoms <= 0 or site.species.num_atoms > 1 + 1e-5 or
           (not allow_vacancies and abs(site.species.num_atoms - 1) > 1e-5) for site in parsed):
        raise ValueError("incomplete or overoccupied site")
    if any(len(neighbors) for neighbors in parsed.get_all_neighbors(r=0.5)):
        raise ValueError("interatomic distance below 0.5 Å")
    if not np.allclose(parsed.lattice.parameters, structure.lattice.parameters, atol=1e-5, rtol=0):
        raise ValueError("cell changed after serialization")
    # CIF sorting can reorder sites. Compare periodic positions and species one to one.
    remaining = set(range(len(parsed)))
    for site in structure:
        delta = parsed.frac_coords - site.frac_coords
        nearby = np.flatnonzero(np.all(np.abs(delta - np.rint(delta)) < 1e-5, axis=1))
        index = next((i for i in nearby if i in remaining and
                      site.species.element_composition.almost_equals(
                          parsed[i].species.element_composition, rtol=0, atol=1e-5)), None)
        if index is None:
            raise ValueError("site occupancy or position changed during CIF export")
        remaining.remove(index)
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


def plan_decoration(base, host, dopant, max_atoms=200, requested_fraction=None):
    """Resolve exact counts before allocating a supercell."""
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
    from .supercell import find_supercell
    x = Fraction(str(requested_fraction if requested_fraction is not None else
                     base[partial[0]].species.get_el_amt_dict()[dopant]))
    if not 0 < x < 1 or any(abs(base[i].species.get_el_amt_dict()[dopant] - float(x)) > 1e-6
                            for i in partial):
        raise ValueError("requested fraction differs from selected orbit")
    count = x * len(partial)
    mult = count.denominator
    if len(base) * mult > max_atoms or len(partial) * mult > 64:
        raise ValueError(f"Exact fraction {x} needs determinant {mult}, {len(base)*mult} atoms "
                         f"and {len(partial)*mult} eligible sites (limits {max_atoms} atoms, 64 sites)")
    work = base.copy()
    if mult > 1:
        if mult <= 12:
            work.make_supercell(find_supercell(work.lattice, mult).matrix)
        else:
            # Keep planning cost bounded by distributing prime factors across short axes.
            scaling = [1, 1, 1]
            remaining = mult
            for divisor in range(mult, 1, -1):
                if any(divisor % i == 0 for i in range(2, int(divisor ** .5) + 1)):
                    continue
                while remaining % divisor == 0:
                    axis = min(range(3), key=lambda i: work.lattice.abc[i] * scaling[i])
                    scaling[axis] *= divisor
                    remaining //= divisor
            work.make_supercell(scaling)
    pool = [i for i, site in enumerate(work) if not site.is_ordered]
    if len(pool) != len(partial) * mult:
        raise ValueError("supercell changed eligible orbit count")
    for i in pool:
        work.replace(i, host)
    return work, pool, count.numerator, mult


def select_candidate(base, host, dopant, seed=0, max_atoms=200, requested_fraction=None):
    """Rank small exhaustive or seeded SQS-style searches of fractional sites."""
    work, pool, n, mult = plan_decoration(base, host, dopant, max_atoms, requested_fraction)
    total = comb(len(pool), n)

    if total <= 64:
        reps = build_enumerate(work, pool, dopant, host, n, max_configs=64)
        method = "enumeration"
    else:
        reps = build_sqs(work, pool, dopant, host, n, n_seeds=8, seed=seed)
        method = "seeded_sqs"
    evaluated = len(reps)
    from pymatgen.analysis.structure_matcher import StructureMatcher
    matcher = StructureMatcher(primitive_cell=False, scale=False, ltol=1e-5, stol=1e-4, angle_tol=1e-3)
    unique = []
    for rep in reps:
        if not any(matcher.fit(rep.structure, other.structure) for other in unique):
            unique.append(rep)
    reps = unique
    return reps, {"unique": len(reps), "seed": seed, "lattice_angstrom": work.lattice.matrix.tolist(),
                  "coverage": "all decorations in selected cell" if total <= 64 else "sampled",
                  "method": method, "possible_combinations": total,
                  "evaluated": evaluated, "pool_size": len(pool),
                  "dopant_count": n, "supercell_multiplier": mult,
                  "metric": "Warren-Cowley L1 (lower is more random)",
                  "scores": [float(r.score) for r in reps]}
