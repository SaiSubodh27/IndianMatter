"""compare_lib.py - reference implementation of every structure-comparison metric. pymatgen only, no network."""
from __future__ import annotations
import numpy as np
from collections import Counter
from pymatgen.core import Structure
from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
from pymatgen.analysis.structure_matcher import StructureMatcher
from pymatgen.analysis.local_env import CrystalNN
from pymatgen.analysis.diffraction.xrd import XRDCalculator

STRICT = dict(ltol=0.2, stol=0.3, angle_tol=5)      # pymatgen defaults
LOOSE = dict(ltol=0.3, stol=0.5, angle_tol=10)      # benchmark-style tolerances used in the literature
SWEEP = (0.001, 0.01, 0.05, 0.1)

def pct(gen, ref):
    return 100.0 * (gen - ref) / ref

def sg_sweep(s: Structure):
    out = {}
    for t in SWEEP:
        try:
            a = SpacegroupAnalyzer(s, symprec=t)
            out[t] = (a.get_space_group_number(), a.get_space_group_symbol())
        except Exception:
            out[t] = (None, None)
    return out

def stable_sg(s: Structure):
    """SG number that is constant over the widest run of tolerances (ties -> tighter tolerance)."""
    sw = sg_sweep(s); nums = [sw[t][0] for t in SWEEP]
    best, run, bestrun = nums[0], 1, 1
    for i in range(1, len(nums)):
        run = run + 1 if nums[i] == nums[i-1] else 1
        if run > bestrun: best, bestrun = nums[i], run
    return best, bestrun, len(set(nums)) > 1      # (number, tolerances agreeing, ambiguous?)

def prim_std(s: Structure, symprec=0.01):
    return SpacegroupAnalyzer(s, symprec=symprec).get_primitive_standard_structure()

def match(gen: Structure, ref: Structure, tol: dict):
    sm = StructureMatcher(**tol, primitive_cell=True, scale=True)
    ok = sm.fit(gen, ref)
    rms = sm.get_rms_dist(gen, ref) if ok else None
    return ok, (None if rms is None else {"rms": rms[0], "max_dist": rms[1]})

def lattice_errors(gen: Structure, ref: Structure, tol=LOOSE):
    """Per-axis % error after mapping gen into ref's setting WITHOUT rescaling volume."""
    sm = StructureMatcher(**tol, primitive_cell=False, scale=False)
    try:
        g2 = sm.get_s2_like_s1(ref, gen)
    except Exception:
        g2 = None
    if g2 is None:
        return None
    ga, ra = g2.lattice.abc, ref.lattice.abc
    gang, rang = g2.lattice.angles, ref.lattice.angles
    return {"a_pct": pct(ga[0], ra[0]), "b_pct": pct(ga[1], ra[1]), "c_pct": pct(ga[2], ra[2]),
            "alpha_deg": gang[0]-rang[0], "beta_deg": gang[1]-rang[1], "gamma_deg": gang[2]-rang[2]}

def volume_density(gen: Structure, ref: Structure):
    return {"vol_per_atom_pct": pct(gen.volume/len(gen), ref.volume/len(ref)),
            "density_pct": pct(gen.density, ref.density)}

def cn_profile(s: Structure):
    cnn = CrystalNN(); prof = Counter()
    for i, site in enumerate(s):
        try: prof[(site.specie.symbol, cnn.get_cn(s, i))] += 1
        except Exception: prof[(site.specie.symbol, -1)] += 1
    tot = sum(prof.values()); return {k: v/tot for k, v in prof.items()}

def cn_agreement(gen: Structure, ref: Structure):
    p, q = cn_profile(gen), cn_profile(ref)
    return sum(min(p.get(k, 0), q.get(k, 0)) for k in set(p) | set(q))     # 1.0 = identical CN distribution

def _profile(pattern, grid, sigma):
    y = np.zeros_like(grid)
    for x, i in zip(pattern.x, pattern.y):
        y += i * np.exp(-0.5 * ((grid - x) / sigma) ** 2)
    return y

