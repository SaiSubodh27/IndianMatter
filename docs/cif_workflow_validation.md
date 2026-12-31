# CIF workflow validation

The recorded run used 20 distinct cached Materials Project CIFs. It checked S1 input, S2 recognition, S3 classification, and CIF round-trip matching. This is a pipeline smoke test, not independent scientific validation.

Round-trip matches 20/20.
S2 recognized 20/20.
Matched reference E_hull comparisons 20.
Mean absolute E_hull difference 0.0037 eV/atom. Values may reflect different reference selection or fallback processing.

| Property | Observed status | Count |
| --- | --- | --- |
| activation_energy | calculated | 20 |
| band_gap | estimated | 20 |
| bulk_modulus | estimated | 20 |
| compressibility | estimated | 20 |
| density | calculated | 20 |
| ehull | estimated | 20 |
| formation_energy | unavailable | 20 |
| fracture_toughness | estimated | 20 |
| ionic_conductivity | calculated | 20 |
| is_stable | estimated | 20 |
| num_sites | calculated | 20 |
| poisson_ratio | estimated | 20 |
| shear_modulus | estimated | 20 |
| volume | calculated | 20 |
| youngs_modulus | estimated | 20 |

The raw run predates the lithium-only IonCast guard. Its numerical IonCast outputs for lithium-free CIFs are out of domain and must be discarded. Native CrystalFormer checkpoints could not be executed because the model source was missing. Estimated properties are heuristics. Formation energy was unavailable. Reference values and exact IDs are in cif_reference_comparison.json.

Re-run with python scripts/validate_workflows.py --count 20, then python scripts/compare_workflow_validation.py. The first command may query the configured Materials Project service and can take a long time.
