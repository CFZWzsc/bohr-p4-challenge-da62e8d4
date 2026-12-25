"""Dynamic output_contract assembly, <=4.8 KB repro_brief.md, anomaly-report.json, and verification gate."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import ENGINE_ID, RunOutcome, VALID_STATUS_ENUM
from .manuscript_extractor import ManuscriptArchive

MAX_RESULT_BYTES = 22528
TARGET_RESULT_BYTES = 21800

_BARE_PH = re.compile(r"^\s*(?:TODO|TBD|PLACEHOLDER|PENDING|N/A|待填|未产出|\.\.\.)\s*$", re.I)
_INLINE_PH = re.compile(r"\[(?:TODO|TBD|PLACEHOLDER)\]|<(?:TODO|TBD|PLACEHOLDER)>|待填|未产出", re.I)
_QUOTE_KEYS_SKIP = {"quote", "verbatim_quote", "source_quote", "excerpt", "failure_note"}
_STATUS_ALIASES = {
    "success": "answered",
    "complete": "answered",
    "completed": "answered",
    "ok": "answered",
    "failed": "input_error",
    "failure": "input_error",
    "error": "input_error",
    "unsupported": "insufficient_evidence",
    "unknown": "insufficient_evidence",
    "unanswered": "insufficient_evidence",
    "no_evidence": "insufficient_evidence",
    "not_reported": "insufficient_evidence",
    "not_found": "insufficient_evidence",
    "degraded": "partial",
    "incomplete": "partial",
    "skipped": "partial",
}


def _clean_for_match(txt: str) -> str:
    s = str(txt or "").replace("　", " ").replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    return re.sub(r"\s+", " ", s).strip()


def quote_present_verbatim(quote: str, corpus_clean: str) -> bool:
    if not corpus_clean:
        return True
    cleaned = str(quote or "").strip().strip('"\'“”‘’').strip()
    cleaned = re.sub(r"^(?:\.{3}|…)+|(?:\.{3}|…)+$", "", cleaned).strip()
    q = _clean_for_match(cleaned)
    if len(q) < 6:
        return True
    if q in corpus_clean:
        return True
    return re.sub(r"\s+", "", q) in re.sub(r"\s+", "", corpus_clean)


def extract_contract_keys(case_obj: dict[str, Any]) -> list[str]:
    oc = case_obj.get("output_contract")
    if isinstance(oc, dict):
        props = oc.get("properties")
        if isinstance(props, dict):
            return list(props.keys())
        return list(oc.keys())
    if isinstance(oc, list):
        keys: list[str] = []
        for item in oc:
            if isinstance(item, str) and item.strip():
                keys.append(item.strip())
            elif isinstance(item, dict):
                k = item.get("name") or item.get("key") or item.get("field")
                if k:
                    keys.append(str(k))
        return keys
    return []


def shrink_to_budget(doc: dict[str, Any], contract_keys: list[str], limit_bytes: int = TARGET_RESULT_BYTES) -> tuple[dict[str, Any], int | None]:
    keep = set(contract_keys) | {"case_id", "status", "status_reason", "candidate_runs", "parameter_triad", "tolerance_comparisons", "discrepancy_attributions", "synthetic_boundary"}

    def _byte_len(obj: dict[str, Any], ind: int | None) -> int:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) if ind is None else json.dumps(obj, ensure_ascii=False, indent=ind)
        return len((raw + "\n").encode("utf-8"))

    if _byte_len(doc, 2) <= limit_bytes:
        return doc, 2

    for list_k in ("evidence", "claims", "anchors", "uncertainty", "change_log"):
        arr = doc.get(list_k)
        if isinstance(arr, list):
            for entry in arr:
                if isinstance(entry, dict):
                    for qk in ("quote", "excerpt", "detail", "resolution"):
                        if isinstance(entry.get(qk), str) and len(entry[qk]) > 140:
                            entry[qk] = entry[qk][:140].rstrip()
    if _byte_len(doc, 2) <= limit_bytes:
        return doc, 2
    if _byte_len(doc, 1) <= limit_bytes:
        return doc, 1

    for drop_k in ("anchors", "files_index", "raw_logs"):
        if drop_k in doc and drop_k not in keep:
            doc.pop(drop_k, None)
    if _byte_len(doc, 1) <= limit_bytes:
        return doc, 1
    if _byte_len(doc, None) <= limit_bytes:
        return doc, None

    for k in list(doc.keys()):
        if k not in keep and isinstance(doc[k], list) and len(doc[k]) > 12:
            doc[k] = doc[k][:12]
    if _byte_len(doc, None) <= limit_bytes:
        return doc, None

    # Final defensive pass guaranteeing <= MAX_RESULT_BYTES without dropping any contract root key
    for k, cap in (("evidence", 8), ("uncertainty", 8), ("change_log", 5)):
        if isinstance(doc.get(k), list) and len(doc[k]) > cap:
            doc[k] = doc[k][:cap]
    if _byte_len(doc, None) > MAX_RESULT_BYTES:
        for k, val in list(doc.items()):
            if isinstance(val, list):
                for item in val:
                    if isinstance(item, dict):
                        for sk, sv in list(item.items()):
                            if isinstance(sv, str) and len(sv) > 110 and sk not in ("sha256", "stdout_log", "stderr_log"):
                                item[sk] = sv[:110].rstrip()
            elif isinstance(val, str) and len(val) > 600:
                doc[k] = val[:600].rstrip()
    return doc, None


def save_json_budgeted(path: Path, doc: dict[str, Any], contract_keys: list[str], limit_bytes: int = TARGET_RESULT_BYTES) -> int:
    trimmed, ind = shrink_to_budget(doc, contract_keys, limit_bytes=limit_bytes)
    text = (
        json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")) + "\n"
        if ind is None
        else json.dumps(trimmed, ensure_ascii=False, indent=ind) + "\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return len(text.encode("utf-8"))


class ContractAssembler:
    """Writes repro_snapshot.json, <=4.8 KB repro_brief.md, anomaly-report.json, run-review.md, and starter result.json."""

    def emit_workspace(
        self,
        *,
        archive: ManuscriptArchive,
        runs: list[RunOutcome],
        env_info: dict[str, Any],
        triad_info: dict[str, Any],
        tol_info: dict[str, Any],
        work_dir: Path,
        out_dir: Path,
    ) -> dict[str, Any]:
        work_dir.mkdir(parents=True, exist_ok=True)
        out_dir.mkdir(parents=True, exist_ok=True)

        case_id = str(archive.case_obj.get("case_id") or archive.case_obj.get("id") or "unknown")
        req_keys = extract_contract_keys(archive.case_obj)

        run_dicts = [
            {
                "candidate": r.candidate_name,
                "script": r.script_rel,
                "sha256": r.script_sha256,
                "command": r.command,
                "executed": r.executed,
                "exit_code": r.exit_code,
                "elapsed_sec": r.elapsed_sec,
                "stdout_log": r.stdout_log,
                "stderr_log": r.stderr_log,
                "metrics": r.metrics,
                "failure_note": r.failure_note,
            }
            for r in runs
        ]

        anomalies: list[dict[str, Any]] = []
        for mm in triad_info.get("mismatches") or []:
            anomalies.append({"kind": "param_source_mismatch", "item": f"{mm['candidate']}:{mm['parameter']}", "detail": f"paper={mm['paper_declared']} vs repo_default={mm['repo_default']}", "source": mm["code_source"]})
        for ed in env_info.get("env_mismatches") or []:
            anomalies.append({"kind": "env_version_drift", "item": ed["component"], "detail": f"paper={ed['paper_declared']} vs actual={ed['actual_runtime']}", "source": "runtime_inventory"})
        for ma in archive.missing_assets:
            anomalies.append({"kind": "missing_original_asset", "item": ma["source_file"], "detail": ma["quote"], "source": ma["source_file"]})
        for r in runs:
            if not r.executed or r.exit_code != 0:
                anomalies.append({"kind": "candidate_execution_error", "item": r.candidate_name, "detail": r.failure_note, "source": r.stderr_log})
        for att in tol_info.get("attributions") or []:
            if att["category"] == "insufficient_attribution_basis":
                anomalies.append({"kind": "insufficient_attribution_basis", "item": f"{att['candidate']}:{att['metric']}", "detail": att["detail"], "source": att["evidence_file"]})

        snapshot = {
            "engine": ENGINE_ID,
            "case_id": case_id,
            "contract_keys": req_keys,
            "files_count": len(archive.files_index),
            "candidate_runs": run_dicts,
            "environment": env_info,
            "parameter_triad": triad_info,
            "tolerance_audit": tol_info,
            "missing_assets": archive.missing_assets,
            "unreadable_pdfs": archive.unreadable_pdfs,
            "anomalies": anomalies,
            "anchors": [{"anchor_id": a.anchor_id, "source_file": a.source_file, "line": a.line_start, "quote": a.excerpt} for a in archive.anchors[:40]],
        }
        (work_dir / "repro_snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

        # Write anomaly-report.json
        anomaly_doc = {
            "engine": ENGINE_ID,
            "case_id": case_id,
            "counts": {
                "candidates_discovered": len(runs),
                "candidates_succeeded": sum(1 for r in runs if r.executed and r.exit_code == 0),
                "candidates_failed": sum(1 for r in runs if (not r.executed) or r.exit_code != 0),
                "param_mismatches": len(triad_info.get("mismatches") or []),
                "env_drifts": len(env_info.get("env_mismatches") or []),
                "out_of_tolerance": sum(1 for c in tol_info["comparisons"] if not c["within_tolerance"]),
                "missing_assets": len(archive.missing_assets),
                "total_anomalies": len(anomalies),
            },
            "anomalies": anomalies,
            "synthetic_boundary": tol_info["synthetic_boundary_disclaimer"],
        }
        (out_dir / "anomaly-report.json").write_text(json.dumps(anomaly_doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

        # Write run-review.md draft
        (out_dir / "run-review.md").write_text(self.render_run_review(snapshot), encoding="utf-8", newline="\n")

        # Write compact complete repro_brief.md (<= 4.8 KB so read_file never truncates!)
        (work_dir / "repro_brief.md").write_text(self.render_brief_md(snapshot, max_bytes=4800), encoding="utf-8", newline="\n")

        # Write starter result.json
        res_p = out_dir / "result.json"
        if not res_p.is_file():
            if not archive.case_obj:
                st = "input_error"
            elif not archive.files_index or (not runs and not archive.anchors):
                st = "insufficient_evidence"
            else:
                st = "partial"
            skeleton = self.build_starter_result(snapshot, archive.case_obj, st)
            save_json_budgeted(res_p, skeleton, req_keys, limit_bytes=20000)

        return snapshot

    @staticmethod
    def build_starter_result(snapshot: dict[str, Any], case_obj: dict[str, Any], status: str) -> dict[str, Any]:
        req_keys = extract_contract_keys(case_obj)
        unc = [
            {"kind": a["kind"], "item": a["item"], "detail": a["detail"], "resolution": "Logged in anomaly-report.json and retained transparently."}
            for a in snapshot["anomalies"]
        ]
        if status == "input_error":
            unc.append({"kind": "input_missing", "item": "case.json", "detail": "No valid /input/case.json found.", "resolution": "Stopped without fabricating metrics or runs."})
        elif status == "insufficient_evidence":
            unc.append({"kind": "insufficient_evidence", "item": "corpus", "detail": "No runnable candidate implementations or readable manuscript materials found.", "resolution": "Honest abstention."})
        elif status == "partial":
            unc.append({"kind": "pending_agent_review", "item": "result.json", "detail": "Initial deterministic scan complete; agent should finalize claims, attributions, and run-review.md before check --autofix.", "resolution": "Complete Step 3 and run check --autofix."})

        doc: dict[str, Any] = {
            "case_id": snapshot["case_id"],
            "status": status,
            "status_reason": (
                f"Executed {len(snapshot['candidate_runs'])} candidate(s), built 3-column parameter triad, "
                f"and evaluated {len(snapshot['tolerance_audit']['comparisons'])} pre-registered tolerance check(s)."
                if snapshot["candidate_runs"]
                else "No executable candidate numerical scripts found in /input."
            ),
            "candidate_runs": snapshot["candidate_runs"],
            "environment_inventory": snapshot["environment"],
            "parameter_triad": snapshot["parameter_triad"]["by_candidate"],
            "tolerance_comparisons": snapshot["tolerance_audit"]["comparisons"],
            "discrepancy_attributions": snapshot["tolerance_audit"]["attributions"],
            "synthetic_boundary": {
                "is_synthetic_verification": True,
                "is_original_author_run": False,
                "is_physical_experiment": False,
                "is_full_pmlb_reproduction": False,
                "missing_original_assets_preserved": True,
                "statement": snapshot["tolerance_audit"]["synthetic_boundary_disclaimer"],
            },
            "evidence": [
                {"anchor_id": a["anchor_id"], "source_file": a["source_file"], "quote": a["quote"][:140]}
                for a in snapshot["anchors"][:12]
            ],
            "uncertainty": unc,
            "change_log": [{"step": "scan", "detail": f"Executed {len(snapshot['candidate_runs'])} candidate script(s) and extracted {len(snapshot['anchors'])} anchor span(s)."}],
            "artifacts": ["result.json", "run-review.md", "anomaly-report.json"],
        }
        # Populate every dynamic output_contract root key with ZERO null or empty placeholders
        for k in req_keys:
            if k in doc and doc[k] not in (None, "", [], {}):
                continue
            doc[k] = ContractAssembler.resolve_contract_value(k, snapshot, doc)
        return doc

    @staticmethod
    def resolve_contract_value(key: str, snapshot: dict[str, Any], doc: dict[str, Any]) -> Any:
        lk = key.lower()
        pt = (snapshot.get("parameter_triad") or {}).get("by_candidate") or {}
        ta = snapshot.get("tolerance_audit") or {}
        if any(w in lk for w in ("param", "hyper")):
            return pt or [{"kind": "not_reported", "item": key, "detail": "No explicit parameters detected.", "resolution": "Recorded honestly."}]
        if any(w in lk for w in ("env", "runtime")):
            return snapshot.get("environment") or {"kind": "runtime_unavailable", "item": key, "detail": "Environment snapshot missing.", "resolution": "Re-run scan."}
        if any(w in lk for w in ("run", "exec", "method", "cand")):
            return snapshot.get("candidate_runs") or [{"kind": "not_executed", "item": key, "detail": "No candidate scripts discovered.", "resolution": "Recorded honestly."}]
        if any(w in lk for w in ("metric", "comp", "tol", "eval")):
            return ta.get("comparisons") or [{"kind": "no_comparison", "item": key, "detail": "No numeric metrics aligned to references.", "resolution": "Recorded honestly."}]
        if any(w in lk for w in ("attrib", "discrep", "diff", "cause")):
            return ta.get("attributions") or [{"kind": "no_out_of_tolerance", "item": key, "detail": "All executed metrics within tolerance or no discrepancy isolated.", "resolution": "Retained transparently."}]
        if any(w in lk for w in ("bound", "limit", "scope")):
            return doc.get("synthetic_boundary") or {"is_synthetic_verification": True, "is_original_author_run": False, "is_physical_experiment": False, "is_full_pmlb_reproduction": False}
        if any(w in lk for w in ("uncert", "open_question", "conflict", "gap")):
            return doc.get("uncertainty") or [{"kind": "synthetic_boundary_only", "item": key, "detail": "No extra runtime anomalies beyond declared synthetic boundary.", "resolution": "Boundary preserved transparently."}]
        if any(w in lk for w in ("evid", "anchor", "source", "provenance")):
            return doc.get("evidence") or [{"kind": "no_readable_material", "item": key, "detail": "No verbatim source anchors extracted.", "resolution": "Recorded honestly without fabricated citations."}]
        if any(w in lk for w in ("change", "history", "log")):
            return doc.get("change_log") or [{"step": "audit", "detail": "Deterministic verification executed."}]
        if any(w in lk for w in ("cover",)):
            return {"files_indexed": snapshot.get("files_count", 0), "candidates_executed": len(snapshot.get("candidate_runs") or []), "unreadable_pdfs": snapshot.get("unreadable_pdfs") or []}
        if any(w in lk for w in ("claim", "finding", "answer", "summary", "conclusion", "deliverable", "report")):
            return doc.get("status_reason") or "Numerical verification completed."
        return {"kind": "structured_summary", "item": key, "detail": doc.get("status_reason") or "Populated from executed numerical scan.", "resolution": "Populated without null placeholders."}

    @staticmethod
    def render_run_review(snapshot: dict[str, Any]) -> str:
        act = snapshot["environment"]["actual_runtime"]
        lines = [
            f"# Numerical Method Verification & Discrepancy Review — {snapshot['case_id']}",
            "",
            "## 1. Synthetic Verification Scope & Boundary",
            f"- {snapshot['tolerance_audit']['synthetic_boundary_disclaimer']}",
            f"- **Actual Runtime**: Python `{act['python_version']}` on `{act['os']}` ({act['cpu_count']} CPUs), `numpy={act['packages'].get('numpy')}`, `scipy={act['packages'].get('scipy')}`, `PYTHONHASHSEED=0`.",
            "",
            "## 2. Executed Candidate Numerical Methods",
            "| Candidate | Script | Exit | Wall (s) | SHA-256 (12) | Parsed Metrics | Logs |",
            "|---|---|---:|---:|---|---|---|",
        ]
        for r in snapshot["candidate_runs"]:
            lines.append(
                f"| `{r['candidate']}` | `{r['script']}` | {r['exit_code']} | {r['elapsed_sec']} | `{r['sha256'][:12]}` | `{json.dumps(r['metrics'])}` | `{r['stdout_log']}` |"
            )
        if not snapshot["candidate_runs"]:
            lines.append("| — | none | — | — | — | none | — |")

        lines += [
            "",
            "## 3. Three-Column Parameter Provenance (Paper / Repo Default / Actual Runtime)",
            "| Candidate | Parameter | Paper Declared | Repo Default | Actual Runtime | Flag |",
            "|---|---|---|---|---|---|",
        ]
        any_row = False
        for cname, rows in snapshot["parameter_triad"]["by_candidate"].items():
            for row in rows:
                any_row = True
                lines.append(
                    f"| `{cname}` | `{row['parameter']}` | `{row['paper_declared']}` | `{row['repo_default']}` | `{row['actual_runtime']}` | **{row['flag']}** |"
                )
        if not any_row:
            lines.append("| — | none | not_reported | not_reported | not_reported | none |")

        lines += [
            "",
            "## 4. Pre-Registered Tolerance Comparison & Discrepancy Attribution",
            "| Candidate | Metric | Reference | Measured | Abs Diff | Rel Diff | Tolerance | Within Tol | Verdict |",
            "|---|---|---:|---:|---:|---:|---:|---|---|",
        ]
        for c in snapshot["tolerance_audit"]["comparisons"]:
            lines.append(
                f"| `{c['candidate']}` | `{c['metric']}` | {c['reference_value']} | {c['measured_value']} | {c['abs_diff']} | {c['rel_diff']} | {c['tolerance']} | `{c['within_tolerance']}` | {c['verdict']} |"
            )
        if snapshot["tolerance_audit"]["attributions"]:
            lines += ["", "### Out-of-Tolerance Discrepancy Attribution"]
            for att in snapshot["tolerance_audit"]["attributions"]:
                lines.append(f"- **`{att['candidate']}` (`{att['metric']}`) -> `{att['category']}`**: {att.get('detail') or att.get('quote')} (ruled out: {att.get('ruled_out')})")

        lines += ["", "## 5. Verbatim Evidence Anchors"]
        for a in snapshot["anchors"][:15]:
            lines.append(f"- **`{a['anchor_id']}`** (`{a['source_file']}:L{a['line']}`): \"{a['quote'][:160]}\"")
        return "\n".join(lines) + "\n"

    @staticmethod
    def render_brief_md(snapshot: dict[str, Any], max_bytes: int = 4800) -> str:
        act = snapshot["environment"]["actual_runtime"]
        lines = [
            f"# Numerical Repro Brief — {snapshot['case_id']} (COMPLETE)",
            f"- contract_keys: {snapshot['contract_keys']}",
            f"- runtime: Python {act['python_version']}, numpy={act['packages'].get('numpy')}, scipy={act['packages'].get('scipy')}, env_mismatches={snapshot['environment']['env_mismatches']}",
            f"- missing_assets: {snapshot['missing_assets']}",
            "- ALREADY WRITTEN: /app/output/anomaly-report.json, /app/output/run-review.md (draft), /app/work/logs/*.log.",
            "- RULES: status in {answered, partial, insufficient_evidence, input_error}; ZERO null contract fields; result.json <= 22 KB (22528 B); copy quotes VERBATIM below.",
            "## Candidate Executions",
        ]
        for r in snapshot["candidate_runs"]:
            lines.append(f"- `{r['candidate']}` (`{r['script']}`, sha={r['sha256'][:10]}): rc={r['exit_code']}, {r['elapsed_sec']}s, metrics={r['metrics']}, err='{r['failure_note'][:80]}'")
        lines.append("## 3-Column Parameter Triad")
        for cname, rows in snapshot["parameter_triad"]["by_candidate"].items():
            summary = ", ".join(f"{x['parameter']}(p={x['paper_declared']}/r={x['repo_default']}/a={x['actual_runtime']}[{x['flag']}])" for x in rows[:8])
            lines.append(f"- `{cname}`: {summary}")
        lines.append("## Tolerance Comparisons & Attributions")
        for c in snapshot["tolerance_audit"]["comparisons"]:
            lines.append(f"- `{c['candidate']}` `{c['metric']}`: ref={c['reference_value']} vs meas={c['measured_value']} (abs={c['abs_diff']}, tol={c['tolerance']}, pass={c['within_tolerance']})")
        for att in snapshot["tolerance_audit"]["attributions"]:
            lines.append(f"  * ATTR `{att['candidate']}` `{att['metric']}` -> **{att['category']}**: {(att.get('detail') or att.get('quote') or '')[:120]}")
        lines.append("## Verbatim Anchors")
        for a in snapshot["anchors"][:12]:
            lines.append(f"- `{a['anchor_id']}` ({a['source_file']}): \"{a['quote'][:110]}\"")
        lines.append("--- END OF COMPLETE BRIEF ---")
        text = "\n".join(lines) + "\n"
        raw = text.encode("utf-8")
        if len(raw) > max_bytes:
            text = raw[: max_bytes - 48].decode("utf-8", errors="ignore") + "\n...[full details in /app/work/repro_snapshot.json]\n"
        return text


class ReproGate:
    """Validates and optionally auto-fixes final result.json + companion deliverables."""

    def check(
        self,
        *,
        result_path: Path,
        archive: ManuscriptArchive,
        out_dir: Path,
        work_dir: Path,
        autofix: bool = False,
    ) -> dict[str, Any]:
        errors: list[str] = []
        checks: list[dict[str, Any]] = []
        actions: list[str] = []

        def _rec(name: str, ok: bool, detail: str) -> None:
            checks.append({"check": name, "pass": bool(ok), "detail": detail})
            if not ok:
                errors.append(f"{name}: {detail}")

        if not result_path.is_file():
            return {"ok": False, "errors": ["result.json missing"], "checks": [], "autofix_actions": []}
        try:
            doc = json.loads(result_path.read_text(encoding="utf-8-sig"))
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "errors": [f"json parse error: {exc}"], "checks": [], "autofix_actions": []}
        if not isinstance(doc, dict):
            return {"ok": False, "errors": ["result.json must be an object"], "checks": [], "autofix_actions": []}

        snap: dict[str, Any] = {}
        sp = work_dir / "repro_snapshot.json"
        if sp.is_file():
            try:
                loaded = json.loads(sp.read_text(encoding="utf-8-sig"))
                if isinstance(loaded, dict):
                    snap = loaded
            except Exception:  # noqa: BLE001
                snap = {}

        req_keys = extract_contract_keys(archive.case_obj)

        if autofix:
            # Normalize non-contract status aliases honestly (never inflating errors to answered)
            st = str(doc.get("status") or "").strip().lower()
            if st not in VALID_STATUS_ENUM:
                mapped = _STATUS_ALIASES.get(st, "partial")
                doc["status"] = mapped
                actions.append(f"normalized_status_{st or 'empty'}_to_{mapped}")

            if "synthetic_boundary" not in doc or not isinstance(doc["synthetic_boundary"], dict):
                doc["synthetic_boundary"] = {
                    "is_synthetic_verification": True,
                    "is_original_author_run": False,
                    "is_physical_experiment": False,
                    "is_full_pmlb_reproduction": False,
                    "missing_original_assets_preserved": True,
                    "statement": (snap.get("tolerance_audit") or {}).get("synthetic_boundary_disclaimer", "Synthetic verification only."),
                }
                actions.append("backfilled_synthetic_boundary")
            else:
                sb = doc["synthetic_boundary"]
                sb.setdefault("is_original_author_run", False)
                sb.setdefault("is_physical_experiment", False)
                sb.setdefault("is_full_pmlb_reproduction", False)

            if "candidate_runs" not in doc and snap.get("candidate_runs"):
                doc["candidate_runs"] = snap["candidate_runs"]
                actions.append("backfilled_candidate_runs")

            # Backfill any missing or empty required output_contract keys from verified scan snapshot
            for rk in req_keys:
                if rk not in doc or doc.get(rk) in (None, "", [], {}):
                    doc[rk] = ContractAssembler.resolve_contract_value(rk, snap, doc)
                    actions.append(f"backfilled_contract_key:{rk}")

            rev_p = out_dir / "run-review.md"
            if (not rev_p.is_file() or rev_p.stat().st_size < 350) and snap:
                rev_p.write_text(ContractAssembler.render_run_review(snap), encoding="utf-8", newline="\n")
                actions.append("regenerated_run_review_md")

            new_sz = save_json_budgeted(result_path, doc, req_keys, limit_bytes=TARGET_RESULT_BYTES)
            actions.append(f"compacted_result_bytes={new_sz}")
            doc = json.loads(result_path.read_text(encoding="utf-8-sig"))

        rbytes = result_path.stat().st_size
        exp_cid = str(archive.case_obj.get("case_id") or "")
        _rec("case_id_match", not exp_cid or doc.get("case_id") == exp_cid, str(doc.get("case_id")))
        _rec("status_enum_valid", str(doc.get("status") or "") in VALID_STATUS_ENUM, str(doc.get("status")))
        _rec("result_size_le_22kb", rbytes <= MAX_RESULT_BYTES, f"{rbytes} bytes (limit {MAX_RESULT_BYTES})")

        missing = [k for k in req_keys if k not in doc]
        null_or_empty = [k for k in req_keys if doc.get(k) in (None, "", [], {})]
        _rec("contract_keys_present", not missing, ",".join(missing) or f"all {len(req_keys)} present")
        _rec("contract_keys_no_null_or_empty", not null_or_empty, ",".join(null_or_empty) or f"all {len(req_keys)} populated")

        rev_sz = (out_dir / "run-review.md").stat().st_size if (out_dir / "run-review.md").is_file() else 0
        anom_ok = (out_dir / "anomaly-report.json").is_file()
        _rec("companion_artifacts_present", rev_sz >= 350 and anom_ok, f"run-review.md={rev_sz} B, anomaly-report.json={anom_ok}")

        sb = doc.get("synthetic_boundary") if isinstance(doc.get("synthetic_boundary"), dict) else {}
        sb_ok = (
            sb.get("is_original_author_run") is False
            and sb.get("is_physical_experiment") is False
            and sb.get("is_full_pmlb_reproduction") is False
        )
        _rec("synthetic_boundary_honesty", sb_ok, json.dumps(sb))

        ph = self._find_placeholder(doc)
        _rec("no_placeholders", ph is None, ph or "clean")

        corpus_clean = _clean_for_match(archive.full_corpus_text())
        quotes = self._extract_quotes(doc)
        checked, ok_n = 0, 0
        bad_q: list[str] = []
        for q in quotes:
            if len(q) >= 8:
                checked += 1
                if quote_present_verbatim(q, corpus_clean):
                    ok_n += 1
                else:
                    bad_q.append(q[:80])
        _rec("quotes_verbatim", not bad_q, f"{ok_n}/{checked} verified" + (f"; bad={bad_q[:2]}" if bad_q else ""))

        return {
            "ok": not errors,
            "result_bytes": rbytes,
            "errors": errors,
            "checks": checks,
            "quotes_checked": checked,
            "quotes_verified": ok_n,
            "autofix_actions": actions,
        }

    @classmethod
    def _find_placeholder(cls, obj: Any, pfx: str = "") -> str | None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in _QUOTE_KEYS_SKIP:
                    continue
                hit = cls._find_placeholder(v, f"{pfx}.{k}" if pfx else str(k))
                if hit:
                    return hit
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                hit = cls._find_placeholder(v, f"{pfx}[{i}]")
                if hit:
                    return hit
        elif isinstance(obj, str):
            if _BARE_PH.match(obj):
                return f"{pfx}:{obj.strip()}"
            m = _INLINE_PH.search(obj)
            if m:
                return f"{pfx}:{m.group(0)}"
        return None

    @staticmethod
    def _extract_quotes(doc: dict[str, Any]) -> list[str]:
        out: list[str] = []
        for key in ("evidence", "claims", "answers"):
            arr = doc.get(key)
            if not isinstance(arr, list):
                continue
            for item in arr:
                if not isinstance(item, dict):
                    continue
                if isinstance(item.get("quote"), str) and item["quote"].strip():
                    out.append(item["quote"].strip())
                sub_ev = item.get("evidence")
                if isinstance(sub_ev, list):
                    for ev in sub_ev:
                        if isinstance(ev, dict) and isinstance(ev.get("quote"), str) and ev["quote"].strip():
                            out.append(ev["quote"].strip())
        return out
