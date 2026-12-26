#!/usr/bin/env python3
"""CLI driver for paper numerical reproduction, execution telemetry, and tolerance auditing."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from repro_audit_kit.contract_finalizer import finalize_outputs, parse_output_contract
from repro_audit_kit.env_and_runner import capture_live_environment, parse_cli_spec, run_candidate_script
from repro_audit_kit.material_scanner import scan_input_corpus
from repro_audit_kit.schema_types import BRIEF_MAX_BYTES, RESULT_JSON_BYTE_CAP, scrub_payload, scrub_sensitive_text
from repro_audit_kit.tolerance_engine import evaluate_metric_tolerance


def _render_compact_brief(workspace: dict[str, Any], exec_records: list[dict[str, Any]]) -> str:
    case_data = workspace.get("case_data") or {}
    ckeys, _ = parse_output_contract(case_data)
    env = workspace.get("environment") or {}
    cands = workspace.get("candidates") or []
    manifest = workspace.get("manifest") or []
    hints = workspace.get("tolerance_hints") or []
    missing = workspace.get("missing_or_unreadable") or []

    installed_pkgs = {k: v for k, v in (env.get("scientific_packages") or {}).items() if v != "not_installed"}
    lines = [
        f"# 复现取证简报（case_id={case_data.get('case_id', 'unknown')}）",
        "",
        f"- 契约键 ({len(ckeys)})：`{', '.join(ckeys)}`",
        f"- 实测环境：Python `{env.get('python_version')}` ({env.get('python_implementation')}) | `{env.get('os_system')}`/{env.get('machine_arch')} | CPU={env.get('cpu_count')} | eps={env.get('float_epsilon')}",
        f"- 已装科学包：`{json.dumps(installed_pkgs, ensure_ascii=False)}`",
        f"- 输入文件 ({len(manifest)} 项，可读 {sum(1 for m in manifest if m.get('readable'))} 项)：",
    ]
    for m in manifest[:14]:
        lines.append(f"  - `{m['rel_path']}` [{m['category']}] {m['size_bytes']}B sha=`{m['sha256'][:12]}`")

    lines.append("")
    lines.append(f"## 候选脚本 ({len(cands)})")
    for c in cands:
        lines.append(f"- `{c['method_id']}` (`{c['rel_path']}`, sha=`{c['sha256'][:12]}`) flags={c['cli_flags']} defaults={c['default_params']}")

    if exec_records:
        lines.append("")
        lines.append(f"## 实跑遥测 ({len(exec_records)} 次)")
        for r in exec_records:
            lines.append(
                f"- `{r['method_id']}`: rc={r['exit_code']} ({r['run_status']}, {r['elapsed_sec']}s) log=`{r['stdout_log']}` metrics={json.dumps(r['parsed_metrics'], ensure_ascii=False)}"
            )

    if hints:
        lines.append("")
        lines.append("## 容差线索")
        for h in hints[:6]:
            lines.append(f"- `{h['source_id']}`: {h['snippet'][:110]}")

    if missing:
        lines.append("")
        lines.append("## 缺失或不可读")
        for item in missing[:6]:
            lines.append(f"- `{item.get('kind')}` ({item.get('item')}): {item.get('detail')}")

    text = scrub_sensitive_text("\n".join(lines) + "\n")
    encoded = text.encode("utf-8")
    if len(encoded) > BRIEF_MAX_BYTES:
        text = encoded[: BRIEF_MAX_BYTES - 48].decode("utf-8", errors="ignore") + "\n...(brief truncated)\n"
    return text


def _execute_specs(
    *,
    input_dir: Path,
    work_dir: Path,
    out_dir: Path | None,
    workspace: dict[str, Any],
    run_specs: list[str],
    timeout_sec: int,
    seed: str,
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    if run_specs:
        for spec in run_specs:
            label, script_rel, extra = parse_cli_spec(spec)
            rec = run_candidate_script(
                method_id=label,
                script_path=input_dir / script_rel,
                script_relpath=script_rel,
                extra_args=extra,
                work_dir=work_dir,
                out_dir=out_dir,
                timeout_sec=timeout_sec,
                seed=seed,
            )
            records.append(rec.to_dict())
    else:
        for cand in workspace.get("candidates") or []:
            rel = str(cand["rel_path"])
            rec = run_candidate_script(
                method_id=str(cand["method_id"]),
                script_path=input_dir / rel,
                script_relpath=rel,
                extra_args=[],
                work_dir=work_dir,
                out_dir=out_dir,
                timeout_sec=timeout_sec,
                seed=seed,
            )
            records.append(rec.to_dict())
    return records


def _write_numbered_anchors(work_dir: Path, corpus: dict[str, Any], exec_records: list[dict[str, Any]]) -> None:
    lines = ["# 逐行行号与逐字引用索引（直接复制 source_id / L行号 / 原文）", ""]
    raw_texts = corpus.get("raw_texts") or {}
    # Place paper/config/tolerance/task docs FIRST, then run logs, then concise code excerpts (total <= 7200 chars)
    doc_keys = sorted(k for k in raw_texts.keys() if k != "case.json" and not k.endswith(".py"))
    code_keys = sorted(k for k in raw_texts.keys() if k.endswith(".py"))

    for sid in doc_keys:
        txt = str(raw_texts.get(sid) or "")
        lines.append(f"## {sid}")
        for idx, raw_ln in enumerate(txt.splitlines()[:55], start=1):
            if raw_ln.strip():
                lines.append(f"L{idx}: {raw_ln[:180]}")
        lines.append("")

    for rec in exec_records:
        log_sid = str(rec.get("stdout_log") or f"logs/{rec.get('method_id')}.stdout.txt")
        preview = str(rec.get("stdout_preview") or "")
        if preview.strip():
            lines.append(f"## {log_sid}")
            for idx, raw_ln in enumerate(preview.splitlines()[:25], start=1):
                if raw_ln.strip():
                    lines.append(f"L{idx}: {raw_ln[:180]}")
            lines.append("")

    for sid in code_keys:
        txt = str(raw_texts.get(sid) or "")
        lines.append(f"## {sid}")
        for idx, raw_ln in enumerate(txt.splitlines()[:45], start=1):
            s = raw_ln.strip()
            if s and any(tok in s for tok in ("def ", "add_argument", "default", "return ", "temp =", "dt", "kappa", "beta", '"""')):
                lines.append(f"L{idx}: {raw_ln[:160]}")
        lines.append("")

    anchors_txt = scrub_sensitive_text("\n".join(lines) + "\n")
    (work_dir / "paragraph_anchors.md").write_text(anchors_txt[:7200], encoding="utf-8", newline="\n")


