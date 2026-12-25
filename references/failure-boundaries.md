# Failure Modes, Adversarial Edge Cases & Graceful Recovery

This reference specifies deterministic fallback behavior for degraded inputs, execution failures, and resource constraints so every case terminates cleanly with exit code `0` and an honest, parseable `/app/output/result.json`.

## 1. Input & Document Extraction Failures

| Failure Condition | Detection Signal | Required Recovery |
|---|---|---|
| Missing `/input` or absent/empty `case.json` | `archive.case_obj == {}` | Emit valid `result.json` with `status: "input_error"`, record `input_missing` in `uncertainty`, write `run-review.md` and `anomaly-report.json`, exit `0` |
| Empty workspace (no scripts and no text anchors) | `runs == []` and `anchors == []` | Emit valid `result.json` with `status: "insufficient_evidence"`, populate any contract keys with structured `not_executed`/`no_readable_material` objects |
| Scanned PDF with no embedded text layer | `extract_pdf_plain()` returns empty string -> recorded in `unreadable_pdfs` | Do not guess manuscript numbers; if platform `ocr-tool` / `pdf-render-tool` is invoked manually, label OCR text as inferred; if still unreadable, set `status: "insufficient_evidence"` |
| Missing `PyMuPDF` (`fitz`) or `pypdf` | Guarded `try/except` in `manuscript_extractor.py` | Automatically cascades `fitz` -> `pypdf` -> `pdftotext` -> stdlib zlib stream fallback with zero crash |

## 2. Candidate Execution & Dependency Failures

| Failure Condition | Detection Signal | Required Recovery |
|---|---|---|
| Candidate throws `ModuleNotFoundError` / `ImportError` | `exit_code != 0` and traceback in `stderr_log` | Record `verdict: "execution_failed_not_metric_mismatch"`, attribute to `category: "environment"`, cite `stderr_log`, and never mark as tolerance failure |
| Candidate syntax/runtime exception | `exit_code != 0` | Record exact traceback tail in `failure_note`, attribute to `category: "implementation"`, continue executing the remaining candidate(s) |
| Candidate hangs or exceeds timeout (`45 s`) | `subprocess.TimeoutExpired` (`exit_code: -1`) | Kill subprocess cleanly, capture partial stdout, log timeout in `stderr_log` and `anomaly-report.json`, continue auditing remaining candidates |
| Candidate prints unstructured stdout with no numeric metrics | `metrics == {}` despite `exit_code == 0` | Emit `verdict: "reference_or_metric_unmatched"`, inspect `/app/work/logs/<cand>.stdout.log` if needed, never fabricate numbers |

## 3. Parameter, Tolerance & Attribution Ambiguities

- **Paper omits parameter present in code**: Record `paper_declared: "not_reported"`, `flag: "paper_not_reported_using_repo_default"`, and treat as evidence for `paper_underspecified` if metrics exceed tolerance.
- **Conflicting values within paper or between paper and config**: Log both values verbatim inside `uncertainty` (`kind: "source_conflict"`), cite both `[DOC-Pnnn]` anchors, and keep `status: "partial"` if the conflict prevents a unique reference verdict.
- **Missing original dataset or author repository**: Flag `missing_original_asset` in `anomaly-report.json` and `uncertainty`; never synthesize replacement data or declare full reproduction.
- **Out-of-tolerance metric with no isolated cause**: Emit `category: "insufficient_attribution_basis"` listing all five eliminated causes in `ruled_out`.

## 4. Verification Gate & Budget Recovery

1. **Quote verification failure (`quotes_verbatim`)**: Replace any paraphrased quote in `result.json` with an exact contiguous substring copied from `/app/work/repro_brief.md`, then re-run `bin/repro_runner.py check --autofix`.
2. **Oversized `result.json` (`> 22,528` B)**: Run `bin/repro_runner.py check --autofix` to invoke `save_json_budgeted()`, moving verbose prose tables into `/app/output/run-review.md`.
3. **Unresolved self-check failure**: Never force `status: "answered"`; downgrade `status` to `"partial"`, explain the exact failing check inside `status_reason`, and retain verified partial artifacts.
4. **Approaching Harbor budget (64 calls / 900 s / 16,384 tokens)**: Halt extra exploration immediately, finalize `result.json` via `check --autofix`, and deliver honest `"partial"` results rather than risking timeout across the 3-case batch.
