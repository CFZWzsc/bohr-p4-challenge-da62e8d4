"""Isolated subprocess runner for discovering and executing candidate numerical methods."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from . import RunOutcome
from .manuscript_extractor import file_digest

_METRIC_KV_RX = re.compile(
    r"(?i)\b([a-z][a-z0-9_\-]{1,30})\s*(?:=|:)\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\b"
)
_IGNORED_METRIC_KEYS = {"step", "steps", "seed", "n", "iter", "iters", "epoch", "epochs", "version", "code", "exit_code"}
_SKIP_PY_NAMES = {"__init__.py", "setup.py", "conftest.py"}


def _parse_numeric_metrics(stdout_text: str) -> dict[str, float]:
    metrics: dict[str, float] = {}
    txt = (stdout_text or "").strip()
    if not txt:
        return metrics
    # 1. Prefer JSON object printed on full stdout or last JSON line
    for cand in [txt] + [ln.strip() for ln in reversed(txt.splitlines()) if ln.strip().startswith("{")]:
        try:
            obj = json.loads(cand)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(obj, dict):
            src = obj.get("metrics") if isinstance(obj.get("metrics"), dict) else obj
            for k, v in src.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    kl = str(k).strip().lower()
                    if kl not in _IGNORED_METRIC_KEYS:
                        metrics[str(k).strip()] = float(v)
            if metrics:
                return metrics
    # 2. Fallback key=value / key: value regex lines
    for m in _METRIC_KV_RX.finditer(txt):
        key = m.group(1).strip()
        if key.lower() in _IGNORED_METRIC_KEYS:
            continue
        try:
            metrics[key] = float(m.group(2))
        except ValueError:
            continue
    return metrics


class CandidateRunner:
    """Discovers and executes candidate numerical implementation scripts under /input."""

    def __init__(self, input_root: Path, work_dir: Path, timeout_sec: int = 45) -> None:
        self.input_root = input_root
        self.work_dir = work_dir
        self.timeout_sec = timeout_sec

    def discover_candidates(self, case_obj: dict[str, Any]) -> list[tuple[str, Path]]:
        found: list[tuple[str, Path]] = []
        seen: set[Path] = set()

        # Check explicit candidate declarations in case.json first
        for key in ("candidates", "methods", "implementations", "scripts"):
            raw = case_obj.get(key)
            if isinstance(raw, list):
                for idx, entry in enumerate(raw, 1):
                    if isinstance(entry, str):
                        p = self.input_root / entry
                        if p.is_file() and p.suffix.lower() == ".py" and p.resolve() not in seen:
                            seen.add(p.resolve())
                            found.append((p.stem, p))
                    elif isinstance(entry, dict):
                        rel = str(entry.get("script") or entry.get("path") or entry.get("file") or "").strip()
                        if rel:
                            p = self.input_root / rel
                            if p.is_file() and p.resolve() not in seen:
                                seen.add(p.resolve())
                                nm = str(entry.get("name") or entry.get("id") or p.stem)
                                found.append((nm, p))

        # Auto-discover remaining runnable .py files under /input
        if self.input_root.is_dir():
            for py in sorted(self.input_root.rglob("*.py")):
                if "__pycache__" in py.parts or py.name.lower() in _SKIP_PY_NAMES:
                    continue
                if py.resolve() in seen:
                    continue
                if py.name.lower().startswith("test_"):
                    continue
                seen.add(py.resolve())
                found.append((py.stem, py))
        return found

    def run_all(self, case_obj: dict[str, Any]) -> list[RunOutcome]:
        logs_dir = self.work_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        outcomes: list[RunOutcome] = []
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONHASHSEED"] = "0"

        for name, script_path in self.discover_candidates(case_obj):
            rel = script_path.relative_to(self.input_root).as_posix()
            sha = file_digest(script_path)
            cmd = [sys.executable, "-B", str(script_path)]
            out_log = logs_dir / f"{name}.stdout.log"
            err_log = logs_dir / f"{name}.stderr.log"

            t0 = time.perf_counter()
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(script_path.parent),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=self.timeout_sec,
                )
                elapsed = round(time.perf_counter() - t0, 4)
                out_log.write_text(proc.stdout or "", encoding="utf-8", errors="replace")
                err_log.write_text(proc.stderr or "", encoding="utf-8", errors="replace")
                metrics = _parse_numeric_metrics(proc.stdout or "")
                fail_note = ""
                if proc.returncode != 0:
                    tail = (proc.stderr or proc.stdout or "").strip().splitlines()
                    fail_note = tail[-1][:220] if tail else f"Non-zero exit status {proc.returncode}"
                outcomes.append(
                    RunOutcome(
                        candidate_name=name,
                        script_rel=rel,
                        script_sha256=sha,
                        command=["python3", "-B", f"/input/{rel}"],
                        executed=True,
                        exit_code=proc.returncode,
                        elapsed_sec=elapsed,
                        stdout_log=f"/app/work/logs/{name}.stdout.log",
                        stderr_log=f"/app/work/logs/{name}.stderr.log",
                        metrics=metrics,
                        failure_note=fail_note,
                    )
                )
            except subprocess.TimeoutExpired as exc:
                elapsed = round(time.perf_counter() - t0, 4)
                out_log.write_text(str(exc.stdout or ""), encoding="utf-8", errors="replace")
                err_log.write_text(f"TimeoutExpired after {self.timeout_sec}s\n", encoding="utf-8")
                outcomes.append(
                    RunOutcome(
                        candidate_name=name,
                        script_rel=rel,
                        script_sha256=sha,
                        command=["python3", "-B", f"/input/{rel}"],
                        executed=True,
                        exit_code=-1,
                        elapsed_sec=elapsed,
                        stdout_log=f"/app/work/logs/{name}.stdout.log",
                        stderr_log=f"/app/work/logs/{name}.stderr.log",
                        metrics={},
                        failure_note=f"Subprocess timed out after {self.timeout_sec}s.",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                elapsed = round(time.perf_counter() - t0, 4)
                out_log.write_text("", encoding="utf-8")
                err_log.write_text(f"{type(exc).__name__}: {exc}\n", encoding="utf-8")
                outcomes.append(
                    RunOutcome(
                        candidate_name=name,
                        script_rel=rel,
                        script_sha256=sha,
                        command=["python3", "-B", f"/input/{rel}"],
                        executed=False,
                        exit_code=None,
                        elapsed_sec=elapsed,
                        stdout_log=f"/app/work/logs/{name}.stdout.log",
                        stderr_log=f"/app/work/logs/{name}.stderr.log",
                        metrics={},
                        failure_note=f"{type(exc).__name__}: {exc}",
                    )
                )
        return outcomes
