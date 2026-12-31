# Wave-4.5 Turn-1-Complete Audit Workflow & Dynamic Contract Reference

## Fast 3-Step Data Flow (Target 4-6 Turns, < 90s)

1. **Step 1 (`run`, alias `extract`)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run \
     --input /input --work /app/work --out /app/output
   ```
   - Discovers case descriptors across four topologies (`/input/case.json`, `/input/input.json`, nested `cases/*/input.json`, or `--case <file>`).
   - Indexes readable materials into verbatim zero-ellipsis paragraph anchors (`P001`, `P002`, ...) with exact `file:L#` locators.
   - Detects unbundled/private/unavailable external assets (`not bundled`, `not included`, `not provided`, `private Git repository`, `not reported`, `unavailable`) and uncomputable reference metrics absent from all solver outputs.
   - Measures live container runtime (`python_version`, installed packages via `importlib.metadata`, OS/CPU, `PYTHONHASHSEED=0`).
   - Executes **all** bundled candidate `.py` numerical solvers inside isolated `/app/work/vl4_sandbox/<candidate>` folders without mutating `/input`, capturing `returncode`, `wall_time_sec`, SHA-256, `/app/work/vl4_logs/<candidate>.stdout.log`, `*.stderr.log`, scalar metrics, and stability diagnostics.
   - Automatically runs a controlled counterfactual probe (`<candidate>__paper_aligned`) via CLI flags or sandboxed AST literal patching when a failing solver has parameter mismatches.
   - Immediately emits complete `status="answered"` `/app/output/result.json` (`100..18,500` B minified), `/app/output/run-review.md`, `/app/output/anomaly-report.json`, and any `type=="path"` companions, alongside one self-contained `/app/work/vl4_probe_manifest.md` (`<= 4,200` B) and `/app/work/vl4_exec_ctx.json`.

2. **Step 2 (Read Manifest & Write ONE Enrichment `/app/work/vl4_enrichment.json`, `<= 9,500` B)**:
   Read `/app/work/vl4_probe_manifest.md` once and write ONE concise JSON file `/app/work/vl4_enrichment.json` (`<= 9,500` B) matching its copy-ready template:
   - `summary`: 2–3 sentence evidence-backed verdict.
   - `method_verdicts`: per-method stability/CFL/discretization & tier pass/fail, cross-checked against actual Step-1 subprocesses.
   - `discrepancy_attributions`: root-cause entries (`candidate`, `metric`, `category`, optional `secondary_category`, `rationale`, `evidence_refs`, `ruled_out`).
   - `claims`: concise claims carrying verbatim zero-ellipsis `evidence` quotes.
   - `synthetic_scope_caveats`, `uncertainties`, optional `contract_fields`, and `repro_report_markdown` (merged into `/app/output/run-review.md`).

3. **Step 3 (`finalize --autofix`)**:
   ```bash
   python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix \
     --input /input --work /app/work --out /app/output
   ```
   Validates verbatim quotes and candidate IDs, recomputes zero-safe tolerances, merges `repro_report_markdown` / narrative sections, scrubs host paths and placeholder residues, preserves Step-1's complete `status="answered"` deliverables losslessly if enrichment is absent or malformed, maintains `/app/output/result.json` within `100..18,500` B (`status="answered"`), updates `/app/output/run-review.md`, `/app/output/anomaly-report.json`, and any `type=="path"` companions, and prints `{"ok": true, "status": "answered", "next_action": "DONE_STOP_NOW"}`.

## Dynamic Contract Routing & Edge-Case Matrix

| Contract Key Family / Edge Condition | Deterministic Handling |
| :--- | :--- |
| `case_id`, `status`, `status_reason`, `summary`, `result` | Ordered first in `result.json`; `status="answered"` emitted directly in Step 1 and Step 3 |
| `candidate_runs` / `candidate_executions` / `method_runs` / `solver_runs` | Subprocess command, SHA-256, `returncode`, `wall_time_sec`, logs, stability diagnostics |
| `environment_inventory` / `environment_snapshot` / `environment_check` | Measured live Python/packages/OS/seed + `env_drifts` and sibling `drift_impact_assessment` |
| `parameter_triad` / `parameter_comparison` / `parameter_alignment` | Three-column parameter audit (`paper_spec_value`, `code_default_value`, `actual_run_value`) |
| `tolerance_comparisons` / `metric_comparison` / `metric_evaluation` / `benchmark_comparison` | Zero-safe quantitative tolerance verdicts recomputed deterministically |
| `discrepancy_attributions` / `deviation_attribution` / `root_cause` | Evidence-backed root cause, optional `secondary_category`, counterfactual delta, `ruled_out` |
| `synthetic_boundary` / `scope_boundary` / `uncertainties` / `type=="path"` | Non-overclaim booleans locked; zero duplicate undeclared alias keys; companions materialized |
| Missing/corrupt case JSON or empty/scanned PDF | Safe exit `0` with `status="input_error"` or `"insufficient_evidence"` (`pdf_no_text_layer`) |
| Missing, empty, or malformed enrichment files | Lossless `finalize --autofix` preserves Step-1 complete `status="answered"` deliverables intact |

## Manual Counterfactual & Offline Verification

Extra custom parameter override:
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py counterfactual \
  --input /input --work /app/work --out /app/output \
  --exec-spec "aligned_step::kinetics_explicit.py --h 0.02"
```

Offline development self-check:
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py --selftest
```
