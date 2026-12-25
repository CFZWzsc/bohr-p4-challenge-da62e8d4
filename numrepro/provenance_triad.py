"""Three-column parameter provenance triad (paper / repo_default / actual_runtime) & live environment probe."""
from __future__ import annotations

import ast
import importlib.metadata
import os
import platform
import re
from pathlib import Path
from typing import Any

from .manuscript_extractor import ManuscriptArchive

_PARAM_NAMES = frozenset({
    "dt", "h", "step_size", "time_step", "t_end", "t_max",
    "omega", "omega0", "gamma", "zeta", "damping", "mass", "k",
    "lr", "learning_rate", "epochs", "batch_size", "seed",
    "tol", "rtol", "atol", "n_steps", "max_iter", "n_iter",
    "alpha", "beta", "lambda", "sigma", "dx", "nx", "nt",
    "cfl", "nu", "mu", "eps", "kappa", "theta", "n_samples", "order",
})
_PAPER_PARAM_RX = re.compile(
    r"(?i)\b(" + "|".join(sorted(_PARAM_NAMES, key=len, reverse=True)) + r")\b\s*(?:=|:|of)\s*([-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?|[a-zA-Z0-9_\-\.]+)"
)
_ENV_VER_RX = re.compile(r"(?i)\b(python|numpy|scipy|torch|jax|sklearn|scikit-learn)\s*(?:==|>=|v)?\s*(\d+\.\d+(?:\.\d+)?)\b")
_DIST_MAP = (
    ("numpy", "numpy"),
    ("scipy", "scipy"),
    ("pandas", "pandas"),
    ("sklearn", "scikit-learn"),
    ("torch", "torch"),
    ("fitz", "PyMuPDF"),
    ("pypdf", "pypdf"),
)


class RuntimeInventory:
    """Probes live execution environment and compares against manuscript-declared versions."""

    @staticmethod
    def capture(archive: ManuscriptArchive) -> dict[str, Any]:
        pkgs: dict[str, str] = {}
        for key_name, dist_name in _DIST_MAP:
            try:
                pkgs[key_name] = str(importlib.metadata.version(dist_name))
            except Exception:  # noqa: BLE001
                pkgs[key_name] = "not_installed"

        actual = {
            "python_version": platform.python_version(),
            "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "cpu_count": os.cpu_count() or 1,
            "python_hash_seed": "0",
            "packages": pkgs,
        }

        declared: dict[str, str] = {}
        mismatches: list[dict[str, str]] = []
        for rel, txt in archive.texts_by_rel.items():
            if rel.endswith((".md", ".txt", ".pdf")):
                for m in _ENV_VER_RX.finditer(txt):
                    lib = m.group(1).lower().replace("scikit-learn", "sklearn")
                    declared.setdefault(lib, m.group(2))

        for lib, p_ver in declared.items():
            act_ver = actual["python_version"] if lib == "python" else pkgs.get(lib, "not_installed")
            if act_ver == "not_installed" or not str(act_ver).startswith(p_ver.split(".")[0]):
                mismatches.append({
                    "component": lib,
                    "paper_declared": p_ver,
                    "actual_runtime": str(act_ver),
                    "severity": "major" if act_ver == "not_installed" else "version_drift",
                })
            elif not str(act_ver).startswith(p_ver):
                mismatches.append({
                    "component": lib,
                    "paper_declared": p_ver,
                    "actual_runtime": str(act_ver),
                    "severity": "minor_version_diff",
                })

        return {
            "actual_runtime": actual,
            "paper_declared_env": declared,
            "env_mismatches": mismatches,
            "declared_resources_yaml": archive.env_resources,
        }


