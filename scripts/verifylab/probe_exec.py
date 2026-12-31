"""Container runtime telemetry, AST parameter extraction, isolated dual-method execution, and stability probes."""

from __future__ import annotations

import ast
import importlib.metadata as importlib_meta
import json
import math
import os
import platform
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .records import CorpusDoc, ParamExtract, SolverRunRecord, digest_file, write_utf8_text

TRACKED_DISTRIBUTIONS: tuple[str, ...] = (
    "numpy",
    "scipy",
    "pandas",
    "scikit-learn",
    "torch",
    "sympy",
    "matplotlib",
    "pymupdf",
    "pypdf",
)

PAPER_ENV_VERSION_RE = re.compile(
    r"\b(python|numpy|scipy|pandas|scikit-learn|sklearn|torch|pytorch|sympy|matplotlib)\s*"
    r"(?:v|version)?\s*[:=]?\s*(\d+\.\d+(?:\.\d+)?)",
    re.I,
)

METRIC_LINE_RE = re.compile(
    r"^\s*([A-Za-z][A-Za-z0-9_.\-]{0,40})\s*[:=]\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)\b"
)

SKIP_ASSIGN_NAMES: frozenset[str] = frozenset({
    "__name__", "__all__", "__version__", "args", "ap", "parser", "res", "result",
    "out", "output", "exact", "ref", "err", "error", "abs_err", "rel_err",
    "stdout", "stderr", "json", "math", "sys", "os", "i", "j", "k", "_",
})

EXTERNAL_IO_RE = re.compile(
    r"\b(?:open|read_csv|read_excel|read_parquet|loadtxt|genfromtxt|load_dataset|urllib|requests|sqlite3|h5py)\s*\("
    r"|\.read_text\s*\(|\.read_bytes\s*\(",
    re.I,
)

BLOWUP_MAGNITUDE = 1e12


@dataclass(slots=True)
class CandidateCodeSpec:
    candidate_id: str
    script_path: Path
    rel_path: str
    sha256: str
    params: list[ParamExtract] = field(default_factory=list)
    cli_flags: dict[str, str] = field(default_factory=dict)
    accepts_cli: bool = False
    uses_external_io: bool = False


def collect_runtime_telemetry(docs: list[CorpusDoc], seed: int = 0) -> dict[str, Any]:
    """Measure live container runtime versions and compare against manuscript declarations."""
    installed: dict[str, str] = {}
    for pkg in TRACKED_DISTRIBUTIONS:
        try:
            installed[pkg] = importlib_meta.version(pkg)
        except importlib_meta.PackageNotFoundError:
            installed[pkg] = "not_installed"
        except Exception:
            installed[pkg] = "unavailable"

    installed_map = {k: v for k, v in installed.items() if v not in {"not_installed", "unavailable"}}
    missing_pkgs = [k for k, v in installed.items() if v in {"not_installed", "unavailable"}]

    actual_runtime: dict[str, Any] = {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "os_system": platform.system(),
        "os_release": platform.release(),
        "machine": platform.machine(),
        "cpu_count": os.cpu_count() or 1,
        "deterministic_seed": seed,
        "pythonhashseed": "0",
        "installed_packages": installed_map,
        "missing_optional_packages": missing_pkgs,
    }

    paper_declared_env: dict[str, str] = {
        "python": "not_reported",
        "os_hardware": "not_reported",
        "deterministic_seed": "not_reported",
    }
    seed_re = re.compile(r"(?<![A-Za-z0-9_])`?(?:random_)?seed`?\s*(?:=|:|is)\s*`?(\d+)`?", re.I)
    hw_re = re.compile(r"\b(linux|ubuntu|windows|macos|darwin|nvidia|cuda|a100|v100|rtx\s*\d+|xeon|apple\s*m\d)\b", re.I)
    for doc in docs:
        if doc.ext == ".py":
            continue
        for match in PAPER_ENV_VERSION_RE.finditer(doc.text):
            lib_key = match.group(1).lower()
            lib_key = "scikit-learn" if lib_key == "sklearn" else ("torch" if lib_key == "pytorch" else lib_key)
            if paper_declared_env.get(lib_key) in {None, "not_reported"}:
                paper_declared_env[lib_key] = match.group(2)
        if paper_declared_env["deterministic_seed"] == "not_reported" and (sm := seed_re.search(doc.text)):
            paper_declared_env["deterministic_seed"] = sm.group(1)
        if paper_declared_env["os_hardware"] == "not_reported" and (hm := hw_re.search(doc.text)):
            paper_declared_env["os_hardware"] = hm.group(1)

    env_drifts: list[dict[str, str]] = []
    for lib_key, declared_ver in sorted(paper_declared_env.items()):
        if declared_ver == "not_reported" or lib_key in {"os_hardware", "deterministic_seed"}:
            continue
        actual_ver = actual_runtime["python_version"] if lib_key == "python" else installed.get(lib_key, "not_installed")
        if actual_ver != declared_ver and not str(actual_ver).startswith(declared_ver + "."):
            env_drifts.append({
                "component": lib_key,
                "paper_declared": declared_ver,
                "actual_runtime": str(actual_ver),
                "severity": "missing_dependency" if actual_ver == "not_installed" else "version_drift",
            })

    return {
        "actual_runtime": actual_runtime,
        "paper_declared_env": paper_declared_env,
        "env_drifts": env_drifts,
    }


