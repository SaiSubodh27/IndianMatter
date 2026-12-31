# CIF doping candidate workflow

1. Recognize the requested composition. With Gemini configured, independently review the input and record up to five suggestions in `S2_gemini_recognition`. The local parser remains authoritative. A formula obtained only from the model requires confirmation.
2. Classify the request as doped or undoped locally. Gemini independently checks the classification in `S3_gemini_classification`. Conflicts or ambiguity require an explicit user classification. Provider failures are recorded and the local result is used.
3. Search for an existing CIF. For a doped request without a match, resolve the parent from configured sources or the parent-generation fallback.
3. Identify symmetry-distinct host sites. Existing family rules and coordination evidence guide site selection. The trace includes approximate anion coordination and Shannon-radius comparisons using default oxidation states. Missing radii and uncertain sites need review.
4. Build the fractional VCA representation for the selected site. The original VCA CIF is retained in the result.
5. For ordered output with a single dopant and one fractional orbit, construct an integer-composition supercell. Enumerate up to 64 configurations. Larger pools use eight seeded SQS-style samples, subject to the 200-atom and 64-site limits. Rank by the implemented Warren–Cowley deviation. This measures randomness, and does not establish thermodynamic stability.
6. Pass the selected structure to the existing relaxation and validation stages. The trace reports the search method, number of possible combinations, number evaluated, scores, and any fallback. Co-doping or unsupported sizes use the existing ordering path. Review warnings and relaxation status before using the CIF.

The S9 gate checks the requested substitution, occupancy, finite cell and coordinates,
minimum separation, and the composition of the serialized CIF. Ordered output
requires integer sites. Export uses P1 to preserve the selected decoration.
The final export is checked again after relaxation. Failed gates and unconverged
relaxation return no accepted CIF. Charge and symmetry checks can still produce
warnings. A passing structural check does not prove physical stability.

The candidate search varies decorations on the selected orbit. It does not enumerate all possible phases, oxidation states, defects or site assignments. The seeded search does not guarantee a global optimum. A fractional VCA CIF is an average-occupancy representation and may not be suitable for atomistic relaxation.

## Optional recognition provider

Set these environment variables on the backend and restart it. Keep the key in a server-side secret store or ignored local `.env` file.

```dotenv
LLM_RECOGNITION=on
LLM_PROVIDER=gemini
LLM_MODEL=<model ID available to your account>
LLM_API_KEY=<server-side API key>
LLM_CANDIDATE_REVIEW=on
LLM_CLASSIFICATION_CHECK=on
```

Use `LLM_PROVIDER=grok` for Grok. Provider presets select their OpenAI-compatible chat endpoint. To use a custom endpoint, leave `LLM_PROVIDER` unset and set `LLM_API_BASE` and `LLM_MODEL` instead. Provider presets take precedence over `LLM_API_BASE`.

With the Gemini provider and a key configured, recognition and candidate review
default to on. Classification review defaults to on for configured providers.
Recognition and classification send user input on each request. Candidate
review sends limited structural information when generation reaches that stage.
Calls may incur charges and disclose materials data to the provider. Local
candidate scoring remains deterministic. Configure the API key in the deployment
secret store separately. Never commit it to Git.

## Gemini review

The system prompts live in `cif_generator/cif_pipeline/recognition_llm.py` as
`RECOGNITION_SYSTEM` and `CANDIDATE_SYSTEM`. Recognition extracts explicit
formulas or unambiguous names and requests confirmation. It does not produce a
complete structured doping specification. The existing classifier resolves that.

With `LLM_CANDIDATE_REVIEW=on`, the backend sends up to eight ranked candidates'
formulas, lattice lengths, dopant fractional positions (up to 32 per candidate),
scores, search coverage and site evidence. This can disclose unpublished
materials data to the provider. Disable review if that is inappropriate.
The response is validated for valid candidate IDs and recorded in
`S9_candidate_review`. It is advisory and cannot override the local ranking.
Provider errors leave the local result unchanged. Review incurs an extra API call.

## Execution details

The main entry point is `orchestrator.run_pipeline`. A cache hit or matching
database record can return before generation. Explicit representation sweeps
use their own path. The default ordered path builds the selected fractional
structure, then invokes `candidate_search.select_candidate` when validation
passes and a single mixed orbit is supported. The smallest denominator of the
total dopant count determines the supercell multiplier, up to the precision and
size limits. Replication uses the shortest lattice axis. The search evaluates
every decoration when there are at most 64 combinations and otherwise evaluates
eight seeded random decorations. This is SQS-style sampling, with no guarantee
of an optimized SQS. The ranking uses the implemented Warren–Cowley score.

The result proceeds to MACE relaxation where available and applicable, followed
by the existing validation checks. The result includes the original fractional
CIF and trace. Relaxation can be skipped or fail. Inspect the result status and
validation report. No DFT calculation runs in this path.
