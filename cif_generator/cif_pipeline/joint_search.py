"""Bounded joint decoration of symmetry-distinct fractional sublattices."""
from fractions import Fraction
from math import factorial, lcm
import itertools
import numpy as np
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
from .representation import _directed_shells, _shell_score


def _arrangements(counts):
    if len(counts) == 1:
        symbol, n = counts[0]
        yield (symbol,) * n
        return
    symbol, n = counts[0]
    total = sum(c for _, c in counts)
    for indices in itertools.combinations(range(total), n):
        chosen = set(indices)
        for tail in _arrangements(counts[1:]):
            it = iter(tail)
            yield tuple(symbol if i in chosen else next(it) for i in range(total))


def joint_candidates(base, spec, seed=0, max_atoms=200, max_sites=64, budget=32):
    if base.is_ordered:
        return [base.copy()], {"method": "already_ordered", "evaluated": 1}
    groups = SpacegroupAnalyzer(base).get_symmetrized_structure().equivalent_indices
    partial_groups = [g for g in groups if any(not base[i].is_ordered for i in g)]
    if not partial_groups:
        raise ValueError("no fractional orbits")
    declared = {}
    for op in [spec, *spec.co_dopants]:
        declared.setdefault(op.dopant_species, set()).add(Fraction(str(op.dopant_fraction)))
    fractions = []
    multiplier = 1
    for group in partial_groups:
        rows = []
        for i in group:
            amounts = base[i].species.get_el_amt_dict()
            if abs(sum(amounts.values()) - 1) > 1e-6:
                raise ValueError("vacancy ordering needs an explicit vacancy model")
            values = {}
            for el, v in amounts.items():
                choices = [x for x in declared.get(el, ()) if abs(float(x)-v) < 1e-7]
                values[el] = choices[0] if len(choices) == 1 else Fraction(str(v)).limit_denominator(1000000)
            # Derive the remaining host fraction exactly from the declared dopants.
            hosts = [el for el in values if el not in declared]
            if len(hosts) == 1:
                values[hosts[0]] = 1 - sum(v for el,v in values.items() if el != hosts[0])
            if any(v <= 0 for v in values.values()) or sum(values.values()) != 1:
                raise ValueError("cannot resolve exact site fractions")
            rows.append(values)
        if any(row != rows[0] for row in rows):
            raise ValueError("inconsistent occupancy within symmetry orbit")
        values = rows[0]
        for v in values.values():
            multiplier = lcm(multiplier, (v * len(group)).denominator)
        fractions.append(values)
    if len(base)*multiplier > max_atoms or sum(map(len,partial_groups))*multiplier > max_sites:
        raise ValueError(f"exact joint ordering requires multiplier {multiplier}; exceeds limits")
    work = base.copy()
    tags = [-1] * len(work)
    for j, group in enumerate(partial_groups):
        for i in group:
            tags[i] = j
    work.add_site_property("_joint_orbit", tags)
    if multiplier > 1:
        scale = [1, 1, 1]
        remaining = multiplier
        for factor in range(multiplier, 1, -1):
            if any(factor % k == 0 for k in range(2, int(factor**.5)+1)):
                continue
            while remaining % factor == 0:
                axis = min(range(3), key=lambda k: work.lattice.abc[k]*scale[k])
                scale[axis] *= factor
                remaining //= factor
        work.make_supercell(scale)
    orbit_tags = work.site_properties["_joint_orbit"]
    pools = [[i for i,t in enumerate(orbit_tags) if t == j] for j in range(len(fractions))]
    counts = []
    total = 1
    for pool, values in zip(pools, fractions):
        c = [(el, int(v*len(pool))) for el,v in sorted(values.items())]
        if sum(n for _,n in c) != len(pool):
            raise ValueError("noninteger joint site counts")
        count = factorial(len(pool))
        for _, n in c:
            count //= factorial(n)
        total *= count
        counts.append(c)
    rng = np.random.default_rng(seed)
    if total <= budget:
        combos = itertools.product(*[_arrangements(c) for c in counts])
        method = "enumeration"
    else:
        def samples():
            seen = set()
            for _ in range(budget * 20):
                item = tuple(tuple(rng.permutation([el for el,n in c for _ in range(n)])) for c in counts)
                if item not in seen:
                    seen.add(item)
                    yield item
                if len(seen) >= budget:
                    break
        combos = samples()
        method = "seeded_joint_sqs"
    shells = [_directed_shells(work, pool, 6.0) for pool in pools]
    orbit_of = {i: j for j, pool in enumerate(pools) for i in pool}
    cross = {}
    for distance, edges in _directed_shells(work, list(orbit_of), 6.0).items():
        for i, j in edges:
            a, b = orbit_of[i], orbit_of[j]
            if a != b:
                cross.setdefault((distance, a, b), []).append((i, j))
    probabilities = [{el: n/len(pool) for el,n in c} for pool,c in zip(pools,counts)]

    def cross_score(candidate):
        from collections import Counter
        score = 0.0
        for (_, a, b), edges in cross.items():
            observed = Counter((candidate[i].specie.symbol, candidate[j].specie.symbol) for i,j in edges)
            for x, px in probabilities[a].items():
                for y, py in probabilities[b].items():
                    score += abs(observed[x,y]/len(edges) - px*py)
        return score

    results = []
    for combo in combos:
        score = 0.0
        candidate = work.copy()
        for pool, assignment, shell, c in zip(pools, combo, shells, counts):
            for el, n in c:
                if 0 < n < len(pool):
                    indices = [i for i,s in zip(pool, assignment) if s == el]
                    score += _shell_score(shell, len(pool), indices)
            for i, el in zip(pool, assignment):
                candidate.replace(i, str(el))
        for site in candidate:
            site.properties.pop("_joint_orbit", None)
        score += cross_score(candidate)
        results.append((score, candidate))
    results.sort(key=lambda row: row[0])
    if not results:
        raise ValueError("no joint candidates")
    return [s for _,s in results], {"method": method, "seed": seed, "multiplier": multiplier,
        "possible_combinations": total, "evaluated": len(results), "orbit_counts": counts,
        "coverage": "exhaustive in selected cell" if total <= budget else "sampled",
        "metric": "per-orbit Warren-Cowley L1 plus cross-orbit pair deviation", "scores": [s for s,_ in results]}