def _eval_literal_node(node: ast.AST) -> tuple[str, float | None] | None:
    match node:
        case ast.Constant(value=bool() as b):
            return ("true" if b else "false"), None
        case ast.Constant(value=(int() | float()) as num):
            return str(num), float(num)
        case ast.Constant(value=str() as s) if len(s) <= 48:
            try:
                return s, float(s)
            except ValueError:
                return s, None
        case ast.UnaryOp(op=ast.USub(), operand=ast.Constant(value=(int() | float()) as num)):
            val = -float(num)
            return str(-num), val
        case ast.BinOp(
            left=ast.Constant(value=(int() | float()) as a),
            op=ast.Div(),
            right=ast.Constant(value=(int() | float()) as b),
        ) if b != 0:
            val = float(a) / float(b)
            return f"{val:g}", val
        case _:
            return None


def _iter_ast_params(tree: ast.AST, rel_path: str) -> Iterator[tuple[ParamExtract | None, str, str]]:
    """Yield (ParamExtract | None, param_name, cli_flag) from argparse, module assignments, dict configs, and function defaults."""
    mod_lits: dict[str, tuple[str, float | None, int]] = {}
    if isinstance(tree, ast.Module):
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                nm = stmt.targets[0].id
                if (lit := _eval_literal_node(stmt.value)) is not None:
                    mod_lits[nm] = (lit[0], lit[1], stmt.lineno)

    for node in ast.walk(tree):
        match node:
            case ast.Call(func=ast.Attribute(attr="add_argument"), args=pos_args, keywords=kw_args):
                flag_str = ""
                for arg in pos_args:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("-"):
                        if arg.value.startswith("--") or not flag_str:
                            flag_str = arg.value
                if not flag_str:
                    continue
                dest_node = next((kw.value for kw in kw_args if kw.arg == "dest"), None)
                if isinstance(dest_node, ast.Constant) and isinstance(dest_node.value, str) and dest_node.value.strip():
                    pname = dest_node.value.strip()
                else:
                    pname = flag_str.lstrip("-").replace("-", "_")
                default_node = next((kw.value for kw in kw_args if kw.arg == "default"), None)
                lit_res: tuple[str, float | None] | None = None
                loc_line = node.lineno
                if default_node is not None:
                    lit_res = _eval_literal_node(default_node)
                    if lit_res is None and isinstance(default_node, ast.Name) and default_node.id in mod_lits:
                        rv, nv, mline = mod_lits[default_node.id]
                        lit_res = (rv, nv)
                        loc_line = mline
                if lit_res is not None:
                    raw_val, num_val = lit_res
                    yield (
                        ParamExtract(pname, raw_val, num_val, rel_path, f"{rel_path}:L{loc_line}", "argparse_default"),
                        pname,
                        flag_str,
                    )
                else:
                    yield (None, pname, flag_str)
            case ast.Assign(targets=[ast.Name(id=var_name)], value=ast.Dict(keys=k_nodes, values=v_nodes)):
                if var_name.lower() in {"params", "config", "defaults", "hyperparams", "settings"}:
                    for kn, vn in zip(k_nodes, v_nodes):
                        if isinstance(kn, ast.Constant) and isinstance(kn.value, str):
                            if (lit := _eval_literal_node(vn)) is not None:
                                kclean = kn.value.strip()
                                yield (
                                    ParamExtract(
                                        kclean,
                                        lit[0],
                                        lit[1],
                                        rel_path,
                                        f"{rel_path}:L{vn.lineno}",
                                        "config_dict",
                                    ),
                                    kclean,
                                    "",
                                )
            case ast.FunctionDef(args=fn_args):
                defaults = list(fn_args.defaults)
                names = [a.arg for a in fn_args.args][-len(defaults) :] if defaults else []
                for aname, dnode in zip(names, defaults):
                    if aname.lower() in SKIP_ASSIGN_NAMES:
                        continue
                    if (lit := _eval_literal_node(dnode)) is not None:
                        yield (
                            ParamExtract(
                                aname,
                                lit[0],
                                lit[1],
                                rel_path,
                                f"{rel_path}:L{dnode.lineno}",
                                "function_default",
                            ),
                            aname,
                            "",
                        )
            case _:
                pass

    if isinstance(tree, ast.Module):
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
                nm = stmt.targets[0].id
                if nm.lower() in SKIP_ASSIGN_NAMES or nm.startswith("_"):
                    continue
                if (lit := _eval_literal_node(stmt.value)) is not None:
                    yield (
                        ParamExtract(nm, lit[0], lit[1], rel_path, f"{rel_path}:L{stmt.lineno}", "module_default"),
                        nm,
                        "",
                    )


