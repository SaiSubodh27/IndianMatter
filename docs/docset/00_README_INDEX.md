# IndianMatter CIF Generator — Document Set

| File | Use it for |
|---|---|
| `01_PIPELINE_WORKFLOW_AND_ERRORS.md` | Folder in execution order, step table, error codes, step tracker code, target flow, defects, validation checklist, library map |
| `02_QUESTIONS_ANSWERED.md` | Every question you asked, answered in order, with corrections |
| `03_TECHNIQUES_EXPLAINED.md` | Worked examples: Shannon radii, CFSE, charge compensation, spinel inversion, Jahn–Teller, VCA/SQS/enumeration, Ewald MC, temperature/top-k, MACE/FIRE math, convergence, symprec, match rate |
| `04_TESTING_AND_VALIDATION.md` | 100-compound set, 20 doped cases, seeded-defect tests, harness skeleton, validation-report template, published accuracy numbers with caveats |
| `05_XRD_TO_CIF.md` | Diffraction → CIF, and CIF → model-ready structure |
| `06_CODING_AGENT_PROMPTS.md` | P0 master prompt + task prompts (P1–P13) for a coding agent |
| `07_TECHNIQUES_PIPELINE_STEPS_AND_TESTED_CODE.md` | Master inventory of all 30 techniques, doped path D1–D15 and undoped path U1–U10 as numbered steps, **tested** code for VCA / SQS / enumeration / Ewald MC / supercell multiplier / charge compensation / round-trip / CFSE / Shannon, real test output |

## Honesty notes

1. Only your architecture docs were available, not the source. Items tagged **[VERIFY]** need checking in code.
2. No accuracy numbers exist for your pipeline yet. Run `04` / prompt P7 to produce them.
3. Literature numbers are quoted from papers/aggregators retrieved in this session. Check originals before citing.
4. Time and size figures for databases are order-of-magnitude **estimates**; measure with the latency script.

## Suggested order

1. Read `01` §2–§5 (find where your flow is wrong).
2. Run P1 → P2 → P4 (tracker, cache order, validation gate).
3. Build the benchmark (P7) and get real numbers.
4. Then P5, P6, P8–P11 driven by what the benchmark shows.
