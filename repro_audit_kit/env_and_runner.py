"""Live runtime environment capture and deterministic sandboxed candidate execution."""

from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import shlex
import subprocess
import sys
import time
from typing import Any

from .material_scanner import file_sha256
from .schema_types import ExecutionTelemetry, scrub_sensitive_text

_TRACKED_PACKAGES = (
    "numpy",
    "scipy",
    "pandas",
    "scikit-learn",
    "torch",
    "sympy",
    "matplotlib",
    "statsmodels",
    "numba",
    "pyyaml",
)

_KV_METRIC_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_\-./]{1,48})\s*[:=]\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\b"
)


def capture_live_environment() -> dict[str, Any]:
    """Record actual host-scrubbed Python, hardware, float precision, and package versions."""
    pkg_versions: dict[str, str] = {}
    for pkg_name in _TRACKED_PACKAGES:
        try:
            pkg_versions[pkg_name] = importlib.metadata.version(pkg_name)
        except importlib.metadata.PackageNotFoundError:
            pkg_versions[pkg_name] = "not_installed"
        except Exception:
            pkg_versions[pkg_name] = "unavailable"

    thread_env = {
        key: os.environ.get(key, "unset")
        for key in ("PYTHONHASHSEED", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "LC_ALL", "LANG")
    }

    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "os_system": platform.system(),
        "os_release": scrub_sensitive_text(platform.release()),
        "machine_arch": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "float_epsilon": sys.float_info.epsilon,
        "float_dig": sys.float_info.dig,
        "deterministic_env_vars": thread_env,
        "scientific_packages": pkg_versions,
        "captured_from_live_runtime": True,
    }


def parse_metrics_from_output(stdout_text: str, run_dir: Path) -> tuple[dict[str, float], list[str]]:
    """Extract numeric metrics from JSON stdout, key=value lines, or emitted JSON files."""
    metrics: dict[str, float] = {}
    produced: list[str] = []

    def harvest_dict(mapping: dict[str, Any], prefix: str = "") -> None:
        for k, v in mapping.items():
            full_k = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                metrics[full_k] = float(v)
                if prefix in {"metrics", "results", "scores"}:
                    metrics.setdefault(str(k), float(v))
            elif isinstance(v, dict) and len(prefix) < 24:
                harvest_dict(v, full_k)

    stripped = stdout_text.strip()
    if stripped:
        try:
            loaded = json.loads(stripped)
            if isinstance(loaded, dict):
                harvest_dict(loaded)
        except Exception:
            brace_idx = stripped.rfind("{")
            if brace_idx >= 0:
                try:
                    loaded = json.loads(stripped[brace_idx:])
                    if isinstance(loaded, dict):
                        harvest_dict(loaded)
                except Exception:
                    pass
        for ln in stripped.splitlines():
            m = _KV_METRIC_RE.match(ln)
            if m:
                key, val = m.group(1), m.group(2)
                try:
                    metrics.setdefault(key, float(val))
                except ValueError:
                    pass

    if run_dir.is_dir():
        for child in sorted(run_dir.rglob("*")):
            if not child.is_file():
                continue
            rel = child.relative_to(run_dir).as_posix()
            produced.append(rel)
            if child.suffix.lower() == ".json" and child.stat().st_size <= 262_144:
                try:
                    obj = json.loads(child.read_text(encoding="utf-8-sig"))
                    if isinstance(obj, dict):
                        harvest_dict(obj)
                except Exception:
                    pass

    return metrics, produced


def _classify_run_failure(rc: int, stderr_text: str) -> tuple[str, str]:
    low = stderr_text.lower()
    if "modulenotfounderror" in low or "importerror" in low:
        first_err = next((ln.strip() for ln in stderr_text.splitlines() if "error" in ln.lower()), stderr_text[:180])
        return "dependency_missing", scrub_sensitive_text(first_err)
    if "filenotfounderror" in low or "no such file" in low:
        first_err = next((ln.strip() for ln in stderr_text.splitlines() if "error" in ln.lower() or "no such" in ln.lower()), stderr_text[:180])
        return "missing_runtime_input", scrub_sensitive_text(first_err)
    tail = stderr_text.strip().splitlines()[-1] if stderr_text.strip() else f"non_zero_exit_{rc}"
    return "execution_failed", scrub_sensitive_text(tail[:220])