def inspect_candidate_code(script_path: Path, case_root: Path) -> CandidateCodeSpec:
    rel = script_path.relative_to(case_root).as_posix()
    spec = CandidateCodeSpec(
        candidate_id=script_path.stem,
        script_path=script_path,
        rel_path=rel,
        sha256=digest_file(script_path),
    )
    src = script_path.read_text(encoding="utf-8", errors="replace")
    spec.accepts_cli = ("argparse" in src) or ("sys.argv" in src)
    spec.uses_external_io = bool(EXTERNAL_IO_RE.search(src))
    try:
        tree = ast.parse(src, filename=rel)
    except SyntaxError:
        return spec

    seen_names: set[str] = set()
    extracted = list(_iter_ast_params(tree, rel))
    order = {"argparse_default": 0, "config_dict": 1, "function_default": 2, "module_default": 3}
    extracted.sort(key=lambda triple: (order.get(triple[0].origin, 9) if triple[0] is not None else 9, triple[0].locator if triple[0] is not None else triple[1]))
    for pext, pname, flag in extracted:
        norm_key = pname.lower()
        if flag and norm_key not in spec.cli_flags:
            spec.cli_flags[norm_key] = flag
        if pext is not None and norm_key not in seen_names:
            seen_names.add(norm_key)
            spec.params.append(pext)
    return spec


def _summarize_numeric_series(vals: list[float]) -> dict[str, Any]:
    finite = [x for x in vals if math.isfinite(x)]
    non_finite = len(vals) - len(finite)
    if not finite:
        return {"length": len(vals), "finite_all": False, "non_finite_count": non_finite}
    diffs = [finite[i + 1] - finite[i] for i in range(len(finite) - 1)]
    flips = 0
    prev_sign = 0
    for d in diffs:
        sgn = 1 if d > 1e-12 else (-1 if d < -1e-12 else 0)
        if sgn != 0:
            if prev_sign != 0 and sgn != prev_sign:
                flips += 1
            prev_sign = sgn
    return {
        "length": len(vals),
        "finite_all": non_finite == 0,
        "min": round(min(finite), 8),
        "max": round(max(finite), 8),
        "final": round(finite[-1], 8),
        "oscillation_flips": flips,
        "blowup": max(abs(x) for x in finite) > BLOWUP_MAGNITUDE,
    }


