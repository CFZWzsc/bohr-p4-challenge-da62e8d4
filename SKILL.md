---
name: ppg-numrepro-verifier
description: Run and audit two bundled numerical-method candidates against manuscript specifications and pre-specified tolerances. Captures live runtime fingerprints, reconciles parameters across three provenance columns (paper_claimed vs repo_default vs actual_executed), evaluates abs/rel tolerance bounds, attributes out-of-tolerance discrepancies across five evidence-backed root causes or insufficient_basis, enforces synthetic-trial boundaries, and caps result.json at 22 KB via bin/repro_runner.py.
---

# Numerical-Method Execution & Discrepancy Attribution Suite

Execute bundled candidate numerical solvers inside the active container, reconcile hyperparameters across manuscript claims, code defaults, and actual executed values, record live runtime fingerprints, evaluate measured metrics against pre-specified tolerances, and classify every out-of-tolerance discrepancy with verbatim evidence using `numrepro/` and `bin/repro_runner.py`.

> **Turn-Efficiency & Progressive-Disclosure Discipline (Target <= 5 Turns)**
> Invoke `bin/repro_runner.py` directly (`scan`, then `check --autofix`) without shell pipes (`| head`/`| tail`) or inline `ENV=1` prefixes. Do **NOT** read `numrepro/*.py`, `bin/*.py`, `samples/*`, `/app/work/repro_snapshot.json`, or starter `/app/output/result.json`, and never write ad-hoc helper scripts (`inspect.py`/`patch.py`). All candidate logs, parameter triads, tolerance verdicts, attributions, and verbatim `[DOC-Pnnn]` quotes are consolidated in `/app/work/repro_brief.md` (`<= 4.8 KB`). Open `references/*.md` only when an edge case, unusual contract, crash, or ambiguous attribution requires deep protocol rules.

## Scope, Triggers & Non-Triggers

- **Activate when**: `/input` supplies manuscript materials (PDF/Markdown/text), two candidate numerical implementations or configs, and pre-specified tolerances, asking to execute the candidates, audit parameters and runtime versions, compare outputs against reference metrics, or attribute numerical discrepancies.
- **Diagnostic-only boundary**: If the prompt asks exclusively for a parameter/environment review or reproducibility checklist without code execution, deliver a structured reconciliation table (`item`, `paper_source`, `actual_state`, `delta`, `impact`, `verification_step`) and state clearly that no solver was executed and reproduction remains unverified.
- **Never activate / refuse overclaims**: Never treat organizer-supplied synthetic trials as original-author executions, physical laboratory experiments, or full PMLB benchmark reproductions, and never fabricate missing raw datasets, weights, or author repositories.

## Core Verification Contract

1. **Runtime Contract Authority**: Read `/input/case.json -> output_contract` dynamically at runtime; preserve exact `case_id` and populate EVERY declared top-level key with concrete structured data. Never emit `null`, empty containers, or placeholder tokens (`TODO`/`TBD`/`N/A`); represent absent facts via `{"kind", "item", "detail", "resolution"}`.
2. **Strict Status Enumeration**: Set `status` exclusively from `{"answered", "partial", "insufficient_evidence", "input_error"}` based on verified execution and evidence checks, never optimistic prose.
3. **Hard Size Guard (`<= 22 KB`)**: Keep `/app/output/result.json` strictly `<= 22 KB` (`22,528` bytes). Offload full prose tables to `/app/output/run-review.md` and detailed diagnostic lists to `/app/output/anomaly-report.json`.
4. **Honest Early Skeleton**: Write a valid contract-complete skeleton during Turn 1 (`scan`) before refining deliverables so a timeout or single-case anomaly never leaves missing or unparseable output.

## Three-Column Parameter Reconciliation & Runtime Fingerprint

