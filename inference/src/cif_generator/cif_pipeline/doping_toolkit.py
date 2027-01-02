"""doping_toolkit.py — tested reference implementations of every doped-path technique.

Provenance: this module consolidates the "07 — Every Technique in the Pipeline"
reference toolkit into the pipeline package so it can be tested by pytest and
consulted by the doped path (D1–D15). Every function here was RUN against the
MgO + Ni test host (Fm-3m, a = 4.21 Å); outputs are asserted in
tests/test_doping_toolkit.py and recorded in
cif_files/11_reports/doping_toolkit_validation.md.

Tested here: T14 fraction→multiplier, T15 supercell, T16 VCA, T17 enumeration
(pure Python, symmetry-deduplicated), T19 Ewald energy + Metropolis ordering +
pymatgen Ewald-ranked ordering, T21 relax wrapper (ASE calculator injected;
verified with EMT on Al as a stand-in), T22 round-trip, T24 SG sweep,
Shannon mismatch, CFSE/OSPE, spinel occupancy formula, Jahn–Teller lookup,
T13 charge-compensation arithmetic, and the build_doped glue over
vca / ordered_mc / enumeration.

NOT tested here (needs what this machine lacks): T18 SQS (icet requires
C++ build tools; pip install fails on this box — tests skip with a note),
T20 MACE single-point (MACE absent), enumlib-backed enumeration.

Known limits (be honest when using these numbers):
1. ewald_monte_carlo temperature scaling is ad-hoc (T*|E|*1e-3) — a search
   heuristic, not a calibrated Metropolis. Re-rank winners with MACE.
2. enumerate_orderings is O(raw x unique) StructureMatcher calls; keep raw
   below ~20 000. Above that use SQS or MC.
3. cfse_ospe ignores pairing energy and covalency — one ranking term, not a
   verdict.
4. jahn_teller_flag is a rule-of-thumb lookup, not a calculation.
5. make_sqs mixes only the host sublattice.
6. build_doped replicates along [m,1,1] — simple, not near-cubic. Replace for
   production.
7. charge_compensation is arithmetic only; it does not choose which ions to
   remove.
8. build_doped reports the aliovalent charge delta but does NOT build the
   compensating vacancies.
"""
from __future__ import annotations

from fractions import Fraction  # noqa: F401  (kept for API parity with doc)
from functools import lru_cache
from itertools import combinations
from math import comb

import numpy as np
from pymatgen.core import Structure, Lattice, Composition, Species
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
from pymatgen.analysis.structure_matcher import StructureMatcher
from pymatgen.analysis.ewald import EwaldSummation
from pymatgen.transformations.standard_transformations import OrderDisorderedStructureTransformation


# ---------- 1. fraction -> supercell multiplier (T14) ----------
def resolve_neat_fraction(x_target, sites_per_cell, max_atoms_cell=None, atoms_per_cell=None,
                          max_supercell=8, tol=0.01):
    """Return dict with (x_real, n_dopant, N_sites, multiplier) sorted by error then size.

    x_real = n/N where N = sites_per_cell * multiplier."""
    out = []
    for m in range(1, max_supercell + 1):
        N = sites_per_cell * m
        if atoms_per_cell and max_atoms_cell and atoms_per_cell * m > max_atoms_cell:
            break
        n = round(x_target * N)
        if n < 1:
            continue
        x_real = n / N
        out.append((x_real, n, N, m, abs(x_real - x_target)))
    exact = [o for o in out if o[4] <= tol]
    pick = exact[0] if exact else min(out, key=lambda o: (o[4], o[3]))
    return {"x_target": x_target, "x_real": pick[0], "n": pick[1], "N": pick[2],
            "multiplier": pick[3], "abs_error": pick[4], "within_tol": pick[4] <= tol}


# ---------- 2. VCA (disordered average structure, T16) ----------
def make_vca(structure: Structure, host: str, dopant: str, x: float) -> Structure:
    """Average host/dopant on one site. Oxidation-state-aware: when the host is
    present as a Species (e.g. Mg2+), the averaged species keeps the same oxi
    state (plain element keys do NOT match oxidized species and would no-op)."""
    s = structure.copy()
    oxi = next((site.specie.oxi_state for site in s
                if getattr(site.specie, "oxi_state", None) is not None
                and site.specie.symbol == host), None)
    if oxi is None:
        s.replace_species({host: {host: 1 - x, dopant: x}})
    else:
        from pymatgen.core import Species
        h, d = Species(host, oxi), Species(dopant, oxi)
        s.replace_species({h: {h: 1 - x, d: x}})
    return s


