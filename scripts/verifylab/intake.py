"""Multi-topology case discovery, guarded corpus harvesting, missing-asset detection, and verbatim anchor indexing."""

from __future__ import annotations

import importlib
import json
import re
import shutil
import subprocess
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .records import (
    ContractFieldSpec,
    ContractSlotKind,
    CorpusDoc,
    QuoteAnchor,
    clip_verbatim_quote,
    digest_bytes,
)

TEXT_SUFFIXES: frozenset[str] = frozenset({
    ".md", ".txt", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".csv", ".tsv", ".py", ".tex", ".rst", ".html", ".xml", ".r", ".jl", ".m",
})

SKIP_BASENAMES: frozenset[str] = frozenset({
    "case.json",
    "input.json",
    "task.md",
    "task.txt",
    "target-fields.json",
})

_ABSENT_PHRASE_RE = re.compile(
    r"\b(?:not\s+(?:bundled|included|provided|supplied|available|accessible|public|released|shared|present)"
    r"|unbundled|unavailable|inaccessible|omitted\s+from|absent\s+from|missing\s+from|cannot\s+be\s+(?:accessed|verified|computed))\b"
    r"|(?:未提供|缺失|未包含|未附带|不在包内|不可用|不可访问|无法获取)",
    re.I,
)

_ASSET_NOUN_RE = re.compile(
    r"\b(?:data(?:set)?s?|traces?|thermocouple|sensor|measurements?|experimental|laboratory|lab|hplc|"
    r"raw|calibration|benchmark|pmlb|corpus|weights?|checkpoints?|archive|logs?|curves?|observations?|ground\s+truth|files?|artifacts?)\b"
    r"|(?:原始数据|实验数据|实验测量|曲线|数据集|标定|日志|权重|附件)",
    re.I,
)

_PRIVATE_REPO_RE = re.compile(
    r"\b(?:private\s+(?:git\s+)?repo(?:sitory)?|closed[- ]source\s+(?:repo(?:sitory)?|code(?:base)?))\b"
    r"|\b(?:original|author(?:'s)?|upstream|external|companion|laboratory)\s+(?:[A-Za-z0-9_\-]+\s+){0,3}"
    r"(?:git\s+)?(?:repo(?:sitory)?|code(?:base)?|github|source\s+code|weights?|checkpoints?)"
    r"[^.;\n]{0,90}\b(?:not\s+(?:bundled|included|provided|supplied|available|accessible|public)|private|absent|missing|omitted|unavailable|inaccessible)\b"
    r"|(?:私有仓库|原作者(?:仓库|代码库)|外部(?:仓库|代码库))[^。；\n]{0,35}(?:未提供|缺失|不可访问|不在包内|不可用|不公开)",
    re.I,
)

_NOT_REPORTED_RE = re.compile(
    r"\b(?:not\s+(?:reported|disclosed|specified|stated)|unreported)\b|(?:未报告|未披露|未说明)",
    re.I,
)

_REPORTABLE_TOPIC_RE = re.compile(
    r"\b(?:seed|hardware|gpu|cpu|os|compiler|version|tolerance|parameter|hyperparameter|uncertainty|"
    r"measurement|calibration|thermocouple|dataset|repository|commit|license|split|preprocessing|solver|error|variance|std)\b"
    r"|(?:种子|硬件|版本|容差|参数|数据|仓库|许可证|切分|误差|实验)",
    re.I,
)


@dataclass(slots=True)
class LoadedWorkspace:
    case_state: str  # "ok" | "missing" | "empty" | "corrupt"
    case_path: Path | None
    case_root: Path | None
    case_data: dict[str, Any]
    case_id: str
    task_instruction: str
    task_md_text: str
    contract_specs: list[ContractFieldSpec]
    documents: list[CorpusDoc] = field(default_factory=list)
    anchors: list[QuoteAnchor] = field(default_factory=list)
    candidate_scripts: list[Path] = field(default_factory=list)
    tolerance_docs: list[CorpusDoc] = field(default_factory=list)
    target_fields: list[dict[str, Any]] = field(default_factory=list)
    missing_assets: list[dict[str, str]] = field(default_factory=list)
    unreadable_pdfs: list[dict[str, str]] = field(default_factory=list)
    parse_error: str = ""