def _write_judgement_template(work_dir: Path, case_id: str, ckeys: list[str]) -> None:
    tmpl = {
        "case_id": case_id,
        "parameter_alignment": [
            {
                "parameter": "参数名",
                "paper_claimed": "论文值或 not_reported",
                "repo_default": "仓库默认值或 not_reported",
                "actual_executed": "实际执行值",
                "alignment_status": "aligned|param_source_mismatch|paper_not_reported|repo_default_overridden_to_paper",
                "impact_note": "影响说明",
                "evidence": [{"source_id": "相对文件名", "locator": "L行号", "quote": "连续逐字片段"}],
            }
        ],
        "metric_checks": [
            {
                "method_id": "候选方法标识",
                "metric": "指标名",
                "reference_value": 0.0,
                "observed_value": 0.0,
                "atol": 0.005,
                "rtol": 0.005,
                "comparison_rule": "combined",
            }
        ],
        "deviation_attributions": [
            {
                "method_id": "超差方法标识",
                "metric": "超差指标名",
                "category": "parameter_mismatch|environment_difference|data_or_split_difference|implementation_difference|paper_underspecified|insufficient_attribution_basis",
                "rationale": "归因依据或缺少判断依据",
                "ruled_out": ["已排除类别"],
                "evidence": [{"source_id": "文件名或logs/xxx.stdout.txt", "locator": "L行号", "quote": "逐字片段"}],
            }
        ],
        "claims": [{"text": "核心结论", "kind": "reported", "evidence": [{"source_id": "", "locator": "", "quote": ""}]}],
        "answers": [{"question": "任务问题", "answer": "结构化回答", "evidence": [{"source_id": "", "locator": "", "quote": ""}]}],
        "evidence": [{"source_id": "", "locator": "", "quote": ""}],
        "uncertainties": [{"kind": "missing_raw_data", "item": "缺失对象", "detail": "客观说明", "resolution": "处置方式"}],
        "scope_boundary": "合成对照试验边界声明（非原作者代码、非物理实验、非全量PMLB复现）",
        "reproducibility_grade": "partially_reproducible",
        "contract_fields": {k: "" for k in ckeys if k not in {"case_id", "status", "parameter_alignment", "environment_snapshot", "method_runs", "metric_comparison", "deviation_attribution", "evidence", "uncertainties", "scope_boundary", "summary"}},
        "summary": "简明核验总结",
    }
    (work_dir / "audit_judgement.template.json").write_text(
        json.dumps(tmpl, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def cmd_prepare(args: argparse.Namespace) -> int:
    """Stage 1: inventory /input, snapshot live env, optionally run candidates (NEVER pre-write result.json)."""
    work_dir: Path = args.work
    work_dir.mkdir(parents=True, exist_ok=True)
    corpus = scan_input_corpus(args.input)
    corpus["environment"] = capture_live_environment()

    ws_path = work_dir / "workspace_index.json"
    ws_path.write_text(json.dumps(scrub_payload(corpus), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    exec_records: list[dict[str, Any]] = []
    if args.run_candidates:
        exec_records = _execute_specs(
            input_dir=args.input,
            work_dir=work_dir,
            out_dir=args.out,
            workspace=corpus,
            run_specs=[],
            timeout_sec=args.timeout,
            seed=args.seed,
        )
        (work_dir / "exec_records.json").write_text(
            json.dumps(scrub_payload(exec_records), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    brief_md = _render_compact_brief(corpus, exec_records)
    (work_dir / "repro_brief.md").write_text(brief_md, encoding="utf-8", newline="\n")
    _write_numbered_anchors(work_dir, corpus, exec_records)

    ckeys, _ = parse_output_contract(corpus.get("case_data") or {})
    _write_judgement_template(work_dir, str((corpus.get("case_data") or {}).get("case_id", "")), ckeys)
    summary = {
        "stage": "prepare",
        "ok": True,
        "case_id": (corpus.get("case_data") or {}).get("case_id", ""),
        "contract_keys": ckeys,
        "files_total": len(corpus.get("manifest") or []),
        "files_readable": sum(1 for m in (corpus.get("manifest") or []) if m.get("readable")),
        "candidates": [c["rel_path"] for c in (corpus.get("candidates") or [])],
        "runs_completed": [
            {
                "method_id": r["method_id"],
                "exit_code": r["exit_code"],
                "run_status": r["run_status"],
                "parsed_metrics": r["parsed_metrics"],
                "stdout_log": r["stdout_log"],
            }
            for r in exec_records
        ],
        "brief_file": "/app/work/repro_brief.md",
        "anchors_file": "/app/work/paragraph_anchors.md",
        "template_file": "/app/work/audit_judgement.template.json",
        "exec_records_file": "/app/work/exec_records.json",
        "result_json_prewritten": False,
    }
    print(json.dumps(scrub_payload(summary), ensure_ascii=False))
    return 0


def cmd_exec(args: argparse.Namespace) -> int:
    """Stage 2A: run discovered or custom-arg candidate scripts and save/append telemetry."""
    work_dir: Path = args.work
    work_dir.mkdir(parents=True, exist_ok=True)
    if args.out is not None:
        args.out.mkdir(parents=True, exist_ok=True)

    ws_path = work_dir / "workspace_index.json"
    workspace = json.loads(ws_path.read_text(encoding="utf-8")) if ws_path.is_file() else scan_input_corpus(args.input)
    workspace.setdefault("environment", capture_live_environment())

    new_records = _execute_specs(
        input_dir=args.input,
        work_dir=work_dir,
        out_dir=args.out,
        workspace=workspace,
        run_specs=list(args.run_spec or []),
        timeout_sec=args.timeout,
        seed=args.seed,
    )

    exec_path = work_dir / "exec_records.json"
    existing: list[dict[str, Any]] = []
    if args.append and exec_path.is_file():
        loaded = json.loads(exec_path.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            existing = loaded
    merged = existing + new_records
    exec_path.write_text(json.dumps(scrub_payload(merged), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _write_numbered_anchors(work_dir, workspace, merged)

    summary = {
        "stage": "exec",
        "ok": True,
        "runs_total": len(merged),
        "new_runs": [
            {
                "method_id": r["method_id"],
                "exit_code": r["exit_code"],
                "run_status": r["run_status"],
                "elapsed_sec": r["elapsed_sec"],
                "parsed_metrics": r["parsed_metrics"],
                "stdout_log": r["stdout_log"],
                "error_summary": r["error_summary"],
            }
            for r in new_records
        ],
    }
    print(json.dumps(scrub_payload(summary), ensure_ascii=False))
    return 0


def cmd_evaluate(args: argparse.Namespace) -> int:
    """Deterministic tolerance calculator from JSON metric check specs."""
    if not args.checks.is_file():
        print(json.dumps({"stage": "evaluate", "ok": False, "error": "checks file missing"}))
        return 0
    raw = json.loads(args.checks.read_text(encoding="utf-8-sig"))
    items = raw if isinstance(raw, list) else (raw.get("metric_checks") if isinstance(raw, dict) else [])
    verdicts = [
        evaluate_metric_tolerance(
            method_id=str(it.get("method_id") or "candidate"),
            metric=str(it.get("metric") or "metric"),
            reference_value=it.get("reference_value"),
            observed_value=it.get("observed_value"),
            atol=it.get("atol"),
            rtol=it.get("rtol"),
            comparison_rule=str(it.get("comparison_rule") or "combined"),
        ).to_dict()
        for it in items
        if isinstance(it, dict)
    ]
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(json.dumps(scrub_payload(verdicts), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(scrub_payload({"stage": "evaluate", "ok": True, "verdicts": verdicts}), ensure_ascii=False))
    return 0


def cmd_finalize(args: argparse.Namespace) -> int:
    """Stage 3: verify verbatim quotes, compute tolerances, and write <=22KB result.json."""
    work_dir: Path = args.work
    out_dir: Path = args.out
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    ws_path = work_dir / "workspace_index.json"
    workspace = json.loads(ws_path.read_text(encoding="utf-8")) if ws_path.is_file() else scan_input_corpus(args.input)
    workspace.setdefault("environment", capture_live_environment())

    exec_path = work_dir / "exec_records.json"
    exec_records = json.loads(exec_path.read_text(encoding="utf-8")) if exec_path.is_file() else []
    if not isinstance(exec_records, list):
        exec_records = []

    judgement_path = args.judgement if args.judgement else (work_dir / "audit_judgement.json")
    judgement: dict[str, Any] | None = None
    if judgement_path.is_file():
        try:
            loaded_j = json.loads(judgement_path.read_text(encoding="utf-8-sig"))
            if isinstance(loaded_j, dict):
                judgement = loaded_j
        except Exception:
            judgement = None

    report = finalize_outputs(
        workspace=workspace,
        exec_records=exec_records,
        judgement=judgement,
        out_dir=out_dir,
        autofix=bool(args.autofix),
    )
    print(json.dumps(scrub_payload({"stage": "finalize", **report}), ensure_ascii=False))
    return 0


def cmd_selftest(_args: argparse.Namespace) -> int:
    """Offline self-test on bundled synthetic ODE benchmark."""
    sample_dir = Path(__file__).resolve().parents[1] / "samples" / "thermal_pulse_bench"
    if not sample_dir.is_dir():
        print(json.dumps({"selftest": False, "error": "sample_dir missing"}))
        return 1

    with tempfile.TemporaryDirectory(prefix="repro_audit_self_") as td:
        td_p = Path(td)
        work, out = td_p / "work", td_p / "output"
        corpus = scan_input_corpus(sample_dir)
        corpus["environment"] = capture_live_environment()
        records = _execute_specs(
            input_dir=sample_dir,
            work_dir=work,
            out_dir=out,
            workspace=corpus,
            run_specs=[],
            timeout_sec=30,
            seed="42",
        )
        by_id = {r["method_id"]: r for r in records}
        judgement = {
            "case_id": corpus["case_data"]["case_id"],
            "parameter_alignment": [
                {"parameter": "dt", "paper_claimed": 0.05, "repo_default": 0.25, "actual_executed": 0.05},
                {"parameter": "kappa", "paper_claimed": 0.35, "repo_default": 0.35, "actual_executed": 0.35},
            ],
            "metric_checks": [
                {"method_id": "method_rk4", "metric": "T_final", "reference_value": 0.651968, "observed_value": by_id["method_rk4"]["parsed_metrics"].get("T_final"), "atol": 0.005, "rtol": 0.005},
                {"method_id": "method_euler", "metric": "T_final", "reference_value": 0.651968, "observed_value": by_id["method_euler"]["parsed_metrics"].get("T_final"), "atol": 0.005, "rtol": 0.005},
            ],
            "deviation_attributions": [
                {
                    "method_id": "method_euler",
                    "metric": "T_final",
                    "category": "parameter_mismatch",
                    "rationale": "采用仓库默认步长 0.25 与一阶显式欧拉格式。",
                    "evidence": [{"source_id": "repo_config.json", "locator": "L8", "quote": '"dt_default": 0.25'}],
                }
            ],
            "summary": "离线自检完成：RK4 落入容差内，显式欧拉超差且已归因。",
        }
        rep = finalize_outputs(workspace=corpus, exec_records=records, judgement=judgement, out_dir=out, autofix=True)
        res_size = (out / "result.json").stat().st_size
        passed = rep["ok"] and rep["status"] == "answered" and res_size <= RESULT_JSON_BYTE_CAP
        print(json.dumps({"selftest": passed, "status": rep["status"], "result_bytes": res_size, "runs": len(records)}, ensure_ascii=False))
        return 0 if passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Paper numerical reproduction & tolerance audit driver")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Inventory /input, snapshot live env, optionally run candidates")
    p_prep.add_argument("--input", type=Path, required=True)
    p_prep.add_argument("--work", type=Path, required=True)
    p_prep.add_argument("--out", type=Path, default=None)
    p_prep.add_argument("--run-candidates", action="store_true")
    p_prep.add_argument("--timeout", type=int, default=60)
    p_prep.add_argument("--seed", default="42")

    p_exec = sub.add_parser("exec", help="Execute candidate numerical scripts and save telemetry")
    p_exec.add_argument("--input", type=Path, required=True)
    p_exec.add_argument("--work", type=Path, required=True)
    p_exec.add_argument("--out", type=Path, default=None)
    p_exec.add_argument("--run-spec", action="append", default=[])
    p_exec.add_argument("--append", action="store_true")
    p_exec.add_argument("--timeout", type=int, default=60)
    p_exec.add_argument("--seed", default="42")

    p_eval = sub.add_parser("evaluate", help="Deterministic tolerance calculator")
    p_eval.add_argument("--checks", type=Path, required=True)
    p_eval.add_argument("--out-json", type=Path, default=None)

    p_fin = sub.add_parser("finalize", help="Verify quotes, autofix contract, emit <=22KB result.json")
    p_fin.add_argument("--input", type=Path, required=True)
    p_fin.add_argument("--work", type=Path, required=True)
    p_fin.add_argument("--out", type=Path, required=True)
    p_fin.add_argument("--judgement", type=Path, default=None)
    p_fin.add_argument("--autofix", action="store_true", default=True)

    sub.add_parser("selftest", help="Offline self-test")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    match args.command:
        case "prepare":
            return cmd_prepare(args)
        case "exec":
            return cmd_exec(args)
        case "evaluate":
            return cmd_evaluate(args)
        case "finalize":
            return cmd_finalize(args)
        case "selftest":
            return cmd_selftest(args)
        case _:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
