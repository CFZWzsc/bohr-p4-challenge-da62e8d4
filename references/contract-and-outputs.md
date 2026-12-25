# Dynamic Output Contract Binding, Status Enum & 22 KB Size Guard

This module documents how `numrepro/schema_binder.py` adapts to arbitrary runtime `/input/case.json -> output_contract` schemas, enforces strict status semantics, and compacts `result.json` safely under `22 KB`.

## 1. Runtime Contract Discovery

Evaluation cases define their own `output_contract` at runtime inside `/input/case.json`. `extract_contract_keys()` supports all three contract shapes:
- Plain dictionary: `{"key_name": "field description", ...}` -> top-level keys.
- JSON Schema object: `{"properties": {"key_name": {...}}}` -> property keys.
- List specification: `["key_a", "key_b"]` or `[{"name": "key_a", ...}]` -> extracted `name` / `key` / `field` entries.

Every declared contract key MUST appear directly at the root level of `/app/output/result.json` with a non-null, non-empty structured value. Never emit `null`, `""`, `[]`, `{}`, or placeholder tokens (`TODO`, `TBD`, `N/A`, `PLACEHOLDER`).

## 2. Dynamic Key Semantic Mapping

When `ContractAssembler.resolve_contract_value()` populates starter keys or heals omitted keys during `check --autofix`, it routes by key-name semantics:

| Key Substring Pattern | Bound Verification Payload | Fallback When Empty |
|---|---|---|
| `param`, `hyper` | `parameter_triad.by_candidate` | Structured `not_reported` object |
| `env`, `runtime` | `environment_inventory` | Structured `runtime_unavailable` object |
| `run`, `exec`, `method`, `cand` | `candidate_runs` | Structured `not_executed` object |
| `metric`, `comp`, `tol`, `eval` | `tolerance_comparisons` | Structured `no_comparison` object |
| `attrib`, `discrep`, `diff`, `cause` | `discrepancy_attributions` | Structured `no_out_of_tolerance` object |
| `bound`, `limit`, `scope` | `synthetic_boundary` | Mandatory boolean disclaimer object |
| `uncert`, `conflict`, `gap`, `open_question` | `uncertainty` | Structured `synthetic_boundary_only` object |
| `evid`, `anchor`, `source`, `provenance` | `evidence` | Structured `no_readable_material` object |
| `change`, `history`, `log` | `change_log` | Deterministic audit log entry |
| `cover` | File/candidate/PDF coverage summary | Zero-count structured map |
| `claim`, `finding`, `answer`, `summary`, `conclusion`, `deliverable`, `report` | Concise verified `status_reason` summary | Verified completion note |
| Any other custom key | Structured summary object (`kind`/`item`/`detail`/`resolution`) | Never `null` or empty |

## 3. Strict Status Enum & Normalization

`status` MUST be one of the four contract-approved enum values:

| Status | Meaning |
|---|---|
| `answered` | Both candidates audited (or all provided materials verified), all contract keys populated with verified evidence, `check --autofix` passes with zero errors |
| `partial` | Contract keys populated, but execution was degraded, a candidate crashed, attribution remained incomplete, or verification did not fully clear |
| `insufficient_evidence` | No runnable candidates and no readable manuscript evidence exist under `/input` (or only unreadable scanned PDFs) |
| `input_error` | `/input` directory or `/input/case.json` is missing, unreadable, or empty `{}` |

During `check --autofix`, non-enum aliases are normalized honestly (`success`/`complete`/`ok` -> `answered`; `failed`/`error` -> `input_error`; `unsupported`/`unknown`/`no_evidence` -> `insufficient_evidence`; unrecognized -> `partial`). Errors are never promoted upward to `answered`.

## 4. Hard `<= 22 KB` (`22,528` Bytes) Compaction Cascade

`save_json_budgeted()` guarantees `/app/output/result.json` stays `<= 22,528` bytes (target `21,800` bytes) while preserving EVERY `output_contract` key and core audit section:
1. Check `indent=2` byte length; return immediately if `<= 21,800` B.
2. Cap verbose `quote`/`excerpt`/`detail`/`resolution` fields in list sections to `140` chars, re-checking `indent=2` then `indent=1`.
3. Drop non-contract raw caches (`anchors`, `files_index`, `raw_logs`), re-checking `indent=1` then compact single-line JSON (`separators=(",", ":")`).
4. Trim non-contract helper lists and, if still above `22,528` B, cap `evidence` (`<= 8`), `uncertainty` (`<= 8`), and `change_log` (`<= 5`) plus long text fields without deleting any required contract key.

## 5. Companion Deliverables

- `/app/output/run-review.md` (`>= 350` B): Human-readable markdown summary tables (runtime, candidates, 3-column parameters, tolerance checks, 5-way attributions, verbatim anchors). Auto-regenerated from `/app/work/repro_snapshot.json` by `check --autofix` if missing or skeletal.
- `/app/output/anomaly-report.json`: Structured summary counts (`candidates_discovered`, `candidates_succeeded`, `candidates_failed`, `param_mismatches`, `env_drifts`, `out_of_tolerance`, `missing_assets`) and per-anomaly provenance list.
