"""Deterministic tolerance arithmetic, 3-column parameter reconciliation, and ACM grading."""

from __future__ import annotations

import math
from typing import Any

from .schema_types import (
    DeviationEntry,
    ParameterAlignmentRow,
    ToleranceVerdictRow,
    VALID_ATTRIBUTION_CATEGORIES,
)


def _to_float_or_none(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        return None if (math.isnan(fval) or math.isinf(fval)) else fval
    if isinstance(value, str):
        cleaned = value.strip().rstrip("%")
        if not cleaned or cleaned.lower() in {"null", "none", "nan", "not_reported", "missing"}:
            return None
        try:
            fval = float(cleaned)
            return None if (math.isnan(fval) or math.isinf(fval)) else fval
        except ValueError:
            return None
    return None


def evaluate_metric_tolerance(
    *,
    method_id: str,
    metric: str,
    reference_value: Any,
    observed_value: Any,
    atol: Any = None,
    rtol: Any = None,
    comparison_rule: str = "combined",
    ref_evidence: dict[str, str] | None = None,
    obs_evidence: dict[str, str] | None = None,
) -> ToleranceVerdictRow:
    """Compute signed diff, abs/rel error, and exact tolerance verdict without LLM guesswork."""
    ref = _to_float_or_none(reference_value)
    obs = _to_float_or_none(observed_value)
    a_tol = _to_float_or_none(atol)
    r_tol = _to_float_or_none(rtol)
    rule = (comparison_rule or "combined").strip().lower()

    if ref is None:
        return ToleranceVerdictRow(
            method_id=method_id,
            metric=metric,
            reference_value=None,
            observed_value=obs,
            signed_diff=None,
            abs_error=None,
            rel_error=None,
            atol=a_tol,
            rtol=r_tol,
            comparison_rule=rule,
            verdict="uncomparable_missing_reference",
            ref_evidence=ref_evidence,
            obs_evidence=obs_evidence,
        )

    if obs is None:
        return ToleranceVerdictRow(
            method_id=method_id,
            metric=metric,
            reference_value=ref,
            observed_value=None,
            signed_diff=None,
            abs_error=None,
            rel_error=None,
            atol=a_tol,
            rtol=r_tol,
            comparison_rule=rule,
            verdict="uncomparable_missing_observed",
            ref_evidence=ref_evidence,
            obs_evidence=obs_evidence,
        )

    diff = obs - ref
    abs_err = abs(diff)
    if abs(ref) > 0.0:
        rel_err: float | None = abs_err / abs(ref)
    else:
        rel_err = 0.0 if abs_err == 0.0 else None

    if a_tol is None and r_tol is None:
        return ToleranceVerdictRow(
            method_id=method_id,
            metric=metric,
            reference_value=round(ref, 8),
            observed_value=round(obs, 8),
            signed_diff=round(diff, 8),
            abs_error=round(abs_err, 8),
            rel_error=round(rel_err, 8) if rel_err is not None else None,
            atol=None,
            rtol=None,
            comparison_rule=rule,
            verdict="uncomparable_no_tolerance",
            ref_evidence=ref_evidence,
            obs_evidence=obs_evidence,
        )

    eff_atol = a_tol if a_tol is not None else 0.0
    eff_rtol = r_tol if r_tol is not None else 0.0
    bound: float
    passed: bool

    match rule:
        case "abs_only" | "atol":
            bound = eff_atol
            passed = abs_err <= bound
        case "rel_only" | "rtol":
            bound = eff_rtol * abs(ref)
            passed = abs_err <= bound
        case "strict_both" | "and":
            cond_a = (abs_err <= eff_atol) if a_tol is not None else True
            cond_r = (abs_err <= eff_rtol * abs(ref)) if r_tol is not None else True
            passed = cond_a and cond_r
            bound = min(
                [b for b in (a_tol, (r_tol * abs(ref)) if r_tol is not None else None) if b is not None],
                default=0.0,
            )
        case "either" | "or":
            cond_a = (abs_err <= eff_atol) if a_tol is not None else False
            cond_r = (abs_err <= eff_rtol * abs(ref)) if r_tol is not None else False
            passed = cond_a or cond_r
            bound = max(eff_atol, eff_rtol * abs(ref))
        case _:
            # IEEE / NumPy isclose standard: |obs - ref| <= atol + rtol * |ref|
            bound = eff_atol + eff_rtol * abs(ref)
            passed = abs_err <= bound

    margin = round(abs_err / bound, 6) if bound > 0.0 else (0.0 if abs_err == 0.0 else 999999.0)
    return ToleranceVerdictRow(
        method_id=method_id,
        metric=metric,
        reference_value=round(ref, 8),
        observed_value=round(obs, 8),
        signed_diff=round(diff, 8),
        abs_error=round(abs_err, 8),
        rel_error=round(rel_err, 8) if rel_err is not None else None,
        atol=a_tol,
        rtol=r_tol,
        comparison_rule=rule,
        verdict="within_tolerance" if passed else "exceeds_tolerance",
        margin_ratio=margin,
        ref_evidence=ref_evidence,
        obs_evidence=obs_evidence,
    )


def _norm_param_token(val: Any) -> str:
    if val is None:
        return "not_reported"
    s = str(val).strip()
    if not s or s.lower() in {"none", "null", "n/a", "not_reported", "missing"}:
        return "not_reported"
    try:
        return f"{float(s):.12g}"
    except ValueError:
        return s


def reconcile_parameter_triad(raw_rows: list[dict[str, Any]]) -> list[ParameterAlignmentRow]:
    """Normalize 3-column parameter comparisons (paper vs repo_default vs actual_executed)."""
    out: list[ParameterAlignmentRow] = []
    for row in raw_rows:
        if not isinstance(row, dict):
            continue
        pname = str(row.get("parameter") or row.get("name") or "").strip()
        if not pname:
            continue
        paper_v = row.get("paper_claimed", row.get("paper", "not_reported"))
        repo_v = row.get("repo_default", row.get("repo", "not_reported"))
        actual_v = row.get("actual_executed", row.get("actual", "not_reported"))

        np_v = _norm_param_token(paper_v)
        nr_v = _norm_param_token(repo_v)
        na_v = _norm_param_token(actual_v)

        if np_v == "not_reported" and nr_v == "not_reported":
            status = "unreported_in_sources"
        elif np_v == "not_reported":
            status = "paper_not_reported" if na_v == nr_v else "param_source_mismatch"
        elif nr_v == "not_reported":
            status = "repo_not_reported" if na_v == np_v else "param_source_mismatch"
        elif np_v == nr_v == na_v:
            status = "aligned"
        elif np_v != nr_v and na_v == np_v:
            status = "repo_default_overridden_to_paper"
        elif np_v != nr_v and na_v == nr_v:
            status = "param_source_mismatch"
        else:
            status = "param_source_mismatch"

        explicit_status = str(row.get("alignment_status") or row.get("status") or "").strip()
        if explicit_status in {"aligned", "param_source_mismatch", "paper_not_reported", "repo_not_reported", "repo_default_overridden_to_paper", "conflict"}:
            status = explicit_status

        ev = row.get("evidence") if isinstance(row.get("evidence"), list) else []
        out.append(
            ParameterAlignmentRow(
                parameter=pname,
                paper_claimed="not_reported" if np_v == "not_reported" else paper_v,
                repo_default="not_reported" if nr_v == "not_reported" else repo_v,
                actual_executed="not_reported" if na_v == "not_reported" else actual_v,
                alignment_status=status,
                impact_note=str(row.get("impact_note") or row.get("detail") or ""),
                evidence=[e for e in ev if isinstance(e, dict)],
            )
        )
    return out


def validate_attributions(
    verdicts: list[ToleranceVerdictRow],
    raw_attributions: list[dict[str, Any]],
) -> tuple[list[DeviationEntry], list[dict[str, str]]]:
    """Ensure every exceeds_tolerance metric carries an evidence-backed or honest unattributable entry."""
    entries: list[DeviationEntry] = []
    covered_keys: set[tuple[str, str]] = set()
    audit_notes: list[dict[str, str]] = []

    for item in raw_attributions:
        if not isinstance(item, dict):
            continue
        mid = str(item.get("method_id") or item.get("method") or "unspecified").strip()
        metric = str(item.get("metric") or "unspecified").strip()
        cat = str(item.get("category") or "insufficient_attribution_basis").strip()
        if cat not in VALID_ATTRIBUTION_CATEGORIES:
            cat = "insufficient_attribution_basis"
        ev = [e for e in (item.get("evidence") or []) if isinstance(e, dict)]
        ruled_out = [str(x) for x in (item.get("ruled_out") or []) if str(x).strip()]
        rationale = str(item.get("rationale") or item.get("explanation") or "").strip()

        explainable = cat != "insufficient_attribution_basis" and len(ev) > 0
        if cat != "insufficient_attribution_basis" and not ev:
            audit_notes.append(
                {
                    "kind": "attribution_missing_evidence",
                    "item": f"{mid}:{metric}",
                    "detail": f"Attribution category '{cat}' lacked explicit evidence; downgraded explainable=false.",
                    "resolution": "Retained rationale transparently and flagged need for supporting source or log quote.",
                }
            )
            cat = "insufficient_attribution_basis"
            explainable = False

        entries.append(
            DeviationEntry(
                method_id=mid,
                metric=metric,
                category=cat,
                explainable=explainable,
                rationale=rationale or "缺少判断依据",
                ruled_out=ruled_out,
                evidence=ev,
            )
        )
        covered_keys.add((mid, metric))

    for v in verdicts:
        if v.verdict == "exceeds_tolerance" and (v.method_id, v.metric) not in covered_keys:
            entries.append(
                DeviationEntry(
                    method_id=v.method_id,
                    metric=v.metric,
                    category="insufficient_attribution_basis",
                    explainable=False,
                    rationale=f"实测值 {v.observed_value} 与参考值 {v.reference_value} 偏差 {v.abs_error} 超出事前容差，当前缺少足够判断依据。",
                    ruled_out=[],
                    evidence=[],
                )
            )
            audit_notes.append(
                {
                    "kind": "auto_registered_unattributed_deviation",
                    "item": f"{v.method_id}:{v.metric}",
                    "detail": "Out-of-tolerance metric had no explicit attribution row; auto-marked insufficient_attribution_basis.",
                    "resolution": "Explicitly recorded as lacking attribution basis rather than guessing.",
                }
            )

    return entries, audit_notes


def classify_reproducibility_tier(
    exec_records: list[dict[str, Any]],
    verdicts: list[ToleranceVerdictRow],
    missing_raw_items: int = 0,
) -> tuple[str, str]:
    """Assign ACM-aligned reproducibility tier strictly from run outcomes and tolerance verdicts."""
    if not exec_records and not verdicts:
        return "insufficient_materials", "未发现可执行的候选数值方法或可比指标。"
    succeeded = [r for r in exec_records if r.get("run_status") == "succeeded"]
    if exec_records and not succeeded:
        return "not_reproducible", "候选数值方法在当前环境中均未成功执行，详见运行退出码与 stderr 日志。"

    comparable = [v for v in verdicts if v.verdict in {"within_tolerance", "exceeds_tolerance"}]
    passed = [v for v in comparable if v.verdict == "within_tolerance"]
    failed = [v for v in comparable if v.verdict == "exceeds_tolerance"]
    uncomp = [v for v in verdicts if v.verdict.startswith("uncomparable_")]

    if comparable and not failed and not uncomp and missing_raw_items == 0:
        return "reproducible_within_tolerance", f"全部 {len(passed)} 项可比指标均落在事前容差内，且无缺失原始材料阻塞。"
    if passed and (failed or uncomp or missing_raw_items > 0):
        return (
            "partially_reproducible",
            f"共 {len(passed)} 项指标落在容差内，{len(failed)} 项超出容差，{len(uncomp)} 项因缺参考/缺实测/缺容差不可比（另含 {missing_raw_items} 项缺失材料边界）。",
        )
    if failed and not passed:
        return "not_reproducible", f"可比指标共 {len(failed)} 项全部超出事前容差，详见偏差归因表。"
    return "insufficient_materials", "缺少完整可比指标或原始运行结果，仅保留已核查事实。"
