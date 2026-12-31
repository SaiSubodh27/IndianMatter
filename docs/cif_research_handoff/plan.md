# Implementation plan for the research pipeline

Status is proposed. No application changes or new tests were executed for this handoff.

## Design objective

Return a reproducible set of structural hypotheses. Each candidate carries its requested and achieved composition, parent, transformations, checks, uncertainty and calculation settings. A single selected CIF is a view over that set. Preserve alternative polymorphs, charge models and arrangements when the evidence does not distinguish them.

Route A retrieves a verified existing structure. Route B modifies a supported parent or prototype. Route C performs structure prediction. Doped versus undoped is a chemical attribute used within routing. It does not alone determine whether a parent or generator is suitable.

## Delivery sequence and acceptance gates

| Phase | Proposed work | Completion evidence |
|---|---|---|
| 0 | Inventory every active entry point, installed model, checkpoint, provider and job store. Compare main and dedicated doping paths. | A route map with capabilities marked implemented, tested, unavailable or unknown. |
| 1 | Introduce immutable chemical specifications, hypothesis IDs, candidate IDs and structured validation outcomes. Preserve exact decimal strings. | Round-trip specifications retain input meaning, uncertainty and user choices. |
| 2 | Centralize validation and acceptance for retrieved, generated, ordered and average structures. | Identical candidates receive equivalent decisions across entry points. Invalid artifacts cannot gain an accepted status through cache or alternate APIs. |
| 3 | Build provider outcome contracts, source provenance, parent hypothesis retention and structure-based deduplication. | Provider outages remain distinct from no match. Equivalent cells merge provenance without losing polymorphs. |
| 4 | Implement exact counts, joint sublattice constraints, cell shape selection and separate candidate families. | Composition and selected orbit are preserved for all generated candidates. Search coverage and limits are recorded. |
| 5 | Audit and replace the SQS objective where necessary, add optimized SQS adapters and symmetry-reduced enumeration. | Independent reference calculations validate correlations and symmetry counts. |
| 6 | Add model capability checks, bounded relaxation, independent potential evaluation and compatible energy grouping. | Real checkpoint smoke tests and force/convergence checks succeed on the declared domain. |
| 7 | Rank eligible candidates, retain uncertainty ties and package evidence. | Every winner has a reproducible selection explanation and alternatives. |
| 8 | Add optional DFT, transport, graph exports and research benchmarks. | Each advanced designation has calculation evidence and an independent reference comparison. |

Do not rename the whole package at once. Add shared contracts and replace one route at a time behind an explicit versioned option. Keep compatibility serialization at the API boundary. Checkpoint every expensive stage before advancing.

## Balancing edge cases

Separate four decisions for each check
1. Is the check applicable to this material and representation?
2. Was it actually evaluated with adequate inputs?
3. Did it pass, fail or remain inconclusive?
4. Does the requested output designation require it?

Use pass, fail, warning, inconclusive, unavailable and not_applicable. A missing model must not become a pass. A chemical heuristic should not be promoted to a universal hard rejection.

| Edge case | Proposed behavior | Evidence required |
|---|---|---|
| CO versus Co, NO versus No | Preserve case and surface alternatives when context is ambiguous. | Original text, parsed tokens and chosen interpretation. |
| Unknown x or delta | Pause dependent calculations. Allow a finite user-requested parameter sweep. | Values or explicit ranges and budget. |
| wt%, at% and site% | Require a concentration basis before conversion. | Conversion inputs and exact fractions. |
| 0.33 versus 1/3 | Preserve exact input. Offer approximation as a separate choice. | Requested fraction, achieved fraction and error. |
| Fractional composition without explicit doping | Retain defect, solid-solution and substitution hypotheses. | User context and parent evidence. |
| Gemini disagrees or times out | Record its status. Explicit user constraints remain authoritative. Pause unresolved chemistry, allow unambiguous local parsing to continue with a warning. | Separate local and provider verdicts. |
| Metals and covalent solids | Skip inappropriate ionic heuristics. | Applicability reason. |
| Mixed valence | Enumerate bounded oxidation hypotheses. Avoid assigning every element one charge by default. | Charge balance and site-dependent evidence. |
| Aliovalent substitution | Propose vacancy, redox or electronic compensation separately. | Original formula preserved and each modified hypothesis identified. |
| Partial occupancy or vacancies | Accept valid average occupancy where requested. Require an explicit ordered realization before an ordered-only model. | Vacancy convention and total counts. |
| Missing Shannon radius or bond-valence parameters | Return unavailable and continue with other evidence. | Parameter coverage and assumptions. |
| Several parent polymorphs | Retain relevant alternatives and phase conditions. | Source, temperature, pressure and selection rule. |
| Provider timeout or restricted access | Record incomplete search coverage. Retry only transient errors. | Per-source outcomes and retrieval time. |
| Duplicate CIFs | Match structures with composition and magnetic context. | Merge map retaining original records. |
| Dilute doping exceeds atom budget | Return an unresolved exact request and bounded alternatives. | Minimum determinant and required atom count. |
| Several sublattices or co-dopants | Solve simultaneous integrality and occupancy constraints. | Per-orbit counts, conserved species and compensation. |
| Random disorder versus clustering | Generate separate families. | Family-specific objective and search coverage. |
| Nonconvergence or unsupported MLIP | Keep a diagnostic artifact with an explicit unrelaxed status. Withhold the relaxed designation. | Failure reason, trajectory and model capabilities. |
| Large geometry change after relaxation | Reclassify symmetry and topology, retaining the initial parent link. | Before/after comparisons. |
| Incompatible energies | Separate comparison groups. | Method, checkpoint, references, corrections, charge and magnetic settings. |
| Candidate energies within uncertainty | Retain tied alternatives. | Uncertainty basis and ranking explanation. |
| Restart, cancellation or duplicate request | Resume committed stages, honor cancellation and prevent duplicate completion events. | Job attempt IDs and persistent event history. |
| No successful candidates | Return a completed unsuccessful report. | Failure counts and explored scope. |

