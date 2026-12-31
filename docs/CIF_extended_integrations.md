# Extended CIF integrations

## Scope

The main CIF route now supports OPTIMADE retrieval, bounded joint substitution search, independent CHGNet relaxation of the selected initial structure, and an optional DiffCSP generation fallback. Native database adapters and CrystaLLM remain available.

## OPTIMADE

The default providers are COD and Materials Project. Set OPTIMADE_ENABLED=0 to disable this path. OPTIMADE_BASE_URLS accepts a comma-separated list of trusted HTTPS v1 base URLs. Optional OPTIMADE_DISCOVER_IDS=aflow,alexandria resolves child endpoints through the OPTIMADE provider index. Discovery is restricted to reviewed hosts and cached for one hour. Provider search follows at most two same-origin pages, checks actual composition and records partial coverage, rejection and availability. It does not claim an exhaustive search. Each provider has independent connection and read timeouts. Avoid putting credentials in URLs.

## Joint substitution

joint_search.joint_candidates plans the least common multiplier needed for integer counts on every fractional symmetry orbit. It preserves spectator sites and supports multiple species on the same orbit and substitutions across distinct orbits. It rejects unresolved vacancies and requests exceeding 200 atoms or 64 eligible sites. Small spaces are enumerated. Larger spaces use bounded seeded sampling. Scores combine within-orbit Warren–Cowley deviation and cross-orbit pair deviation. They describe disorder similarity, not thermodynamic stability. The search is not symmetry-complete or a global energy optimizer. Ordered candidates are checked for composition before export.

## Independent CHGNet

chgnet_relax.relax_chgnet runs ASE FIRE on a copy of the selected initial ordered structure. The main route records its independent result alongside the MACE output. The generated undoped route compares the selected MACE candidate's original input. If MACE fails or is skipped, a converged CHGNet result can supply the final structure. The undoped fallback tries at most three candidates per iteration and ranks them using CHGNet energies only. CHGNet energies and MACE energies are not directly comparable. Reports include convergence, force, energy, steps, device and the CHGNet CIF. Missing dependencies, invalid output and partial occupancy return explicit non-success statuses.

Set CHGNET_ENABLED=0 to disable, CHGNET_DEVICE=cpu or cuda to select device, and optionally CHGNET_VERSION to a name supported by the installed CHGNet release. The default uses the installed package's default model. CHGNet and its weights must be provisioned in the API environment. The compatibility shim handles the old ASE import used by CHGNet 0.1.x. The local CPU smoke test used CHGNet 0.1.4 and ASE 3.29.0 on an ordered NaCl cell and converged in 19 steps. This is a smoke test and does not validate accuracy across chemistries.

## DiffCSP

Provision the upstream DiffCSP checkout and a compatible trained CSP checkpoint in an isolated environment. Set DIFFCSP_REPO_DIR to the checkout, DIFFCSP_PYTHON to the absolute Python executable in that environment, and DIFFCSP_MODEL_PATH to the checkpoint experiment directory containing hparams.yaml and ckpt files. Set DIFFCSP_TIMEOUT_SECONDS to override the 300 second subprocess timeout. The upstream sample.py requires CUDA in its sampling path. The adapter invokes it without a shell, limits samples to 16, and accepts only ordered CIFs matching the requested composition. Decimal compositions are converted to the smallest exact integer formula, subject to a 52-atom budget. Large formulas abstain. The fallback runs when CrystaLLM produces no valid candidates, and candidates enter the normal filtering and relaxation path.

Upstream reference https://github.com/jiaor17/DiffCSP . A real DiffCSP checkpoint and CUDA runtime were unavailable for local end-to-end verification. Adapter tests cover process success, timeout, missing configuration and wrong compositions using a subprocess stub. Provision trusted checkpoints only.

## Verification and limits

Run python -m pytest tests -q for offline contracts. The default test fixture disables native CHGNet and network OPTIMADE calls. RUN_NATIVE_MODEL_TESTS=1 enables those paths for separately provisioned integration testing. LLM_RECOGNITION=off disables language-provider calls. Live OPTIMADE smoke testing found two Materials Project NaCl records; COD timed out during the same run. A timeout is reported as unavailable.

Before production, test the configured DiffCSP checkpoint on its supported chemistry, benchmark CHGNet and MACE independently, and validate representative disordered, multi-orbit and polymorphic materials against independent references. Resource limits, uncertainty and cross-model scientific validation remain deployment responsibilities.

Install a platform-appropriate PyTorch and then install requirements-cif-chgnet.txt in the API environment to enable the tested CHGNet runtime. The default CPU Docker image does not install these optional ML dependencies.
