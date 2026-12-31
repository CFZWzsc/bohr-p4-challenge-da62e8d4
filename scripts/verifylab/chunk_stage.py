"""Wave-4.5 Turn-1 deterministic chunker (<=6 KB chunks) and self-contained probe manifest (<=6.8 KB)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .intake import LoadedWorkspace
from .probe_exec import CandidateCodeSpec
from .reconcile import AuditAnalysis
from .records import SolverRunRecord, clip_verbatim_quote, sanitize_string, write_pretty_json, write_utf8_text

MAX_CHUNK_BYTES = 5_800
MAX_MANIFEST_BYTES = 6_750
MANIFEST_FILENAME = "vl4_probe_manifest.md"
EXEC_CTX_FILENAME = "vl4_exec_ctx.json"
CHUNK_PREFIX = "vl4_method_chunk_"


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _split_oversized_line(line: str, limit: int) -> list[str]:
    if _utf8_len(line) <= limit:
        return [line]
    pieces: list[str] = []
    buf: list[str] = []
    cur = 0
    for ch in line:
        ch_b = len(ch.encode("utf-8"))
        if cur + ch_b > limit and buf:
            pieces.append("".join(buf))
            buf = [ch]
            cur = ch_b
        else:
            buf.append(ch)
            cur += ch_b
    if buf:
        pieces.append("".join(buf))
    return pieces


def _pack_sections_into_chunks(sections: list[tuple[str, str]], max_bytes: int = MAX_CHUNK_BYTES) -> list[tuple[str, list[str]]]:
    """Pack (title, body) sections into UTF-8 chunks each strictly <= max_bytes."""
    chunks: list[tuple[str, list[str]]] = []
    cur_lines: list[str] = []
    cur_titles: list[str] = []
    cur_bytes = 0
    header_reserve = 120

    def _flush() -> None:
        nonlocal cur_lines, cur_titles, cur_bytes
        if cur_lines:
            chunks.append(("\n".join(cur_lines).rstrip() + "\n", list(cur_titles)))
            cur_lines = []
            cur_titles = []
            cur_bytes = 0

    budget = max(800, max_bytes - header_reserve)
    for title, body in sections:
        clean_body = sanitize_string(body).rstrip()
        sec_lines = [f"## {title}", ""] + clean_body.splitlines() + [""]
        expanded: list[str] = []
        for raw_ln in sec_lines:
            expanded.extend(_split_oversized_line(raw_ln, budget - 64))

        title_recorded = False
        for ln in expanded:
            ln_bytes = _utf8_len(ln) + 1
            if cur_bytes + ln_bytes > budget and cur_lines:
                _flush()
                cont = f"## {title} (cont.)"
                cur_lines.append(cont)
                cur_bytes += _utf8_len(cont) + 1
                cur_titles.append(f"{title} (cont.)")
                title_recorded = True
            if not title_recorded:
                cur_titles.append(title)
                title_recorded = True
            cur_lines.append(ln)
            cur_bytes += ln_bytes

    _flush()
    return chunks


def _build_full_sections(
    ws: LoadedWorkspace,
    code_specs: list[CandidateCodeSpec],
    runs: list[SolverRunRecord],
    env_info: dict[str, Any],
    analysis: AuditAnalysis,
) -> list[tuple[str, str]]:
    sections: list[tuple[str, str]] = []

    # 1. Task & Output Contract
    contract_lines = [
        f"- case_id: `{ws.case_id}`",
        f"- case_state: `{ws.case_state}`",
        f"- task_instruction: {ws.task_instruction or 'not_specified'}",
        f"- declared_output_contract_keys ({len(ws.contract_specs)}):",
    ]
    for sp in ws.contract_specs:
        contract_lines.append(f"  - `{sp.name}` (slot={sp.slot_kind.value}, type={sp.declared_type or 'any'}): {sp.description or 'required field'}")
    if ws.task_md_text.strip():
        contract_lines.extend(["", "### Full task.md", ws.task_md_text.strip()])
    sections.append(("Case Specification & Output Contract", "\n".join(contract_lines)))

    # 2. Live Container Telemetry
    act = env_info.get("actual_runtime") or {}
    pdecl = env_info.get("paper_declared_env") or {}
    drifts = env_info.get("env_drifts") or []
    env_lines = [
        f"- Python: `{act.get('python_version')}` ({act.get('python_implementation')}), OS: `{act.get('os_system')} {act.get('machine')}`, CPUs: `{act.get('cpu_count')}`, `PYTHONHASHSEED=0`",
        f"- Installed scientific packages: `{json.dumps(act.get('installed_packages') or {}, ensure_ascii=False)}`",
        f"- Paper-declared runtime: `{json.dumps(pdecl, ensure_ascii=False)}`",
        f"- Detected env_drifts ({len(drifts)}): `{json.dumps(drifts, ensure_ascii=False)}`",
        f"- Drift impact assessment: {env_info.get('drift_impact_assessment', 'not_assessed')}",
    ]
    sections.append(("Live Container Runtime Telemetry", "\n".join(env_lines)))

    # 3. Dual-Method Execution Telemetry & Stability Diagnostics
    exec_lines: list[str] = []
    if not runs:
        exec_lines.append("Diagnostic-only workspace: zero executable candidate numerical scripts bundled.")
    for r in runs:
        tag = "counterfactual" if r.is_counterfactual else "primary"
        exec_lines.extend([
            f"### Candidate `{r.candidate}` [{tag}]",
            f"- script: `{r.script_rel}` | sha256: `{r.sha256}`",
            f"- command: `{' '.join(r.command)}`",
            f"- returncode: `{r.returncode}` | wall_time_sec: `{r.wall_time_sec:.4f}` | executed: `{r.executed}`",
            f"- logs: stdout=`{r.stdout_log}` | stderr=`{r.stderr_log}`",
            f"- metrics: `{json.dumps(r.metrics, ensure_ascii=False)}`",
            f"- reported_params: `{json.dumps(r.reported_params, ensure_ascii=False)}`",
            f"- stability_diagnostics: `{json.dumps(r.stability_diagnostics, ensure_ascii=False)}`",
        ])
        if r.failure_kind:
            exec_lines.append(f"- failure: `{r.failure_kind}` — {r.failure_detail}")
        if r.override_args:
            exec_lines.append(f"- override_args: `{r.override_args}` (cli_override_ignored={r.cli_override_ignored})")
        if r.stdout_preview.strip():
            exec_lines.extend(["- stdout:", "```text", r.stdout_preview.strip(), "```"])
        if r.stderr_preview.strip():
            exec_lines.extend(["- stderr:", "```text", r.stderr_preview.strip(), "```"])
    sections.append(("Dual-Method Execution Telemetry & Logs", "\n".join(exec_lines)))

    # 4. Deterministic 3-Column Parameter Audit Table
    triad_lines = [
        "| Candidate | Parameter | Paper Spec Value | Code Default Value | Actual Run Value | Flag | Silent Override | Locators |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |",
    ]
    for t in analysis.triad_rows:
        locs = f"{t.paper_locator} / {t.code_locator}"
        triad_lines.append(
            f"| `{t.candidate}` | `{t.parameter}` | `{t.paper_spec_value}` | `{t.code_default_value}` | "
            f"`{t.actual_run_value}` | `{t.flag}` | `{t.silent_override}` | `{locs}` |"
        )
    if not analysis.triad_rows:
        triad_lines.append("| none | none | not_reported | not_found | not_executed | none | false | none |")
    sections.append(("Three-Column Parameter Audit Table", "\n".join(triad_lines)))

    # 5. Deterministic Tolerance Verdicts & Baseline Root-Cause Signals
    tol_lines = [
        "| Candidate | Metric | Reference | Measured | Signed Diff | Abs Diff | Rel Diff | Tol (Rule) | Verdict |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
    ]
    for v in analysis.tolerance_verdicts:
        tol_lines.append(
            f"| `{v.candidate}` | `{v.metric}` | `{v.reference_value}` | `{v.measured_value}` | "
            f"`{v.signed_diff}` | `{v.abs_diff}` | `{v.rel_diff}` | `{v.tolerance} ({v.rule})` | `{v.verdict}` |"
        )
    if not analysis.tolerance_verdicts:
        tol_lines.append("| none | none | n/a | n/a | n/a | n/a | n/a | n/a | no_tolerances_evaluated |")
    tol_lines.append("")
    tol_lines.append("### Deterministic Baseline Attributions (Optional Step-2 Refinement)")
    for a in analysis.attributions:
        sec = f" + {a.secondary_category}" if a.secondary_category else ""
        tol_lines.append(
            f"- `{a.candidate}.{a.metric}` -> `{a.category}{sec}` | refs=`{a.evidence_refs}` | "
            f"ruled_out=`{a.ruled_out}` | rationale: {a.rationale}"
        )
    if not analysis.attributions:
        tol_lines.append("- All evaluated tolerances passed; no out-of-tolerance discrepancies detected.")
    sections.append(("Pre-Registered Tolerance Verdicts & Baseline Attribution", "\n".join(tol_lines)))

    # 6. Verbatim Paragraph Anchors (Zero-Ellipsis)
    anc_lines = [f"- `{a.anchor_id}` (`{a.locator}`): {a.quote}" for a in ws.anchors]
    sections.append(("Verbatim Paragraph Anchors (Zero-Ellipsis)", "\n".join(anc_lines) or "No anchors extracted."))

    # 7. Full Source Corpus Documents (100% full protocol, tolerance specs, and candidate code!)
    for doc in ws.documents:
        if not doc.text.strip():
            sections.append((f"Source File: {doc.rel_path}", f"Unreadable or empty ({doc.unreadable_reason or 'empty'})."))
            continue
        numbered = [f"L{idx:03d}: {ln}" for idx, ln in enumerate(doc.lines, start=1)]
        lang = "python" if doc.ext == ".py" else ("json" if doc.ext == ".json" else "text")
        body = f"SHA-256: `{doc.sha256}` | Size: `{doc.size_bytes}` B\n\n```{lang}\n" + "\n".join(numbered) + "\n```"
        sections.append((f"Source File: {doc.rel_path}", body))

    # 8. Target Fields (if any) & Missing External Assets
    extra_lines: list[str] = []
    if ws.missing_assets:
        extra_lines.append("### Explicit Missing External Assets")
        for m in ws.missing_assets:
            extra_lines.append(f"- `[{m['kind']}]` `{m['item']}`: {m['detail']}")
    if ws.target_fields:
        extra_lines.append("### Target Fields Specification")
        extra_lines.append(json.dumps(ws.target_fields, ensure_ascii=False, indent=2))
    if code_specs:
        extra_lines.append("### AST-Extracted Candidate CLI & Parameter Signatures")
        for sp in code_specs:
            pdesc = ", ".join(f"{p.name}={p.raw_value}@{p.locator}" for p in sp.params)
            extra_lines.append(f"- `{sp.candidate_id}` (accepts_cli={sp.accepts_cli}, external_io={sp.uses_external_io}): {pdesc or 'none'}")
    if extra_lines:
        sections.append(("Assets, Target Fields & AST Signatures", "\n".join(extra_lines)))

    return sections


def emit_turn1_chunks_and_manifest(
    ws: LoadedWorkspace,
    code_specs: list[CandidateCodeSpec],
    runs: list[SolverRunRecord],
    env_info: dict[str, Any],
    analysis: AuditAnalysis,
    work_dir: Path,
    base_result: dict[str, Any],
    result_bytes: int,
) -> dict[str, Any]:
    """Write vl4_method_chunk_*.md (<=6 KB), vl4_probe_manifest.md (<=4.2 KB), and vl4_exec_ctx.json."""
    work_dir.mkdir(parents=True, exist_ok=True)
    # Clean any stale vl4_method_chunk_*.md files from prior runs in the same work_dir
    for stale in work_dir.glob(f"{CHUNK_PREFIX}*.md"):
        try:
            stale.unlink()
        except Exception:
            pass

    sections = _build_full_sections(ws, code_specs, runs, env_info, analysis)
    packed = _pack_sections_into_chunks(sections, max_bytes=MAX_CHUNK_BYTES)

    chunk_meta: list[dict[str, Any]] = []
    total_chunks = len(packed)
    for idx, (chunk_body, titles) in enumerate(packed, start=1):
        fname = f"{CHUNK_PREFIX}{idx:02d}.md"
        header = f"# Method Audit Chunk {idx:02d}/{total_chunks:02d} — `{ws.case_id or 'case'}`\n\n"
        full_text = header + chunk_body
        nbytes = write_utf8_text(work_dir / fname, full_text)
        chunk_meta.append({
            "file": f"/app/work/{fname}",
            "bytes": nbytes,
            "sections": titles[:6],
        })

    # Build self-contained vl4_probe_manifest.md (strictly <= 6,400 B — 100% untruncated in 1 read_file)
    primary_runs = [r for r in runs if not r.is_counterfactual]
    cf_runs = [r for r in runs if r.is_counterfactual]
    passed = sum(1 for v in analysis.tolerance_verdicts if v.within_tolerance)
    failed_verdicts = [v for v in analysis.tolerance_verdicts if v.verdict == "fail_out_of_tolerance"]
    unobs_verdicts = [v for v in analysis.tolerance_verdicts if v.verdict == "metric_not_observed"]
    mismatches = [t for t in analysis.triad_rows if t.silent_override or t.flag != "aligned"]

    act_env = env_info.get("actual_runtime") or {}
    pdecl_env = env_info.get("paper_declared_env") or {}
    drifts = env_info.get("env_drifts") or []
    drift_str = ", ".join(f"{d.get('component')}: paper={d.get('paper_declared')} vs live={d.get('actual_runtime')}" for d in drifts[:4]) or "none"
    core_pkgs = {k: v for k, v in (act_env.get("installed_packages") or {}).items() if k in {"numpy", "scipy", "pandas", "scikit-learn", "sympy", "torch", "matplotlib"}}

    m_lines = [
        f"# VL4 Probe Manifest — `{ws.case_id or 'case'}`",
        "",
        "## Fast Finish (100% Self-Contained — Skip Reading `/input/*` or `/app/output/*`)",
        f"- Turn-1 ready: `/app/output/result.json` (`status={base_result.get('status')}`, {result_bytes} B), `/app/output/run-review.md`, `/app/output/anomaly-report.json`.",
        f"- Solvers: `{len(primary_runs)}` primary + `{len(cf_runs)}` counterfactual | Tolerances: `{passed}` pass / `{len(failed_verdicts)}` fail / `{len(unobs_verdicts)}` unobserved | Param anomalies: `{len(mismatches)}`.",
        f"- Contract keys ({len(ws.contract_specs)}): {', '.join(s.name for s in ws.contract_specs) or 'canonical_superset'}.",
        "",
        "## Environment Snapshot (2-Line Summary)",
        f"- Live: Python `{act_env.get('python_version')}` ({act_env.get('os_system')} {act_env.get('machine')}, {act_env.get('cpu_count')} CPUs, `PYTHONHASHSEED=0`), pkgs=`{json.dumps(core_pkgs, ensure_ascii=False)}`.",
        f"- Declared: `{json.dumps(pdecl_env, ensure_ascii=False)}` | Drifts: `{drift_str}` | Impact: `{env_info.get('drift_impact_assessment', 'not_assessed')}`.",
        "",
        "## Run Logs & Dual-Method Telemetry",
    ]
    for r in runs[:6]:
        tag = "CF" if r.is_counterfactual else "primary"
        m_lines.append(
            f"- `{r.candidate}` [{tag}]: rc={r.returncode}, t={r.wall_time_sec:.4f}s, "
            f"finite={r.stability_diagnostics.get('finite_all', True)}, metrics={r.metrics}"
        )
    if not runs:
        m_lines.append("- Diagnostic-only mode: zero executable candidate `.py` scripts bundled.")

    if mismatches:
        m_lines.extend(["", "## Parameter Mismatches (Paper / Code Default / Actual Run)"])
        ordered_mm = sorted(mismatches, key=lambda t: (0 if t.silent_override or t.flag == "param_source_mismatch" else 1, t.candidate, t.parameter))
        for t in ordered_mm[:6]:
            m_lines.append(
                f"- `{t.candidate}.{t.parameter}`: paper=`{t.paper_spec_value}` | code=`{t.code_default_value}` | "
                f"actual=`{t.actual_run_value}` [{t.flag}, {t.paper_locator}, {t.code_locator}]"
            )

    m_lines.extend([
        "",
        "## Full Tolerance Table (Primary + Counterfactual Error Reduction)",
        "| Candidate | Metric | Ref | Measured | AbsDiff | Tol | Verdict |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :--- |",
    ])
    for v in analysis.tolerance_verdicts[:18]:
        v_short = "PASS" if v.within_tolerance else ("FAIL" if v.verdict == "fail_out_of_tolerance" else v.verdict)
        ad_str = f"{v.abs_diff:.6f}" if isinstance(v.abs_diff, float) and abs(v.abs_diff) < 0.001 and v.abs_diff != 0 else str(v.abs_diff)
        m_lines.append(
            f"| `{v.candidate}` | `{v.metric}` | {v.reference_value} | {v.measured_value} | "
            f"{ad_str} | {v.tolerance}({v.rule}) | `{v_short}` |"
        )
    if not analysis.tolerance_verdicts:
        m_lines.append("| none | none | n/a | n/a | n/a | n/a | no_tolerances |")

    for a in analysis.attributions[:2]:
        sec = f"+{a.secondary_category}" if a.secondary_category else ""
        cf_note = ""
        if a.counterfactual_evidence:
            cf = a.counterfactual_evidence
            after_v = cf.get("abs_diff_after")
            after_s = f"{after_v:.6f}" if isinstance(after_v, float) and abs(after_v) < 0.001 and after_v != 0 else str(after_v)
            cf_note = f" | CF `{cf.get('run')}`: {cf.get('abs_diff_before')} -> {after_s} (-{cf.get('reduction_pct')}%)"
        m_lines.append(f"- Attr `{a.candidate}.{a.metric}` -> `{a.category}{sec}`{cf_note} (refs={a.evidence_refs[:3]})")
    if unobs_verdicts:
        unobs_names = sorted({v.metric for v in unobs_verdicts})
        m_lines.append(f"- Uncomputable reference metrics: {', '.join(unobs_names[:4])}")
    if analysis.boundary.missing_assets:
        m_lines.append(f"- Missing assets: {'; '.join(analysis.boundary.missing_assets[:4])}")

    # Select 5 complete, zero-truncation prose quotes (equations, params, targets, missing assets); avoid mid-JSON snippets
    prose_all = [a for a in ws.anchors if not a.quote.lstrip().startswith("#") and not a.source_file.endswith(".py")]
    md_anchors = [
        a for a in prose_all
        if not a.source_file.endswith(".json")
        and not a.quote.lstrip().startswith("|")
        and not a.quote.rstrip().endswith((":", "："))
    ]
    if len(md_anchors) < 4:
        md_anchors = [a for a in prose_all if not a.source_file.endswith(".json") and not a.quote.lstrip().startswith("|")]

    def _quote_priority(a: Any) -> tuple[int, str]:
        q = a.quote.lower()
        if any(tok in q for tok in ("dt =", "delta_t", "n_grid", "h =", "runge-kutta", "not reported", "not bundled", "unavailable", "缺失", "数值配置", "tol =")):
            return (0, a.anchor_id)
        if "=" in q:
            return (1, a.anchor_id)
        return (2, a.anchor_id)

    ranked_md = sorted(md_anchors, key=_quote_priority)
    selected_anchors: list[Any] = []
    seen_aids: set[str] = set()
    for a in ranked_md:
        if len(selected_anchors) < 5 and a.anchor_id not in seen_aids:
            selected_anchors.append(a)
            seen_aids.add(a.anchor_id)
    if md_anchors and md_anchors[-1].anchor_id not in seen_aids:
        if len(selected_anchors) >= 5:
            selected_anchors[-1] = md_anchors[-1]
        else:
            selected_anchors.append(md_anchors[-1])
        seen_aids.add(md_anchors[-1].anchor_id)
    selected_anchors.sort(key=lambda a: a.anchor_id)
    if not selected_anchors:
        selected_anchors = list(ws.anchors[:4])

    m_lines.extend(["", "## Complete Verbatim Quotes (Zero-Truncation — Reuse Directly in `claims`)"])
    protected_quote_prefixes: list[str] = []
    for anc in selected_anchors[:5]:
        q_full = clip_verbatim_quote(anc.quote, 220)
        m_lines.append(f"- `{anc.anchor_id}` (`{anc.locator}`): {q_full}")
        protected_quote_prefixes.append(f"- `{anc.anchor_id}`")

    # Pre-fill Step-3 template method_verdicts with EACH executed candidate's REAL Turn-1 verdict!
    real_mvs = ((base_result.get("result") or {}).get("method_verdicts") or [])
    tpl_mvs: list[dict[str, Any]] = []
    for mv in real_mvs[:4]:
        if isinstance(mv, dict) and mv.get("candidate"):
            tpl_mvs.append({
                "candidate": str(mv["candidate"]),
                "verdict": str(mv.get("verdict") or "pass_all_tiers"),
                "stability_assessment": clip_verbatim_quote(str(mv.get("stability_assessment") or "Order/CFL/finiteness summary."), 110),
                "tolerance_tier": "pre_registered",
                "rationale": clip_verbatim_quote(str(mv.get("rationale") or "Measured error vs tolerance."), 130),
            })
    if not tpl_mvs:
        tpl_mvs.append({
            "candidate": "manuscript_only",
            "verdict": "diagnostic_only",
            "stability_assessment": "No executable solver bundled.",
            "tolerance_tier": "pre_registered",
            "rationale": "Diagnostic-only verification.",
        })

    sample_anc = selected_anchors[0] if selected_anchors else None
    sample_aid = sample_anc.anchor_id if sample_anc else "P001"
    sample_quote = clip_verbatim_quote(sample_anc.quote, 120) if sample_anc else "Exact verbatim substring"
    attr0 = analysis.attributions[0] if analysis.attributions else None
    tpl_lines = [
        "{",
        '  "summary": "2-3 concise sentences on verified methods, tolerances, and counterfactual outcome.",',
        '  "method_verdicts": ' + json.dumps(tpl_mvs, ensure_ascii=False) + ",",
        '  "discrepancy_attributions": [' + json.dumps({
            "candidate": attr0.candidate if attr0 else tpl_mvs[0]["candidate"],
            "metric": failed_verdicts[0].metric if failed_verdicts else "metric_name",
            "category": attr0.category if attr0 else "parameter_mismatch",
            "secondary_category": attr0.secondary_category if attr0 else "",
            "rationale": "Concise triad, stability, and counterfactual explanation.",
            "evidence_refs": attr0.evidence_refs[:3] if attr0 else ["protocol.md:L1"],
            "ruled_out": ["environment_drift", "execution_crash", "data_mismatch"],
        }, ensure_ascii=False) + "],",
        '  "claims": [' + json.dumps({
            "claim_id": "A01",
            "kind": "derived",
            "text": "Short grounded finding.",
            "evidence": [{"anchor_id": sample_aid, "quote": sample_quote}],
        }, ensure_ascii=False) + "],",
        '  "synthetic_scope_caveats": ["Offline local synthetic check only; absent datasets/repos remain unfabricated."],',
        '  "uncertainties": [],',
        '  "repro_report_markdown": "## Executive Addendum\\n\\nConcise <=900 B synthesis (Turn-1 already wrote full run-review.md)."',
        "}",
    ]

    tail_lines = [
        "",
        "## Step-3 Copy-Ready Template (`/app/work/vl4_enrichment.json`)",
        "Valid `verdict` enum: `pass_all_tiers | fail_out_of_tolerance | execution_failed | diagnostic_only`.",
        "Write `/app/work/vl4_enrichment.json` ONCE (concise JSON; any file <= 9,500 B is accepted immediately — NEVER trim or rewrite after writing; run Step 4 `finalize --autofix` on the very next turn!).",
        "```json",
        *tpl_lines,
        "```",
        "",
        "## Step-4 Finalize & STOP Immediately on `DONE_STOP_NOW`",
        "```bash",
        "python3 -B -X utf8 /skills/weekly-skill/scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output",
        "```",
    ]
    body_lines = list(m_lines)
    manifest_text = "\n".join(body_lines + tail_lines) + "\n"
    keep_tokens = (
        "Turn-1 ready", "Solvers:", "Live:", "Declared:",
        "Uncomputable reference metrics:", "Missing assets:", "Attr ", "| `",
        "[param_source_mismatch", "[silent_code_override", "[paper_not_reported",
        *protected_quote_prefixes[:5],
    )
    while _utf8_len(manifest_text) > MAX_MANIFEST_BYTES and len(body_lines) > 12:
        drop_idx = next(
            (
                i for i in range(len(body_lines) - 1, -1, -1)
                if body_lines[i].startswith("- ")
                and not any(tok in body_lines[i] for tok in keep_tokens)
            ),
            -1,
        )
        if drop_idx < 0:
            drop_idx = next(
                (
                    i for i in range(len(body_lines) - 1, -1, -1)
                    if body_lines[i].startswith("| `") and "`PASS`" in body_lines[i] and "__paper_aligned" not in body_lines[i]
                ),
                -1,
            )
        if drop_idx < 0:
            drop_idx = next(
                (
                    i for i in range(len(body_lines) - 1, -1, -1)
                    if (body_lines[i].startswith("- ") or body_lines[i].startswith("| `"))
                    and "Turn-1 ready" not in body_lines[i]
                    and "[param_source_mismatch" not in body_lines[i]
                    and not any(p in body_lines[i] for p in protected_quote_prefixes[:4])
                ),
                -1,
            )
        if drop_idx < 0:
            break
        body_lines.pop(drop_idx)
        manifest_text = "\n".join(body_lines + tail_lines) + "\n"

    manifest_bytes = write_utf8_text(work_dir / MANIFEST_FILENAME, manifest_text)

    # Save deterministic execution context for Turn 4 validation & merge
    log_blobs = "\n\n".join(
        f"{r.candidate} stdout:\n{r.stdout_preview}\n{r.stderr_preview}"
        for r in runs
        if r.stdout_preview or r.stderr_preview
    )
    corpus_text = "\n\n".join(d.text for d in ws.documents if d.text)
    if ws.task_md_text:
        corpus_text = corpus_text + "\n\n" + ws.task_md_text
    if log_blobs:
        corpus_text = corpus_text + "\n\n" + log_blobs

    ctx = {
        "case_id": ws.case_id,
        "case_state": ws.case_state,
        "has_readable_materials": bool(any(d.text.strip() for d in ws.documents) or ws.task_md_text.strip()),
        "unreadable_pdfs": ws.unreadable_pdfs,
        "contract_keys": sorted({s.name for s in ws.contract_specs}),
        "verified_candidates": [r.candidate for r in runs],
        "reference_specs": [
            {
                "metric": s.metric,
                "reference_value": s.reference_value,
                "atol": s.atol,
                "rtol": s.rtol,
                "rule": s.rule,
                "unit": s.unit,
                "locator": s.locator,
            }
            for s in analysis.reference_specs
        ],
        "chunks": chunk_meta,
        "corpus_text": corpus_text,
        "base_result": base_result,
    }
    write_pretty_json(work_dir / EXEC_CTX_FILENAME, ctx)

    return {
        "manifest_file": f"/app/work/{MANIFEST_FILENAME}",
        "manifest_bytes": manifest_bytes,
        "chunks": chunk_meta,
        "chunk_count": len(chunk_meta),
        "exec_ctx_file": f"/app/work/{EXEC_CTX_FILENAME}",
    }