def _iter_sorted_files(root: Path) -> Iterator[Path]:
    if not root.is_dir():
        return
    for item in sorted(root.rglob("*")):
        if not item.is_file():
            continue
        if any(part == "__pycache__" or part.startswith(".") for part in item.relative_to(root).parts):
            continue
        if item.suffix.lower() in {".pyc", ".pyo"}:
            continue
        yield item


def resolve_case_descriptor(
    input_dir: Path | None,
    case_file: Path | None,
) -> tuple[str, Path | None, Path | None, dict[str, Any], str]:
    """Support 4 topologies: /input/case.json, /input/input.json, nested cases/*/input.json, and --case <file>."""
    chosen: Path | None = None
    if case_file is not None:
        if not case_file.is_file():
            return (
                "missing",
                None,
                case_file.parent if case_file.parent.is_dir() else None,
                {},
                "specified --case file does not exist",
            )
        chosen = case_file
    elif input_dir is not None and input_dir.is_dir():
        for name in ("case.json", "input.json"):
            direct = input_dir / name
            if direct.is_file():
                chosen = direct
                break
        if chosen is None:
            nested = [
                p for p in _iter_sorted_files(input_dir)
                if p.name.lower() in {"case.json", "input.json"}
            ]
            if nested:
                nested.sort(
                    key=lambda p: (
                        len(p.relative_to(input_dir).parts),
                        0 if p.name.lower() == "case.json" else 1,
                        p.as_posix(),
                    )
                )
                chosen = nested[0]
    else:
        return "missing", None, None, {}, "input directory does not exist"

    if chosen is None:
        return "missing", None, input_dir, {}, "no case.json or input.json discovered under input directory"

    try:
        parsed = json.loads(chosen.read_text(encoding="utf-8"))
    except Exception as exc:
        return "corrupt", chosen, chosen.parent, {}, f"failed to parse case JSON: {type(exc).__name__}"

    if not isinstance(parsed, dict):
        return "corrupt", chosen, chosen.parent, {}, "case descriptor root is not a JSON object"
    if not parsed:
        return "empty", chosen, chosen.parent, {}, "case descriptor JSON object is empty"
    return "ok", chosen, chosen.parent, parsed, ""


