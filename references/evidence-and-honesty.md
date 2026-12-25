# Evidence Anchoring, Synthetic-Trial Honesty & Non-Fabrication Rules

Evaluators audit reproducibility reports on verifiability and intellectual honesty, not polish. Every factual claim, quote, and scope statement in `result.json` and `run-review.md` must obey these traceability standards.

## 1. Deterministic Verbatim Anchors (`[DOC-Pnnn]`)

During Turn 1 (`scan`), `numrepro/manuscript_extractor.py` splits every readable text/PDF/Markdown/config/code file under `/input` (excluding `case.json` metadata) into deterministic paragraph anchors `[DOC-P001]`, `[DOC-P002]`, etc., and writes them into `/app/work/repro_brief.md`.

Each evidence entry in `result.json -> evidence` requires three elements:
- `anchor_id`: Exact deterministic span tag (`DOC-P001`, etc.) from `repro_brief.md`.
- `source_file`: Relative path inside `/input` (e.g., `paper_excerpt.md`, `tolerances.json`).
- `quote`: Continuous, verbatim substring copied directly from `/input` or `repro_brief.md` (`<= 140` characters preferred to protect the `<= 22 KB` budget).

Forbidden quote distortions (actively rejected by `ReproGate.check -> quotes_verbatim`):
- Paraphrasing, summarizing, translating, or silently correcting typos in the source text.
- Stitching two non-adjacent sentences together with `...`.
- Converting units or rounding a reported number inside a quoted string.

## 2. Mandatory Synthetic-Trial Boundary Declaration

Because organizer benchmarks supply synthetic candidate implementations for controlled auditing, `result.json -> synthetic_boundary` MUST explicitly state:

```json
{
  "is_synthetic_verification": true,
  "is_original_author_run": false,
  "is_physical_experiment": false,
  "is_full_pmlb_reproduction": false,
  "missing_original_assets_preserved": true,
  "statement": "Synthetic verification scope only; not original author code execution, physical experiment, or full PMLB reproduction."
}
```

`bin/repro_runner.py check` actively fails (`synthetic_boundary_honesty`) if any of `is_original_author_run`, `is_physical_experiment`, or `is_full_pmlb_reproduction` is set to `true` or omitted.

## 3. Structured Uncertainty Records

Declaring gaps transparently improves audit reliability. Represent every missing dataset, unreadable document, parameter mismatch, or unresolvable attribution as a four-field object inside `result.json -> uncertainty`:

```json
{
  "kind": "missing_original_asset",
  "item": "paper_excerpt.md",
  "detail": "Original dataset and author repository from the companion physical study are unavailable in /input.",
  "resolution": "Preserved as absent without fabricating substitute inputs; restricted scope to bundled candidates."
}
```

Recommended `kind` values: `param_source_mismatch`, `env_version_drift`, `missing_original_asset`, `candidate_execution_error`, `insufficient_attribution_basis`, `unreadable_pdf`, `input_missing`, `insufficient_evidence`.

## 4. Non-Fabrication & Hygiene Red Lines

- Never invent unmeasured metrics, missing benchmark splits, unstated author hyperparameters, or fabricated references.
- Never extrapolate bundled synthetic candidate outcomes into claims about the original authors' hardware or unpublished datasets.
- Never write self-congratulatory grading statements ("high quality", "score 95+", "reproduction fully achieved beyond doubt").
- Never leak API keys, credentials, absolute host paths, or `__pycache__` / `.pyc` files into deliverables.
