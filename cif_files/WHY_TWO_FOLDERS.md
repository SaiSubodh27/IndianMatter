# Why there are TWO "cif" folders

Short version: **one has the code, the other has what's going on.** They never mix.

## `cif_generator\` — THE CODE (runnable .py files)

```
cif_generator\
├── webapp.py                  # FastAPI app mounted at /cif
├── cif_pipeline\              # the engine — every .py lives HERE
│   ├── orchestrator.py        # run_pipeline: stages S1–S10
│   ├── recognition.py         # Stage 0: messy text → formula (10 strategies)
│   ├── recognition_llm.py     # Stage 0 LLM fallback (P3)
│   ├── classify.py            # Stage 1: doped/undoped branch
│   ├── matching.py            # Stage 2: normalization + polymorph dedupe
│   ├── search_external.py     # Stage 4: MP/OQMD/JARVIS/COD (+ local mirror)
│   ├── cache.py               # P2 result cache (L1/L2)
│   ├── generate.py            # CrystaLLM generation loop
│   ├── doping.py              # doped path (engine A)
│   ├── dopant_pipeline.py     # doped path (engine B, webapp)
│   ├── doping_toolkit.py      # tested reference implementations (doc 07)
│   ├── validate.py            # P4 validation gate
│   ├── symmetry_utils.py      # P8 SG sweep
│   ├── trace.py               # P1 per-stage trace
│   └── relax.py / supercell.py / ...
└── (cif_analyzer\, frontend\ subpackages)
```

This is where you read, edit and run code. Tests import from here
(`tests\` → `sys.path` → `cif_generator`).

## `cif_files\` — THE ORGANIZED MIRROR + ARTIFACTS (no .py, ever)

```
cif_files\
├── PIPELINE_MAP.md            # concept → code file → stage (points INTO cif_generator)
├── README.md / QA_ANSWERS.md
├── 00_raw_input\ … 12_property_prediction\   # one folder per pipeline stage
│   └── each contains ONLY:
│       ├── _README.txt        # what this stage does, in plain language
│       └── _CODE.md           # which functions in cif_generator\ implement it
└── 11_reports\                # validation/audit/benchmark outputs, analyses
```

`cif_files` never contains runnable code because:
1. **Imports break if code moves** — `cif_pipeline` modules use relative imports
   (`from .models import ...`); relocating them to `cif_files` would break every
   `from cif_pipeline.x import y` in the orchestrator, webapp and backend.
2. **Single source of truth** — `cif_files` documents the code, it never
   duplicates it. The `_CODE.md` maps are regenerated with
   `python scripts\build_code_maps.py`, so they can't drift from reality.
3. **Artifacts need a home** — CIF outputs, logs, audit CSVs and reports are
   data, not code; they belong beside the stage that produced them.

## One-line rule

> **Edit .py in `cif_generator\cif_pipeline\`; look up what's going on in
> `cif_files\`. If you want to see how stage N works, open
> `cif_files\0N_*\_CODE.md` and it will point you to the exact file/function
> in `cif_generator\cif_pipeline\`.**
