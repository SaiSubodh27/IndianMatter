# CIF implementation status

## Implemented on the main generation route

- Preserve case-sensitive formulas, reject unresolved nonstoichiometry and ambiguous oxide names, and retain Gemini recognition and classification reviews.
- Record immutable requested composition, conditional charge evidence, provider outcomes, source records and selected artifact hashes.
- Check parent composition and validate retrieved, generated and cached structures before accepting exports.
- Plan exact single-orbit substitutions with bounded supercells. Distinguish exact decimals from rational fractions. Preserve spectators and verify serialized site occupancies and lattice.
- Enumerate small searches or sample seeded configurations using periodic Warren–Cowley correlations. Deduplicate equivalent structures and report coverage.
- Display recorded evidence alongside the workflow trace in the generation page.

## Boundaries

- Fractional occupancy is an average-structure representation. It does not calculate an electronic virtual-crystal potential.
- Ordered joint co-doping and multiple fractional orbits require a separate joint search. The main route abstains when it cannot produce a supported ordered result.
- Radius and oxidation evidence are heuristic. Randomness scores do not establish thermodynamic stability.
- Full candidate artifact storage, restart-safe durable execution, cross-route unification, independently validated MLIP ranking and uncertainty, DFT, transport and research recovery benchmarks remain follow-up work under the gates in plan.md.
- Live provider availability, real checkpoint convergence and production notification delivery require environment-specific verification. Offline tests cannot establish those capabilities.

## Verification

Run the Python tests with LLM_RECOGNITION=off for offline contracts, then run npm run typecheck and npm run build in frontend. Real-provider and checkpoint tests should be separate and must record credentials through environment configuration only.