def route_contract_slot(key_name: str, declared_type: str = "", output_path: str = "") -> ContractSlotKind:
    low = (key_name or "").strip().lower()
    dtype = (declared_type or "").strip().lower()
    if dtype == "path" or output_path:
        return ContractSlotKind.PATH_FILE

    match low:
        case k if any(t in k for t in ("provenance_and_changes", "render_and_version_log", "change_log", "modification", "changelog")):
            return ContractSlotKind.CHANGE_LOG
        case k if "editable_source" in k:
            return ContractSlotKind.EDITABLE
        case k if any(t in k for t in ("compliance_check", "export_check")):
            return ContractSlotKind.COMPLIANCE
        case k if any(t in k for t in ("page_evidence_map", "evidence_map", "content_map")):
            return ContractSlotKind.EVIDENCE_MAP
        case k if any(t in k for t in ("status_reason",)):
            return ContractSlotKind.STATUS_REASON
        case k if any(t in k for t in ("case_id", "case_identifier")):
            return ContractSlotKind.CASE_ID
        case k if any(t in k for t in ("answer_status", "status", "state")):
            return ContractSlotKind.STATUS
        case k if any(t in k for t in ("synthetic_boundary", "scope_boundary", "scope_limit", "disclaimer", "boundary")):
            return ContractSlotKind.BOUNDARY
        case k if any(t in k for t in ("parameter_triad", "parameter_comparison", "parameter_reconciliation", "parameter_alignment", "parameter_table", "method_param", "param")):
            return ContractSlotKind.PARAMETERS
        case k if any(t in k for t in ("environment_inventory", "environment_snapshot", "environment_check", "runtime_snapshot", "environment", "runtime", "env_")):
            return ContractSlotKind.ENVIRONMENT
        case k if any(t in k for t in ("candidate_run", "candidate_execution", "solver_run", "method_run", "method_execution", "execution_log", "execution_record", "runs")):
            return ContractSlotKind.CANDIDATES
        case k if any(t in k for t in (
            "tolerance_comparison", "tolerance_evaluation", "metric_comparison", "metrics_comparison",
            "benchmark_comparison", "result_comparison", "comparison_table", "metric_evaluation",
            "metric_check", "verification_matrix", "tolerance",
        )):
            return ContractSlotKind.TOLERANCES
        case k if any(t in k for t in ("discrepancy_attribution", "deviation_attribution", "difference_attribution", "root_cause", "attribution")):
            return ContractSlotKind.ATTRIBUTIONS
        case k if any(t in k for t in ("unanswered",)):
            return ContractSlotKind.UNANSWERED
        case k if any(t in k for t in ("uncertain", "exception", "limit", "open_question", "conflict", "human_review", "missing_asset")):
            return ContractSlotKind.UNCERTAINTY
        case k if any(t in k for t in ("evidence", "anchor", "locator", "citation", "provenance", "sources")):
            return ContractSlotKind.EVIDENCE
        case k if any(t in k for t in ("claim", "finding", "assertion", "conclusion")):
            return ContractSlotKind.CLAIMS
        case k if any(t in k for t in ("answer", "qa")):
            return ContractSlotKind.ANSWERS
        case k if any(t in k for t in ("artifact",)):
            return ContractSlotKind.ARTIFACTS
        case k if any(t in k for t in ("export",)):
            return ContractSlotKind.EXPORTS
        case k if any(t in k for t in ("coverage", "scope", "read_scope")):
            return ContractSlotKind.COVERAGE
        case k if any(t in k for t in ("quality", "score")):
            return ContractSlotKind.QUALITY
        case k if any(t in k for t in ("metadata", "publication_info")):
            return ContractSlotKind.METADATA
        case k if k == "source":
            return ContractSlotKind.SOURCE
        case k if any(t in k for t in ("summary", "abstract", "overview")):
            return ContractSlotKind.SUMMARY
        case k if any(t in k for t in ("result", "deliverable", "report", "method_comparison", "reproduction_plan")):
            return ContractSlotKind.RESULT
        case _:
            return ContractSlotKind.GENERIC


def parse_output_contract(case_data: dict[str, Any]) -> list[ContractFieldSpec]:
    raw = case_data.get("output_contract")
    specs: list[ContractFieldSpec] = []

    def _add(name: str, dtype: str, desc: str, out_path: str) -> None:
        clean_name = name.strip()
        if not clean_name:
            return
        specs.append(
            ContractFieldSpec(
                name=clean_name,
                declared_type=dtype,
                description=desc,
                output_path=out_path,
                slot_kind=route_contract_slot(clean_name, dtype, out_path),
            )
        )

    match raw:
        case {"properties": dict() as props}:
            for k, v in props.items():
                if isinstance(v, dict):
                    _add(str(k), str(v.get("type") or ""), str(v.get("description") or ""), str(v.get("path") or ""))
                else:
                    _add(str(k), "", str(v or ""), "")
        case dict():
            for k, v in raw.items():
                if isinstance(v, dict):
                    _add(
                        str(k),
                        str(v.get("type") or ""),
                        str(v.get("description") or v.get("desc") or ""),
                        str(v.get("path") or v.get("file") or ""),
                    )
                else:
                    desc = str(v or "")
                    inferred_path = ""
                    m_path = re.search(r"(/app/output/[\w.\-/]+|\b[\w\-]+\.(?:md|json|csv|txt)\b)", desc)
                    if m_path and ("file" in desc.lower() or "path" in desc.lower() or "/app/output/" in desc):
                        inferred_path = m_path.group(1)
                    _add(str(k), "path" if inferred_path else "", desc, inferred_path)
        case list():
            for entry in raw:
                match entry:
                    case str():
                        _add(entry, "", "", "")
                    case dict():
                        nm = str(entry.get("name") or entry.get("key") or entry.get("field") or "")
                        _add(
                            nm,
                            str(entry.get("type") or ""),
                            str(entry.get("description") or ""),
                            str(entry.get("path") or entry.get("file") or ""),
                        )
        case _:
            pass

    return specs


