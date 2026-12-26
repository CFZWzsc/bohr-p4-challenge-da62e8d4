#!/usr/bin/env python3
"""Safe three-state offline runner and smoke adapter for repro_audit_kit."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

PKG_ROOT = Path(__file__).resolve().parents[1]
if str(PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(PKG_ROOT))

from repro_audit_kit.contract_finalizer import finalize_outputs
from repro_audit_kit.driver import cmd_selftest
from repro_audit_kit.env_and_runner import capture_live_environment, run_candidate_script
from repro_audit_kit.material_scanner import scan_input_corpus
from repro_audit_kit.schema_types import scrub_payload


def _run_from_case_file(case_path: Path, output_path: Path) -> int:
    out_dir = output_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir.parent / "work"
    work_dir.mkdir(parents=True, exist_ok=True)

    if not case_path.is_file():
        workspace: dict[str, Any] = {
            "input_exists": False,
            "case_data": {},
            "task_text": "",
            "manifest": [],
            "paragraphs": [],
            "candidates": [],
            "parsed_configs": {},
            "tolerance_hints": [],
            "missing_or_unreadable": [
                {
                    "kind": "missing_case_file",
                    "item": "case.json",
                    "detail": "Specified case.json path does not exist.",
                    "resolution": "Returned input_error status safely without fabricating data.",
                }
            ],
            "raw_texts": {},
            "environment": capture_live_environment(),
        }
        rep = finalize_outputs(
            workspace=workspace,
            exec_records=[],
            judgement=None,
            out_dir=out_dir,
            result_path=output_path,
            autofix=True,
        )
        print(json.dumps(scrub_payload(rep), ensure_ascii=False))
        return 0

    input_dir = case_path.parent
    workspace = scan_input_corpus(input_dir)
    workspace["environment"] = capture_live_environment()

    # Check if case.json was empty '{}' with no sibling materials
    readable_non_case = [m for m in workspace.get("manifest", []) if m.get("readable") and m.get("rel_path") != "case.json"]
    if not workspace.get("case_data") and not readable_non_case:
        workspace["missing_or_unreadable"].append(
            {
                "kind": "empty_case_payload",
                "item": "case.json",
                "detail": "case.json contains an empty object and no readable sibling materials.",
                "resolution": "Returned insufficient_evidence status honestly.",
            }
        )
        rep = finalize_outputs(
            workspace=workspace,
            exec_records=[],
            judgement={"status": "insufficient_evidence", "status_reason": "输入案例为空且缺少可读材料。"},
            out_dir=out_dir,
            result_path=output_path,
            autofix=True,
        )
        print(json.dumps(scrub_payload(rep), ensure_ascii=False))
        return 0

    exec_records = [
        run_candidate_script(
            method_id=str(cand["method_id"]),
            script_path=input_dir / str(cand["rel_path"]),
            script_relpath=str(cand["rel_path"]),
            extra_args=[],
            work_dir=work_dir,
            out_dir=out_dir,
        ).to_dict()
        for cand in workspace.get("candidates", [])
    ]

    rep = finalize_outputs(
        workspace=workspace,
        exec_records=exec_records,
        judgement=None,
        out_dir=out_dir,
        result_path=output_path,
        autofix=True,
    )
    print(json.dumps(scrub_payload(rep), ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Safe non-blocking runner for paper numerical reproduction audit")
    ap.add_argument("--case", type=Path, default=None, help="Path to input case.json")
    ap.add_argument("--output", type=Path, default=None, help="Path to target result.json")
    ap.add_argument("--selftest", action="store_true", help="Run bundled offline self-test")
    args = ap.parse_args(argv)

    if args.selftest:
        return cmd_selftest(args)
    if args.case is not None and args.output is not None:
        return _run_from_case_file(args.case, args.output)
    print(json.dumps({"ok": True, "hint": "Pass --case <case.json> --output <result.json> or --selftest"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
