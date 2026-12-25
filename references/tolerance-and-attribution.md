# Pre-Registered Tolerance Evaluation & Five-Way Discrepancy Attribution

This module defines the exact numerical comparison arithmetic and the disciplined hierarchy for attributing out-of-tolerance deviations without speculation.

## 1. Loading Pre-Specified References & Tolerances

`numrepro/tolerance_attributor.py` loads benchmark targets strictly in deterministic priority order:
1. Structured fields in `/input/case.json` (`reference_metrics`, `reference_values`, `paper_metrics`, `targets`, `expected_metrics`, plus `tolerances`, `pre_registered_tolerances`, `metric_tolerances`, or scalar `tolerance`).
2. Companion JSON specification files under `/input` (for example `tolerances.json`).
3. Fallback regex extraction from manuscript `.md`/`.txt`/`.pdf` prose only when no structured reference dictionary is provided.

If a candidate executes cleanly (`exit_code == 0`) yet emits metrics that cannot be aligned to any declared reference key, record `verdict: "reference_or_metric_unmatched"` and `within_tolerance: false` rather than inventing reference values.

## 2. Quantitative Tolerance Arithmetic

For each matched metric `(measured_value, reference_value, tolerance)`:

```text
abs_diff = |measured_value - reference_value|
rel_diff = abs_diff / |reference_value|    (if |reference_value| > 1e-15; else 0.0 when abs_diff == 0.0, else null)
within_tolerance = (abs_diff <= tolerance)
```

Mandatory reporting rules:
- Emit all six fields (`reference_value`, `measured_value`, `abs_diff`, `rel_diff`, `tolerance`, `within_tolerance`) plus `verdict` (`pass_within_tolerance` or `fail_out_of_tolerance`).
- Never substitute qualitative assertions such as "visually close", "roughly consistent", or "negligible difference" in place of the boolean tolerance verdict.
- When no per-metric tolerance is declared, fall back to the case-level default tolerance (`__default__`) and disclose that threshold transparently.

## 3. Five-Way Root-Cause Attribution Hierarchy

Every metric with `within_tolerance: false` MUST be evaluated sequentially against five concrete root-cause categories, keeping an explicit `ruled_out` trail of checks that did not fire:

| Priority | Category | Required Evidence Condition | Typical Evidence Anchor |
|---|---|---|---|
| 1 | `parameter` | Verified `param_source_mismatch` in the 3-column triad for this candidate (e.g., `dt=0.1` vs manuscript `dt=0.01`) | Candidate source file + manuscript quote |
| 2 | `implementation` | Explicit numerical scheme divergence between manuscript and candidate source (e.g., manuscript declares RK4 while script implements explicit Euler), or non-import runtime crash | Candidate script path + scheme mismatch detail |
| 3 | `environment` | Live container Python or library version drift vs. manuscript declaration, or missing dependency (`ImportError`/`ModuleNotFoundError`) | `runtime_inventory` or `stderr_log` |
| 4 | `data` | Declared absence of original dataset, raw data split, or author repository preventing identical data inputs | Asset disclosure file + verbatim quote |
| 5 | `paper_underspecified` | Candidate relies on code-only hyperparameters flagged `paper_not_reported_using_repo_default` because the manuscript omitted required settings | Candidate script path + omitted parameter list |

## 4. Honest `insufficient_attribution_basis` (`insufficient_basis`)

When all five categories are checked and no material evidence isolates a root cause:
- Set `category: "insufficient_attribution_basis"` and `attribution_basis: "insufficient_attribution_basis"`.
- Populate `ruled_out` with all five checked categories and why each was eliminated.
- Log the unresolved item simultaneously inside `/app/output/anomaly-report.json` and `result.json -> uncertainty`.
- Never fabricate a plausible-sounding cause (such as blaming floating-point rounding or hardware noise without evidence).
