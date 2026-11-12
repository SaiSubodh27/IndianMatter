Experiments folder (P-series task P11).

- sampling_policy.py — temperature / top_k sampling-policy experiment harness
  (top_p is NOT applied: the nanoGPT sampler has no top_p; rows record this).
- results/ — CSVs + report.md written by runs (gitignored; never committed).

NOT YET EXECUTED: the full 30-compound run takes hours on CPU. Start with:
  python experiments\sampling_policy.py --smoke