class ParameterTriadBuilder:
    """Constructs the 3-column provenance table: paper_declared / repo_default / actual_runtime."""

    def build(self, archive: ManuscriptArchive, candidate_files: list[tuple[str, Path]]) -> dict[str, Any]:
        paper_params: dict[str, dict[str, str]] = {}
        # 1. Explicit case.json paper_parameters if supplied
        raw_pp = archive.case_obj.get("paper_parameters")
        if isinstance(raw_pp, dict):
            for k, v in raw_pp.items():
                paper_params[str(k).lower()] = {"value": str(v), "source": "case.json"}

        # 2. Extract from manuscript Markdown/TXT/PDF files (never from candidate .py files!)
        for rel, txt in archive.texts_by_rel.items():
            if rel.endswith((".py", "#decoded")) or rel == "case.json":
                continue
            if rel.endswith((".md", ".txt", ".pdf")):
                for m in _PAPER_PARAM_RX.finditer(txt):
                    k = m.group(1).lower()
                    v = m.group(2).rstrip(".,;)")
                    if k not in paper_params:
                        paper_params[k] = {"value": v, "source": rel, "quote": re.sub(r"\s+", " ", m.group(0))}

        # 3. Extract repo defaults via AST from each candidate .py script
        per_candidate_triads: dict[str, list[dict[str, Any]]] = {}
        mismatches: list[dict[str, Any]] = []

        for cname, cpath in candidate_files:
            rel = cpath.relative_to(archive.input_root).as_posix()
            repo_defaults = self._extract_py_defaults(cpath)
            all_keys = sorted(set(paper_params.keys()) | set(repo_defaults.keys()))
            rows: list[dict[str, Any]] = []
            for k in all_keys:
                p_entry = paper_params.get(k)
                p_val = p_entry["value"] if p_entry else "not_reported"
                r_val = repo_defaults.get(k, "not_reported")
                # Actual runtime executes candidate with its own default unless CLI override exists
                a_val = r_val if r_val != "not_reported" else p_val
                flag = "aligned"
                if p_val == "not_reported" and r_val != "not_reported":
                    flag = "paper_not_reported_using_repo_default"
                elif p_val != "not_reported" and r_val == "not_reported":
                    flag = "repo_default_not_found"
                elif not self._vals_equivalent(p_val, r_val):
                    flag = "param_source_mismatch"
                    mismatches.append({
                        "candidate": cname,
                        "parameter": k,
                        "paper_declared": p_val,
                        "repo_default": r_val,
                        "actual_runtime": a_val,
                        "paper_source": p_entry.get("source", "") if p_entry else "",
                        "code_source": rel,
                        "flag": "param_source_mismatch",
                    })
                rows.append({
                    "parameter": k,
                    "paper_declared": p_val,
                    "repo_default": r_val,
                    "actual_runtime": a_val,
                    "flag": flag,
                    "paper_source": p_entry.get("source", "not_reported") if p_entry else "not_reported",
                    "code_source": rel if r_val != "not_reported" else "not_reported",
                })
            per_candidate_triads[cname] = rows

        return {
            "paper_parameters_found": paper_params,
            "by_candidate": per_candidate_triads,
            "mismatches": mismatches,
            "mismatch_count": len(mismatches),
        }

    @staticmethod
    def _extract_py_defaults(py_path: Path) -> dict[str, str]:
        defaults: dict[str, str] = {}
        try:
            tree = ast.parse(py_path.read_text(encoding="utf-8-sig", errors="replace"))
        except SyntaxError:
            return defaults

        def _const_str(node: ast.AST) -> str | None:
            if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str, bool)):
                return str(node.value)
            if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
                return f"-{node.operand.value}"
            return None

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                val = _const_str(node.value)
                if val is not None:
                    for tgt in node.targets:
                        if isinstance(tgt, ast.Name):
                            nm = tgt.id.lower()
                            if nm in _PARAM_NAMES:
                                defaults.setdefault(nm, val)
                elif isinstance(node.value, ast.Dict):
                    for k_node, v_node in zip(node.value.keys, node.value.values):
                        if isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
                            nm = k_node.value.strip().lower()
                            v_str = _const_str(v_node)
                            if nm in _PARAM_NAMES and v_str is not None:
                                defaults.setdefault(nm, v_str)
            elif isinstance(node, ast.FunctionDef):
                arg_names = [a.arg.lower() for a in node.args.args]
                defs = node.args.defaults
                if defs:
                    for nm, dnode in zip(arg_names[-len(defs):], defs):
                        val = _const_str(dnode)
                        if val is not None and nm in _PARAM_NAMES:
                            defaults.setdefault(nm, val)
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
                flag_name = ""
                for arg_node in node.args:
                    if isinstance(arg_node, ast.Constant) and isinstance(arg_node.value, str) and arg_node.value.startswith("-"):
                        flag_name = arg_node.value.lstrip("-").replace("-", "_").lower()
                if flag_name in _PARAM_NAMES:
                    for kw in node.keywords:
                        if kw.arg == "default":
                            v_str = _const_str(kw.value)
                            if v_str is not None:
                                defaults.setdefault(flag_name, v_str)
        return defaults

    @staticmethod
    def _vals_equivalent(a: str, b: str) -> bool:
        if a.strip().lower() == b.strip().lower():
            return True
        try:
            return abs(float(a) - float(b)) <= 1e-12
        except ValueError:
            return False
