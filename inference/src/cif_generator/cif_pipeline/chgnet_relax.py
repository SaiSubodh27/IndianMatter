"""Independent CHGNet relaxation of a copy of the selected initial structure."""
import os
from threading import Lock
import numpy as np

_LOCK = Lock()
_CALCULATORS = {}


def relax_chgnet(structure, fmax=0.05, steps=200):
    if os.getenv("CHGNET_ENABLED", "1").lower() in ("0", "false", "off"):
        return {"status": "disabled"}
    if not structure.is_ordered:
        return {"status": "not_applicable", "reason": "integer occupancy required"}
    try:
        # CHGNet 0.1.x imports ExpCellFilter from its old ASE location.
        import ase.constraints
        from ase.filters import ExpCellFilter
        if not hasattr(ase.constraints, "ExpCellFilter"):
            ase.constraints.ExpCellFilter = ExpCellFilter
        from chgnet.model.model import CHGNet
        from chgnet.model.dynamics import CHGNetCalculator
        from pymatgen.io.ase import AseAtomsAdaptor
        from ase.optimize import FIRE
        from ase.filters import ExpCellFilter
        device = os.getenv("CHGNET_DEVICE", "cpu")
        version = os.getenv("CHGNET_VERSION", "")
        with _LOCK:
            key = (version, device)
            if key not in _CALCULATORS:
                model = CHGNet.load(model_name=version) if version else CHGNet.load()
                _CALCULATORS[key] = CHGNetCalculator(model=model, use_device=device)
            atoms = AseAtomsAdaptor.get_atoms(structure.copy())
            atoms.calc = _CALCULATORS[key]
            opt = FIRE(ExpCellFilter(atoms), logfile=None)
            optimizer_converged = bool(opt.run(fmax=fmax, steps=steps))
            forces = atoms.get_forces()
            max_force = float(np.linalg.norm(forces, axis=1).max())
            energy = float(atoms.get_potential_energy())
            if not np.isfinite([max_force, energy]).all():
                raise ValueError("non-finite energy or force")
            result = AseAtomsAdaptor.get_structure(atoms)
            from .candidate_search import checked_cif
            cif = checked_cif(result, structure.composition, require_ordered=True)
            from importlib.metadata import version as package_version
            return {"status": "converged" if optimizer_converged and max_force <= fmax else "unconverged",
                    "model": "CHGNet", "version": version or "package_default",
                    "package_version": package_version("chgnet"), "device": device,
                    "energy_eV": energy, "energy_eV_per_atom": energy / len(result),
                    "max_force_eV_A": max_force, "steps": opt.nsteps,
                    "cif": cif}
    except Exception as exc:
        return {"status": "unavailable", "reason": type(exc).__name__}