def run_candidate_script(
    *,
    method_id: str,
    script_path: Path,
    script_relpath: str,
    extra_args: list[str],
    work_dir: Path,
    out_dir: Path | None = None,
    timeout_sec: int = 60,
    seed: str = "42",
) -> ExecutionTelemetry:
    """Execute one candidate numerical Python script in an isolated run directory."""
    safe_id = re.sub(r"[^A-Za-z0-9_\-]", "_", method_id) or "candidate"
    run_dir = work_dir / "runs" / safe_id
    run_dir.mkdir(parents=True, exist_ok=True)
    log_dir = (out_dir / "logs") if out_dir is not None else (work_dir / "logs")
    log_dir.mkdir(parents=True, exist_ok=True)

    digest = file_sha256(script_path) if script_path.is_file() else "missing"
    virtual_cmd = " ".join(["python", "-B", f"/input/{script_relpath}", *extra_args])

    if not script_path.is_file():
        return ExecutionTelemetry(
            method_id=method_id,
            script_relpath=script_relpath,
            script_sha256="missing",
            command=virtual_cmd,
            exit_code=None,
            elapsed_sec=0.0,
            run_status="not_executed",
            stdout_log="",
            stderr_log="",
            stdout_preview="",
            stderr_preview="",
            error_summary="Candidate script file does not exist.",
        )

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PYTHONHASHSEED"] = str(seed)
    env.setdefault("OMP_NUM_THREADS", "1")
    env.setdefault("OPENBLAS_NUM_THREADS", "1")
    env.pop("PLAYGROUND_TOKEN", None)
    env.pop("PLAYGROUND_CREDENTIALS_PATH", None)

    real_cmd = [sys.executable, "-B", str(script_path), *extra_args]
    t0 = time.monotonic()
    timed_out = False
    stdout_raw = ""
    stderr_raw = ""
    rc: int | None = None

    try:
        proc = subprocess.run(
            real_cmd,
            cwd=str(run_dir),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        rc = proc.returncode
        stdout_raw = proc.stdout or ""
        stderr_raw = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        stdout_raw = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr_raw = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
    except Exception as exc:
        stderr_raw = f"LauncherError({type(exc).__name__}): {exc}"

    elapsed = round(time.monotonic() - t0, 4)
    stdout_clean = scrub_sensitive_text(stdout_raw)
    stderr_clean = scrub_sensitive_text(stderr_raw)

    stdout_file = log_dir / f"{safe_id}.stdout.txt"
    stderr_file = log_dir / f"{safe_id}.stderr.txt"
    stdout_file.write_text(stdout_clean, encoding="utf-8", newline="\n")
    stderr_file.write_text(stderr_clean, encoding="utf-8", newline="\n")

    stdout_rel = f"logs/{safe_id}.stdout.txt"
    stderr_rel = f"logs/{safe_id}.stderr.txt"

    if timed_out:
        run_status = "timeout"
        err_note = f"Execution exceeded timeout ({timeout_sec}s)."
    elif rc == 0:
        run_status = "succeeded"
        err_note = ""
    elif rc is None:
        run_status = "execution_failed"
        err_note = stderr_clean[:200]
    else:
        run_status, err_note = _classify_run_failure(rc, stderr_clean)

    metrics, produced = parse_metrics_from_output(stdout_clean, run_dir)
    return ExecutionTelemetry(
        method_id=method_id,
        script_relpath=script_relpath,
        script_sha256=digest,
        command=scrub_sensitive_text(virtual_cmd),
        exit_code=rc,
        elapsed_sec=elapsed,
        run_status=run_status,
        stdout_log=stdout_rel,
        stderr_log=stderr_rel,
        stdout_preview=stdout_clean[:900],
        stderr_preview=stderr_clean[:500],
        parsed_metrics=metrics,
        produced_files=produced,
        error_summary=err_note,
    )


def parse_cli_spec(spec: str) -> tuple[str, str, list[str]]:
    """Parse `--run-spec 'label::relative/script.py --arg val'` into components."""
    if "::" in spec:
        label, rest = spec.split("::", 1)
        label = label.strip()
    else:
        label, rest = "", spec
    tokens = shlex.split(rest.strip())
    if not tokens:
        raise ValueError(f"Empty run spec: {spec!r}")
    script_rel = tokens[0].lstrip("/")
    if script_rel.startswith("input/"):
        script_rel = script_rel[len("input/") :]
    if not label:
        label = Path(script_rel).stem
    return label, script_rel, tokens[1:]
