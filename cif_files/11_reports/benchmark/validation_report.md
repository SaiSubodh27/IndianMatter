# CIF Pipeline Benchmark

**Run:** 2026-11-12T09:09:12  
**Scope:** offline stages 0/1/2 (no network)  
**Cases run:** 100 of 100

| Metric | Result |
|---|---|
| Stage 0 recognition | 100/100 (100.0%) |
| Stage 1 classification | 100/100 |
| Stage 2 normalization | 100/100 |
| Determinism (same input twice) | 100/100 |
| Latency p50 / p95 (ms) | 0.0 / 0.1 |

## Per family

| Family | n | Stage 0 | Stage 1 | Stage 2 | p50 ms |
|---|---|---|---|---|---|
| A. plain formulas | 30 | 30/30 | 30/30 | 30/30 | 0.0 |
| B. abbreviations | 14 | 14/14 | 14/14 | 14/14 | 0.0 |
| C. mineral names | 14 | 14/14 | 14/14 | 14/14 | 0.0 |
| D. case fixes | 12 | 12/12 | 12/12 | 12/12 | 0.1 |
| E. sentences | 8 | 8/8 | 8/8 | 8/8 | 0.0 |
| F. doped stoichiometry | 15 | 15/15 | 15/15 | 15/15 | 0.0 |
| G. extra families | 7 | 7/7 | 7/7 | 7/7 | 0.0 |