- **Parameter Triad (`paper_claimed` vs `repo_default` vs `actual_executed`)**: Reconcile every discovered hyperparameter across three explicit provenance columns — `paper_declared` (manuscript-claimed value), `repo_default` (AST-extracted code/CLI/config default), and `actual_runtime` (actual executed value).
  - Tag divergences between manuscript and code defaults as `param_source_mismatch`.
  - When a hyperparameter appears only in code, record `paper_declared: "not_reported"` and flag `paper_not_reported_using_repo_default`; never promote a code default into a manuscript claim.
  - When a paper parameter is absent from code, flag `repo_default_not_found`.
- **Live Environment Fingerprint**: Record actual container Python version, installed numerical distributions (`numpy`, `scipy`, `pandas`, `sklearn`, `torch`), OS/CPU hardware, and deterministic seed (`PYTHONHASHSEED=0`), comparing them against manuscript environment statements rather than echoing paper declarations.
- **Isolated Candidate Execution**: Run both bundled candidate scripts in isolated subprocesses (`python3 -B`, `PYTHONHASHSEED=0`), capturing exact command, exit code, elapsed seconds, `/app/work/logs/*.stdout.log` and `*.stderr.log`, parsed numeric metrics, and source SHA-256. Never conflate an execution failure (`exit_code != 0` or `ImportError`) with a numerical tolerance mismatch.

## Tolerance Arithmetic, 5-Way Attribution & Synthetic Boundary

- **Pre-Specified Tolerance Verdicts**: For every aligned metric, emit `reference_value`, `measured_value`, `abs_diff`, `rel_diff`, `tolerance`, boolean `within_tolerance`, and categorical `verdict`. Never replace quantitative bounds with vague words such as "close" or "similar".
- **Five-Way Root-Cause Attribution + Honest `insufficient_basis`**: Classify every out-of-tolerance metric strictly into one of five evidence-backed root causes — `parameter`, `environment`, `data`, `implementation`, or `paper_underspecified` — citing the exact source file, config line, or log path. When available artifacts cannot isolate a single driver, emit `insufficient_attribution_basis` (honest `insufficient_basis`) and enumerate every `ruled_out` category without speculation.
- **Synthetic-Trial & Missing-Asset Boundary**: Always include `synthetic_boundary` with `is_synthetic_verification: true`, `is_original_author_run: false`, `is_physical_experiment: false`, `is_full_pmlb_reproduction: false`, and `missing_original_assets_preserved: true`. Retain any missing raw datasets or author repositories verbatim inside `uncertainty`.

## Progressive Disclosure Reference Map

Consult these clean-room modules under `/skills/weekly-skill/references/` only when deeper specification is needed:

| Reference Module | Read On Demand When |
|---|---|
| `references/repro-protocol.md` | Auditing complex candidate layouts, CLI/config defaults, or runtime version drift |
| `references/tolerance-and-attribution.md` | Resolving multi-factor discrepancies, `paper_underspecified`, or `insufficient_attribution_basis` |
| `references/evidence-and-honesty.md` | Verifying verbatim `[DOC-Pnnn]` anchor slicing, uncertainty records, or non-fabrication red lines |
| `references/contract-and-outputs.md` | Handling unusual `output_contract` schemas, status normalization, or `<= 22 KB` compaction |
| `references/failure-boundaries.md` | Recovering from crashed solvers, scanned/unreadable PDFs, absent raw data, or self-check failure |

## Four-Turn Execution Protocol

### Turn 1 — Scan Inputs, Fingerprint Runtime & Execute Both Candidates
```bash
python3 -B /skills/weekly-skill/bin/repro_runner.py scan --input /input --work /app/work --out /app/output
```
Indexes `/input` into deterministic `[DOC-P001]` anchors, captures live runtime versions, executes discovered candidate `.py` scripts with SHA-256 and log files under `/app/work/logs/`, builds the 3-column parameter triad, evaluates pre-registered tolerances and 5-way attributions, and generates `/app/work/repro_brief.md` (`<= 4.8 KB`), `/app/output/anomaly-report.json`, draft `/app/output/run-review.md`, and starter `/app/output/result.json`.

