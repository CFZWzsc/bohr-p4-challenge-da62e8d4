# Reproduction Execution Protocol, Parameter Triad & Runtime Fingerprinting

This module governs how candidate numerical methods are discovered, executed deterministically, reconciled across three parameter provenance columns, and anchored to the actual container runtime.

## 1. Candidate Discovery & Isolated Subprocess Execution

1. **Discovery precedence**: `numrepro/sandbox_executor.py` inspects `/input/case.json` keys (`candidates`, `methods`, `implementations`, `scripts`) first, then recursively discovers runnable `.py` files under `/input`, skipping `__init__.py`, `setup.py`, `conftest.py`, `test_*.py`, and `__pycache__`.
2. **Deterministic isolation**: Every candidate runs as a dedicated subprocess using `python3 -B` with `PYTHONDONTWRITEBYTECODE=1`, `PYTHONHASHSEED=0`, working directory anchored to the script's parent folder, and a strict wall-clock timeout (`45 s` default).
3. **Mandatory execution trace fields**: Each candidate record MUST preserve:
   - `candidate` and `script` (relative path under `/input`)
   - `sha256` (full SHA-256 digest of the executed source file for independent re-verification)
   - `command` (exact argv list)
   - `executed` (boolean), `exit_code` (integer or `null`), and `elapsed_sec`
   - `stdout_log` and `stderr_log` paths under `/app/work/logs/`
   - `metrics` (parsed numeric dictionary from JSON stdout or `key=value` lines) and `failure_note`
4. **Crash vs. Discrepancy Separation**: When `exit_code != 0` or a timeout occurs, classify the outcome as `execution_failed_not_metric_mismatch` and inspect `stderr_log` (`ModuleNotFoundError`/`ImportError` -> `environment`; runtime traceback -> `implementation`). Never treat an execution abort as a numerical accuracy mismatch.

## 2. Three-Column Parameter Reconciliation (`paper_claimed` vs `repo_default` vs `actual_executed`)

Numerical agreement can mask hidden compensations when manuscript values, code defaults, and runtime arguments diverge. Every hyperparameter MUST be audited across three explicit columns:

| Logical Column | JSON Field | Authoritative Source | Guardrail |
|---|---|---|---|
| `paper_claimed` | `paper_declared` | `/input/case.json -> paper_parameters` or manuscript prose/tables (`.md`, `.txt`, `.pdf`) | Never read from candidate `.py` files; emit `"not_reported"` when paper omits the value |
| `repo_default` | `repo_default` | Static AST extraction of module assignments, config dict literals, function defaults, and `argparse` `default=` values inside each candidate `.py` | Emit `"not_reported"` if no default exists in code |
| `actual_executed` | `actual_runtime` | Actual value passed during isolated execution (code default unless explicit CLI/config override ran) | Always reflect what actually ran, never what the paper wished to run |

### Provenance Flags
- `aligned`: `paper_declared` and `repo_default` match within floating-point equality (`1e-12`) or case-insensitive string equality.
- `param_source_mismatch`: Manuscript declaration conflicts with repository default; logged simultaneously in `parameter_triad.mismatches` and `anomaly-report.json`.
- `paper_not_reported_using_repo_default`: Candidate depends on a code default omitted from the manuscript; feeds into `paper_underspecified` attribution if metrics fail tolerance.
- `repo_default_not_found`: Paper specifies a parameter that could not be located statically in the candidate script.

## 3. Live Environment Fingerprinting

Never substitute environment descriptions copied from a paper for the container's real software stack. `RuntimeInventory.capture()` records:
- Live `python_version`, `os`, `machine`, `cpu_count`, and `python_hash_seed: "0"`.
- Installed package versions queried via `importlib.metadata.version()` (`numpy`, `scipy`, `pandas`, `sklearn`, `torch`, `fitz`, `pypdf`), labeling absent libraries honestly as `"not_installed"`.
- Detected `env_mismatches` whenever a manuscript explicitly names a library or Python version that differs from live runtime (`major` when uninstalled or major-version mismatch; `minor_version_diff` on minor drift).
- Redacted tool declarations discovered in `environment/resources.yaml` (stripping any secret/token-like lines).