def _parse_outputs_and_stability(
    stdout_text: str,
    stderr_text: str,
    sandbox_dir: Path,
    known_param_names: set[str],
) -> tuple[dict[str, float], dict[str, str], dict[str, Any]]:
    metrics: dict[str, float] = {}
    reported_params: dict[str, str] = {}
    series_map: dict[str, dict[str, Any]] = {}
    non_finite_keys: list[str] = []

    def _ingest_mapping(obj: dict[str, Any]) -> None:
        for k, v in obj.items():
            ks = str(k).strip()
            if isinstance(v, dict):
                _ingest_mapping(v)
                continue
            if isinstance(v, list) and v and all(isinstance(el, (int, float)) and not isinstance(el, bool) for el in v):
                series_map[ks] = _summarize_numeric_series([float(el) for el in v])
                continue
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, (int, float)):
                fv = float(v)
                if not math.isfinite(fv):
                    non_finite_keys.append(ks)
                    continue
                if ks.lower() in known_param_names:
                    reported_params[ks] = str(v)
                else:
                    metrics[ks] = fv
            elif isinstance(v, str):
                if ks.lower() in known_param_names:
                    reported_params[ks] = v.strip()

    stripped = stdout_text.strip()
    parsed_any_json = False
    if stripped:
        candidates_json = [stripped] + [ln.strip() for ln in reversed(stripped.splitlines()) if ln.strip().startswith("{")]
        for chunk in candidates_json:
            try:
                loaded = json.loads(chunk)
                if isinstance(loaded, dict):
                    _ingest_mapping(loaded)
                    parsed_any_json = True
                    break
            except Exception:
                continue

    if not parsed_any_json:
        for line in stdout_text.splitlines():
            if m := METRIC_LINE_RE.match(line):
                key, val_s = m.group(1), m.group(2)
                if key.lower() in known_param_names:
                    reported_params[key] = val_s
                else:
                    try:
                        fv = float(val_s)
                        if math.isfinite(fv):
                            metrics[key] = fv
                        else:
                            non_finite_keys.append(key)
                    except ValueError:
                        pass

    for extra_json in sorted(sandbox_dir.glob("*.json")):
        try:
            loaded = json.loads(extra_json.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                _ingest_mapping(loaded)
        except Exception:
            continue

    blowup = bool(
        non_finite_keys
        or any(abs(v) > BLOWUP_MAGNITUDE for v in metrics.values())
        or any(s.get("blowup") for s in series_map.values())
        or re.search(r"\b(?:nan|inf|overflowerror|zerodivisionerror)\b", stdout_text + "\n" + stderr_text, re.I)
    )
    conservation = {
        k: round(abs(v), 12)
        for k, v in metrics.items()
        if any(tok in k.lower() for tok in ("mass_balance", "conservation", "energy_drift", "residual"))
    }
    stability: dict[str, Any] = {
        "finite_all": len(non_finite_keys) == 0 and not blowup,
        "blowup_detected": blowup,
        "non_finite_keys": non_finite_keys,
        "series_count": len(series_map),
    }
    if series_map:
        stability["series_summary"] = dict(list(series_map.items())[:4])
    if conservation:
        stability["conservation_residuals"] = conservation

    return metrics, reported_params, stability


def _classify_execution_failure(returncode: int, stderr_text: str, timed_out: bool) -> tuple[str, str]:
    if timed_out:
        return "execution_timeout", "Candidate execution exceeded wall-clock timeout; isolated from metric mismatch."
    if returncode == 0:
        return "", ""
    low = stderr_text.lower()
    if "modulenotfounderror" in low or "importerror" in low:
        last = next((ln.strip() for ln in reversed(stderr_text.splitlines()) if ln.strip()), "ImportError")
        return "dependency_missing", f"Missing Python dependency ({last}); isolated from numerical tolerance mismatch."
    if "overflowerror" in low or "zerodivisionerror" in low:
        last = next((ln.strip() for ln in reversed(stderr_text.splitlines()) if ln.strip()), "NumericalError")
        return "numerical_instability_crash", f"Solver diverged numerically ({last})."
    last_err = next((ln.strip() for ln in reversed(stderr_text.splitlines()) if ln.strip()), f"returncode={returncode}")
    return "execution_failed_not_metric_mismatch", f"Solver exited with code {returncode}: {last_err[:180]}"


def _build_isolated_env(script_parent: Path) -> dict[str, str]:
    run_env = {k: v for k, v in os.environ.items() if k != "PLAYGROUND_TOKEN"}
    run_env["PYTHONDONTWRITEBYTECODE"] = "1"
    run_env["PYTHONHASHSEED"] = "0"
    run_env["PYTHONUTF8"] = "1"
    existing_pp = run_env.get("PYTHONPATH", "")
    run_env["PYTHONPATH"] = f"{script_parent}{os.pathsep}{existing_pp}" if existing_pp else str(script_parent)
    return run_env


def execute_candidate(
    spec: CandidateCodeSpec,
    work_dir: Path,
    extra_args: list[str] | None = None,
    run_label: str = "",
    timeout_sec: int = 30,
    is_counterfactual: bool = False,
) -> SolverRunRecord:
    """Run a candidate solver in an isolated sandbox directory without mutating /input."""
    label = run_label or spec.candidate_id
    safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
    sandbox_dir = work_dir / "vl4_sandbox" / safe_label
    logs_dir = work_dir / "vl4_logs"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    override = list(extra_args or [])
    exec_cmd = [sys.executable, "-B", "-X", "utf8", str(spec.script_path.resolve()), *override]
    display_cmd = ["python3", "-B", "-X", "utf8", f"/input/{spec.rel_path}", *override]
    run_env = _build_isolated_env(spec.script_path.resolve().parent)

    t0 = time.perf_counter()
    timed_out = False
    stdout_txt = ""
    stderr_txt = ""
    returncode = 0
    try:
        proc = subprocess.run(
            exec_cmd,
            cwd=str(sandbox_dir),
            env=run_env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        returncode = int(proc.returncode)
        stdout_txt = proc.stdout or ""
        stderr_txt = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = 124
        stdout_txt = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr_txt = ((exc.stderr or "") if isinstance(exc.stderr, str) else "") + "\nTimeoutExpired"
    except Exception as exc:
        returncode = 1
        stderr_txt = f"{type(exc).__name__}: {exc}"
    wall_time = time.perf_counter() - t0

    stdout_path = logs_dir / f"{safe_label}.stdout.log"
    stderr_path = logs_dir / f"{safe_label}.stderr.log"
    write_utf8_text(stdout_path, stdout_txt)
    write_utf8_text(stderr_path, stderr_txt)

    known_pnames = {p.name.lower() for p in spec.params}
    metrics, reported_params, stability = _parse_outputs_and_stability(stdout_txt, stderr_txt, sandbox_dir, known_pnames)
    fail_kind, fail_detail = _classify_execution_failure(returncode, stderr_txt, timed_out)

    return SolverRunRecord(
        candidate=label,
        script_rel=spec.rel_path,
        sha256=spec.sha256,
        command=display_cmd,
        executed=not timed_out,
        returncode=returncode,
        wall_time_sec=wall_time,
        stdout_log=f"/app/work/vl4_logs/{safe_label}.stdout.log",
        stderr_log=f"/app/work/vl4_logs/{safe_label}.stderr.log",
        metrics=metrics,
        reported_params=reported_params,
        stability_diagnostics=stability,
        stdout_preview=stdout_txt[:1800],
        stderr_preview=stderr_txt[:1200],
        failure_kind=fail_kind,
        failure_detail=fail_detail,
        is_counterfactual=is_counterfactual,
        base_candidate=spec.candidate_id if is_counterfactual else "",
        override_args=override,
    )


def execute_patched_counterfactual(
    spec: CandidateCodeSpec,
    work_dir: Path,
    param_patches: list[tuple[str, str, str]],
    run_label: str = "",
    timeout_sec: int = 30,
) -> SolverRunRecord | None:
    """Copy a non-CLI candidate into /app/work/vl4_sandbox and AST-line-patch mismatched literals read-only wrt /input."""
    if not param_patches:
        return None
    label = run_label or f"{spec.candidate_id}__paper_aligned"
    safe_label = re.sub(r"[^A-Za-z0-9_.-]+", "_", label)
    sandbox_dir = work_dir / "vl4_sandbox" / safe_label
    logs_dir = work_dir / "vl4_logs"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)

    orig_lines = spec.script_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
    applied: list[str] = []
    for pname, paper_val, code_loc in param_patches:
        m_line = re.search(r":L(\d+)$", code_loc or "")
        if not m_line:
            continue
        idx = int(m_line.group(1)) - 1
        if idx < 0 or idx >= len(orig_lines):
            continue
        line = orig_lines[idx]
        assign_pat = re.compile(rf"^(\s*{re.escape(pname)}\s*(?::[^=]+)?=\s*)([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)(.*)$")
        dict_pat = re.compile(rf"""(["']{re.escape(pname)}["']\s*:\s*)([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)""")
        fn_pat = re.compile(rf"(\b{re.escape(pname)}\s*(?::[^=,)]+)?=\s*)([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)")
        if m_a := assign_pat.match(line):
            orig_lines[idx] = f"{m_a.group(1)}{paper_val}{m_a.group(3)}"
            if not orig_lines[idx].endswith("\n"):
                orig_lines[idx] += "\n"
            applied.append(f"{pname}={paper_val}")
        elif dict_pat.search(line):
            orig_lines[idx] = dict_pat.sub(rf"\g<1>{paper_val}", line, count=1)
            applied.append(f"{pname}={paper_val}")
        elif fn_pat.search(line):
            orig_lines[idx] = fn_pat.sub(rf"\g<1>{paper_val}", line, count=1)
            applied.append(f"{pname}={paper_val}")

    if not applied:
        return None

    patched_src = "".join(orig_lines)
    try:
        ast.parse(patched_src, filename=spec.script_path.name)
    except SyntaxError:
        return None

    patched_path = sandbox_dir / spec.script_path.name
    patched_path.write_text(patched_src, encoding="utf-8")

    exec_cmd = [sys.executable, "-B", "-X", "utf8", str(patched_path.resolve())]
    display_cmd = ["python3", "-B", "-X", "utf8", f"/app/work/vl4_sandbox/{safe_label}/{spec.script_path.name}"]
    run_env = _build_isolated_env(spec.script_path.resolve().parent)

    t0 = time.perf_counter()
    timed_out = False
    stdout_txt = ""
    stderr_txt = ""
    returncode = 0
    try:
        proc = subprocess.run(
            exec_cmd,
            cwd=str(sandbox_dir),
            env=run_env,
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        returncode = int(proc.returncode)
        stdout_txt = proc.stdout or ""
        stderr_txt = proc.stderr or ""
    except subprocess.TimeoutExpired as exc:
        timed_out = True
        returncode = 124
        stdout_txt = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        stderr_txt = ((exc.stderr or "") if isinstance(exc.stderr, str) else "") + "\nTimeoutExpired"
    except Exception as exc:
        returncode = 1
        stderr_txt = f"{type(exc).__name__}: {exc}"
    wall_time = time.perf_counter() - t0

    stdout_path = logs_dir / f"{safe_label}.stdout.log"
    stderr_path = logs_dir / f"{safe_label}.stderr.log"
    write_utf8_text(stdout_path, stdout_txt)
    write_utf8_text(stderr_path, stderr_txt)

    known_pnames = {p.name.lower() for p in spec.params}
    metrics, reported_params, stability = _parse_outputs_and_stability(stdout_txt, stderr_txt, sandbox_dir, known_pnames)
    fail_kind, fail_detail = _classify_execution_failure(returncode, stderr_txt, timed_out)

    return SolverRunRecord(
        candidate=label,
        script_rel=f"vl4_sandbox/{safe_label}/{spec.script_path.name}",
        sha256=digest_file(patched_path),
        command=display_cmd,
        executed=not timed_out,
        returncode=returncode,
        wall_time_sec=wall_time,
        stdout_log=f"/app/work/vl4_logs/{safe_label}.stdout.log",
        stderr_log=f"/app/work/vl4_logs/{safe_label}.stderr.log",
        metrics=metrics,
        reported_params=reported_params,
        stability_diagnostics=stability,
        stdout_preview=stdout_txt[:1800],
        stderr_preview=stderr_txt[:1200],
        failure_kind=fail_kind,
        failure_detail=fail_detail,
        is_counterfactual=True,
        base_candidate=spec.candidate_id,
        override_args=applied,
    )


def parse_counterfactual_spec(spec_text: str, case_root: Path) -> tuple[str, Path, list[str]]:
    """Parse 'label::relative_script.py --flag val' into (label, script_path, args)."""
    if "::" in spec_text:
        label, cmd_part = spec_text.split("::", 1)
    else:
        label, cmd_part = "counterfactual_run", spec_text
    tokens = shlex.split(cmd_part.strip())
    if not tokens:
        raise ValueError("empty counterfactual spec")
    script_rel = tokens[0]
    candidate_path = (case_root / script_rel).resolve()
    if not candidate_path.is_file():
        matches = [p for p in case_root.rglob("*.py") if p.name == Path(script_rel).name]
        if not matches:
            raise FileNotFoundError(f"candidate script not found: {script_rel}")
        candidate_path = matches[0]
    return label.strip() or f"{candidate_path.stem}__override", candidate_path, tokens[1:]
