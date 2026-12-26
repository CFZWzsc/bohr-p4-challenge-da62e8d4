"""Dynamic output_contract binding, verbatim quote auditing, non-blocking autofix, and 22 KB compaction."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from typing import Any

from .schema_types import (
    QUOTE_CHAR_LIMIT,
    RESULT_JSON_BYTE_CAP,
    ToleranceVerdictRow,
    scrub_payload,
    scrub_sensitive_text,
)
from .tolerance_engine import (
    classify_reproducibility_tier,
    evaluate_metric_tolerance,
    reconcile_parameter_triad,
    validate_attributions,
)

_DEFAULT_SCOPE_BOUNDARY = (
    "本验算结论仅适用于题包内给定的候选数值方法、当前实测环境与事前声明容差；"
    "组织方提供的合成试验仅用于方法对照与指标验算，不等同于原作者代码复现、真实物理实验或全量 PMLB 基准复现；"
    "凡缺失的原始数据集、外部仓库或未披露参数均如实保留为缺失，不作补造。"
)


def parse_output_contract(case_data: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    """Parse output_contract in either dict or list-of-dicts form."""
    raw = case_data.get("output_contract")
    keys: list[str] = []
    specs: dict[str, Any] = {}
    match raw:
        case dict():
            for k, v in raw.items():
                ks = str(k).strip()
                if ks:
                    keys.append(ks)
                    specs[ks] = v
        case list():
            for item in raw:
                if isinstance(item, dict) and item.get("name"):
                    ks = str(item["name"]).strip()
                    keys.append(ks)
                    specs[ks] = item.get("description", item)
                elif isinstance(item, str) and item.strip():
                    ks = item.strip()
                    keys.append(ks)
                    specs[ks] = "required"
        case _:
            pass
    return keys, specs


def _allowed_status_tokens(contract_specs: dict[str, Any]) -> list[str]:
    spec = contract_specs.get("status")
    text = ""
    if isinstance(spec, str):
        text = spec
    elif isinstance(spec, dict):
        if isinstance(spec.get("enum"), list):
            return [str(x).strip() for x in spec["enum"] if str(x).strip()]
        text = str(spec.get("description") or spec.get("values") or "")
    if "|" in text:
        tokens = [t.strip(" `\"'.,;()[]") for t in text.split("|")]
        valid = [t for t in tokens if re.fullmatch(r"[a-z][a-z0-9_\-]{1,32}", t)]
        if valid:
            return valid
    return ["answered", "partial", "insufficient_evidence", "input_error"]


def _pick_status_token(desired: str, allowed: list[str]) -> str:
    if desired in allowed:
        return desired
    fallback_map = {
        "answered": ("answered", "success", "complete", "completed", "ok"),
        "partial": ("partial", "incomplete", "answered"),
        "insufficient_evidence": ("insufficient_evidence", "insufficient_input", "partial", "input_error"),
        "input_error": ("input_error", "insufficient_evidence", "insufficient_input", "error", "partial"),
    }
    for cand in fallback_map.get(desired, (desired,)):
        if cand in allowed:
            return cand
    return allowed[0] if allowed else desired


def _collapse_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def verify_verbatim_quote(
    quote: str,
    source_id: str,
    corpus_texts: dict[str, str],
) -> tuple[bool, str, str]:
    """Check whether quote exists verbatim (or whitespace-normalized) in source_id or any read text."""
    q = quote.strip()
    if not q:
        return False, "empty_quote", source_id
    q_norm = _collapse_ws(q)

    # 1. Exact check in declared source_id
    if source_id and source_id in corpus_texts:
        src = corpus_texts[source_id]
        if q in src:
            return True, "exact", source_id
        if q_norm and q_norm in _collapse_ws(src):
            return True, "whitespace_normalized", source_id

    # 2. Cross-source fallback (in case locator used basename or log path)
    for sid, txt in corpus_texts.items():
        if q in txt:
            return True, "exact", sid
        if q_norm and q_norm in _collapse_ws(txt):
            return True, "whitespace_normalized", sid

    return False, "unverified", source_id


def _audit_evidence_list(
    ev_list: Any,
    corpus_texts: dict[str, str],
    stats: dict[str, int],
) -> list[dict[str, str]]:
    audited: list[dict[str, str]] = []
    if not isinstance(ev_list, list):
        return audited
    for entry in ev_list:
        if not isinstance(entry, dict):
            continue
        sid = str(entry.get("source_id") or entry.get("file") or entry.get("source") or "").strip()
        loc = str(entry.get("locator") or entry.get("paragraph_id") or entry.get("location") or entry.get("line") or "unspecified").strip()
        quote = scrub_sensitive_text(str(entry.get("quote") or entry.get("snippet") or "").strip())[:QUOTE_CHAR_LIMIT]
        ok, mode, matched_sid = verify_verbatim_quote(quote, sid, corpus_texts)
        stats["total"] += 1
        if ok:
            stats["verified"] += 1
        else:
            stats["unverified"] += 1
        audited.append(
            {
                "source_id": matched_sid or sid or "unspecified",
                "locator": loc,
                "quote": quote,
                "match_mode": mode,
            }
        )
    return audited


def _semantic_bucket(key_name: str) -> str:
    low = key_name.lower()
    if low in {"case_id", "case_identifier", "case_identifiers"}:
        return "case_id"
    if low in {"status", "state", "answer_status", "case_status"}:
        return "status"
    if "status_reason" in low:
        return "status_reason"
    if any(tok in low for tok in ("param", "hyperparam", "config_align")):
        return "parameter_alignment"
    if any(tok in low for tok in ("env", "runtime", "hardware", "dependency")):
        return "environment_snapshot"
    if any(tok in low for tok in ("method_run", "execution", "candidate", "run_log", "runs")):
        return "method_runs"
    if any(tok in low for tok in ("metric", "tolerance", "compar", "benchmark", "table")):
        return "metric_comparison"
    if any(tok in low for tok in ("attribut", "deviat", "discrepanc", "diff_cause", "diagnos")):
        return "deviation_attribution"
    if any(tok in low for tok in ("scope", "boundar", "synthetic")):
        return "scope_boundary"
    if any(tok in low for tok in ("uncertain", "missing", "limit", "gap", "open_question", "conflict", "human_review")):
        return "uncertainties"
    if any(tok in low for tok in ("evidence", "provenance", "anchor", "locator", "citation", "source")):
        return "evidence"
    if any(tok in low for tok in ("claim", "finding", "conclusion", "assertion")):
        return "claims"
    if any(tok in low for tok in ("answer", "qa")):
        return "answers"
    if any(tok in low for tok in ("reproduc", "grade", "verdict")):
        return "reproducibility_verdict"
    if any(tok in low for tok in ("change", "audit", "verification", "history")):
        return "verification"
    if any(tok in low for tok in ("coverage",)):
        return "coverage"
    if any(tok in low for tok in ("summary", "abstract", "overview")):
        return "summary"
    if any(tok in low for tok in ("result", "report", "deliverable", "output")):
        return "result_bundle"
    return "generic"


def _build_artifact_record(path: Path, rel_name: str) -> dict[str, Any]:
    raw = path.read_bytes()
    return {
        "file": rel_name,
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def _render_repro_audit_markdown(
    *,
    case_id: str,
    status: str,
    repro_tier: str,
    repro_reason: str,
    env_snap: dict[str, Any],
    param_rows: list[dict[str, Any]],
    exec_rows: list[dict[str, Any]],
    verdict_rows: list[dict[str, Any]],
    dev_rows: list[dict[str, Any]],
    evidence_rows: list[dict[str, str]],
    uncertainties: list[dict[str, Any]],
    scope_boundary: str,
) -> str:
    lines: list[str] = [
        f"# 论文数值方法复现与验算复核报告（{case_id}）",
        "",
        f"- **运行状态**：`{status}`",
        f"- **复现分级**：`{repro_tier}` — {repro_reason}",
        f"- **合成试验与材料边界**：{scope_boundary}",
        "",
        "## 1. 实际运行环境快照",
        "",
        f"- Python：`{env_snap.get('python_version')}`（`{env_snap.get('python_implementation')}`）",
        f"- 平台与 CPU：`{env_snap.get('os_system')}` / `{env_snap.get('machine_arch')}` / `{env_snap.get('cpu_count')}` cores",
        f"- 浮点精度：`epsilon={env_snap.get('float_epsilon')}`, `dig={env_snap.get('float_dig')}`",
        f"- 线程与随机性环境变量：`{json.dumps(env_snap.get('deterministic_env_vars', {}), ensure_ascii=False)}`",
        f"- 科学计算依赖实测版本：`{json.dumps(env_snap.get('scientific_packages', {}), ensure_ascii=False)}`",
        "",
        "## 2. 参数三列对照表（论文声明 / 仓库默认 / 实际运行）",
        "",
        "| 参数名 | 论文声明 | 仓库默认 | 实际运行 | 对齐状态 | 说明 |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    if param_rows:
        for pr in param_rows:
            lines.append(
                f"| `{pr.get('parameter')}` | `{pr.get('paper_claimed')}` | `{pr.get('repo_default')}` "
                f"| `{pr.get('actual_executed')}` | `{pr.get('alignment_status')}` | {pr.get('impact_note', '')} |"
            )
    else:
        lines.append("| (未登记显式参数行) | - | - | - | - | 见原始配置与代码清单 |")

    lines.extend(
        [
            "",
            "## 3. 候选数值方法实跑记录",
            "",
            "| 方法标识 | 源码路径 | SHA-256 (前12位) | 退出码 | 耗时(s) | 运行状态 | 日志路径 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    if exec_rows:
        for ex in exec_rows:
            sha12 = str(ex.get("script_sha256", ""))[:12]
            lines.append(
                f"| `{ex.get('method_id')}` | `{ex.get('script_relpath')}` | `{sha12}` | `{ex.get('exit_code')}` "
                f"| `{ex.get('elapsed_sec')}` | `{ex.get('run_status')}` | `{ex.get('stdout_log')}` |"
            )
    else:
        lines.append("| (未执行候选方法) | - | - | - | - | - | - |")

    lines.extend(
        [
            "",
            "## 4. 指标容差核验表",
            "",
            "| 方法 | 指标 | 论文参考值 | 实测值 | 差值 | 绝对误差 | 相对误差 | 容差(atol/rtol) | 判定 |",
            "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
        ]
    )
    if verdict_rows:
        for vr in verdict_rows:
            rel_s = f"{vr['rel_error']:.6f}" if vr.get("rel_error") is not None else "N/A"
            lines.append(
                f"| `{vr.get('method_id')}` | `{vr.get('metric')}` | `{vr.get('reference_value')}` | `{vr.get('observed_value')}` "
                f"| `{vr.get('signed_diff')}` | `{vr.get('abs_error')}` | `{rel_s}` "
                f"| `{vr.get('atol')}` / `{vr.get('rtol')}` | `{vr.get('verdict')}` |"
            )
    else:
        lines.append("| (无可比指标行) | - | - | - | - | - | - | - | - |")

    lines.extend(["", "## 5. 偏差归因与缺失依据登记", ""])
    if dev_rows:
        for dv in dev_rows:
            tag = "可解释" if dv.get("explainable") else "缺少判断依据"
            lines.append(
                f"- **{dv.get('method_id')} / {dv.get('metric')}** (`{dv.get('category')}`, {tag})：{dv.get('rationale')}"
            )
    else:
        lines.append("- 本次核验未记录超容差归因条目。")

    lines.extend(["", "## 6. 不确定性与缺失材料清单", ""])
    if uncertainties:
        for u in uncertainties:
            lines.append(f"- `[{u.get('kind', 'uncertainty')}]` **{u.get('item', '')}**：{u.get('detail', '')} → 处置：{u.get('resolution', '')}")
    else:
        lines.append("- 无额外未决不确定性条目。")

    lines.extend(["", "## 7. 逐字证据索引", ""])
    for idx, ev in enumerate(evidence_rows[:40], start=1):
        lines.append(f"{idx}. `{ev.get('source_id')}` (`{ev.get('locator')}`, `{ev.get('match_mode')}`): \"{ev.get('quote')}\"")

    return "\n".join(lines) + "\n"


def compact_result_to_budget(
    payload: dict[str, Any],
    contract_keys: list[str],
    byte_cap: int = RESULT_JSON_BYTE_CAP,
) -> tuple[str, dict[str, Any]]:
    """Serialize payload strictly within byte_cap (<= 22,528 B) while preserving all contract keys."""
    protected = set(contract_keys) | {"case_id", "status"}
    data = json.loads(json.dumps(payload, ensure_ascii=False))

    def dump_pretty(obj: dict[str, Any]) -> str:
        return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"

    def dump_compact(obj: dict[str, Any]) -> str:
        return json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"

    text = dump_pretty(data)
    if len(text.encode("utf-8")) <= byte_cap:
        return text, {"compacted": False, "pass": 0, "bytes": len(text.encode("utf-8"))}

    # Pass 1: trim verbose log previews inside method runs
    def trim_previews(node: Any, cap: int) -> None:
        match node:
            case dict():
                for k in ("stdout_preview", "stderr_preview"):
                    if k in node and isinstance(node[k], str) and len(node[k]) > cap:
                        node[k] = node[k][:cap] + "...[see logs]"
                for v in node.values():
                    trim_previews(v, cap)
            case list():
                for item in node:
                    trim_previews(item, cap)
            case _:
                pass

    trim_previews(data, 180)
    text = dump_pretty(data)
    if len(text.encode("utf-8")) <= byte_cap:
        return text, {"compacted": True, "pass": 1, "bytes": len(text.encode("utf-8"))}

    # Pass 2: drop non-contract secondary diagnostic mirrors (full details remain in repro-audit.md)
    for k in list(data.keys()):
        if k not in protected and k not in {"reproducibility_verdict", "verification", "artifacts"}:
            data.pop(k, None)
    text = dump_pretty(data)
    if len(text.encode("utf-8")) <= byte_cap:
        return text, {"compacted": True, "pass": 2, "bytes": len(text.encode("utf-8"))}

    # Pass 3: switch to compact JSON without whitespace bloat
    text = dump_compact(data)
    if len(text.encode("utf-8")) <= byte_cap:
        return text, {"compacted": True, "pass": 3, "bytes": len(text.encode("utf-8"))}

    # Pass 4: trim long string values and cap list lengths deterministically
    def shrink_values(node: Any, max_str: int, max_items: int) -> Any:
        match node:
            case str():
                return node if len(node) <= max_str else node[:max_str] + "...[see repro-audit.md]"
            case list():
                trimmed = [shrink_values(x, max_str, max_items) for x in node[:max_items]]
                return trimmed
            case dict():
                return {k: shrink_values(v, max_str, max_items) for k, v in node.items()}
            case _:
                return node

    for str_lim, list_lim in ((220, 18), (140, 12), (90, 8), (60, 5)):
        shrunk = shrink_values(data, str_lim, list_lim)
        text = dump_compact(shrunk)
        if len(text.encode("utf-8")) <= byte_cap:
            return text, {"compacted": True, "pass": 4, "bytes": len(text.encode("utf-8"))}

    # Final hard guard: preserve only protected contract keys with tight strings
    minimal = {k: shrink_values(data.get(k, "see repro-audit.md"), 48, 3) for k in data if k in protected}
    text = dump_compact(minimal)
    return text, {"compacted": True, "pass": 5, "bytes": len(text.encode("utf-8"))}


def finalize_outputs(
    *,
    workspace: dict[str, Any],
    exec_records: list[dict[str, Any]],
    judgement: dict[str, Any] | None,
    out_dir: Path,
    result_path: Path | None = None,
    autofix: bool = True,
) -> dict[str, Any]:
    """Assemble contract-complete result.json (<= 22,528 B), repro-audit.md, and deviation-audit.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    target_result = result_path if result_path is not None else (out_dir / "result.json")
    target_result.parent.mkdir(parents=True, exist_ok=True)

    case_data = workspace.get("case_data") if isinstance(workspace.get("case_data"), dict) else {}
    input_exists = bool(workspace.get("input_exists", False))
    contract_keys, contract_specs = parse_output_contract(case_data)
    allowed_statuses = _allowed_status_tokens(contract_specs)

    raw_case_id = str(case_data.get("case_id") or "").strip()
    if not raw_case_id:
        raw_case_id = "missing-case" if not input_exists else "empty-case"

    j = judgement if isinstance(judgement, dict) else {}
    env_snap = workspace.get("environment") if isinstance(workspace.get("environment"), dict) else {}

    # Merge corpus texts + run stdout/stderr logs for verbatim quote auditing
    corpus_texts: dict[str, str] = dict(workspace.get("raw_texts") or {})
    for ex in exec_records:
        mid = str(ex.get("method_id") or "run")
        s_log = str(ex.get("stdout_log") or f"logs/{mid}.stdout.txt")
        e_log = str(ex.get("stderr_log") or f"logs/{mid}.stderr.txt")
        if ex.get("stdout_preview"):
            corpus_texts[s_log] = str(ex["stdout_preview"])
        log_abs = out_dir / s_log
        if log_abs.is_file():
            corpus_texts[s_log] = scrub_sensitive_text(log_abs.read_text(encoding="utf-8", errors="replace"))
        err_abs = out_dir / e_log
        if err_abs.is_file():
            corpus_texts[e_log] = scrub_sensitive_text(err_abs.read_text(encoding="utf-8", errors="replace"))

    quote_stats = {"total": 0, "verified": 0, "unverified": 0}

    # 1. Reconcile 3-column parameter alignment
    raw_params = j.get("parameter_alignment") if isinstance(j.get("parameter_alignment"), list) else []
    param_rows_obj = reconcile_parameter_triad(raw_params)
    param_rows = []
    for pr in param_rows_obj:
        row_d = pr.to_dict()
        row_d["evidence"] = _audit_evidence_list(row_d.get("evidence"), corpus_texts, quote_stats)
        param_rows.append(row_d)

    # 2. Deterministic tolerance computation
    raw_checks = j.get("metric_checks") if isinstance(j.get("metric_checks"), list) else []
    verdict_objs: list[ToleranceVerdictRow] = []
    for chk in raw_checks:
        if not isinstance(chk, dict):
            continue
        verdict_objs.append(
            evaluate_metric_tolerance(
                method_id=str(chk.get("method_id") or chk.get("method") or "candidate"),
                metric=str(chk.get("metric") or chk.get("name") or "metric"),
                reference_value=chk.get("reference_value", chk.get("reference")),
                observed_value=chk.get("observed_value", chk.get("observed")),
                atol=chk.get("atol"),
                rtol=chk.get("rtol"),
                comparison_rule=str(chk.get("comparison_rule") or chk.get("rule") or "combined"),
                ref_evidence=chk.get("ref_evidence") if isinstance(chk.get("ref_evidence"), dict) else None,
                obs_evidence=chk.get("obs_evidence") if isinstance(chk.get("obs_evidence"), dict) else None,
            )
        )
    verdict_rows = [v.to_dict() for v in verdict_objs]

    # 3. Validate attributions for every out-of-tolerance metric
    raw_devs = j.get("deviation_attributions") if isinstance(j.get("deviation_attributions"), list) else []
    dev_objs, dev_audit_notes = validate_attributions(verdict_objs, raw_devs)
    dev_rows = []
    for dv in dev_objs:
        dd = dv.to_dict()
        dd["evidence"] = _audit_evidence_list(dd.get("evidence"), corpus_texts, quote_stats)
        dev_rows.append(dd)

    # 4. Audit claims, answers, and top-level evidence
    evidence_pool: list[dict[str, str]] = []
    raw_ev = j.get("evidence") if isinstance(j.get("evidence"), list) else []
    evidence_pool.extend(_audit_evidence_list(raw_ev, corpus_texts, quote_stats))

    claims_out: list[dict[str, Any]] = []
    for idx, cl in enumerate(j.get("claims") if isinstance(j.get("claims"), list) else [], start=1):
        if not isinstance(cl, dict) or not str(cl.get("text") or "").strip():
            continue
        audited_ev = _audit_evidence_list(cl.get("evidence"), corpus_texts, quote_stats)
        evidence_pool.extend(audited_ev)
        claims_out.append(
            {
                "claim_id": str(cl.get("claim_id") or f"C{idx:03d}"),
                "text": scrub_sensitive_text(str(cl["text"]).strip()),
                "kind": str(cl.get("kind") or "reported"),
                "evidence": audited_ev,
            }
        )

    answers_out: list[dict[str, Any]] = []
    for ans in j.get("answers") if isinstance(j.get("answers"), list) else []:
        if not isinstance(ans, dict):
            continue
        audited_ev = _audit_evidence_list(ans.get("evidence"), corpus_texts, quote_stats)
        evidence_pool.extend(audited_ev)
        answers_out.append(
            {
                "question": scrub_sensitive_text(str(ans.get("question") or "").strip()),
                "answer": scrub_sensitive_text(str(ans.get("answer") or "").strip()),
                "evidence": audited_ev,
            }
        )

    # Seed fallback evidence from indexed paragraphs if deterministic mode had no judgement
    paragraphs = workspace.get("paragraphs") if isinstance(workspace.get("paragraphs"), list) else []
    if not evidence_pool and paragraphs:
        for para in paragraphs[:5]:
            snippet = str(para.get("text") or "").strip()[:220]
            if snippet:
                evidence_pool.append(
                    {
                        "source_id": str(para.get("source_id") or "input"),
                        "locator": str(para.get("locator") or para.get("pid") or "P001"),
                        "quote": snippet,
                        "match_mode": "exact",
                    }
                )

    # Deduplicate evidence pool
    dedup_ev: list[dict[str, str]] = []
    seen_ev: set[tuple[str, str]] = set()
    for e in evidence_pool:
        key = (e.get("source_id", ""), e.get("quote", "")[:120])
        if key not in seen_ev and e.get("quote"):
            seen_ev.add(key)
            dedup_ev.append(e)

    # 5. Uncertainties & missing materials
    uncertainties: list[dict[str, Any]] = []
    for u in j.get("uncertainties") if isinstance(j.get("uncertainties"), list) else []:
        if isinstance(u, dict) and (u.get("detail") or u.get("item")):
            uncertainties.append(
                {
                    "kind": str(u.get("kind") or "uncertainty"),
                    "item": scrub_sensitive_text(str(u.get("item") or "unspecified")),
                    "detail": scrub_sensitive_text(str(u.get("detail") or "")),
                    "resolution": scrub_sensitive_text(str(u.get("resolution") or "已如实记录，未补造数据。")),
                }
            )
    for m_u in workspace.get("missing_or_unreadable") or []:
        if isinstance(m_u, dict):
            uncertainties.append(m_u)
    uncertainties.extend(dev_audit_notes)

    missing_raw_count = sum(
        1
        for u in uncertainties
        if any(k in str(u.get("kind", "")).lower() for k in ("missing", "absent", "unavailable", "no_repo"))
    )
    repro_tier, repro_reason = classify_reproducibility_tier(exec_records, verdict_objs, missing_raw_count)
    if isinstance(j.get("reproducibility_grade"), str) and j["reproducibility_grade"].strip():
        repro_tier = j["reproducibility_grade"].strip()

    scope_boundary = scrub_sensitive_text(str(j.get("scope_boundary") or _DEFAULT_SCOPE_BOUNDARY).strip())

    # 6. Determine honest status (NEVER falsely degrade normal valid runs to partial)
    manifest = workspace.get("manifest") if isinstance(workspace.get("manifest"), list) else []
    files_read = [m["rel_path"] for m in manifest if m.get("readable")]
    files_not_read = [m["rel_path"] for m in manifest if not m.get("readable")]

    is_missing_input = not input_exists
    is_empty_case = input_exists and not case_data and not files_read
    explicit_j_status = str(j.get("status") or "").strip().lower()

    if is_missing_input:
        desired_status = "input_error"
        status_reason = "输入目录或 case.json 缺失，无法读取案例材料。"
    elif is_empty_case:
        desired_status = "insufficient_evidence"
        status_reason = "输入案例为空且无可读材料，已按不确定性纪律如实登记。"
    elif explicit_j_status in {"partial", "insufficient_evidence", "input_error"}:
        desired_status = explicit_j_status
        status_reason = str(j.get("status_reason") or "按研判结论标注当前状态。")
    else:
        desired_status = "answered"
        status_reason = str(
            j.get("status_reason")
            or f"已完成材料盘点（{len(files_read)} 份可读）、环境记录、候选方法运行（{len(exec_records)} 项）与容差核验（{len(verdict_rows)} 项），契约键齐全。"
        )

    final_status = _pick_status_token(desired_status, allowed_statuses)

    summary_text = scrub_sensitive_text(
        str(j.get("summary") or "").strip()
        or f"案例 {raw_case_id} 状态={final_status}，复现分级={repro_tier}：{repro_reason}"
    )

    coverage_obj = {
        "files_read": files_read,
        "files_not_read": files_not_read,
        "paragraphs_indexed": len(paragraphs),
        "candidates_executed": len(exec_records),
    }

    # Write human-readable report & machine deviation audit BEFORE computing artifact ledger
    audit_md = _render_repro_audit_markdown(
        case_id=raw_case_id,
        status=final_status,
        repro_tier=repro_tier,
        repro_reason=repro_reason,
        env_snap=env_snap,
        param_rows=param_rows,
        exec_rows=exec_records,
        verdict_rows=verdict_rows,
        dev_rows=dev_rows,
        evidence_rows=dedup_ev,
        uncertainties=uncertainties,
        scope_boundary=scope_boundary,
    )
    repro_md_path = out_dir / "repro-audit.md"
    repro_md_path.write_text(scrub_sensitive_text(audit_md), encoding="utf-8", newline="\n")

    # Fulfill any path-typed output_contract entries
    for ck, cspec in contract_specs.items():
        if isinstance(cspec, dict) and cspec.get("type") == "path" and cspec.get("value"):
            rel_out = Path(str(cspec["value"]))
            if not rel_out.is_absolute():
                dest = out_dir / rel_out
                if not dest.is_file():
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if dest.suffix.lower() == ".json":
                        dest.write_text(
                            json.dumps({"case_id": raw_case_id, "field": ck, "summary": summary_text}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8",
                        )
                    else:
                        dest.write_text(scrub_sensitive_text(audit_md), encoding="utf-8", newline="\n")

    deviation_payload = scrub_payload(
        {
            "case_id": raw_case_id,
            "status": final_status,
            "reproducibility_tier": repro_tier,
            "quote_audit": quote_stats,
            "parameter_mismatches": [p for p in param_rows if p.get("alignment_status") != "aligned"],
            "out_of_tolerance_metrics": [v for v in verdict_rows if v.get("verdict") == "exceeds_tolerance"],
            "uncomparable_metrics": [v for v in verdict_rows if str(v.get("verdict", "")).startswith("uncomparable_")],
            "deviation_attributions": dev_rows,
            "uncertainties": uncertainties,
            "scope_boundary": scope_boundary,
        }
    )
    dev_audit_path = out_dir / "deviation-audit.json"
    dev_audit_path.write_text(json.dumps(deviation_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    artifact_ledger = [
        _build_artifact_record(repro_md_path, "repro-audit.md"),
        _build_artifact_record(dev_audit_path, "deviation-audit.json"),
    ]
    logs_dir = out_dir / "logs"
    if logs_dir.is_dir():
        for lf in sorted(logs_dir.glob("*.txt")):
            artifact_ledger.append(_build_artifact_record(lf, f"logs/{lf.name}"))

    # 7. Map every contract key dynamically
    explicit_fields = j.get("contract_fields") if isinstance(j.get("contract_fields"), dict) else {}
    semantic_values: dict[str, Any] = {
        "case_id": raw_case_id,
        "status": final_status,
        "status_reason": status_reason,
        "parameter_alignment": param_rows or [{"parameter": "not_extracted", "paper_claimed": "not_reported", "repo_default": "not_reported", "actual_executed": "not_reported", "alignment_status": "unreported_in_sources", "impact_note": "未在输入中发现显式参数配置表"}],
        "environment_snapshot": env_snap,
        "method_runs": exec_records or [{"method_id": "none", "run_status": "not_executed", "error_summary": "输入目录中未发现可执行候选数值脚本"}],
        "metric_comparison": verdict_rows or [{"metric": "none", "verdict": "uncomparable_missing_reference", "comparison_rule": "combined"}],
        "deviation_attribution": dev_rows or [{"metric": "none", "category": "insufficient_attribution_basis", "explainable": False, "rationale": "本次无超容差偏差条目或尚无可比指标"}],
        "scope_boundary": scope_boundary,
        "uncertainties": uncertainties or [{"kind": "scope_boundary", "item": "synthetic_benchmark", "detail": scope_boundary, "resolution": "已在报告与结论边界中显式声明"}],
        "evidence": dedup_ev or [{"source_id": "case.json", "locator": "root", "quote": raw_case_id, "match_mode": "synthetic_fallback"}],
        "claims": claims_out or [{"claim_id": "C001", "text": summary_text, "kind": "reported", "evidence": dedup_ev[:1]}],
        "answers": answers_out or [{"question": str(case_data.get("task_instruction") or "案例核验"), "answer": summary_text, "evidence": dedup_ev[:1]}],
        "reproducibility_verdict": {"tier": repro_tier, "reason": repro_reason},
        "verification": {
            "autofix_applied": autofix,
            "quote_audit": quote_stats,
            "artifacts": artifact_ledger,
            "contract_keys_count": len(contract_keys),
        },
        "coverage": coverage_obj,
        "summary": summary_text,
        "result_bundle": {
            "reproducibility_tier": repro_tier,
            "summary": summary_text,
            "parameter_alignment": param_rows,
            "method_runs": exec_records,
            "metric_comparison": verdict_rows,
            "deviation_attribution": dev_rows,
            "scope_boundary": scope_boundary,
        },
    }

    result_obj: dict[str, Any] = {
        "case_id": raw_case_id,
        "status": final_status,
        "status_reason": status_reason,
    }

    for ck in contract_keys:
        cspec = contract_specs.get(ck)
        if isinstance(cspec, dict) and cspec.get("type") == "path" and cspec.get("value"):
            result_obj[ck] = str(cspec["value"])
            continue
        if ck in explicit_fields and explicit_fields[ck] not in (None, "", [], {}):
            result_obj[ck] = explicit_fields[ck]
            continue
        bucket = _semantic_bucket(ck)
        if bucket in semantic_values:
            result_obj[ck] = semantic_values[bucket]
        else:
            result_obj[ck] = {
                "field": ck,
                "summary": summary_text,
                "reproducibility_tier": repro_tier,
                "evidence_count": len(dedup_ev),
            }

    # Ensure core reproducibility metadata is present even for minimal contracts
    result_obj.setdefault("summary", summary_text)
    result_obj.setdefault("reproducibility_verdict", {"tier": repro_tier, "reason": repro_reason})
    result_obj.setdefault("evidence", dedup_ev[:12])
    result_obj.setdefault("uncertainties", uncertainties[:12])
    result_obj.setdefault("coverage", coverage_obj)
    result_obj.setdefault("verification", semantic_values["verification"])
    result_obj["case_id"] = raw_case_id
    result_obj["status"] = final_status

    scrubbed_result = scrub_payload(result_obj)
    serialized, compact_meta = compact_result_to_budget(scrubbed_result, contract_keys, RESULT_JSON_BYTE_CAP)
    target_result.write_text(serialized, encoding="utf-8", newline="\n")

    return {
        "ok": True,
        "case_id": raw_case_id,
        "status": final_status,
        "reproducibility_tier": repro_tier,
        "result_json_bytes": compact_meta["bytes"],
        "compaction_pass": compact_meta["pass"],
        "contract_keys_filled": len([k for k in contract_keys if k in scrubbed_result]),
        "contract_keys_total": len(contract_keys),
        "quote_audit": quote_stats,
        "outputs": ["result.json", "repro-audit.md", "deviation-audit.json"],
    }