def _extract_pdf_streams_stdlib(raw_pdf: bytes) -> str:
    fragments: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", raw_pdf, re.S):
        stream_bytes = match.group(1)
        try:
            unpacked = zlib.decompress(stream_bytes)
        except Exception:
            unpacked = stream_bytes
        decoded = unpacked.decode("latin-1", errors="ignore")
        for lit in re.finditer(r"\((?:\\.|[^()\\])*\)", decoded):
            token = (
                lit.group(0)[1:-1]
                .replace(r"\(", "(")
                .replace(r"\)", ")")
                .replace(r"\\", "\\")
            )
            if token.strip():
                fragments.append(token)
        fragments.append("\n")
    return re.sub(r"[ \t]{2,}", " ", " ".join(fragments)).strip()


def extract_pdf_text(path: Path) -> tuple[str, str]:
    """Extract PDF text via guarded optional packages, pdftotext, or stdlib FlateDecode fallback."""
    try:
        fitz_mod = importlib.import_module("fitz")
        with fitz_mod.open(str(path)) as doc:
            pages = [page.get_text("text") or "" for page in doc]
        joined = "\n\n".join(p.strip() for p in pages if p.strip())
        if joined:
            return joined, ""
    except Exception:
        pass

    try:
        pypdf_mod = importlib.import_module("pypdf")
        reader = pypdf_mod.PdfReader(str(path))
        pages = [(pg.extract_text() or "").strip() for pg in reader.pages]
        joined = "\n\n".join(p for p in pages if p)
        if joined:
            return joined, ""
    except Exception:
        pass

    try:
        plumber_mod = importlib.import_module("pdfplumber")
        with plumber_mod.open(str(path)) as pdf:
            pages = [(pg.extract_text() or "").strip() for pg in pdf.pages]
        joined = "\n\n".join(p for p in pages if p)
        if joined:
            return joined, ""
    except Exception:
        pass

    if shutil.which("pdftotext"):
        try:
            proc = subprocess.run(
                ["pdftotext", str(path), "-"],
                capture_output=True,
                text=True,
                timeout=20,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip(), ""
        except Exception:
            pass

    try:
        text = _extract_pdf_streams_stdlib(path.read_bytes())
        if len(re.findall(r"[A-Za-z0-9\u4e00-\u9fff]{2,}", text)) >= 3:
            return text, ""
    except Exception:
        pass

    return "", "pdf_no_text_layer"


def _extract_docx_or_xlsx(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".docx":
        try:
            docx_mod = importlib.import_module("docx")
            doc = docx_mod.Document(str(path))
            return "\n\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())
        except Exception:
            return ""
    if ext == ".xlsx":
        try:
            xl_mod = importlib.import_module("openpyxl")
            wb = xl_mod.load_workbook(str(path), data_only=True, read_only=True)
            rows: list[str] = []
            for sheet in wb.sheetnames[:6]:
                ws = wb[sheet]
                rows.append(f"## Sheet: {sheet}")
                for idx, row in enumerate(ws.iter_rows(values_only=True)):
                    if idx >= 80:
                        break
                    cells = [str(c) for c in row if c is not None]
                    if cells:
                        rows.append(" | ".join(cells))
            wb.close()
            return "\n".join(rows)
        except Exception:
            return ""
    return ""


def _split_numbered_paragraphs(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    blocks: list[tuple[int, str]] = []
    start_line = 0
    buf: list[str] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped:
            if buf:
                blocks.append((start_line, " ".join(buf)))
                buf.clear()
            continue
        if stripped.startswith("#"):
            if buf:
                blocks.append((start_line, " ".join(buf)))
                buf.clear()
            blocks.append((idx, stripped))
            continue
        is_bullet = bool(re.match(r"^(?:[-*+]|\d+[.)])\s+", stripped))
        if is_bullet:
            if buf:
                blocks.append((start_line, " ".join(buf)))
                buf.clear()
            blocks.append((idx, stripped))
            continue
        if not buf:
            start_line = idx
        buf.append(stripped)
        if stripped.endswith(("。", "！", "？")):
            blocks.append((start_line, " ".join(buf)))
            buf.clear()
    if buf:
        blocks.append((start_line, " ".join(buf)))
    return blocks


def _is_tolerance_doc(doc: CorpusDoc) -> bool:
    low_name = doc.basename.lower()
    if any(tok in low_name for tok in ("tol", "spec", "metric", "benchmark", "reference", "config", "param")):
        if doc.ext == ".json" and isinstance(doc.parsed_json, (dict, list)):
            return True
    if doc.ext == ".json" and isinstance(doc.parsed_json, dict):
        keys = {str(k).lower() for k in doc.parsed_json.keys()}
        if keys & {"tolerances", "metrics", "reference_metrics", "atol", "rtol", "references", "expected"}:
            return True
    return False


def _is_candidate_script(path: Path, case_root: Path) -> bool:
    if path.suffix.lower() != ".py":
        return False
    low = path.name.lower()
    if low in {"__init__.py", "setup.py", "conftest.py"} or low.startswith("test_"):
        return False
    rel_parts = [p.lower() for p in path.relative_to(case_root).parts[:-1]]
    if any(p in {"work", "output", "__pycache__"} for p in rel_parts):
        return False
    return True


def _filter_pure_helper_modules(scripts: list[Path]) -> list[Path]:
    """Skip pure utility .py modules imported by sibling scripts when they contain no CLI/output entrypoint."""
    if len(scripts) <= 1:
        return scripts
    sources = {p: p.read_text(encoding="utf-8", errors="replace") for p in scripts}
    keep: list[Path] = []
    for sp in scripts:
        stem = sp.stem
        src = sources[sp]
        has_entry = bool(
            re.search(r"if\s+__name__\s*==\s*['\"]__main__['\"]|\bprint\s*\(|\bjson\.dump|\bwrite_text\s*\(", src)
        )
        imported_elsewhere = any(
            other != sp and re.search(rf"\b(?:import|from)\s+{re.escape(stem)}\b", other_src)
            for other, other_src in sources.items()
        )
        if imported_elsewhere and not has_entry:
            continue
        keep.append(sp)
    return keep or scripts


def _detect_missing_assets(docs: list[CorpusDoc], task_text: str) -> list[dict[str, str]]:
    """Detect missing external assets, private/absent repos, and explicitly unreported protocol items."""
    found: list[dict[str, str]] = []
    seen_loc: set[tuple[str, str]] = set()
    sources: list[tuple[str, str]] = [(d.rel_path, d.text) for d in docs if d.ext != ".py"]
    if task_text.strip():
        sources.append(("task.md", task_text))

    def _add(kind: str, loc: str, line: str, resolution: str) -> None:
        sig = (kind, loc)
        if sig in seen_loc or len(found) >= 10:
            return
        seen_loc.add(sig)
        found.append({
            "kind": kind,
            "item": loc,
            "detail": clip_verbatim_quote(line, 200),
            "resolution": resolution,
        })

    for src_name, body in sources:
        for line_no, raw_line in enumerate(body.splitlines(), start=1):
            line = raw_line.strip()
            if len(line) < 10 or line.startswith("#"):
                continue
            loc = f"{src_name}:L{line_no}"
            if _PRIVATE_REPO_RE.search(line):
                _add(
                    "author_repository_absent",
                    loc,
                    line,
                    "Preserved as absent/private without fabricating upstream repository artifacts.",
                )
            if _ABSENT_PHRASE_RE.search(line) and _ASSET_NOUN_RE.search(line):
                _add(
                    "original_dataset_absent",
                    loc,
                    line,
                    "Preserved as unbundled/absent without fabricating substitute experimental datasets.",
                )
            elif _NOT_REPORTED_RE.search(line) and _REPORTABLE_TOPIC_RE.search(line):
                _add(
                    "manuscript_item_not_reported",
                    loc,
                    line,
                    "Preserved as not_reported rather than guessing missing manuscript details.",
                )
    return found


def harvest_workspace(input_dir: Path | None, case_file: Path | None) -> LoadedWorkspace:
    state, cpath, croot, cdata, perr = resolve_case_descriptor(input_dir, case_file)
    case_id = str(cdata.get("case_id") or (cpath.parent.name if cpath else "") or "")
    task_instruction = str(cdata.get("task_instruction") or cdata.get("prompt") or cdata.get("question") or "")
    specs = parse_output_contract(cdata)

    ws = LoadedWorkspace(
        case_state=state,
        case_path=cpath,
        case_root=croot,
        case_data=cdata,
        case_id=case_id,
        task_instruction=task_instruction,
        task_md_text="",
        contract_specs=specs,
        parse_error=perr,
    )
    if croot is None or not croot.is_dir():
        return ws

    raw_scripts: list[Path] = []
    for fpath in _iter_sorted_files(croot):
        rel = fpath.relative_to(croot).as_posix()
        base_low = fpath.name.lower()
        ext = fpath.suffix.lower()

        if base_low in {"task.md", "task.txt"}:
            ws.task_md_text = fpath.read_text(encoding="utf-8", errors="replace")
            if not ws.task_instruction:
                ws.task_instruction = clip_verbatim_quote(ws.task_md_text, 400)
            continue

        if base_low == "target-fields.json":
            try:
                tf_raw = json.loads(fpath.read_text(encoding="utf-8"))
                if isinstance(tf_raw, list):
                    ws.target_fields = [x for x in tf_raw if isinstance(x, dict)]
                elif isinstance(tf_raw, dict):
                    arr = tf_raw.get("fields") or tf_raw.get("target_fields") or []
                    if isinstance(arr, list):
                        ws.target_fields = [x for x in arr if isinstance(x, dict)]
            except Exception:
                pass
            continue

        if (
            base_low in SKIP_BASENAMES
            or base_low.startswith("vl4_")
            or base_low.endswith(".example.json")
            or fpath == cpath
        ):
            continue

        raw_bytes = fpath.read_bytes()
        sha = digest_bytes(raw_bytes)
        text = ""
        unreadable = ""
        parsed_json: Any = None

        match ext:
            case ".pdf":
                text, unreadable = extract_pdf_text(fpath)
                if unreadable:
                    ws.unreadable_pdfs.append({"file": rel, "reason": unreadable})
            case ".docx" | ".xlsx":
                text = _extract_docx_or_xlsx(fpath)
            case _ if ext in TEXT_SUFFIXES:
                text = raw_bytes.decode("utf-8", errors="replace")
                if ext == ".json":
                    try:
                        parsed_json = json.loads(text)
                    except Exception:
                        parsed_json = None
            case _:
                continue

        doc = CorpusDoc(
            rel_path=rel,
            basename=fpath.name,
            ext=ext,
            sha256=sha,
            size_bytes=len(raw_bytes),
            text=text,
            lines=text.splitlines(),
            paragraphs=_split_numbered_paragraphs(text),
            parsed_json=parsed_json,
            unreadable_reason=unreadable,
        )
        ws.documents.append(doc)
        if _is_tolerance_doc(doc):
            ws.tolerance_docs.append(doc)
        if _is_candidate_script(fpath, croot):
            raw_scripts.append(fpath)

    ws.candidate_scripts = _filter_pure_helper_modules(raw_scripts)

    anchor_seq = 0
    for doc in ws.documents:
        if not doc.text.strip():
            continue
        for start_line, para in doc.paragraphs:
            anchor_seq += 1
            ws.anchors.append(
                QuoteAnchor(
                    anchor_id=f"P{anchor_seq:03d}",
                    source_file=doc.rel_path,
                    line_no=start_line,
                    locator=f"{doc.rel_path}:L{start_line}",
                    quote=clip_verbatim_quote(para, 260),
                )
            )

    ws.missing_assets = _detect_missing_assets(ws.documents, ws.task_md_text)
    return ws
