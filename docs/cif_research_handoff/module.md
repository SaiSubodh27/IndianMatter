# Module contracts and repository mapping

All additions below are proposed. Existing filenames identify integration points and do not establish complete capability.

| Module | Existing integration points | Planned contract |
|---|---|---|
| Recognition | recognition.py, recognition_llm.py, classify.py | ChemicalSpec with raw text, exact composition, fraction basis, constraints, alternatives and provenance per field. |
| Chemistry | site_preference.py, general_doping.py, intent.py, regime.py | ChemistryHypothesis with oxidation assignments, compensation, applicability and unresolved questions. |
| Retrieval | search_external.py, search_internal.py, reference_fetch.py; backend database routes | ProviderSearchResult with FOUND, NO_MATCH, UNAVAILABLE or ACCESS_RESTRICTED, records and coverage. |
| Parent selection | parents.py, doping.py, family.py, matching.py | ParentHypothesis with source record, original structure, phase relevance and selected orbit alternatives. |
| Standardization | symmetry_utils.py, symmetry_matrix.py, matching.py | Comparison structure plus transformation and site mapping. Preserve the original artifact. |
| Generation | generate.py, geometry.py, spinel_build.py, symmetry_paths.py | Candidate batch with generator version, cell composition, seed, constraints and failure reasons. |
| Substitution | doping.py, dopant_pipeline.py, general_doping.py | Validated site operations applied to a parent copy, including co-dopants and explicit defect semantics. |
| Supercell planning | fractions.py, supercell.py, candidate_search.py | Exact counts, determinant, matrix, image-distance checks and explicit approximation status. |
| Configurations | representation.py, ordering.py, doping_toolkit.py | Candidate families, objective definitions, coverage, deduplication and bounded search provenance. |
| Relaxation | relax.py, mlip.py | Model capabilities, settings, trajectory, convergence measurements and failure state. |
| Validation | validate.py, validation.py, filter_rules.py, candidate_search.py | Shared check results with applicability, evidence, units and impact on requested designation. |
| Ranking | orchestrator.py, representation.py | Eligible comparison groups and ranked alternatives with ties and explanations. Add a shared ranking module after contract review. |
| Persistence | backend/routes/workflow_routes.py, provenance.py, cache.py | Durable jobs, candidate lineage, immutable artifacts, stage attempts, cancellation and versioned cache scope. |
| API and UI | cif_generator/webapp.py, backend/routes/cif_routes.py, frontend/src/pages/cif/CIFGenerationPage.tsx | Job progress, clarification choices, candidate comparisons, output designation and actual check results. |
| Advanced analysis | backend/routes/transport_router.py and relevant property services | Separate optional capabilities for DFT, migration, graphs and properties, each with tested model coverage. |

Paths in the first twelve rows are relative to cif_generator/cif_pipeline unless specified otherwise.

## Proposed shared records

ChemicalSpec
- spec_id, raw_input, exact element amounts, concentration basis, user constraints and unresolved variables.
- Each inferred field records its origin and confirmation state.

Hypothesis
- hypothesis_id, spec_id, parent candidate, phase, charge model, selected orbit, defect model and representation.
- No hypothesis silently replaces the original request.

Candidate
- candidate_id, hypothesis_id, parent artifact, current artifact, transformation history, seed and algorithm versions.
- requested and achieved composition, eligible site counts and vacancy mapping.
- candidate_family, search budget and coverage.

CheckResult
- check_name, version, status, applicability, measured value, units, threshold source, evidence and remediation.
- Severity depends on the requested output and material domain.

EnergyRecord
- candidate_id, total energy, atom count, units, method, checkpoint, settings, charge, spin and reference set.
- comparison_group_id prevents comparisons across incompatible references.

Job
- job_id, owner_id, spec_id, state, attempts, budgets, checkpoint references and completion event.
- States include queued, running, needs_input, partially_completed, succeeded, failed and cancelled.
- A candidate failure does not automatically fail the whole search.

## Acceptance and export

Maintain separate facts for parseability, composition agreement, geometry screening, relaxation and experimental support. The proposed E0–E5 labels in the research source must be documented as internal designations. Experimental support is independent provenance rather than an automatic upgrade from a computational level.

average_structure.cif may contain partial occupancy. initial_candidate.cif is explicit but unrelaxed. relaxed_candidate.cif requires measured convergence. Failed or incomplete candidates may be retained as diagnostic artifacts but must not occupy the accepted-result field.

The package should include original parent, working parent, candidate alternatives, validation, site analysis, comparable energies, provenance and calculation settings. Optional trajectory, graph and migration artifacts appear only when produced. Missing artifacts should have a reason in the manifest.

## Implementation review checklist

- Can every decision be traced to input, observation, mathematical derivation or model inference?
- Can each source failure be distinguished from absence of a matching structure?
- Is the original parent recoverable after every transformation?
- Are charge compensation and approximation explicit?
- Are orbit membership and non-substituted species conserved?
- Is a randomness objective kept distinct from an energy objective?
- Are all exported forms tested against their actual serialized content?
- Can a stale cache bypass a new validation version?
- Can a job resume without duplicate external actions?
- Are UI statuses derived from recorded events instead of a static success timeline?
- Are unavailable advanced capabilities visible without fabricated values?
