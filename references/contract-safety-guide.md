# Dynamic Contract Routing, Zero-Duplication Budget Guard & Turn-4 Safety Invariants

## Runtime Contract Authority & Zero Alias Duplication

- Parse `/input/case.json -> output_contract` dynamically across flat dicts, nested schema dicts (`{type, description, path}`), JSON Schema (`properties`), and list forms.
- Route every domain alias (`method_runs`, `parameter_alignment`, `metric_comparison`, `metrics_comparison`, `benchmark_comparison`, `deviation_attribution`, `scope_boundary`, `environment_snapshot`, `uncertainties`) directly to its canonical structured payload — never falling back to generic summary boilerplate.
- **Zero undeclared alias duplication**: Whenever `output_contract` declares a key for a semantic family (`candidates`, `environment`, `parameters`, `tolerances`, `attributions`, `boundary`, `uncertainty`), omit undeclared duplicate canonical keys (`candidate_runs`, `candidate_executions`, `parameter_triad`, `parameter_comparison`, `tolerance_comparisons`, `metric_evaluation`, `discrepancy_attributions`, `discrepancy_attribution`, `synthetic_boundary`, `uncertainty`) to preserve budget headroom for complete parameter and tolerance rows.
- Emit every declared `output_contract` key first in `/app/output/result.json` with zero `null` placeholders and auto-materialize any `type == "path"` companion under `/app/output/`.

## Deterministic `100..18,500` B Compaction Cascade

If minified UTF-8 `/app/output/result.json` exceeds `18,500` bytes:
1. Compact undeclared auxiliary metadata (`source.digests`, `editable_sources`, `exports`, `result.numeric_facts`) first without touching declared contract tables.
2. Clip verbatim quotes on sentence/word boundaries (`140 -> 96 -> 64` chars) without ever inserting `...` or `…`, and trim undeclared auxiliary lists.
3. Trim long prose fields (`note`, `detail`, `resolution`, `rationale`) inside domain entries while retaining full parameter triad and tolerance comparison rows, zero `null` values, zero `NaN`/`Inf`, zero host filesystem paths, and zero forbidden residues.

## Lossless `finalize --autofix` & Anti-Clobber Rules

- Missing, empty, or malformed `/app/work/vl4_enrichment.json`: `finalize --autofix` preserves Step-1's complete `status="answered"` `/app/output/result.json` and all companion files (`run-review.md`, `anomaly-report.json`, `type=="path"` companions) 100% intact and exits `0`.
- Single-file enrichment `/app/work/vl4_enrichment.json` (`<= 9,500` B): merges refined verdicts, attributions, verified quotes, caveats, uncertainties, and `repro_report_markdown` (stitched cleanly with the deterministic telemetry ledger into `/app/output/run-review.md`).
- Candidate verification gate: any candidate referenced in enrichment `method_verdicts` or `discrepancy_attributions` must match an actual Step-1 subprocess ID; fabricated candidate names are rejected into `uncertainty` (`unverified_candidate_rejected`).
- Protected structured slots: plain-string overrides on structured dict/list slots are blocked and logged in `metadata.audit_notes`; non-overclaim booleans on `synthetic_boundary`/`scope_boundary` are locked unconditionally.

## Three-State & Degraded-Solver Recovery

- **Missing/corrupt case JSON**: emits valid minified `result.json` with `status: "input_error"`, sanitized paths, and exit code `0`.
- **Empty `{}` case or scanned PDF**: flags `pdf_no_text_layer`, sets `status: "insufficient_evidence"`, and exits `0`.
- **Solver crash or `ImportError`**: isolates execution failure (`dependency_missing` / `execution_failed_not_metric_mismatch`) in `candidate_runs`, `uncertainty`, and `anomaly-report.json` without polluting tolerance tables, completing Turn 4 with terminal `status: "answered"`.
