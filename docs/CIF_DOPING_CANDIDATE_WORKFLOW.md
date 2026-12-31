# CIF doping candidate workflow

1. Recognize the requested composition and resolve the host, substituting species and fraction. An optional language model can suggest a formula when deterministic recognition fails. Suggestions require confirmation.
2. Search for the parent CIF in the configured databases or internal library. The existing parent-generation fallback is used when no reference is found.
3. Identify symmetry-distinct host sites. Existing family rules and coordination evidence guide site selection. The trace includes approximate anion coordination and Shannon-radius comparisons using default oxidation states. Missing radii and uncertain sites need review.
4. Build the fractional VCA representation for the selected site. The original VCA CIF is retained in the result.
5. For ordered output with a single dopant and one fractional orbit, construct an integer-composition supercell. Enumerate up to 64 configurations. Larger pools use eight seeded SQS-style samples, subject to the 200-atom and 64-site limits. Rank by the implemented Warren–Cowley deviation. This measures randomness, and does not establish thermodynamic stability.
6. Pass the selected structure to the existing relaxation and validation stages. The trace reports the search method, number of possible combinations, number evaluated, scores, and any fallback. Co-doping or unsupported sizes use the existing ordering path. Review warnings and relaxation status before using the CIF.

The candidate search varies decorations on the selected orbit. It does not enumerate all possible phases, oxidation states, defects or site assignments. The seeded search does not guarantee a global optimum. A fractional VCA CIF is an average-occupancy representation and may not be suitable for atomistic relaxation.

## Optional recognition provider

Set these environment variables on the backend and restart it. Keep the key in a server-side secret store or ignored local `.env` file.

```dotenv
LLM_RECOGNITION=on
LLM_PROVIDER=gemini
LLM_MODEL=<model ID available to your account>
LLM_API_KEY=<server-side API key>
```

Use `LLM_PROVIDER=grok` for Grok. Provider presets select their OpenAI-compatible chat endpoint. To use a custom endpoint, leave `LLM_PROVIDER` unset and set `LLM_API_BASE` and `LLM_MODEL` instead. Provider presets take precedence over `LLM_API_BASE`.

Enabling this fallback sends unrecognized input to the selected provider and may incur API charges. Candidate scoring remains local and deterministic. No API key is required for the structural search. A live provider call requires a valid key and model access.
