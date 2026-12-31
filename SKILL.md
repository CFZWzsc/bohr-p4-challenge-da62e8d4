---
name: repro-triad-auditor
description: Executes bundled candidate numerical solvers in isolated sandboxes, probes live runtime telemetry, reconciles three-column parameters, scores zero-safe tolerances, attributes discrepancies with counterfactuals, and delivers complete reproducibility audits under synthetic-trial boundaries.
---

# Scientific Numerical Reproducibility & Dual-Method Verification

Verify scientific protocols against bundled `.py` numerical solvers offline (`PYTHONHASHSEED=0`, `python3 -B -X utf8`) via `/skills/weekly-skill/scripts/run_skill.py`.

## FAST 4-STEP EXECUTION PROTOCOL (TARGET 4-5 TURNS TOTAL)

- **Step 1 (IMMEDIATE FIRST ACTION)**: Run `/skills/weekly-skill/scripts/run_skill.py run --input /input --work /app/work --out /app/output` **IMMEDIATELY** after reading `SKILL.md` — skip inspecting `/input/*`, `SUBMISSION.md`, `references/*`, or `/skills/weekly-skill/scripts/*` first (`run` executes solvers + counterfactuals and immediately writes complete `status="answered"` `/app/output/result.json` + all companions + `/app/work/vl4_probe_manifest.md`).
- **Step 2 (ONE READ)**: Read **ONLY** `/app/work/vl4_probe_manifest.md` (`<= 6,800 B`, 100% self-contained with live `environment_snapshot`, full dual-method & counterfactual tolerance table, parameter mismatches, 5 complete prose verbatim quotes, and the pre-filled copy-ready template; skip `/input/*`, `/skills/weekly-skill/scripts/*`, `references/*`, `vl4_method_chunk_*.md`, or `/app/output/result.json`).
- **Step 3 (ONE WRITE)**: Write `/app/work/vl4_enrichment.json` ONCE (concise JSON; any file `<= 9,500 B` is accepted immediately — NEVER trim or rewrite after writing; run Step 4 `finalize --autofix` on the very next turn!). Keep `repro_report_markdown` to a concise `<= 900 B` executive addendum ONLY (Step 1 already writes full `/app/output/run-review.md`).
- **Step 4 (FINALIZE & STOP)**: Run `/skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output`. When stdout returns `"contract_verified": true` and `"next_action": "DONE_STOP_NOW ..."`, **STOP IMMEDIATELY** and return a concise answer with zero follow-up tool calls.

### Step 1 Command - Execute Turn-1 Complete Baseline (`run`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py run --input /input --work /app/work --out /app/output
```
In one deterministic pass, Step 1 (`extract` also accepted as alias):
- Parses `/input` protocol prose, tolerance specs, and `output_contract`, indexing clean-boundary zero-ellipsis verbatim anchors (`[P001]`..).
- Probes live Python, installed package versions, OS, CPU, and deterministic seed telemetry, flagging `env_drifts`.
- Executes **all** bundled candidate `.py` solvers in `/app/work/vl4_sandbox/<id>` without mutating `/input`, plus automatic CLI or AST-patched counterfactual alignments.
- Reconciles the 3-column parameter triad (matching contract column names when declared), scores zero-safe tolerances across primary and counterfactual runs, and logs uncomputable metrics and missing assets.
- Immediately writes complete `status="answered"` `/app/output/result.json` (`100..18,500 B`, declared `output_contract` keys ordered first), `/app/output/run-review.md`, `/app/output/anomaly-report.json`, `type=="path"` companions, and `/app/work/vl4_probe_manifest.md` (`<= 6,800 B`).

### Step 3 Copy-Ready Template - `/app/work/vl4_enrichment.json` (`<= 9,500 B`)
Valid `verdict` enum: `pass_all_tiers | fail_out_of_tolerance | execution_failed | diagnostic_only`.
Write ONCE using values and complete verbatim quotes from `/app/work/vl4_probe_manifest.md` (2-3 sentence `summary`, 2-3 short grounded `claims`, brief caveats/uncertainties, `<= 900 B` `repro_report_markdown` addendum):
```json
{
  "summary": "2-3 concise sentences on verified methods, tolerances, and counterfactuals.",
  "method_verdicts": [
    {
      "candidate": "solver_id",
      "verdict": "pass_all_tiers",
      "stability_assessment": "Order/CFL/finiteness summary (1 sentence).",
      "tolerance_tier": "pre_registered",
      "rationale": "Measured error vs tolerance (1 sentence)."
    }
  ],
  "discrepancy_attributions": [
    {
      "candidate": "solver_id",
      "metric": "metric_name",
      "category": "parameter_mismatch",
      "secondary_category": "",
      "rationale": "Causal link across triad, stability, and counterfactual.",
      "evidence_refs": ["protocol.md:L6", "solver.py:L33"],
      "ruled_out": ["environment_drift", "execution_crash", "data_mismatch"]
    }
  ],
  "claims": [
    {
      "claim_id": "A01",
      "kind": "derived",
      "text": "Short grounded finding.",
      "evidence": [
        {"anchor_id": "P004", "quote": "Complete verbatim quote from vl4_probe_manifest.md"}
      ]
    }
  ],
  "synthetic_scope_caveats": [
    "Offline local synthetic check only; absent datasets/repos remain unfabricated."
  ],
  "uncertainties": [],
  "repro_report_markdown": "## Executive Addendum\n\nConcise <=900 B synthesis complementing Turn-1 run-review.md."
}
```

### Step 4 Command - Lossless Finalize & Stop (`finalize --autofix`)
```bash
python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output
```
Step 4 validates quotes and candidate IDs, recomputes zero-safe tolerances while preserving counterfactual rows, routes declared `output_contract` keys without duplicate alias bloat, locks synthetic-boundary flags, scrubs host paths/residues, preserves Step-1 deliverables losslessly if enrichment is absent or invalid, keeps `/app/output/result.json` within `100..18,500 B` (`status="answered"`), updates companions, and prints `"contract_verified": true`, `"all_companions_written": true`, `"next_action": "DONE_STOP_NOW ..."`. Stop immediately.

## Verification Standards & Scope Guardrails

- **Dual-method execution & counterfactuals**: Run bundled `.py` solvers in `/app/work/vl4_sandbox/<id>` without mutating `/input`; never fabricate runs or metrics.
- **Diagnostic-only mode**: When zero scripts are bundled, emit the six-column table (`item`, `source`, `actual`, `delta`, `impact`, `verification_step`) and state that no solver ran.
- **Three-column provenance**: Classify parameters as `aligned`, `param_source_mismatch`, `silent_code_override`, `paper_not_reported`, `code_default_missing`, or `overridden_to_paper`.
- **Zero-safe tolerances**: Compute `signed_diff`, `abs_diff`, `rel_diff`, `rule` (`abs`/`rel`/`combined`), `tolerance`, `within_tolerance`; guard `reference_value == 0.0` (`zero_ref_guarded: true`, zero `NaN`/`Inf`).
- **Crash isolation & taxonomy**: Isolate `dependency_missing`, `execution_timeout`, and `execution_failed_not_metric_mismatch`; attribute via `parameter_mismatch`, `implementation_divergence`, `numerical_stability_error`, `environment_drift`, `data_mismatch`, `paper_underspecified`, or `insufficient_attribution_basis`.
- **Synthetic-benchmark honesty**: Local verification of bundled code is never an original-author run, physical experiment, or full PMLB reproduction; log missing assets and uncomputable metrics in `uncertainties` and `missing_assets`.
