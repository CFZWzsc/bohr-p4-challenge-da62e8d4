"""Two-pass 3-column parameter audit, zero-safe tolerance scoring, stability/root-cause attribution, and reading extraction."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .intake import LoadedWorkspace
from .probe_exec import CandidateCodeSpec
from .records import (
    AttributionEntry,
    CauseCategory,
    CorpusDoc,
    ParamExtract,
    QuoteAnchor,
    SolverRunRecord,
    SyntheticBoundary,
    ToleranceVerdict,
    TriadEntry,
    TriadState,
    UncertaintyItem,
    clip_verbatim_quote,
)

PARAM_ASSIGN_RE = re.compile(
    r"(?<![A-Za-z0-9_])`?"
    r"(dt|delta_t|h|step_size|dx|delta_x|dy|cfl|alpha|alpha0|beta|beta0|gamma|gamma0|omega|omega0|omega_0|"
    r"zeta|lambda|mu|nu|sigma|k1|k2|k3|k_1|k_2|lr|learning_rate|epochs|steps|n_steps|"
    r"t_end|t_max|y0|x0|v0|A0|c0|seed|tol|tolerance|damping|mass|stiffness|viscosity|kappa|diffusivity|order|grid_points|nx|nt)"
    r"`?\s*(?:=|:|is|of)\s*`?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)`?",
    re.I,
)

UPPER_SINGLE_PARAM_RE = re.compile(
    r"(?<![A-Za-z0-9_])`?(T|N|L)`?\s*(?:=|:)\s*`?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)`?"
)

METRIC_REF_TEXT_RE = re.compile(
    r"(?<![A-Za-z0-9_])`?"
    r"([A-Za-z][A-Za-z0-9_]{1,28})`?\s*(?:=|is)\s*`?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)`?"
    r"\s*(?:\(?\s*(?:(?:pre-?(?:registered|specified)|abs(?:olute)?|rel(?:ative)?)\s+)*"
    r"(?:atol|rtol|tol|tolerance|\+/-|±)\s*(?:=|:)?\s*`?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)`?\s*\)?)",
    re.I,
)

UNIT_VAL_RE = re.compile(
    r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?\s*"
    r"(?:"
    r"wt%|%(?![A-Za-z0-9_])"
    r"|(?:mol/L|mmol/L|mg/mL|g/L|mg/cm\^?2|mg/cm²|mAh/g|mA/g|A/g|W/kg|Wh/kg|min\^-1|s\^-1|°C|℃)"
    r"|(?:MPa|GPa|kPa|Pa|nm|µm|μm|mm|cm|km|kg|mg|g|mM|µM|μM|nM|eV|keV|MeV|W|mW|V|mV|A|mA|Hz|kHz|MHz|GHz|T|J|kJ|MJ|ms|min|h|s|K)"
    r"(?:/[A-Za-z0-9^²³\-]+)?\b"
    r")"
)

FIGURE_RE = re.compile(r"\b(?:Fig(?:ure)?|Table|Eq(?:uation)?|图|表|公式)\s*\.?\s*[A-Z]?\d+(?:\.\d+)?", re.I)

ROOT_CAUSE_TAXONOMY: tuple[str, ...] = (
    CauseCategory.PARAMETER.value,
    CauseCategory.IMPLEMENTATION.value,
    CauseCategory.STABILITY.value,
    CauseCategory.ENVIRONMENT.value,
    CauseCategory.DATA.value,
    CauseCategory.UNDERSPECIFIED.value,
)


@dataclass(slots=True)
class ReferenceMetricSpec:
    metric: str
    reference_value: float
    atol: float = 1e-3
    rtol: float = 0.0
    rule: str = "abs"
    unit: str = ""
    locator: str = ""


@dataclass(slots=True)
class AuditAnalysis:
    paper_params: dict[str, ParamExtract]
    reference_specs: list[ReferenceMetricSpec]
    triad_rows: list[TriadEntry]
    tolerance_verdicts: list[ToleranceVerdict]
    attributions: list[AttributionEntry]
    boundary: SyntheticBoundary
    claims: list[dict[str, Any]]
    answers: list[dict[str, Any]]
    unanswered_parts: list[dict[str, Any]]
    target_field_results: list[dict[str, Any]]
    numeric_facts: list[dict[str, str]]
    uncertainties: list[UncertaintyItem] = field(default_factory=list)
    diagnostic_only: bool = False


def parse_reference_specs(ws: LoadedWorkspace) -> list[ReferenceMetricSpec]:
    """Pass 1: parse structured tolerance/reference specifications before scanning prose parameters."""
    specs: dict[str, ReferenceMetricSpec] = {}

    def _register(
        name: str,
        ref_val: Any,
        atol: Any = None,
        rtol: Any = None,
        rule: str = "",
        unit: str = "",
        loc: str = "",
    ) -> None:
        key = name.strip()
        if not key or ref_val is None:
            return
        try:
            rv = float(ref_val)
        except (TypeError, ValueError):
            return
        if math.isnan(rv) or math.isinf(rv):
            return
        a_val = float(atol) if atol is not None else 0.0
        r_val = float(rtol) if rtol is not None else 0.0
        if a_val == 0.0 and r_val == 0.0:
            a_val = 1e-3
        eff_rule = (rule or ("combined" if (a_val > 0 and r_val > 0) else ("rel" if r_val > 0 else "abs"))).lower()
        specs[key.lower()] = ReferenceMetricSpec(
            metric=key,
            reference_value=rv,
            atol=a_val,
            rtol=r_val,
            rule=eff_rule,
            unit=unit,
            locator=loc,
        )

    def _walk_json_spec(blob: Any, src_name: str) -> None:
        match blob:
            case {"metrics": dict() as mdict}:
                for mk, mv in mdict.items():
                    if isinstance(mv, dict):
                        _register(
                            str(mk),
                            mv.get("reference") if "reference" in mv else mv.get("reference_value", mv.get("expected")),
                            mv.get("atol", mv.get("tolerance", mv.get("abs_tol"))),
                            mv.get("rtol", mv.get("rel_tol")),
                            str(mv.get("rule", mv.get("comparison_rule", ""))),
                            str(mv.get("unit", "")),
                            src_name,
                        )
            case {"tolerances": dict() as tdict}:
                refs: dict[str, Any] = {}
                for ref_key in (
                    "reference_metrics",
                    "references",
                    "reference_values",
                    "reference",
                    "targets",
                    "target_metrics",
                    "paper_metrics",
                    "ground_truth",
                    "expected",
                ):
                    if isinstance(blob.get(ref_key), dict):
                        refs = blob[ref_key]
                        break
                for mk, tv in tdict.items():
                    if isinstance(tv, dict):
                        rv = tv.get("reference", tv.get("reference_value", refs.get(mk) if isinstance(refs, dict) else None))
                        _register(
                            str(mk),
                            rv,
                            tv.get("atol", tv.get("tolerance", tv.get("abs_tol"))),
                            tv.get("rtol", tv.get("rel_tol")),
                            str(tv.get("rule", "")),
                            str(tv.get("unit", "")),
                            src_name,
                        )
                    elif isinstance(refs, dict) and mk in refs:
                        _register(str(mk), refs[mk], tv, 0.0, "abs", "", src_name)
            case {"metrics": list() as mlist} | {"tolerances": list() as mlist} | (list() as mlist):
                for row in mlist:
                    if isinstance(row, dict) and (mname := row.get("metric") or row.get("name")):
                        _register(
                            str(mname),
                            row.get("reference") if "reference" in row else row.get("reference_value", row.get("expected")),
                            row.get("atol", row.get("tolerance", row.get("abs_tol"))),
                            row.get("rtol", row.get("rel_tol")),
                            str(row.get("rule", row.get("comparison_rule", ""))),
                            str(row.get("unit", "")),
                            src_name,
                        )
            case _:
                pass

    _walk_json_spec(ws.case_data, "case.json")
    for doc in ws.tolerance_docs:
        _walk_json_spec(doc.parsed_json, doc.rel_path)

    for doc in ws.documents:
        if doc.ext in {".py", ".json"}:
            continue
        for lno, line in enumerate(doc.lines, start=1):
            for m in METRIC_REF_TEXT_RE.finditer(line):
                mk = m.group(1)
                if mk.lower() not in specs:
                    _register(mk, m.group(2), m.group(3), 0.0, "abs", "", f"{doc.rel_path}:L{lno}")

    return list(specs.values())


def extract_manuscript_parameters(
    ws: LoadedWorkspace,
    excluded_metric_names: set[str],
    code_param_names: set[str] | None = None,
) -> dict[str, ParamExtract]:
    """Pass 2: extract manuscript-claimed hyperparameters while excluding known output metric names."""
    params: dict[str, ParamExtract] = {}
    output_blocklist = excluded_metric_names | {
        "final_x", "final_y", "final_energy", "y_final", "x_final", "rmse", "mae", "mse",
        "abs_err", "rel_err", "max_err", "conc_a", "conc_b", "conc_c", "mass_balance_err",
    }

    for doc in ws.tolerance_docs:
        if isinstance(doc.parsed_json, dict):
            raw_p = doc.parsed_json.get("paper_parameters") or doc.parsed_json.get("parameters")
            if isinstance(raw_p, dict):
                for pk, pv in raw_p.items():
                    low = str(pk).strip().lower()
                    if low in output_blocklist or pv is None:
                        continue
                    try:
                        nv: float | None = float(pv)
                    except (TypeError, ValueError):
                        nv = None
                    params[low] = ParamExtract(str(pk), str(pv), nv, doc.rel_path, doc.rel_path, "spec_json")

    code_patterns: list[tuple[str, re.Pattern[str]]] = []
    for sym in sorted(code_param_names or ()):
        if sym.lower() in output_blocklist:
            continue
        flags = 0 if len(sym) == 1 else re.I
        pat = re.compile(
            rf"(?<![A-Za-z0-9_])`?({re.escape(sym)})`?\s*(?:=|:)\s*`?([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)`?",
            flags,
        )
        code_patterns.append((sym, pat))

    def _record(raw_name: str, raw_val: str, rel_path: str, lno: int) -> None:
        low = raw_name.lower()
        if low in output_blocklist or low in params:
            return
        try:
            num: float | None = float(raw_val)
        except ValueError:
            num = None
        params[low] = ParamExtract(raw_name, raw_val, num, rel_path, f"{rel_path}:L{lno}", "manuscript")

    for doc in ws.documents:
        if doc.ext in {".py", ".json"}:
            continue
        for lno, line in enumerate(doc.lines, start=1):
            if line.lstrip().startswith("#"):
                continue
            for sym, pat in code_patterns:
                if cm := pat.search(line):
                    _record(sym, cm.group(2), doc.rel_path, lno)
            for m in PARAM_ASSIGN_RE.finditer(line):
                _record(m.group(1), m.group(2), doc.rel_path, lno)
            for um in UPPER_SINGLE_PARAM_RE.finditer(line):
                _record(um.group(1), um.group(2), doc.rel_path, lno)
    return params


def _values_match(a: str, b: str) -> bool:
    if a.strip().lower() == b.strip().lower():
        return True
    try:
        fa, fb = float(a), float(b)
        return math.isclose(fa, fb, rel_tol=1e-9, abs_tol=1e-12)
    except ValueError:
        return False


def build_parameter_triad(
    paper_params: dict[str, ParamExtract],
    code_specs: list[CandidateCodeSpec],
    runs_by_cand: dict[str, SolverRunRecord],
) -> list[TriadEntry]:
    """Build deterministic 3-column parameter audit table (paper_spec_value vs code_default_value vs actual_run_value)."""
    rows: list[TriadEntry] = []
    if not code_specs:
        for _, pext in sorted(paper_params.items()):
            rows.append(
                TriadEntry(
                    candidate="manuscript_only",
                    parameter=pext.name,
                    paper_spec_value=pext.raw_value,
                    code_default_value="not_applicable",
                    actual_run_value="not_executed",
                    flag=TriadState.CODE_OMITTED.value,
                    silent_override=False,
                    paper_locator=pext.locator,
                    code_locator="no_candidate_script",
                    note="Pure-reading/diagnostic mode without executable solver script.",
                )
            )
        return rows

    for spec in code_specs:
        run = runs_by_cand.get(spec.candidate_id)
        code_map = {p.name.lower(): p for p in spec.params}
        all_keys = sorted(set(paper_params.keys()) | set(code_map.keys()))
        for key in all_keys:
            p_rec = paper_params.get(key)
            c_rec = code_map.get(key)
            display_name = (p_rec.name if p_rec else c_rec.name) if (p_rec or c_rec) else key
            paper_val = p_rec.raw_value if p_rec else "not_reported"
            code_val = c_rec.raw_value if c_rec else "not_found"

            actual_val = code_val
            if run is not None:
                for rk, rv in run.reported_params.items():
                    if rk.lower() == key:
                        actual_val = rv
                        break
            if run is not None and not run.executed:
                actual_val = "not_executed"

            silent_ov = False
            if p_rec is None and c_rec is not None:
                flag = TriadState.PAPER_OMITTED.value
                note = "Code default omitted in manuscript."
            elif p_rec is not None and c_rec is None:
                flag = TriadState.CODE_OMITTED.value
                note = ""
            elif _values_match(paper_val, code_val) and _values_match(paper_val, actual_val):
                flag = TriadState.ALIGNED.value
                note = ""
            elif not _values_match(paper_val, code_val) and _values_match(paper_val, actual_val):
                flag = TriadState.OVERRIDDEN.value
                note = f"Code default {code_val} explicitly overridden to paper spec {actual_val}."
            elif _values_match(paper_val, code_val) and not _values_match(paper_val, actual_val):
                flag = TriadState.SILENT_OVERRIDE.value
                silent_ov = True
                note = f"Silent runtime override: paper/code={paper_val} vs actual_run={actual_val}."
            else:
                flag = TriadState.SOURCE_MISMATCH.value
                silent_ov = True
                note = f"Discrepancy/silent default drift: paper_spec={paper_val} vs code_default={code_val} vs actual_run={actual_val}."

            rows.append(
                TriadEntry(
                    candidate=spec.candidate_id,
                    parameter=display_name,
                    paper_spec_value=paper_val,
                    code_default_value=code_val,
                    actual_run_value=actual_val,
                    flag=flag,
                    silent_override=silent_ov,
                    paper_locator=p_rec.locator if p_rec else "not_reported",
                    code_locator=c_rec.locator if c_rec else "not_found",
                    note=note,
                )
            )
    return rows


def compute_tolerance_verdict(
    candidate: str,
    spec: ReferenceMetricSpec,
    measured: float | None,
) -> ToleranceVerdict:
    """Zero-safe tolerance evaluator supporting abs, rel, and combined rules with zero NaN/Inf."""
    ref = float(spec.reference_value)
    rule = spec.rule.lower().strip() or "abs"
    atol = abs(float(spec.atol))
    rtol = abs(float(spec.rtol))
    eff_tol = atol + rtol * abs(ref) if rule == "combined" else (rtol * abs(ref) if rule == "rel" else atol)

    if measured is None or math.isnan(measured) or math.isinf(measured):
        return ToleranceVerdict(
            candidate=candidate,
            metric=spec.metric,
            reference_value=ref,
            measured_value=None,
            signed_diff=None,
            abs_diff=None,
            rel_diff=None,
            atol=atol,
            rtol=rtol,
            rule=rule,
            tolerance=round(eff_tol, 12),
            within_tolerance=False,
            verdict="metric_not_observed",
            unit=spec.unit,
        )

    meas = float(measured)
    signed = meas - ref
    abs_d = abs(signed)
    zero_guarded = ref == 0.0
    if zero_guarded:
        rel_d: float | None = 0.0 if abs_d == 0.0 else None
    else:
        rel_d = abs_d / abs(ref)

    match rule:
        case "rel":
            passed = (abs_d == 0.0) if zero_guarded else (rel_d is not None and rel_d <= rtol + 1e-15)
        case "combined":
            passed = abs_d <= (atol + rtol * abs(ref)) + 1e-15
        case _:
            passed = abs_d <= atol + 1e-15

    return ToleranceVerdict(
        candidate=candidate,
        metric=spec.metric,
        reference_value=round(ref, 10),
        measured_value=round(meas, 10),
        signed_diff=round(signed, 10),
        abs_diff=round(abs_d, 10),
        rel_diff=None if rel_d is None else round(rel_d, 10),
        atol=atol,
        rtol=rtol,
        rule=rule,
        tolerance=round(eff_tol, 10),
        within_tolerance=passed,
        verdict="pass_within_tolerance" if passed else "fail_out_of_tolerance",
        zero_ref_guarded=zero_guarded,
        unit=spec.unit,
    )


def evaluate_all_tolerances(
    runs: list[SolverRunRecord],
    ref_specs: list[ReferenceMetricSpec],
) -> list[ToleranceVerdict]:
    verdicts: list[ToleranceVerdict] = []
    for run in runs:
        if run.returncode != 0:
            continue
        lower_metrics = {k.lower(): v for k, v in run.metrics.items()}
        for spec in ref_specs:
            mval = lower_metrics.get(spec.metric.lower())
            verdicts.append(compute_tolerance_verdict(run.candidate, spec, mval))
    return verdicts


def _find_passing_siblings(
    runs: list[SolverRunRecord],
    verdicts: list[ToleranceVerdict],
) -> list[tuple[str, float]]:
    passing: list[tuple[str, float]] = []
    for r in runs:
        if r.is_counterfactual or r.returncode != 0:
            continue
        c_verdicts = [v for v in verdicts if v.candidate == r.candidate]
        if c_verdicts and all(v.within_tolerance for v in c_verdicts):
            max_err = max((v.abs_diff or 0.0) for v in c_verdicts)
            passing.append((r.candidate, round(max_err, 10)))
    return passing


def attribute_discrepancies(
    runs: list[SolverRunRecord],
    code_specs: list[CandidateCodeSpec],
    triad_rows: list[TriadEntry],
    verdicts: list[ToleranceVerdict],
    env_info: dict[str, Any],
    counterfactual_verdicts: list[ToleranceVerdict],
    missing_assets: list[dict[str, str]],
) -> list[AttributionEntry]:
    """Deterministic baseline attribution across parameter/implementation/stability/environment/data/underspecified causes."""
    attributions: list[AttributionEntry] = []
    run_map = {r.candidate: r for r in runs}
    spec_map = {s.candidate_id: s for s in code_specs}
    env_drifts = env_info.get("env_drifts") or []
    passing_siblings = _find_passing_siblings(runs, verdicts)

    cf_map: dict[tuple[str, str], ToleranceVerdict] = {}
    cf_run_map: dict[str, SolverRunRecord] = {r.base_candidate: r for r in runs if r.is_counterfactual}
    for cv in counterfactual_verdicts:
        crun = run_map.get(cv.candidate)
        if crun and crun.is_counterfactual:
            cf_map[(crun.base_candidate, cv.metric.lower())] = cv

    def _base_ruled_out(
        run_rec: SolverRunRecord | None,
        spec_rec: CandidateCodeSpec | None,
        extra: list[str] | None = None,
    ) -> list[str]:
        ruled: list[str] = []
        if passing_siblings or not env_drifts:
            ruled.append(CauseCategory.ENVIRONMENT.value)
        if run_rec is not None and run_rec.returncode == 0:
            ruled.append("execution_crash")
        if spec_rec is not None and not spec_rec.uses_external_io:
            ruled.append(CauseCategory.DATA.value)
        for item in extra or ():
            if item not in ruled:
                ruled.append(item)
        return ruled

    for v in verdicts:
        r = run_map.get(v.candidate)
        if r is not None and r.is_counterfactual:
            continue
        if v.within_tolerance or v.verdict == "metric_not_observed":
            continue

        spec = spec_map.get(v.candidate)
        cand_triads = [t for t in triad_rows if t.candidate == v.candidate]
        mismatches = [
            t for t in cand_triads
            if t.flag in {TriadState.SOURCE_MISMATCH.value, TriadState.SILENT_OVERRIDE.value}
        ]
        omitted = [t for t in cand_triads if t.flag == TriadState.PAPER_OMITTED.value]
        cf_verdict = cf_map.get((v.candidate, v.metric.lower()))
        cf_run = cf_run_map.get(v.candidate)
        blowup = bool((r.stability_diagnostics if r else {}).get("blowup_detected"))

        refs: list[str] = []
        if r is not None:
            refs.append(r.stdout_log)

        if mismatches:
            for mm in mismatches[:3]:
                if mm.paper_locator != "not_reported":
                    refs.append(mm.paper_locator)
                if mm.code_locator != "not_found":
                    refs.append(mm.code_locator)
            param_summary = ", ".join(
                f"{m.parameter}: paper={m.paper_spec_value} vs actual={m.actual_run_value}" for m in mismatches[:2]
            )
            sib_note = (
                f" Sibling {passing_siblings[0][0]} passed all tolerances (max_abs_diff={passing_siblings[0][1]}) in this runtime."
                if passing_siblings
                else ""
            )

            if cf_verdict is not None and cf_run is not None and not cf_run.cli_override_ignored:
                if cf_run.stdout_log not in refs:
                    refs.append(cf_run.stdout_log)
                red_pct = (
                    round((1.0 - (cf_verdict.abs_diff / v.abs_diff)) * 100.0, 1)
                    if (cf_verdict.abs_diff is not None and v.abs_diff is not None and v.abs_diff > 0)
                    else 0.0
                )
                cf_ev = {
                    "run": cf_run.candidate,
                    "measured_after": cf_verdict.measured_value,
                    "abs_diff_before": v.abs_diff,
                    "abs_diff_after": cf_verdict.abs_diff,
                    "reduction_pct": red_pct,
                    "within_tolerance_after": cf_verdict.within_tolerance,
                }
                if cf_verdict.within_tolerance:
                    rationale = (
                        f"Parameter mismatch ({param_summary}) caused abs_diff={v.abs_diff} > tol={v.tolerance}; "
                        f"counterfactual '{cf_run.candidate}' reduced abs_diff to {cf_verdict.abs_diff} (-{red_pct}%, within tolerance).{sib_note}"
                    )
                    cat = CauseCategory.PARAMETER.value
                    sec_cat = CauseCategory.STABILITY.value if blowup else ""
                    ruled = _base_ruled_out(r, spec, [CauseCategory.IMPLEMENTATION.value])
                elif cf_verdict.abs_diff is not None and v.abs_diff is not None and cf_verdict.abs_diff < v.abs_diff * 0.5:
                    rationale = (
                        f"Dual causes: dominant parameter_mismatch ({param_summary}) and secondary implementation_divergence. "
                        f"Counterfactual '{cf_run.candidate}' cut abs_diff {v.abs_diff} -> {cf_verdict.abs_diff} (-{red_pct}%), "
                        f"yet residual error still exceeds tol={v.tolerance} due to truncation-order/algorithmic divergence.{sib_note}"
                    )
                    cat = CauseCategory.PARAMETER.value
                    sec_cat = CauseCategory.IMPLEMENTATION.value
                    ruled = _base_ruled_out(r, spec)
                else:
                    rationale = (
                        f"Counterfactual '{cf_run.candidate}' aligned parameters ({param_summary}) yet abs_diff={cf_verdict.abs_diff} "
                        f"remained > tol={cf_verdict.tolerance}, isolating implementation_divergence alongside parameter drift.{sib_note}"
                    )
                    cat = CauseCategory.IMPLEMENTATION.value
                    sec_cat = CauseCategory.PARAMETER.value
                    ruled = _base_ruled_out(r, spec)

                attributions.append(
                    AttributionEntry(
                        v.candidate, v.metric, cat, rationale, refs, ruled,
                        secondary_category=sec_cat,
                        counterfactual_evidence=cf_ev,
                    )
                )
            else:
                rationale = (
                    f"Parameter provenance mismatch ({param_summary}) explains out-of-tolerance deviation "
                    f"abs_diff={v.abs_diff} > tol={v.tolerance}.{sib_note}"
                )
                attributions.append(
                    AttributionEntry(
                        v.candidate,
                        v.metric,
                        CauseCategory.PARAMETER.value,
                        rationale,
                        refs,
                        _base_ruled_out(r, spec),
                        secondary_category=CauseCategory.STABILITY.value if blowup else "",
                    )
                )
            continue

        if blowup:
            attributions.append(
                AttributionEntry(
                    v.candidate,
                    v.metric,
                    CauseCategory.STABILITY.value,
                    f"Numerical instability/blow-up detected despite aligned parameters; abs_diff={v.abs_diff} exceeds tol={v.tolerance}.",
                    refs,
                    _base_ruled_out(r, spec, [CauseCategory.PARAMETER.value]),
                )
            )
            continue

        if env_drifts and not passing_siblings:
            drift_txt = ", ".join(f"{d['component']}({d['paper_declared']}!={d['actual_runtime']})" for d in env_drifts[:3])
            attributions.append(
                AttributionEntry(
                    v.candidate,
                    v.metric,
                    CauseCategory.ENVIRONMENT.value,
                    f"Runtime drift detected ({drift_txt}) with aligned hyperparameters; deviation abs_diff={v.abs_diff} exceeds tol={v.tolerance}.",
                    refs,
                    [CauseCategory.PARAMETER.value],
                )
            )
            continue

        if omitted:
            refs.extend(t.code_locator for t in omitted[:2] if t.code_locator != "not_found")
            attributions.append(
                AttributionEntry(
                    v.candidate,
                    v.metric,
                    CauseCategory.UNDERSPECIFIED.value,
                    f"Manuscript omits required parameter(s) ({', '.join(t.parameter for t in omitted[:3])}) supplied only by code defaults.",
                    refs,
                    _base_ruled_out(r, spec),
                )
            )
            continue

        if missing_assets and (spec is None or spec.uses_external_io):
            attributions.append(
                AttributionEntry(
                    v.candidate,
                    v.metric,
                    CauseCategory.DATA.value,
                    f"Original external dataset/input assets are absent while parameters and environment align; abs_diff={v.abs_diff} > tol={v.tolerance}.",
                    refs + [m["item"] for m in missing_assets[:2]],
                    _base_ruled_out(r, spec, [CauseCategory.PARAMETER.value]),
                )
            )
            continue

        attributions.append(
            AttributionEntry(
                v.candidate,
                v.metric,
                CauseCategory.INSUFFICIENT_BASIS.value,
                (
                    f"Metric '{v.metric}' exceeds tolerance (abs_diff={v.abs_diff} > tol={v.tolerance}), "
                    "while parameters and environment align; available artifacts cannot uniquely isolate one single root cause."
                ),
                refs,
                list(ROOT_CAUSE_TAXONOMY),
                confidence="insufficient_basis",
            )
        )

    for run in runs:
        if run.returncode != 0:
            cat = CauseCategory.STABILITY.value if run.failure_kind == "numerical_instability_crash" else CauseCategory.ENVIRONMENT.value
            attributions.append(
                AttributionEntry(
                    run.candidate,
                    "execution_status",
                    cat,
                    run.failure_detail,
                    [run.stderr_log],
                    [CauseCategory.PARAMETER.value, CauseCategory.DATA.value],
                )
            )
    return attributions


def extract_target_field_rows(ws: LoadedWorkspace) -> list[dict[str, Any]]:
    """Support reading cases that provide /input/target-fields.json."""
    if not ws.target_fields:
        return []
    results: list[dict[str, Any]] = []
    for idx, spec in enumerate(ws.target_fields, start=1):
        fid = str(spec.get("field_id") or spec.get("id") or f"F{idx:03d}")
        desc = str(spec.get("description") or spec.get("field") or spec.get("name") or fid)
        expected_unit = str(spec.get("unit") or "")
        tokens = [t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", desc)]
        best_anchor: QuoteAnchor | None = None
        best_score = 0
        for anc in ws.anchors:
            low_q = anc.quote.lower()
            score = sum(1 for tok in tokens if tok in low_q)
            if score > best_score:
                best_score = score
                best_anchor = anc
        if best_anchor is None or best_score == 0:
            results.append({
                "field_id": fid,
                "status": "not_reported",
                "answer_status": "insufficient_evidence",
                "value": None,
                "unit": expected_unit,
                "statistic": "",
                "condition": "",
                "paragraph_id": "",
                "quote": "",
                "note": "Field was not found verbatim in supplied materials; preserved as not_reported.",
            })
            continue
        m_num = UNIT_VAL_RE.search(best_anchor.quote) or re.search(r"[-+]?\d+(?:\.\d+)?", best_anchor.quote)
        val_str = m_num.group(0).strip() if m_num else ""
        results.append({
            "field_id": fid,
            "status": "reported" if val_str else "not_reported",
            "answer_status": "answered" if val_str else "insufficient_evidence",
            "value": val_str or None,
            "unit": expected_unit,
            "statistic": "",
            "condition": "",
            "paragraph_id": best_anchor.anchor_id,
            "source_id": best_anchor.source_file,
            "locator": best_anchor.locator,
            "quote": best_anchor.quote,
        })
    return results


def _build_claims_and_answers(
    ws: LoadedWorkspace,
    runs: list[SolverRunRecord],
    triad_rows: list[TriadEntry],
    verdicts: list[ToleranceVerdict],
    attributions: list[AttributionEntry],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    claims: list[dict[str, Any]] = []
    prose_anchors = [
        a for a in ws.anchors
        if not a.source_file.endswith(".py") and not a.quote.lstrip().startswith("#")
    ] or [a for a in ws.anchors if not a.quote.lstrip().startswith("#")] or list(ws.anchors)
    prose_limit = 1 if verdicts else 3
    for anc in prose_anchors[:prose_limit]:
        if len(anc.quote) < 16:
            continue
        short_q = clip_verbatim_quote(anc.quote, 105)
        claims.append({
            "claim_id": f"C{len(claims) + 1:03d}",
            "kind": "reported",
            "text": short_q,
            "source_id": anc.source_file,
            "location": anc.locator,
            "evidence": [{
                "anchor_id": anc.anchor_id,
                "locator": anc.locator,
                "quote": short_q,
            }],
        })

    if verdicts and prose_anchors:
        passed = sum(1 for v in verdicts if v.within_tolerance)
        failed = sum(1 for v in verdicts if v.verdict == "fail_out_of_tolerance")
        mismatches = sum(
            1 for t in triad_rows
            if t.flag in {TriadState.SOURCE_MISMATCH.value, TriadState.SILENT_OVERRIDE.value}
        )
        lead = next(
            (a for a in prose_anchors if re.search(r"(=|tolerance|atol|rtol|metric|dt|step)", a.quote, re.I)),
            prose_anchors[0],
        )
        claims.append({
            "claim_id": f"C{len(claims) + 1:03d}",
            "kind": "derived",
            "text": (
                f"Executed {len(runs)} solver run(s): {passed} tolerance check(s) passed, "
                f"{failed} failed tolerance, {mismatches} parameter mismatch/override(s), "
                f"{len(attributions)} attributed discrepancy item(s)."
            ),
            "source_id": lead.source_file,
            "location": lead.locator,
            "evidence": [{
                "anchor_id": lead.anchor_id,
                "locator": lead.locator,
                "quote": clip_verbatim_quote(lead.quote, 110),
            }],
        })

    raw_sents = re.split(r"(?<=[.?！？])\s+", ws.task_instruction or "")
    questions = [s.strip() for s in raw_sents if s.strip().endswith(("?", "？")) and len(s.strip()) > 6][:8]
    answers: list[dict[str, Any]] = []
    unanswered: list[dict[str, Any]] = []

    if questions:
        for idx, q in enumerate(questions, start=1):
            qtoks = set(re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", q.lower()))
            best = max(
                claims,
                key=lambda c: len(qtoks & set(re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", c["text"].lower()))),
                default=None,
            )
            overlap = len(qtoks & set(re.findall(r"[a-z]{3,}|[\u4e00-\u9fff]{2,}", best["text"].lower()))) if best else 0
            if best and overlap > 0:
                answers.append({
                    "question_id": f"Q{idx:03d}",
                    "question": q,
                    "answer": best["text"],
                    "status": "answered",
                    "evidence": best["evidence"],
                    "source_id": best["source_id"],
                })
            else:
                answers.append({
                    "question_id": f"Q{idx:03d}",
                    "question": q,
                    "answer": "",
                    "status": "insufficient_evidence",
                    "evidence": [],
                    "source_id": "",
                })
                unanswered.append({
                    "item_id": f"U{idx:03d}",
                    "question": q,
                    "reason": "No supporting statement was located in the supplied files.",
                    "resolution": "Preserved as unanswered rather than inferred.",
                })
    else:
        for idx, c in enumerate(claims[:6], start=1):
            answers.append({
                "question_id": f"Q{idx:03d}",
                "question": f"Material verification point {idx}",
                "answer": c["text"],
                "status": "answered",
                "evidence": c["evidence"],
                "source_id": c["source_id"],
            })

    return claims, answers, unanswered


def _extract_numeric_facts(
    docs: list[CorpusDoc],
    ref_specs: list[ReferenceMetricSpec] | None = None,
    limit: int = 30,
) -> list[dict[str, str]]:
    facts: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for doc in docs:
        if doc.ext == ".py":
            continue
        for lno, line in enumerate(doc.lines, start=1):
            for m in UNIT_VAL_RE.finditer(line):
                val = m.group(0).strip()
                sig = (doc.rel_path, val)
                if sig in seen:
                    continue
                seen.add(sig)
                facts.append({"source_id": doc.rel_path, "locator": f"{doc.rel_path}:L{lno}", "value": val})
                if len(facts) >= limit:
                    return facts
    if not facts and ref_specs:
        for spec in ref_specs[:limit]:
            loc = spec.locator or "tol_spec.json"
            src = loc.split(":L", 1)[0]
            facts.append({
                "source_id": src,
                "locator": loc,
                "value": f"{spec.metric}={spec.reference_value}",
            })
    return facts


def run_reconciliation(
    ws: LoadedWorkspace,
    code_specs: list[CandidateCodeSpec],
    runs: list[SolverRunRecord],
    env_info: dict[str, Any],
) -> AuditAnalysis:
    ref_specs = parse_reference_specs(ws)
    excluded_metrics = {s.metric.lower() for s in ref_specs}
    code_param_names = {p.name for spec in code_specs for p in spec.params}
    paper_params = extract_manuscript_parameters(ws, excluded_metrics, code_param_names)

    base_runs = {r.candidate: r for r in runs if not r.is_counterfactual}
    triad_rows = build_parameter_triad(paper_params, code_specs, base_runs)

    primary_runs = [r for r in runs if not r.is_counterfactual]
    cf_runs = [r for r in runs if r.is_counterfactual]
    primary_verdicts = evaluate_all_tolerances(primary_runs, ref_specs)
    cf_verdicts = evaluate_all_tolerances(cf_runs, ref_specs)
    for cv in cf_verdicts:
        cv.is_counterfactual = True
    observed_cf_verdicts = [cv for cv in cf_verdicts if cv.verdict != "metric_not_observed"]
    verdicts = primary_verdicts + observed_cf_verdicts

    passing_siblings = _find_passing_siblings(primary_runs, primary_verdicts)
    env_drifts = env_info.get("env_drifts") or []
    if passing_siblings and env_drifts:
        sib_name, sib_err = passing_siblings[0]
        env_info["drift_impact_assessment"] = (
            f"immaterial_for_reproduction: sibling {sib_name} reproduced all reference metrics "
            f"within tolerance (max_abs_diff={sib_err}) in this live runtime"
        )
    elif passing_siblings:
        sib_name, sib_err = passing_siblings[0]
        env_info["drift_impact_assessment"] = (
            f"aligned_and_verified: sibling {sib_name} reproduced all reference metrics "
            f"within tolerance (max_abs_diff={sib_err})"
        )
    elif env_drifts:
        env_info["drift_impact_assessment"] = "unverified_potential_impact: runtime drift present with no passing sibling control"
    else:
        env_info["drift_impact_assessment"] = "no_runtime_drift_detected"

    attributions = attribute_discrepancies(runs, code_specs, triad_rows, primary_verdicts, env_info, cf_verdicts, ws.missing_assets)

    # Detect pre-registered reference metrics absent from ALL successful primary candidate outputs.
    successful_primary = [r for r in primary_runs if r.returncode == 0]
    uncomputable_specs: list[ReferenceMetricSpec] = []
    if successful_primary and ref_specs:
        observed_keys = {k.lower() for r in successful_primary for k in r.metrics.keys()}
        for spec in ref_specs:
            if spec.metric.lower() not in observed_keys:
                uncomputable_specs.append(spec)

    missing_asset_tags = [f"{m['kind']}:{m['item']}" for m in ws.missing_assets]
    for uspec in uncomputable_specs:
        missing_asset_tags.append(
            f"uncomputable_reference_metric:{uspec.metric}(ref={uspec.reference_value},loc={uspec.locator or 'tol_spec'})"
        )
    boundary = SyntheticBoundary(missing_assets=missing_asset_tags)
    claims, answers, unanswered = _build_claims_and_answers(ws, primary_runs, triad_rows, primary_verdicts, attributions)
    tf_rows = extract_target_field_rows(ws)
    num_facts = _extract_numeric_facts(ws.documents, ref_specs)

    uncertainties: list[UncertaintyItem] = [
        UncertaintyItem(m["kind"], m["item"], m["detail"], m["resolution"])
        for m in ws.missing_assets
    ]
    for uspec in uncomputable_specs:
        tol_label = uspec.atol if uspec.atol > 0 else uspec.rtol
        uncertainties.append(
            UncertaintyItem(
                "uncomputable_reference_metric",
                uspec.metric,
                (
                    f"Reference metric '{uspec.metric}' (ref={uspec.reference_value}, tol={tol_label}) "
                    f"from {uspec.locator or 'tolerance_spec'} is absent from all bundled candidate solver outputs "
                    "and cannot be computed locally without the missing external measurement/dataset."
                ),
                "Preserved as metric_not_observed without fabricating experimental or external measurements.",
            )
        )
    for updf in ws.unreadable_pdfs:
        uncertainties.append(
            UncertaintyItem(
                "pdf_no_text_layer",
                updf["file"],
                "PDF lacks an extractable text layer under installed readers.",
                "Use ocr-tool or pdf-render-tool if available; unextracted pages are not fabricated.",
            )
        )
    for run in primary_runs:
        if run.returncode != 0:
            uncertainties.append(
                UncertaintyItem(
                    run.failure_kind or "execution_failed_not_metric_mismatch",
                    run.script_rel,
                    run.failure_detail,
                    f"Inspect {run.stderr_log}; isolated from numerical tolerance failure.",
                )
            )
    for drift in env_info.get("env_drifts") or []:
        uncertainties.append(
            UncertaintyItem(
                "environment_drift",
                drift["component"],
                f"Paper declares {drift['paper_declared']} while container runs {drift['actual_runtime']}.",
                "Recorded live container version without substituting manuscript declarations.",
            )
        )
    for t in triad_rows:
        if t.flag == TriadState.PAPER_OMITTED.value:
            uncertainties.append(
                UncertaintyItem(
                    "paper_not_reported_parameter",
                    f"{t.candidate}.{t.parameter}",
                    f"Parameter '{t.parameter}' (code default={t.code_default_value} at {t.code_locator or t.candidate}) is used by {t.candidate} but not reported in the manuscript.",
                    "Preserved as paper_not_reported in the three-column parameter table without fabricating a manuscript specification.",
                )
            )
    for att in attributions:
        if att.category == CauseCategory.INSUFFICIENT_BASIS.value:
            uncertainties.append(
                UncertaintyItem(
                    "insufficient_attribution_basis",
                    f"{att.candidate}:{att.metric}",
                    att.rationale,
                    f"Ruled out: {', '.join(att.ruled_out)}. Additional diagnostic data required.",
                )
            )

    diagnostic_mode = len(code_specs) == 0
    if diagnostic_mode and ws.documents:
        uncertainties.append(
            UncertaintyItem(
                "diagnostic_only_no_solver_executed",
                "candidate_scripts",
                "No executable candidate solver scripts were bundled in the workspace; verification stayed in pure-reading/diagnostic mode.",
                "Supply executable candidate implementations to run numerical tolerance verification.",
            )
        )
        referenced_visuals: list[str] = []
        seen_vis: set[str] = set()
        for doc in ws.documents:
            if doc.ext == ".py":
                continue
            for fm in FIGURE_RE.finditer(doc.text):
                label = re.sub(r"\s+", " ", fm.group(0)).strip()
                if label.lower() not in seen_vis:
                    seen_vis.add(label.lower())
                    referenced_visuals.append(label)
        has_table_or_img = any(d.ext in {".csv", ".tsv", ".xlsx", ".png", ".svg"} for d in ws.documents)
        if referenced_visuals and not has_table_or_img:
            joined = ", ".join(referenced_visuals[:6])
            uncertainties.append(
                UncertaintyItem(
                    "referenced_visual_assets_absent",
                    joined,
                    f"Material references standalone visual/tabular items ({joined}) not bundled in the input workspace.",
                    "Preserved text citations only without fabricating missing figure curves or tables.",
                )
            )

    if not uncertainties and (ws.documents or ws.task_md_text.strip()):
        uncertainties.append(
            UncertaintyItem(
                "synthetic_scope_boundary",
                "workspace_scope",
                "Offline synthetic verification evaluates bundled candidate methods only; original-author executions, laboratory measurements, and full upstream datasets are outside local scope.",
                "Recorded honestly in scope_boundary without extrapolating beyond executed workspace artifacts.",
            )
        )

    return AuditAnalysis(
        paper_params=paper_params,
        reference_specs=ref_specs,
        triad_rows=triad_rows,
        tolerance_verdicts=verdicts,
        attributions=attributions,
        boundary=boundary,
        claims=claims,
        answers=answers,
        unanswered_parts=unanswered,
        target_field_results=tf_rows,
        numeric_facts=num_facts,
        uncertainties=uncertainties,
        diagnostic_only=diagnostic_mode,
    )
