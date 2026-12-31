# Three-Column Parameter Audit, Zero-Safe Tolerances & Root-Cause Attribution

## Two-Pass Extraction Discipline

- **Pass 1 (Structured Metrics & Tolerances)**: Parse `tol_spec.json` / `tolerances.json` / embedded `case.json` metric specs first to register every output metric symbol (`conc_A`, `final_x`, `rmse`, `mass_balance_err`, etc.).
- **Pass 2 (Manuscript Hyperparameters)**: Extract named numerical parameters (`dt`, `h`, `dx`, `cfl`, `k1`, `k2`, `omega0`, `alpha`, `steps`, `seed`, etc.) while excluding registered output metrics so output quantities never pollute the parameter table.

## Three-Column Parameter Provenance Flags

Audit every parameter across `paper_spec_value`, `code_default_value`, and `actual_run_value`:

| Flag | Meaning |
| :--- | :--- |
| `aligned` | Manuscript spec, AST/config code default, and executed runtime value match |
| `param_source_mismatch` | Manuscript spec disagrees with code default and executed value (`silent_override: true`) |
| `silent_code_override` | Code default matched manuscript, yet runtime executed a different value (`silent_override: true`) |
| `paper_not_reported` | Present in code defaults only; `paper_spec_value` recorded as `"not_reported"` |
| `code_default_missing` | Stated in manuscript, absent as an explicit default literal in candidate source |
| `overridden_to_paper` | Code default differed from manuscript, explicitly overridden at runtime to match paper |

## Zero-Safe Tolerance Arithmetic

For reference $r$, measured value $m$, absolute tolerance $a$, relative tolerance $\rho$:
- `signed_diff` $= m - r$, `abs_diff` $= |m - r|$.
- **Zero-reference guard** ($r = 0$): set `zero_ref_guarded: true`; if $|m - r| = 0$ then `rel_diff = 0.0`, otherwise `rel_diff = null` (zero `NaN`/`Inf`), and evaluate `abs` / `combined` via `atol`.
- Rules:
  - `abs`: $|m - r| \le a$
  - `rel`: $|m - r| / |r| \le \rho$ (or $|m| = 0$ when $r = 0$)
  - `combined`: $|m - r| \le a + \rho |r|$
- Never substitute vague prose ("close", "almost identical") for quantitative tolerance verdicts.

## Root-Cause Taxonomy & Honest Fallback

1. `parameter_mismatch` — hyperparameter or silent default drift confirmed by the 3-column audit table and/or counterfactual alignment.
2. `implementation_divergence` — discretization order, governing equation, or boundary condition mismatch persisting after parameter alignment.
3. `numerical_stability_error` — CFL violation, explicit-integrator blow-up, oscillation, or `NaN`/`Inf`/`OverflowError`.
4. `environment_drift` — container Python/package/hardware drift or missing dependency (`ImportError`).
5. `data_mismatch` — absent external datasets, split differences, or preprocessing mismatch.
6. `paper_underspecified` — required hyperparameters or metric definitions omitted from manuscript text.
7. `insufficient_attribution_basis` — honest fallback when artifacts cannot uniquely isolate one cause; list eliminated categories in `ruled_out`.

## Diagnostic-Only Six-Column Table

When no executable candidate script is supplied, populate `result.diagnostic_table` with `item`, `source`, `actual`, `delta`, `impact`, `verification_step` and state plainly that no solver executed.
