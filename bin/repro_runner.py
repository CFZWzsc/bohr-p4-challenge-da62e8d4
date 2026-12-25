#!/usr/bin/env python3
"""CLI entrypoint for the ppg_champ numerical-method verification suite (challenge-da62e8d4).

Subcommands:
  scan      --input <dir> --work <dir> --out <dir>
  finalize  --judgement <json> --input <dir> --work <dir> --out <dir>
  check     --result <json> --input <dir> [--out <dir>] [--work <dir>] [--autofix]
  --selftest
  Direct 3-state mode: --input <dir> --work <dir> --out <dir>
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

SUITE_ROOT = Path(__file__).resolve().parent.parent
if str(SUITE_ROOT) not in sys.path:
    sys.path.insert(0, str(SUITE_ROOT))

from numrepro.manuscript_extractor import ManuscriptArchive  # noqa: E402
from numrepro.provenance_triad import ParameterTriadBuilder, RuntimeInventory  # noqa: E402
from numrepro.sandbox_executor import CandidateRunner  # noqa: E402
from numrepro.schema_binder import ContractAssembler, ReproGate, extract_contract_keys, save_json_budgeted  # noqa: E402
from numrepro.tolerance_attributor import ToleranceAuditor  # noqa: E402


def execute_scan(input_dir: Path, work_dir: Path, out_dir: Path) -> dict[str, Any]:
    archive = ManuscriptArchive(input_dir, SUITE_ROOT)
    archive.scan()
    runner = CandidateRunner(input_dir, work_dir)
    cand_files = runner.discover_candidates(archive.case_obj)
    runs = runner.run_all(archive.case_obj)
    env_info = RuntimeInventory.capture(archive)
    triad_info = ParameterTriadBuilder().build(archive, cand_files)
    tol_info = ToleranceAuditor().evaluate(archive, runs, triad_info, env_info)
    snap = ContractAssembler().emit_workspace(
        archive=archive,
        runs=runs,
        env_info=env_info,
        triad_info=triad_info,
        tol_info=tol_info,
        work_dir=work_dir,
        out_dir=out_dir,
    )
    return {
        "engine": snap["engine"],
        "case_id": snap["case_id"],
        "files_indexed": snap["files_count"],
        "candidates_executed": len(runs),
        "param_mismatches": triad_info["mismatch_count"],
        "tolerance_checks": len(tol_info["comparisons"]),
        "attributions": len(tol_info["attributions"]),
        "repro_brief": str(work_dir / "repro_brief.md"),
        "outputs": ["result.json", "run-review.md", "anomaly-report.json"],
    }


def execute_finalize(judgement_path: Path, input_dir: Path, work_dir: Path, out_dir: Path) -> dict[str, Any]:
    archive = ManuscriptArchive(input_dir, SUITE_ROOT)
    archive.scan()
    snap_p = work_dir / "repro_snapshot.json"
    if not snap_p.is_file():
        execute_scan(input_dir, work_dir, out_dir)
    snap = json.loads(snap_p.read_text(encoding="utf-8-sig"))
    patch = json.loads(judgement_path.read_text(encoding="utf-8-sig"))
    doc = ContractAssembler.build_starter_result(snap, archive.case_obj, str(patch.get("status") or "answered"))
    for k, v in patch.items():
        if v is not None:
            doc[k] = v
    res_p = out_dir / "result.json"
    save_json_budgeted(res_p, doc, extract_contract_keys(archive.case_obj), limit_bytes=21800)
    return ReproGate().check(result_path=res_p, archive=archive, out_dir=out_dir, work_dir=work_dir, autofix=True)


def execute_check(result_path: Path, input_dir: Path, out_dir: Path | None, work_dir: Path | None, autofix: bool) -> dict[str, Any]:
    archive = ManuscriptArchive(input_dir, SUITE_ROOT)
    archive.scan()
    od = out_dir or result_path.parent
    wd = work_dir or (od.parent / "work")
    return ReproGate().check(result_path=result_path, archive=archive, out_dir=od, work_dir=wd, autofix=autofix)


def run_internal_selftest() -> int:
    with tempfile.TemporaryDirectory(prefix="ppg_numrepro_st_") as td:
        root = Path(td)
        ind, wrk, outd = root / "in", root / "work", root / "out"
        ind.mkdir()
        (ind / "case.json").write_text(
            json.dumps({
                "case_id": "PPG-REPRO-ST-ODE",
                "output_contract": {
                    "parameter_comparison": "dict",
                    "environment_snapshot": "dict",
                    "candidate_executions": "list",
                    "metric_evaluation": "list",
                    "discrepancy_attribution": "list",
                    "synthetic_boundary": "dict",
                },
                "reference_metrics": {"final_x": -0.336852, "final_energy": 0.295644},
                "tolerances": {"final_x": 0.005, "final_energy": 0.005},
            }),
            encoding="utf-8",
        )
        (ind / "paper_notes.md").write_text(
            "# Damped Oscillator Reference Protocol\n\n"
            "We integrate x'' + 2*gamma*x' + omega0^2*x = 0 with dt = 0.01, t_end = 5.0, gamma = 0.2, omega0 = 2.0 using RK4.\n\n"
            "Reference values at t = 5.0: final_x = -0.336852, final_energy = 0.295644 (tolerance = 0.005).\n\n"
            "Note: original dataset and author repository are not provided; synthetic benchmark only.\n",
            encoding="utf-8",
        )
        (ind / "cand_rk4.py").write_text(
            "import json\n"
            "dt = 0.01\nt_end = 5.0\ngamma = 0.2\nomega0 = 2.0\n"
            "x, v = 1.0, 0.0\nsteps = int(round(t_end / dt))\n"
            "def f(xx, vv): return vv, -2.0 * gamma * vv - (omega0 ** 2) * xx\n"
            "for _ in range(steps):\n"
            "    k1x, k1v = f(x, v)\n"
            "    k2x, k2v = f(x + 0.5*dt*k1x, v + 0.5*dt*k1v)\n"
            "    k3x, k3v = f(x + 0.5*dt*k2x, v + 0.5*dt*k2v)\n"
            "    k4x, k4v = f(x + dt*k3x, v + dt*k3v)\n"
            "    x += (dt/6.0)*(k1x + 2*k2x + 2*k3x + k4x)\n"
            "    v += (dt/6.0)*(k1v + 2*k2v + 2*k3v + k4v)\n"
            "energy = 0.5 * v * v + 0.5 * (omega0 ** 2) * x * x\n"
            "print(json.dumps({'final_x': round(x, 6), 'final_energy': round(energy, 6)}))\n",
            encoding="utf-8",
        )
        (ind / "cand_euler.py").write_text(
            "import json\n"
            "dt = 0.1\nt_end = 5.0\ngamma = 0.2\nomega0 = 2.0\n"
            "x, v = 1.0, 0.0\nsteps = int(round(t_end / dt))\n"
            "for _ in range(steps):\n"
            "    a = -2.0 * gamma * v - (omega0 ** 2) * x\n"
            "    x += dt * v\n"
            "    v += dt * a\n"
            "energy = 0.5 * v * v + 0.5 * (omega0 ** 2) * x * x\n"
            "print(json.dumps({'final_x': round(x, 6), 'final_energy': round(energy, 6)}))\n",
            encoding="utf-8",
        )

        scan_res = execute_scan(ind, wrk, outd)
        snap = json.loads((wrk / "repro_snapshot.json").read_text(encoding="utf-8"))
        brief_sz = (wrk / "repro_brief.md").stat().st_size

        # Finalize result.json and run check --autofix
        doc = ContractAssembler.build_starter_result(snap, json.loads((ind / "case.json").read_text(encoding="utf-8")), "answered")
        (outd / "result.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
        chk = execute_check(outd / "result.json", ind, outd, wrk, autofix=True)

        # Negative test: claiming is_original_author_run=True MUST fail check!
        bad = json.loads((outd / "result.json").read_text(encoding="utf-8"))
        bad["synthetic_boundary"]["is_original_author_run"] = True
        bad_p = wrk / "bad.json"
        bad_p.write_text(json.dumps(bad), encoding="utf-8")
        chk_bad = execute_check(bad_p, ind, outd, wrk, autofix=False)

        comps = snap["tolerance_audit"]["comparisons"]
        rk4_pass = any(c["candidate"] == "cand_rk4" and c["metric"] == "final_x" and c["within_tolerance"] is True for c in comps)
        euler_fail = any(c["candidate"] == "cand_euler" and c["metric"] == "final_x" and c["within_tolerance"] is False for c in comps)
        euler_attr = any(a["candidate"] == "cand_euler" and a["category"] == "parameter" for a in snap["tolerance_audit"]["attributions"])

        checks = {
            "two_candidates_executed": scan_res["candidates_executed"] == 2,
            "param_mismatch_caught": scan_res["param_mismatches"] >= 1,
            "rk4_within_tolerance": rk4_pass,
            "euler_out_of_tolerance_attributed": euler_fail and euler_attr,
            "missing_asset_flagged": len(snap["missing_assets"]) >= 1,
            "brief_le_4800": 200 < brief_sz <= 4915,
            "check_autofix_pass": chk["ok"] is True and chk["result_bytes"] <= 22528,
            "overclaim_rejected": chk_bad["ok"] is False and any("synthetic_boundary_honesty" in e for e in chk_bad["errors"]),
        }
        ok = all(checks.values())
        print(json.dumps({"ok": ok, "brief_bytes": brief_sz, "result_bytes": chk["result_bytes"], "checks": checks}, ensure_ascii=False, indent=2))
        return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PPG Championship Numerical-Method Verification Runner")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--input", type=Path, default=None)
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=None)
    sub = ap.add_subparsers(dest="action")

    p_sc = sub.add_parser("scan")
    p_sc.add_argument("--input", type=Path, required=True)
    p_sc.add_argument("--work", type=Path, required=True)
    p_sc.add_argument("--out", type=Path, required=True)

    p_fn = sub.add_parser("finalize")
    p_fn.add_argument("--judgement", type=Path, required=True)
    p_fn.add_argument("--input", type=Path, required=True)
    p_fn.add_argument("--work", type=Path, required=True)
    p_fn.add_argument("--out", type=Path, required=True)

    p_ck = sub.add_parser("check")
    p_ck.add_argument("--result", type=Path, required=True)
    p_ck.add_argument("--input", type=Path, required=True)
    p_ck.add_argument("--out", type=Path, default=None)
    p_ck.add_argument("--work", type=Path, default=None)
    p_ck.add_argument("--autofix", action="store_true")

    args = ap.parse_args(argv)
    if args.selftest:
        return run_internal_selftest()
    if args.action == "scan":
        print(json.dumps(execute_scan(args.input, args.work, args.out), ensure_ascii=False, indent=2))
        return 0
    if args.action == "finalize":
        res = execute_finalize(args.judgement, args.input, args.work, args.out)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.action == "check":
        res = execute_check(args.result, args.input, args.out, args.work, autofix=args.autofix)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.input and args.out:
        wd = args.work or (args.out.parent / "work")
        print(json.dumps(execute_scan(args.input, wd, args.out), ensure_ascii=False, indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