### Turn 2 — Parallel Read of Contract & Consolidated Brief
Issue ONE parallel `read_file` turn on `/input/case.json` and `/app/work/repro_brief.md` (plus `/input/task.md` if present). Only load a targeted `references/*.md` file if the brief surfaces a crash, missing reference spec, or unusual contract key.

### Turn 3 — Parallel Write of Final `run-review.md` & Compact `result.json`
In ONE parallel `write_file` turn, overwrite both final deliverables grounded exclusively in verified data and verbatim quotes from `/app/work/repro_brief.md`:
1. `/app/output/run-review.md` — concise audit report covering synthetic verification scope, runtime fingerprint, executed candidate table (command, SHA-256, exit code, timing, logs), 3-column parameter reconciliation, tolerance verdicts, 5-way attributions, and verbatim evidence anchors.
2. `/app/output/result.json` — contract-complete JSON strictly `<= 22 KB` (`22,528` bytes), including EVERY top-level key required by `/input/case.json -> output_contract`:
```json
{
  "case_id": "<verbatim case_id>",
  "status": "answered",
  "status_reason": "<concise evidence-backed summary>",
  "candidate_runs": [{"candidate": "cand_rk4", "script": "cand_rk4.py", "sha256": "...", "command": ["python3", "-B", "/input/cand_rk4.py"], "executed": true, "exit_code": 0, "elapsed_sec": 0.04, "stdout_log": "/app/work/logs/cand_rk4.stdout.log", "stderr_log": "/app/work/logs/cand_rk4.stderr.log", "metrics": {}}],
  "environment_inventory": {"actual_runtime": {}, "paper_declared_env": {}, "env_mismatches": []},
  "parameter_triad": {"cand_rk4": [{"parameter": "dt", "paper_declared": "0.01", "repo_default": "0.01", "actual_runtime": "0.01", "flag": "aligned"}]},
  "tolerance_comparisons": [{"candidate": "cand_rk4", "metric": "final_x", "reference_value": -0.336852, "measured_value": -0.336852, "abs_diff": 0.0, "rel_diff": 0.0, "tolerance": 0.005, "within_tolerance": true, "verdict": "pass_within_tolerance"}],
  "discrepancy_attributions": [{"candidate": "cand_euler", "metric": "final_x", "category": "parameter", "detail": "...", "ruled_out": []}],
  "synthetic_boundary": {"is_synthetic_verification": true, "is_original_author_run": false, "is_physical_experiment": false, "is_full_pmlb_reproduction": false, "missing_original_assets_preserved": true},
  "evidence": [{"anchor_id": "DOC-P001", "source_file": "...", "quote": "<verbatim quote from repro_brief.md>"}],
  "uncertainty": [],
  "change_log": [{"step": "finalize", "detail": "Reconciled parameters, executed both candidates, verified tolerances and attributions."}],
  "artifacts": ["result.json", "run-review.md", "anomaly-report.json"]
}
```

### Turn 4 — Mandatory Self-Check & 22 KB Compaction Gate
```bash
python3 -B /skills/weekly-skill/bin/repro_runner.py check --result /app/output/result.json --input /input --out /app/output --work /app/work --autofix
```
Verify `"ok": true`, `status_enum_valid: true`, `result_bytes <= 22528`, 100% `quotes_verbatim`, `synthetic_boundary_honesty: true`, and `errors == []`. If verification still fails after autofix, downgrade `status` to `"partial"` with exact `status_reason` and never report `"answered"`.

## Deliverables & Pre-Flight Quality Gate

| Artifact Path | Responsibility |
|---|---|
| `/app/output/result.json` | Contract-complete structured audit (`<= 22,528` B), verbatim `case_id`, valid status enum, zero nulls |
| `/app/output/run-review.md` | Human-auditable tables for runtime, executions, 3-column parameters, tolerances, attributions, anchors |
| `/app/output/anomaly-report.json` | Machine-readable counts of execution errors, parameter/env drifts, missing assets, and unresolved deviations |