# ---------- 3. supercell + substitution helpers (T15) ----------
def make_supercell(structure: Structure, mult):
    s = structure.copy()
    s.make_supercell(mult)
    return s


def substitute_n(structure: Structure, host: str, dopant: str, idx_list):
    s = structure.copy()
    for i in idx_list:
        assert s[i].specie.symbol == host
        s.replace(i, dopant)
    return s


# ---------- 4. symmetry-deduplicated enumeration without enumlib (T17) ----------
def enumerate_orderings(supercell: Structure, host: str, dopant: str, n: int, max_raw=20000):
    sites = [i for i, s in enumerate(supercell) if s.specie.symbol == host]
    raw = comb(len(sites), n)
    if raw > max_raw:
        raise ValueError(f"{raw} raw configs > max_raw={max_raw}; use SQS or Ewald-MC")
    sm = StructureMatcher(ltol=0.01, stol=0.01, angle_tol=0.1,
                          primitive_cell=False, scale=False)
    uniq = []
    for combo in combinations(sites, n):
        cand = substitute_n(supercell, host, dopant, combo)
        if not any(sm.fit(cand, u) for u in uniq):
            uniq.append(cand)
    return uniq, raw


# ---------- 5. Ewald ranking and Metropolis ordering (T19) ----------
def ewald_energy(structure: Structure) -> float:
    return EwaldSummation(structure).total_energy


def ewald_monte_carlo(supercell: Structure, host: str, dopant: str, n: int,
                      steps=2000, T0=2.0, T1=0.05, seed=0, eligible_indices=None):
    """Metropolis swap MC on Ewald energy. supercell must carry oxidation states."""
    rng = np.random.default_rng(seed)
    # The caller may already have decorated the input. Reassign the entire
    # substitution pool so that every candidate has exactly n dopants.
    sites = [i for i, site in enumerate(supercell) if site.specie.symbol in (host, dopant)
             and (eligible_indices is None or i in eligible_indices)]
    if not sites or not 0 <= n <= len(sites):
        raise ValueError(f"Cannot place {n} dopants on {len(sites)} sites")
    charges = {supercell[i].specie.oxi_state for i in sites if supercell[i].specie.symbol == host}
    if not charges and n == len(sites):
        unchanged = supercell.copy()
        return unchanged, ewald_energy(unchanged)
    if len(charges) != 1:
        raise ValueError("Ewald ordering requires one host oxidation state")
    host_charge = charges.pop()
    dopant_charges = {supercell[i].specie.oxi_state for i in sites if supercell[i].specie.symbol == dopant}
    if len(dopant_charges) > 1:
        raise ValueError("Ewald ordering requires one dopant oxidation state")
    dopant_charge = next(iter(dopant_charges), host_charge)
    state = list(rng.choice(sites, size=n, replace=False))

    def build(sel):
        selected = set(sel)
        structure = supercell.copy()
        for i in sites:
            species = Species(dopant, dopant_charge) if i in selected else Species(host, host_charge)
            structure.replace(i, species, properties=supercell[i].properties)
        return structure

    # Isovalent permutations have identical point charges at every site.
    # Scoring a second permutation would give the same Ewald energy.
    if host_charge == dopant_charge or n in (0, len(sites)):
        initial = build(state)
        return initial, ewald_energy(initial)

    @lru_cache(maxsize=4096)
    def energy(selected):
        return ewald_energy(build(selected))

    E = energy(tuple(sorted(state)))
    best = (E, list(state))
    for k in range(steps):
        T = T0 * (T1 / T0) ** (k / max(steps - 1, 1))
        a = int(rng.integers(len(state)))
        pool = [i for i in sites if i not in state]
        if not pool:
            break
        new = list(state)
        new[a] = int(rng.choice(pool))
        En = energy(tuple(sorted(new)))
        if En < E or rng.random() < np.exp(-(En - E) / (T * abs(E) * 1e-3 + 1e-12)):
            state, E = new, En
            if E < best[0]:
                best = (E, list(state))
    return build(best[1]), best[0]


