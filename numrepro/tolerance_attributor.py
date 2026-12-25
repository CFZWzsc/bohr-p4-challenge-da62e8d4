"""Pre-registered tolerance comparison and evidence-backed discrepancy attribution."""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

from . import RunOutcome
from .manuscript_extractor import ManuscriptArchive

_REF_VAL_RX = re.compile(
    r"(?i)\b(final_x|x_final|final_energy|energy_err|rmse|mae|l2_error|max_error|accuracy|f1|loss|steady_state|amplitude|peak_value)\b\s*(?:=|:|of)\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
)
_TOL_RX = re.compile(
    r"(?i)\b(?:tolerance|abs_tol|atol|max_abs_diff)\b[^0-9eE\-\+\n]{0,20}([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
)
_SCHEME_HINT_RX = re.compile(r"(?i)\b(euler|rk4|runge[- ]?kutta|crank[- ]?nicolson|verlet|leapfrog|implicit|explicit|trapezoidal)\b")


class ToleranceAuditor:
    """Evaluates measured candidate outputs against pre-registered reference values & tolerances."""

    SYNTHETIC_BOUNDARY_NOTE = (
        "Synthetic verification scope: organizer-supplied candidate runs verify parameter provenance, "
        "runtime environment, and pre-registered tolerances ONLY; they are NOT the original authors' "
        "code execution, physical laboratory experiments, or full PMLB benchmark reproductions."
    )

    def evaluate(
        self,
        archive: ManuscriptArchive,
        runs: list[RunOutcome],
        triad_info: dict[str, Any],
        env_info: dict[str, Any],
    ) -> dict[str, Any]:
        refs, tolerances, ref_sources = self._load_references_and_tolerances(archive)
        comparisons: list[dict[str, Any]] = []
        attributions: list[dict[str, Any]] = []

        mismatches_by_cand: dict[str, list[dict[str, Any]]] = {}
        for mm in triad_info.get("mismatches") or []:
            mismatches_by_cand.setdefault(mm["candidate"], []).append(mm)

        triad_by_cand: dict[str, list[dict[str, Any]]] = triad_info.get("by_candidate") or {}
        env_drifts = env_info.get("env_mismatches") or []

        for run in runs:
            if not run.executed or run.exit_code != 0:
                comparisons.append({
                    "candidate": run.candidate_name,
                    "metric": "execution_status",
                    "reference_value": "exit_code=0",
                    "measured_value": f"exit_code={run.exit_code}",
                    "abs_diff": None,
                    "rel_diff": None,
                    "tolerance": None,
                    "within_tolerance": False,
                    "verdict": "execution_failed_not_metric_mismatch",
                    "detail": run.failure_note,
                })
                attributions.append({
                    "candidate": run.candidate_name,
                    "metric": "execution_status",
                    "category": "environment" if "ModuleNotFoundError" in run.failure_note or "ImportError" in run.failure_note else "implementation",
                    "attribution_basis": "direct_execution_error",
                    "evidence_file": run.stderr_log,
                    "quote": run.failure_note[:180],
                    "ruled_out": ["metric_mismatch (candidate failed before emitting valid outputs)"],
                })
                continue

            matched_any = False
            for m_name, measured in run.metrics.items():
                ref_key = self._match_ref_key(m_name, refs)
                if ref_key is None:
                    continue
                matched_any = True
                ref_val = refs[ref_key]
                tol = tolerances.get(ref_key, tolerances.get("__default__", 1e-3))
                abs_diff = abs(measured - ref_val)
                rel_diff = (abs_diff / abs(ref_val)) if abs(ref_val) > 1e-15 else (0.0 if abs_diff == 0.0 else math.inf)
                within = abs_diff <= tol
                comparisons.append({
                    "candidate": run.candidate_name,
                    "metric": m_name,
                    "reference_key": ref_key,
                    "reference_source": ref_sources.get(ref_key, "case_spec"),
                    "reference_value": ref_val,
                    "measured_value": measured,
                    "abs_diff": round(abs_diff, 8),
                    "rel_diff": round(rel_diff, 8) if math.isfinite(rel_diff) else None,
                    "tolerance": tol,
                    "within_tolerance": within,
                    "verdict": "pass_within_tolerance" if within else "fail_out_of_tolerance",
                })
                if not within:
                    attributions.append(
                        self._attribute_out_of_tolerance(
                            run=run,
                            metric=m_name,
                            abs_diff=abs_diff,
                            tol=tol,
                            param_mismatches=mismatches_by_cand.get(run.candidate_name, []),
                            triad_rows=triad_by_cand.get(run.candidate_name, []),
                            env_drifts=env_drifts,
                            archive=archive,
                        )
                    )

            if not matched_any:
                comparisons.append({
                    "candidate": run.candidate_name,
                    "metric": "unaligned_metrics",
                    "reference_value": refs or "not_reported",
                    "measured_value": run.metrics or "none_parsed",
                    "abs_diff": None,
                    "rel_diff": None,
                    "tolerance": tolerances or "not_reported",
                    "within_tolerance": False,
                    "verdict": "reference_or_metric_unmatched",
                })

        return {
            "references_loaded": refs,
            "tolerances_loaded": tolerances,
            "comparisons": comparisons,
            "attributions": attributions,
            "synthetic_boundary_disclaimer": self.SYNTHETIC_BOUNDARY_NOTE,
        }

    def _load_references_and_tolerances(self, archive: ManuscriptArchive) -> tuple[dict[str, float], dict[str, float], dict[str, str]]:
        refs: dict[str, float] = {}
        tols: dict[str, float] = {}
        srcs: dict[str, str] = {}

        def _ingest_spec(obj: dict[str, Any], src_label: str) -> None:
            for rk in ("reference_metrics", "reference_values", "paper_metrics", "targets", "expected_metrics"):
                sub = obj.get(rk)
                if isinstance(sub, dict):
                    for k, v in sub.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            refs[str(k)] = float(v)
                            srcs[str(k)] = src_label
                        elif isinstance(v, dict) and isinstance(v.get("value"), (int, float)):
                            refs[str(k)] = float(v["value"])
                            srcs[str(k)] = src_label
                            if isinstance(v.get("tolerance"), (int, float)):
                                tols[str(k)] = float(v["tolerance"])
            for tk in ("tolerances", "pre_registered_tolerances", "metric_tolerances"):
                sub = obj.get(tk)
                if isinstance(sub, dict):
                    for k, v in sub.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            tols[str(k)] = float(v)
                elif isinstance(sub, (int, float)) and not isinstance(sub, bool):
                    tols["__default__"] = float(sub)
            if isinstance(obj.get("tolerance"), (int, float)):
                tols["__default__"] = float(obj["tolerance"])

        _ingest_spec(archive.case_obj, "case.json")
        for rel, txt in archive.texts_by_rel.items():
            if rel.endswith(".json") and rel != "case.json":
                try:
                    loaded = json.loads(txt)
                    if isinstance(loaded, dict):
                        _ingest_spec(loaded, rel)
                except Exception:  # noqa: BLE001
                    continue

        # Fallback regex scan of manuscript prose if no explicit JSON reference values
        if not refs:
            for rel, txt in archive.texts_by_rel.items():
                if rel.endswith((".md", ".txt", ".pdf")):
                    for m in _REF_VAL_RX.finditer(txt):
                        refs.setdefault(m.group(1), float(m.group(2)))
                        srcs.setdefault(m.group(1), rel)
                    for tm in _TOL_RX.finditer(txt):
                        tols.setdefault("__default__", float(tm.group(1)))

        return refs, tols, srcs

    @staticmethod
    def _match_ref_key(metric_name: str, refs: dict[str, float]) -> str | None:
        if metric_name in refs:
            return metric_name
        low = metric_name.lower()
        for k in refs:
            if k.lower() == low:
                return k
        return None

    @staticmethod
    def _attribute_out_of_tolerance(
        *,
        run: RunOutcome,
        metric: str,
        abs_diff: float,
        tol: float,
        param_mismatches: list[dict[str, Any]],
        triad_rows: list[dict[str, Any]],
        env_drifts: list[dict[str, Any]],
        archive: ManuscriptArchive,
    ) -> dict[str, Any]:
        ruled_out: list[str] = []
        # 1. Parameter mismatch check
        if param_mismatches:
            mm = param_mismatches[0]
            return {
                "candidate": run.candidate_name,
                "metric": metric,
                "category": "parameter",
                "attribution_basis": "param_source_mismatch_verified",
                "detail": (
                    f"{metric} abs_diff={abs_diff:.6g} exceeds tolerance={tol:.6g}; "
                    f"parameter '{mm['parameter']}' differs (paper={mm['paper_declared']} vs repo_default={mm['repo_default']})."
                ),
                "evidence_file": mm["code_source"],
                "ruled_out": ["execution_crash (exit_code=0)"],
            }
        ruled_out.append("parameter (all matched paper vs repo defaults aligned)")

        # 2. Implementation scheme difference (e.g. paper declares RK4 while candidate implements Euler)
        paper_schemes: set[str] = set()
        for rel, txt in archive.texts_by_rel.items():
            if rel.endswith((".md", ".txt", ".pdf")):
                paper_schemes |= {m.group(1).lower() for m in _SCHEME_HINT_RX.finditer(txt)}
        code_txt = archive.texts_by_rel.get(run.script_rel, "")
        code_schemes = {m.group(1).lower() for m in _SCHEME_HINT_RX.finditer(code_txt)}
        if paper_schemes and code_schemes and not (paper_schemes & code_schemes):
            return {
                "candidate": run.candidate_name,
                "metric": metric,
                "category": "implementation",
                "attribution_basis": "numerical_scheme_mismatch",
                "detail": (
                    f"{metric} abs_diff={abs_diff:.6g} exceeds tolerance={tol:.6g}; "
                    f"paper specifies {sorted(paper_schemes)} whereas {run.script_rel} implements {sorted(code_schemes)}."
                ),
                "evidence_file": run.script_rel,
                "ruled_out": ruled_out,
            }
        ruled_out.append("implementation (no explicit numerical scheme divergence found)")

        # 3. Environment drift
        if env_drifts:
            d0 = env_drifts[0]
            return {
                "candidate": run.candidate_name,
                "metric": metric,
                "category": "environment",
                "attribution_basis": "runtime_version_drift",
                "detail": f"{metric} abs_diff={abs_diff:.6g} > tol={tol:.6g}; {d0['component']} paper={d0['paper_declared']} vs actual={d0['actual_runtime']}.",
                "evidence_file": "runtime_inventory",
                "ruled_out": ruled_out,
            }
        ruled_out.append("environment (no declared dependency drift detected)")

        # 4. Missing original data/repo
        if archive.missing_assets:
            return {
                "candidate": run.candidate_name,
                "metric": metric,
                "category": "data",
                "attribution_basis": "missing_original_dataset_or_repo",
                "detail": f"{metric} abs_diff={abs_diff:.6g} > tol={tol:.6g}; original data/repository is absent from /input.",
                "evidence_file": archive.missing_assets[0]["source_file"],
                "ruled_out": ruled_out,
            }
        ruled_out.append("data (no missing-data note detected)")

        # 5. Paper underspecification (candidate depends on parameters omitted in manuscript)
        omitted_params = [r["parameter"] for r in triad_rows if r.get("flag") == "paper_not_reported_using_repo_default"]
        if omitted_params:
            joined = ", ".join(omitted_params[:5])
            return {
                "candidate": run.candidate_name,
                "metric": metric,
                "category": "paper_underspecified",
                "attribution_basis": "manuscript_omitted_hyperparameters",
                "detail": (
                    f"{metric} abs_diff={abs_diff:.6g} > tol={tol:.6g}; manuscript omits value(s) for "
                    f"[{joined}], forcing reliance on repository default(s) in {run.script_rel}."
                ),
                "evidence_file": run.script_rel,
                "ruled_out": ruled_out,
            }
        ruled_out.append("paper_underspecified (no code-only unstated hyperparameters detected)")

        # 6. Honest fallback: insufficient_attribution_basis
        return {
            "candidate": run.candidate_name,
            "metric": metric,
            "category": "insufficient_attribution_basis",
            "attribution_basis": "insufficient_attribution_basis",
            "detail": (
                f"{metric} abs_diff={abs_diff:.6g} exceeds tolerance={tol:.6g}, "
                "but available files do not isolate a single root cause; recorded honestly without speculation."
            ),
            "evidence_file": run.stdout_log,
            "ruled_out": ruled_out,
        }