### Pre-Flight Verification Checklist
1. Every `output_contract` key is present at root level, non-null, and non-empty; `case_id` matches verbatim; JSON parses cleanly under `22,528` bytes.
2. Both bundled candidate methods have logged execution metadata (command, exit code, duration, stdout/stderr log paths, SHA-256) or an explicit execution-error record.
3. The 3-column parameter triad (`paper_claimed` / `repo_default` / `actual_executed`) flags every discrepancy without promoting code defaults into manuscript claims, and live runtime versions are measured directly.
4. Every benchmarked metric reports reference value, measured value, `abs_diff`, `rel_diff`, `tolerance`, and boolean `within_tolerance` without vague qualitative substitutes.
5. Every out-of-tolerance metric carries either one of the 5 evidence-backed root causes (`parameter`, `environment`, `data`, `implementation`, `paper_underspecified`) or honest `insufficient_attribution_basis` with `ruled_out` causes.
6. Synthetic-trial boundary flags (`is_original_author_run: false`, `is_physical_experiment: false`, `is_full_pmlb_reproduction: false`) are explicit and missing raw data/repositories remain unfabricated.

## Suite Components & Offline Self-Check

| Path | Role |
|---|---|
| `bin/repro_runner.py` | Main CLI orchestrator (`scan`, `finalize`, `check --autofix`, `--selftest`) |
| `numrepro/manuscript_extractor.py` | PDF/text/config indexer generating `[DOC-Pnnn]` verbatim anchors & missing-asset alerts |
| `numrepro/sandbox_executor.py` | Isolated deterministic subprocess runner with SHA-256 digests and log capture |
| `numrepro/provenance_triad.py` | 3-column parameter triad builder (AST/dict/argparse defaults) & live runtime probe |
| `numrepro/tolerance_attributor.py` | Pre-registered tolerance arithmetic & 5-way root-cause / `insufficient_basis` classifier |
| `numrepro/schema_binder.py` | Dynamic `output_contract` binder, `<= 4.8 KB` brief, `<= 22 KB` size guard & verification gate |
| `scripts/run_skill_safe.py` | Three-state container entrypoint adapter (`normal` / `missing` / `empty` safe exit `0`) |
| `samples/ode_repro_case/` | Offline damped-oscillator demonstration bundle (illustrative fixture, not evaluation output) |

Offline self-check command (isolated temp workspace, zero bytecode):
```bash
python3 -B /skills/weekly-skill/bin/repro_runner.py --selftest
```

## Failure Modes & Operational Envelope

| Condition | Mandated Action |
|---|---|
| Missing or unparseable `/input/case.json` | Emit valid `result.json` with `status: "input_error"` and exact `uncertainty` entry; exit 0 |
| Scanned PDF lacking embedded text layer | Note OCR/render dependency; if unreadable, log `unreadable_pdfs` and set `status: "insufficient_evidence"` |
| Candidate crash or missing Python package | Record `exit_code`, `stderr_log`, and `execution_failed_not_metric_mismatch`; never report as tolerance failure |
| Code-only parameter omitted by paper | Set `paper_declared: "not_reported"` and flag `paper_not_reported_using_repo_default` |
| Missing original dataset or author repo | Preserve absence in `uncertainty` and `anomaly-report.json`; never synthesize substitute data |
| Unexplained out-of-tolerance drift | Assign `insufficient_attribution_basis` with explicit `ruled_out` list; do not invent causes |
| Approaching execution budget | Stop expanding analysis, preserve verified partial deliverables, and set `status: "partial"` |

Hard red lines: zero fabricated numbers, quotes, or datasets; zero self-grading claims; zero credentials, host paths, or `__pycache__` artifacts. Operating budget: 64 requests, 900 s wall-clock, 16,384 tokens/reply, deterministic offline execution (`python3 -B`, `PYTHONHASHSEED=0`).