def xrd_similarity(gen: Structure, ref: Structure, wavelength="CuKa", rng=(10, 90), step=0.02, sigma=0.15):
    """Cosine similarity of broadened Cu K-alpha patterns, plus matched-peak 2theta error."""
    calc = XRDCalculator(wavelength=wavelength)
    pg, pr = calc.get_pattern(gen, two_theta_range=rng), calc.get_pattern(ref, two_theta_range=rng)
    grid = np.arange(rng[0], rng[1], step)
    yg, yr = _profile(pg, grid, sigma), _profile(pr, grid, sigma)
    cos = float(yg @ yr / (np.linalg.norm(yg) * np.linalg.norm(yr) + 1e-12))
    # peak-position error for the 10 strongest reference peaks (nearest generated peak)
    order = np.argsort(pr.y)[::-1][:10]; errs = []
    for k in order:
        errs.append(float(np.min(np.abs(np.array(pg.x) - pr.x[k]))))
    return {"xrd_cosine": cos, "xrd_peak_mae_deg": float(np.mean(errs)), "xrd_peak_max_deg": float(np.max(errs))}

def compare(gen: Structure, ref: Structure):
    out = {"composition_match": gen.composition.reduced_formula == ref.composition.reduced_formula}
    sg_g, run_g, amb_g = stable_sg(gen); sg_r, run_r, amb_r = stable_sg(ref)
    out.update({"sg_gen": sg_g, "sg_ref": sg_r, "sg_match": sg_g == sg_r, "sg_gen_ambiguous": amb_g, "sg_ref_ambiguous": amb_r})
    if not out["composition_match"]:
        return out
    for name, tol in (("strict", STRICT), ("loose", LOOSE)):
        ok, d = match(gen, ref, tol); out[f"match_{name}"] = ok
        if d: out[f"rms_{name}"] = d["rms"]; out[f"maxdist_{name}"] = d["max_dist"]
    le = lattice_errors(gen, ref)
    if le: out.update(le)
    out.update(volume_density(gen, ref))
    out["cn_agreement"] = cn_agreement(gen, ref)
    out.update(xrd_similarity(gen, ref))                       # raw: sensitive to lattice-constant error
    g2 = gen.copy(); g2.scale_lattice(ref.volume / len(ref) * len(gen))      # same volume per atom as reference
    al = xrd_similarity(g2, ref)                                # aligned: isolates atomic arrangement
    out["xrd_cosine_aligned"] = al["xrd_cosine"]; out["xrd_peak_mae_aligned_deg"] = al["xrd_peak_mae_deg"]
    return out

# ---------------- outcome classification against a polymorph-aware reference set ----------------
def classify_outcome(gen: Structure, refs: list[dict], lat_exact=1.0, lat_good=3.0, eps=1e-6):
    """refs: [{"id": str, "structure": Structure, "is_target": bool}, ...] = ALL known polymorphs of the formula.
    IMPORTANT: assignment uses the STRICT matcher. The loose matcher (ltol .3, stol .5, angle 10) is known to
    match different structure types (tested: rock-salt ZnS 'matches' zincblende ZnS), so a loose-only match is
    reported as LOOSE-ONLY and counted as a failure in headline numbers.
    Labels: EXACT, GOOD, RIGHT-TOPOLOGY-WRONG-LATTICE, WRONG-POLYMORPH, LOOSE-ONLY, FAIL."""
    rows = []
    for r in refs:
        c = compare(gen, r["structure"]); c["ref_id"], c["is_target"] = r["id"], r["is_target"]; rows.append(c)
    strict = [c for c in rows if c.get("match_strict")]
    if not strict:
        return ("LOOSE-ONLY" if any(c.get("match_loose") for c in rows) else "FAIL"), rows
    tgt = [c for c in strict if c["is_target"]]
    if not tgt:
        return "WRONG-POLYMORPH", rows
    c = min(tgt, key=lambda x: x.get("rms_strict", 9e9))
    worst = max(abs(c.get(k, 0.0)) for k in ("a_pct", "b_pct", "c_pct"))
    if c["sg_match"] and worst <= lat_exact + eps: return "EXACT", rows
    if worst <= lat_good + eps:                    return "GOOD", rows
    return "RIGHT-TOPOLOGY-WRONG-LATTICE", rows