# ---------- 6. SQS via icet (T18; needs icet) ----------
def make_sqs(primitive: Structure, host: str, dopant: str, x: float, max_cells: int = 8,
             cutoffs=(6.0, 4.0), n_steps=3000, seed=0):
    """Special quasirandom structure. Only `host` sites are mixed; others stay fixed.

    max_cells = max supercell size in primitive cells. Requires icet (pip
    install icet needs C++ build tools)."""
    from icet import ClusterSpace
    from icet.tools.structure_generation import generate_sqs
    from pymatgen.io.ase import AseAtomsAdaptor
    prim = AseAtomsAdaptor.get_atoms(primitive)
    chem = [[host, dopant] if s.specie.symbol == host else [s.specie.symbol] for s in primitive]
    cs = ClusterSpace(prim, list(cutoffs), chem)
    # icet labels sublattices A, B, ... in order of first appearance of the
    # distinct allowed-species lists
    seen, conc = [], {}
    for c in chem:
        key = tuple(c)
        if key not in seen:
            seen.append(key)
    for i, key in enumerate(seen):
        name = chr(ord("A") + i)
        conc[name] = ({host: 1 - x, dopant: x} if key == (host, dopant) else {key[0]: 1.0})
    sqs = generate_sqs(cluster_space=cs, max_size=max_cells, target_concentrations=conc,
                       n_steps=n_steps, random_seed=seed)
    return AseAtomsAdaptor.get_structure(sqs)


# ---------- 7. charge compensation arithmetic (T13) ----------
def charge_compensation(host_ox: float, dopant_ox: float, n_dopant: float,
                        mobile_ox: float = None):
    """Net charge delta and number of mobile ions to remove (negative => add)."""
    delta = (dopant_ox - host_ox) * n_dopant
    if mobile_ox in (None, 0):
        return {"delta_charge": delta, "vacancies_of_mobile": None}
    return {"delta_charge": delta, "vacancies_of_mobile": delta / mobile_ox}


# ---------- 8. stoichiometry round trip (T22) ----------
def roundtrip_ok(structure: Structure, target: Composition, tol=0.03):
    got = structure.composition.fractional_composition
    want = Composition(target).fractional_composition
    worst = max(abs(got[e] - want[e]) / max(want[e], 1e-9) for e in want.elements)
    return worst <= tol, worst


# ---------- 9. symmetry sweep (T24) ----------
def sg_sweep(s: Structure, tols=(0.001, 0.01, 0.05, 0.1)):
    return {t: SpacegroupAnalyzer(s, symprec=t).get_space_group_symbol() for t in tols}


# ---------- 10. Ewald-ranked ordering of a VCA cell (pymatgen) ----------
def order_vca_ewald(vca_supercell: Structure, n_return=3):
    """vca_supercell must be a supercell of a disordered structure WITH oxidation states."""
    # replace_species can drop oxidation states; Ewald needs them — re-apply.
    oxi = {}
    for site in vca_supercell:
        for sp, _amt in site.species.items():
            if getattr(sp, "oxi_state", None) is not None:
                oxi[sp.symbol] = sp.oxi_state
    vca = vca_supercell.copy()
    if oxi:
        vca.add_oxidation_state_by_element(oxi)
    t = OrderDisorderedStructureTransformation(algo=OrderDisorderedStructureTransformation.ALGO_FAST)
    ranked = t.apply_transformation(vca, return_ranked_list=n_return)
    return [(r["structure"], r["energy"]) for r in ranked]


# ---------- 11. relaxation: ASE FIRE + FrechetCellFilter; calculator injected (T21) ----------
def relax(structure: Structure, calc, fmax=0.05, steps=500, rattle=0.0, seed=0):
    from ase.optimize import FIRE
    from ase.filters import FrechetCellFilter
    from pymatgen.io.ase import AseAtomsAdaptor
    atoms = AseAtomsAdaptor.get_atoms(structure)
    if rattle:
        atoms.rattle(stdev=rattle, seed=seed)
    atoms.calc = calc
    opt = FIRE(FrechetCellFilter(atoms), logfile=None)
    converged = opt.run(fmax=fmax, steps=steps)
    f = np.linalg.norm(atoms.get_forces(), axis=1).max()
    return (AseAtomsAdaptor.get_structure(atoms),
            {"converged": bool(converged), "steps": opt.get_number_of_steps(),
             "max_force": float(f),
             "e_per_atom": atoms.get_potential_energy() / len(atoms)})


# ---------- 12. site-preference ingredients (T11, T12, T09) ----------
_ROMAN = {4: "IV", 5: "V", 6: "VI", 7: "VII", 8: "VIII", 9: "IX", 12: "XII"}


def shannon_radius(symbol: str, ox: int, cn: int = 6, spin: str = ""):
    """Shannon effective ionic radius (A). pymatgen keys coordination by roman numerals."""
    sp = Species(symbol, ox)
    return sp.get_shannon_radius(_ROMAN[cn], spin) if spin else sp.get_shannon_radius(_ROMAN[cn])


