#!/usr/bin/env python3
"""Container 3-state entrypoint adapter invoking bin/repro_runner.py."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

from bin.repro_runner import execute_scan  # noqa: E402


def _parse_kv_flags(argv: list[str]) -> tuple[Path | None, Path | None, Path]:
    case_f: Path | None = None
    in_d: Path | None = None
    out_p = Path("/app/output/result.json")
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--case" and i + 1 < len(argv):
            case_f = Path(argv[i + 1])
            i += 2
        elif tok == "--input" and i + 1 < len(argv):
            in_d = Path(argv[i + 1])
            i += 2
        elif tok in ("--output", "--out") and i + 1 < len(argv):
            out_p = Path(argv[i + 1])
            i += 2
        else:
            i += 1
    return case_f, in_d, out_p


def run_adapter() -> int:
    case_f, in_d, out_p = _parse_kv_flags(sys.argv[1:])
    target_dir = out_p.parent if out_p.suffix.lower() == ".json" else out_p
    target_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="repro_3state_") as tmp:
        wdir = Path(tmp)
        source_dir = in_d if in_d is not None else (case_f.parent if (case_f and case_f.is_file()) else wdir / "absent_dir")
        info = execute_scan(source_dir, wdir, target_dir)
        emitted = target_dir / "result.json"
        if out_p.suffix.lower() == ".json" and emitted.is_file() and emitted.resolve() != out_p.resolve():
            out_p.write_text(emitted.read_text(encoding="utf-8"), encoding="utf-8")
        sys.stdout.write(json.dumps(info, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_adapter())
