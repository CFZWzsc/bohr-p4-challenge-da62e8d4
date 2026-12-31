#!/usr/bin/env python3
"""Wave-4.5 Turn-1-Complete OpenClaw-Agnostic CLI entrypoint for repro-triad-auditor (run -> finalize)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, NamedTuple

sys.dont_write_bytecode = True

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
if str(_SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPT_DIR))

from verifylab.deliver import (  # noqa: E402
    run_finalize,
    run_selftest,
    run_turn1_complete,
)
from verifylab.records import AuditStatus, write_minified_json  # noqa: E402


class FlagSpec(NamedTuple):
    names: tuple[str, ...]
    dest: str
    default: Any
    kind: str
    help_text: str


CLI_FLAGS: tuple[FlagSpec, ...] = (
    FlagSpec(("--input",), "input_dir", None, "str", "Input directory containing case.json or input.json"),
    FlagSpec(("--case",), "case_file", None, "str", "Direct path to case.json or input.json"),
    FlagSpec(("--work",), "work_dir", None, "str", "Working directory for vl4_* manifest, chunks, logs, sandbox, and enrichment files"),
    FlagSpec(("--out", "--output"), "out_target", None, "str", "Output directory or explicit result.json path"),
    FlagSpec(("--enrichment-json",), "enrichment_json", None, "str", "Optional explicit path to vl4_enrichment.json"),
    FlagSpec(("--audit-json",), "audit_json", None, "str", "Optional legacy path to vl4_tolerance_audit.json"),
    FlagSpec(("--report-md",), "report_md", None, "str", "Optional legacy path to vl4_repro_report.md"),
    FlagSpec(("--exec-spec",), "exec_specs", None, "append", "Optional counterfactual override 'label::script.py --arg val'"),
    FlagSpec(("--autofix",), "autofix", False, "bool", "Enable autofix compaction and status hygiene during finalize"),
    FlagSpec(("--selftest",), "selftest", False, "bool", "Run offline Wave-4.5 Turn-1-complete self-test suite"),
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Repro-Triad-Auditor Wave-4.5 Turn-1-Complete CLI")
    parser.add_argument(
        "mode",
        nargs="?",
        default="run",
        choices=("run", "extract", "counterfactual", "finalize", "verify"),
        help="Execution mode: run (alias: extract), counterfactual, finalize, verify",
    )
    for spec in CLI_FLAGS:
        match spec.kind:
            case "bool":
                parser.add_argument(*spec.names, dest=spec.dest, action="store_true", default=spec.default, help=spec.help_text)
            case "append":
                parser.add_argument(*spec.names, dest=spec.dest, action="append", default=[], help=spec.help_text)
            case _:
                parser.add_argument(*spec.names, dest=spec.dest, default=spec.default, help=spec.help_text)
    return parser


def _resolve_io_targets(ns: argparse.Namespace) -> tuple[Path | None, Path | None, Path, Path, Path]:
    case_path = Path(ns.case_file).resolve() if ns.case_file else None
    input_dir = Path(ns.input_dir).resolve() if ns.input_dir else (None if case_path else Path("/input"))

    raw_out = ns.out_target or "/app/output"
    out_candidate = Path(raw_out).resolve()
    if out_candidate.suffix.lower() == ".json":
        result_path = out_candidate
        out_dir = out_candidate.parent
    else:
        out_dir = out_candidate
        result_path = out_dir / "result.json"

    if ns.work_dir:
        work_dir = Path(ns.work_dir)
    elif out_candidate.suffix.lower() == ".json":
        work_dir = out_dir.parent / "work"
    else:
        work_dir = Path("/app/work")

    return input_dir, case_path, work_dir, out_dir, result_path


def _emit_fallback_error(result_path: Path, exc: BaseException) -> None:
    payload = {
        "case_id": "",
        "status": AuditStatus.INPUT_ERROR.value,
        "status_reason": f"unexpected_cli_error: {type(exc).__name__}",
        "summary": "CLI encountered an unexpected error and emitted a safe contract envelope.",
        "result": {"kind": "error_envelope", "error": type(exc).__name__},
        "claims": [],
        "evidence": [],
        "uncertainty": [{
            "kind": "cli_exception",
            "item": "/skills/weekly-skill/scripts/run_skill.py",
            "detail": f"{type(exc).__name__}: {exc}",
            "resolution": "Inspect input files and re-run /skills/weekly-skill/scripts/run_skill.py run.",
        }],
        "uncertainties": [],
        "change_log": [{"step": "fallback", "detail": type(exc).__name__}],
        "synthetic_boundary": {
            "is_synthetic_verification": True,
            "is_original_author_run": False,
            "is_physical_experiment": False,
            "is_full_pmlb_reproduction": False,
            "missing_original_assets_preserved": True,
        },
    }
    try:
        write_minified_json(result_path, payload)
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    fallback_result = Path("/app/output/result.json")
    try:
        ns = _build_parser().parse_args(argv)
        if ns.selftest:
            report = run_selftest(_PKG_ROOT)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report.get("ok") else 1

        input_dir, case_path, work_dir, out_dir, result_path = _resolve_io_targets(ns)
        fallback_result = result_path
        enrichment_json_path = Path(ns.enrichment_json) if ns.enrichment_json else None
        audit_json_path = Path(ns.audit_json) if ns.audit_json else None
        report_md_path = Path(ns.report_md) if ns.report_md else None

        match ns.mode:
            case "finalize" | "verify":
                summary = run_finalize(
                    input_dir=input_dir,
                    case_file=case_path,
                    work_dir=work_dir,
                    out_dir=out_dir,
                    result_path=result_path,
                    enrichment_json_path=enrichment_json_path,
                    audit_json_path=audit_json_path,
                    report_md_path=report_md_path,
                    autofix=True,
                )
            case "run" | "extract" | "counterfactual" | _:
                summary = run_turn1_complete(
                    input_dir=input_dir,
                    case_file=case_path,
                    work_dir=work_dir,
                    out_dir=out_dir,
                    result_path=result_path,
                    extra_specs=list(ns.exec_specs or []),
                )
        print(json.dumps(summary, ensure_ascii=False))
        return 0
    except Exception as exc:
        _emit_fallback_error(fallback_result, exc)
        print(json.dumps({"ok": False, "status": "input_error", "error": type(exc).__name__}, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as _exc:
        print(json.dumps({"ok": False, "status": "input_error", "error": type(_exc).__name__}, ensure_ascii=False))
        raise SystemExit(0)