def shannon_mismatch(dopant: str, d_ox: int, host: str, h_ox: int, cn: int = 6):
    rd, rh = shannon_radius(dopant, d_ox, cn), shannon_radius(host, h_ox, cn)
    return {"r_dopant": rd, "r_host": rh, "mismatch_pct": round(100 * (rd - rh) / rh, 1)}


def _fill_energy(level_energies, n, high_spin):
    """level_energies: one entry per orbital, ascending. Fill n electrons."""
    orbs = sorted(level_energies)
    if high_spin:                          # Hund: single occupancy first, then pair
        first = min(n, len(orbs))
        return sum(orbs[:first]) + sum(orbs[:max(n - len(orbs), 0)])
    e, rem = 0.0, n                        # low spin: pair the lowest orbitals first
    for o in orbs:
        k = min(rem, 2)
        e += k * o
        rem -= k
    return e


def cfse_ospe(d_electrons: int, high_spin: bool = True):
    """CFSE (units of delta_oct) for octahedral and tetrahedral; delta_tet = 4/9 delta_oct.
    OSPE = CFSE_oct - CFSE_tet (more negative = prefers octahedral). Pairing energy ignored."""
    oct_orbs = [-0.4] * 3 + [0.6] * 2
    tet_orbs = [-0.6 * 4 / 9] * 2 + [0.4 * 4 / 9] * 3
    co = _fill_energy(oct_orbs, d_electrons, high_spin)
    ct = _fill_energy(tet_orbs, d_electrons, high_spin)
    return {"CFSE_oct": round(co, 3), "CFSE_tet": round(ct, 3), "OSPE": round(co - ct, 3)}


def spinel_site_occupancy(A: str, B: str, lam: float):
    """(A_{1-l} B_l)_tet [A_l B_{2-l}]_oct O4 -> occupancy per tet and per oct site."""
    return {"tet": {A: 1 - lam, B: lam}, "oct": {A: lam / 2, B: 1 - lam / 2}}


def jahn_teller_flag(d_electrons: int, high_spin: bool = True):
    """Octahedral site. strong: degenerate eg occupation; weak: degenerate t2g;
    none otherwise. Rule-of-thumb lookup, not a calculation."""
    strong = {(4, True), (9, True), (9, False), (7, False)}
    weak = {(1, True), (2, True), (1, False), (2, False), (4, False), (5, False),
            (6, True), (7, True)}
    k = (d_electrons, high_spin)
    return "strong" if k in strong else "weak" if k in weak else "none"


# ---------- 13. glue: one entry point choosing the representation ----------
def build_doped(primitive: Structure, host: str, dopant: str, x_target: float, host_ox: int,
                dopant_ox: int, representation: str = "sqs", max_atoms: int = 64, seed: int = 0):
    """representation: 'vca' | 'ordered_mc' | 'enumeration' | 'sqs'. Returns (structure, report)."""
    n_host_prim = sum(1 for s in primitive if s.specie.symbol == host)
    frac = resolve_neat_fraction(x_target, n_host_prim, atoms_per_cell=len(primitive),
                                 max_atoms_cell=max_atoms, max_supercell=max_atoms)
    rep = {"x_target": x_target, **frac, "representation": representation}
    if dopant_ox != host_ox:   # aliovalent: report what must be compensated (does NOT build it)
        rep["charge_delta_per_cell"] = (dopant_ox - host_ox) * frac["n"]
        rep["needs_compensation"] = True
    if representation == "vca":
        s = make_vca(primitive, host, dopant, frac["x_real"])
    else:
        # supercell with N host sites: simple diagonal along a (see limit #6)
        sc = make_supercell(primitive, [frac["multiplier"], 1, 1])
        if representation == "sqs":
            s = make_sqs(primitive, host, dopant, frac["x_real"],
                         max_cells=frac["multiplier"], seed=seed)
        elif representation == "enumeration":
            uniq, raw = enumerate_orderings(sc, host, dopant, frac["n"])
            s = uniq[0]
            rep["n_unique"] = len(uniq)
            rep["n_raw"] = raw
        elif representation == "ordered_mc":
            sc.add_oxidation_state_by_element({host: host_ox, dopant: dopant_ox,
                                               **{e.symbol: -2 for e in sc.composition.elements
                                                  if e.symbol not in (host, dopant)}})
            s, rep["ewald_energy"] = ewald_monte_carlo(sc, host, dopant, frac["n"], seed=seed)
        else:
            raise ValueError(representation)
    rep["is_ordered"] = s.is_ordered
    rep["natoms"] = len(s)
    rep["composition"] = str(s.composition)
    rep["sg_sweep"] = sg_sweep(s)
    return s, rep
