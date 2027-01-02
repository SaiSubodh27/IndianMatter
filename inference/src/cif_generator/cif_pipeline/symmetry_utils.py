"""Space-group tolerance sweep (P8).

A single symprec (0.1 by default) can report HIGHER symmetry than is real,
merging small distortions that matter (Jahn-Teller, octahedral tilts). This
module reports the space group across several tolerances and flags ambiguity.

Example:
    >>> from pymatgen.core import Lattice, Structure
    >>> s = Structure.from_spacegroup("Fm-3m", Lattice.cubic(5.64),
    ...                               ["Na", "Cl"], [[0,0,0],[0.5,0.5,0.5]])
    >>> stable_sg(s)[0]          # doctest: +SKIP
    'Fm-3m'
"""

from __future__ import annotations

from typing import Dict, Optional, Tuple

DEFAULT_TOLS = (0.001, 0.01, 0.05, 0.1)


def sg_sweep(structure, tols=DEFAULT_TOLS) -> Dict[str, Dict[str, Optional[int]]]:
    """Space group at each symprec: {tol_str: {"symbol": str|None, "number": int|None}}.

    A tolerance where spglib fails yields {"symbol": None, "number": None}
    rather than raising — a failed analysis is data, not an error.
    """
    from pymatgen.symmetry.analyzer import SpacegroupAnalyzer
    out: Dict[str, Dict[str, Optional[int]]] = {}
    for tol in tols:
        try:
            sga = SpacegroupAnalyzer(structure, symprec=tol)
            out[str(tol)] = {
                "symbol": sga.get_space_group_symbol(),
                "number": sga.get_space_group_number(),
            }
        except Exception:
            out[str(tol)] = {"symbol": None, "number": None}
    return out


def stable_sg(structure, tols=DEFAULT_TOLS) -> Tuple[Optional[str], Optional[int], bool]:
    """(symbol, number, symmetry_ambiguous).

    Picks the space group that is constant over the WIDEST tolerance range,
    not the loosest one. symmetry_ambiguous is True when the sweep does not
    agree on a single (symbol, number) across all tolerances.
    """
    sweep = sg_sweep(structure, tols)
    # Count runs: which (symbol, number) spans the most consecutive tolerances
    best_key, best_run, cur_key, cur_run = None, 0, None, 0
    for tol in sorted(sweep, key=float):
        entry = sweep[tol]
        key = (entry["symbol"], entry["number"])
        if key == cur_key:
            cur_run += 1
        else:
            cur_key, cur_run = key, 1
        if cur_key[0] is not None and cur_run > best_run:
            best_key, best_run = cur_key, cur_run
    distinct = {(v["symbol"], v["number"]) for v in sweep.values()}
    ambiguous = len([d for d in distinct if d[0] is not None]) > 1
    return best_key[0], best_key[1], ambiguous