## Scientific corrections to prioritize

The existing SQS score deserves an independent audit before further claims. In representation.py, dopant-dopant pairs and pairs touching a dopant use different counting conventions. Verify directed neighbor probabilities, periodic image multiplicities and shell construction against a reference. Do not calibrate downstream ranking against an unverified objective.

The current denominator-limited fraction conversion is not a general exact-stoichiometry solution. Store Fraction values from input strings, then calculate D_min = q / gcd(q, m) for a reduced fraction p/q and m eligible sites. Combine independent orbit constraints through an LCM and verify the complete integer system when vacancies or charge constraints couple them.

Inspect occupancy requirements by representation. Requiring every site to sum to one would reject legitimate vacancy averages. Ordered vacancy structures can omit the vacant atomic site while preserving a separate parent-site mapping.

Retain the recent P1 export and round-trip checks. Compare composition against the immutable requested hypothesis as well as the intermediate VCA. Matching the VCA alone cannot reveal an earlier interpretation error.

Check validation on database and cache paths. Main-route generated-output checks do not establish equivalent guarantees for every early return.

## Resource and retry policy

Set limits per job for provider calls, wall time, atoms, candidates, relaxation steps and GPU memory. Persist used and remaining budget. Keep current caps as explicit temporary capability limits until benchmarked.

Retry timeouts and rate limits with bounded backoff and provider guidance. Do not retry invalid chemistry unchanged. Repair serialization without changing coordinates. For invalid geometry, choose another candidate or generator. Any change of composition, charge model or requested phase creates a new hypothesis.

Always report raw combinations, symmetry-unique combinations when known, evaluated candidates and discarded candidates. Exhaustive means exhaustive only within the stated fixed hypothesis and cell.

## Validation plan for the future implementer

Build table-driven cases for capitalization, ambiguous names, nested formulas, unresolved variables, percentages, exact decimals and malformed provider JSON. Add property tests for atom counts, co-dopant conservation, primitive/conventional equivalence and CIF round-trips.

Use NaCl, Si, Fe, Fe3O4, TiO2, BaTiO3, LiFePO4, dilute and 50% Mn-substituted LiFePO4, mixed spinels, yttria-stabilized zirconia, variable ceria, layered mixed-metal oxides and disordered electrolytes. Expected behavior may be abstention or unavailable, rather than an accepted CIF.

Separate offline contracts, real-provider smoke tests, real-checkpoint tests and research evaluation. Include timeout, worker crash, duplicate callback, cross-user artifact access and notification delivery failures.

For recovery benchmarks disable exact retrieval and cache reuse. Group splits by parent, sample and structural family. Record pretrained-data overlap where known. Report failures, abstentions, runtime and confidence intervals. Do not convert a 10–20 compound smoke test into a claim of general scientific accuracy.

## Completion definition

The first research release supports verified retrieval and a documented single-substitution domain, preserves all artifacts and explains every rejection. Multi-sublattice SQS, model ensembles, DFT and transport are separate completion gates. Each may be unavailable without invalidating the supported core.
