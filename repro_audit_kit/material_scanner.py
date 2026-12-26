"""Deterministic input corpus inventory, safe PDF/text extraction, and code inspection."""

from __future__ import annotations

import ast
import csv
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
from typing import Any
import zlib

from .schema_types import CandidateMethodInfo, FileManifestEntry, ParagraphUnit, scrub_sensitive_text

_IGNORED_NAMES = frozenset({".ds_store", "thumbs.db", "desktop.ini"})
_TEXT_EXTS = frozenset({".md", ".txt", ".tex", ".rst", ".log", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg"})
_CODE_EXTS = frozenset({".py", ".sh", ".r", ".jl", ".m"})
_TOL_HINT_RE = re.compile(r"(?:atol|rtol|tol(?:erance)?|容差|误差|±)\s*[:=：]?\s*([0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?%?)", re.I)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _classify_extension(suffix: str) -> str:
    match suffix.lower():
        case ".pdf":
            return "pdf_document"
        case ".md" | ".txt" | ".tex" | ".rst":
            return "paper_text"
        case ".json" | ".yaml" | ".yml" | ".toml" | ".ini" | ".cfg":
            return "config_or_spec"
        case ".csv" | ".tsv":
            return "tabular_data"
        case ".py" | ".sh" | ".r" | ".jl" | ".m":
            return "candidate_code"
        case ".docx" | ".xlsx" | ".pptx":
            return "office_document"
        case _:
            return "other_artifact"


def _extract_pdf_via_stdlib_streams(pdf_bytes: bytes) -> list[tuple[int, str]]:
    """Dependency-free fallback extracting literal strings from FlateDecode PDF streams."""
    stream_re = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.S)
    text_blocks: list[str] = []
    for match_obj in stream_re.finditer(pdf_bytes):
        blob = match_obj.group(1)
        decoded_chunk = blob
        try:
            decoded_chunk = zlib.decompress(blob)
        except zlib.error:
            pass
        if b"BT" not in decoded_chunk or b"Tj" not in decoded_chunk and b"TJ" not in decoded_chunk:
            continue
        raw_tokens = re.findall(rb"\(([^()\\]*(?:\\.[^()\\]*)*)\)", decoded_chunk)
        pieces: list[str] = []
        for tok in raw_tokens:
            unescaped = tok.replace(rb"\(", b"(").replace(rb"\)", b")").replace(rb"\n", b" ").replace(rb"\\", b"\\")
            txt = unescaped.decode("utf-8", errors="ignore").strip()
            if txt:
                pieces.append(txt)
        if pieces:
            text_blocks.append(" ".join(pieces))
    if not text_blocks:
        return []
    return [(idx + 1, blk) for idx, blk in enumerate(text_blocks)]


def extract_pdf_pages(path: Path) -> tuple[list[tuple[int, str]], str]:
    """Extract PDF page text using guarded optional libraries with stdlib fallback."""
    try:
        import fitz  # type: ignore

        pages: list[tuple[int, str]] = []
        with fitz.open(str(path)) as doc:
            for idx, page in enumerate(doc, start=1):
                txt = (page.get_text("text") or "").strip()
                if txt:
                    pages.append((idx, txt))
        if pages:
            return pages, "pymupdf"
    except ImportError:
        pass
    except Exception:
        pass

    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = []
        for idx, page in enumerate(reader.pages, start=1):
            txt = (page.extract_text() or "").strip()
            if txt:
                pages.append((idx, txt))
        if pages:
            return pages, "pypdf"
    except ImportError:
        pass
    except Exception:
        pass

    pdftotext_bin = shutil.which("pdftotext")
    if pdftotext_bin:
        try:
            proc = subprocess.run(
                [pdftotext_bin, str(path), "-"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=20,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                raw_pages = [p.strip() for p in proc.stdout.split("\x0c") if p.strip()]
                return [(i + 1, p) for i, p in enumerate(raw_pages)], "pdftotext"
        except Exception:
            pass

    try:
        fallback_pages = _extract_pdf_via_stdlib_streams(path.read_bytes())
        if fallback_pages:
            return fallback_pages, "stdlib_flate_stream"
    except Exception:
        pass
    return [], "scanned_no_text_layer"


def extract_office_text(path: Path) -> tuple[str, str]:
    """Read optional Office files only if parser libraries exist; otherwise fail softly."""
    ext = path.suffix.lower()
    if ext == ".docx":
        try:
            import docx  # type: ignore

            document = docx.Document(str(path))
            lines = [p.text.strip() for p in document.paragraphs if p.text.strip()]
            return "\n\n".join(lines), "python-docx"
        except ImportError:
            return "", "docx_library_unavailable"
        except Exception:
            return "", "docx_parse_error"
    if ext == ".xlsx":
        try:
            import openpyxl  # type: ignore

            wb = openpyxl.load_workbook(str(path), data_only=True, read_only=True)
            rows_out: list[str] = []
            for sheet_name in wb.sheetnames[:8]:
                ws = wb[sheet_name]
                rows_out.append(f"[Sheet: {sheet_name}]")
                for row in ws.iter_rows(values_only=True, max_row=200):
                    vals = [str(v) for v in row if v is not None]
                    if vals:
                        rows_out.append(" | ".join(vals))
            return "\n".join(rows_out), "openpyxl"
        except ImportError:
            return "", "openpyxl_library_unavailable"
        except Exception:
            return "", "xlsx_parse_error"
    return "", "unsupported_office_ext"


def inspect_python_candidate(path: Path, rel_path: str, digest: str) -> CandidateMethodInfo:
    """Inspect a candidate Python script via AST to list CLI options and default parameters."""
    cli_flags: list[str] = []
    defaults: dict[str, Any] = {}
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
        tree = ast.parse(source)
    except Exception:
        return CandidateMethodInfo(
            method_id=path.stem,
            rel_path=rel_path,
            sha256=digest,
        )

    for node in ast.walk(tree):
        match node:
            case ast.Assign(targets=[ast.Name(id=var_name)], value=ast.Constant(value=val)):
                if isinstance(val, (int, float, str, bool)) and len(defaults) < 30:
                    if var_name.isupper() or var_name.startswith(("default_", "DEFAULT_")):
                        defaults[var_name] = val
            case ast.Call(func=ast.Attribute(attr="add_argument"), args=call_args, keywords=call_kw):
                flag_names = [
                    a.value
                    for a in call_args
                    if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("-")
                ]
                cli_flags.extend(flag_names)
                for kw in call_kw:
                    if kw.arg == "default" and isinstance(kw.value, ast.Constant) and flag_names:
                        defaults[flag_names[-1].lstrip("-")] = kw.value.value
            case ast.FunctionDef(args=fn_args):
                n_def = len(fn_args.defaults)
                if n_def:
                    names = [a.arg for a in fn_args.args[-n_def:]]
                    for pname, dnode in zip(names, fn_args.defaults):
                        if isinstance(dnode, ast.Constant) and isinstance(dnode.value, (int, float, str, bool)):
                            defaults.setdefault(pname, dnode.value)
            case _:
                pass

    return CandidateMethodInfo(
        method_id=path.stem,
        rel_path=rel_path,
        sha256=digest,
        cli_flags=sorted(set(cli_flags)),
        default_params=defaults,
    )


def _split_into_paragraphs(text: str, source_id: str, prefix: str, counter: list[int], max_blocks: int = 160) -> list[ParagraphUnit]:
    units: list[ParagraphUnit] = []
    lines = text.splitlines()
    buf: list[str] = []
    start_line = 1

    def flush(end_line: int) -> None:
        if not buf or len(units) >= max_blocks:
            return
        body = "\n".join(buf).strip()
        if not body:
            return
        counter[0] += 1
        loc = f"{prefix}:L{start_line}-L{end_line}" if prefix else f"L{start_line}-L{end_line}"
        units.append(
            ParagraphUnit(
                pid=f"P{counter[0]:03d}",
                source_id=source_id,
                locator=loc,
                text=scrub_sensitive_text(body[:1600]),
            )
        )

    for line_no, raw_line in enumerate(lines, start=1):
        if raw_line.strip() == "":
            if buf:
                flush(line_no - 1)
                buf.clear()
            start_line = line_no + 1
        else:
            if not buf:
                start_line = line_no
            buf.append(raw_line)
            if len(buf) >= 18:
                flush(line_no)
                buf.clear()
                start_line = line_no + 1
    if buf:
        flush(len(lines))
    return units


def _extract_table_preview(path: Path, delim: str) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    reader = csv.reader(io.StringIO(raw), delimiter=delim)
    lines: list[str] = []
    for idx, row in enumerate(reader):
        if idx >= 80:
            lines.append(f"... ({idx} rows previewed)")
            break
        lines.append(" | ".join(cell.strip() for cell in row))
    return "\n".join(lines)


def scan_input_corpus(input_dir: Path) -> dict[str, Any]:
    """Walk /input, build SHA-256 manifest, extract paragraphs, candidates, configs, and hints."""
    manifest: list[FileManifestEntry] = []
    paragraphs: list[ParagraphUnit] = []
    candidates: list[CandidateMethodInfo] = []
    parsed_configs: dict[str, Any] = {}
    tolerance_hints: list[dict[str, str]] = []
    missing_or_unreadable: list[dict[str, str]] = []
    raw_texts: dict[str, str] = {}

    if not input_dir.is_dir():
        return {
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
                    "kind": "missing_input_dir",
                    "item": "/input",
                    "detail": "Input directory does not exist.",
                    "resolution": "Emit input_error status with honest uncertainty.",
                }
            ],
            "raw_texts": {},
        }

    counter = [0]
    case_data: dict[str, Any] = {}
    task_text = ""

    for fpath in sorted(input_dir.rglob("*")):
        if not fpath.is_file():
            continue
        if "__pycache__" in fpath.parts or fpath.name.lower() in _IGNORED_NAMES:
            continue
        rel = fpath.relative_to(input_dir).as_posix()
        size = fpath.stat().st_size
        digest = file_sha256(fpath)
        cat = _classify_extension(fpath.suffix)

        if rel == "case.json":
            try:
                raw_case = fpath.read_text(encoding="utf-8-sig")
                loaded = json.loads(raw_case)
                if isinstance(loaded, dict):
                    case_data = loaded
                raw_texts[rel] = scrub_sensitive_text(raw_case)
                manifest.append(FileManifestEntry(rel, "case_contract", size, digest, True, "parsed_json"))
                paragraphs.extend(_split_into_paragraphs(raw_case, rel, "", counter, max_blocks=40))
            except Exception as exc:
                manifest.append(FileManifestEntry(rel, "case_contract", size, digest, False, f"json_error:{type(exc).__name__}"))
                missing_or_unreadable.append(
                    {
                        "kind": "case_json_unreadable",
                        "item": rel,
                        "detail": f"Failed to parse case.json ({type(exc).__name__}).",
                        "resolution": "Proceed with fallback empty contract and flag input_error.",
                    }
                )
            continue

        if cat == "pdf_document":
            pages, engine = extract_pdf_pages(fpath)
            if pages:
                joined = "\n\n".join(f"[Page {pg}]\n{txt}" for pg, txt in pages)
                raw_texts[rel] = scrub_sensitive_text(joined)
                manifest.append(FileManifestEntry(rel, cat, size, digest, True, f"pdf_engine={engine};pages={len(pages)}"))
                for pg, ptxt in pages:
                    paragraphs.extend(_split_into_paragraphs(ptxt, rel, f"page={pg}", counter, max_blocks=40))
            else:
                manifest.append(FileManifestEntry(rel, cat, size, digest, False, engine))
                missing_or_unreadable.append(
                    {
                        "kind": "pdf_no_text_layer",
                        "item": rel,
                        "detail": f"PDF text extraction yielded empty text ({engine}); file may be scanned.",
                        "resolution": "Use platform pdf-render-tool or ocr-tool if needed and mark OCR text as inferred.",
                    }
                )
            continue

        if cat == "office_document":
            extracted, engine = extract_office_text(fpath)
            if extracted:
                raw_texts[rel] = scrub_sensitive_text(extracted)
                manifest.append(FileManifestEntry(rel, cat, size, digest, True, f"office_engine={engine}"))
                paragraphs.extend(_split_into_paragraphs(extracted, rel, "", counter, max_blocks=60))
            else:
                manifest.append(FileManifestEntry(rel, cat, size, digest, False, engine))
                missing_or_unreadable.append(
                    {
                        "kind": "office_parser_unavailable",
                        "item": rel,
                        "detail": f"Could not extract text from Office document ({engine}).",
                        "resolution": "Inspect via platform office-renderer or document limitation honestly.",
                    }
                )
            continue

        if fpath.suffix.lower() in (_TEXT_EXTS | _CODE_EXTS):
            try:
                if fpath.suffix.lower() in {".csv", ".tsv"}:
                    delim = "\t" if fpath.suffix.lower() == ".tsv" else ","
                    content = _extract_table_preview(fpath, delim)
                else:
                    content = fpath.read_text(encoding="utf-8-sig", errors="replace")
            except Exception as exc:
                manifest.append(FileManifestEntry(rel, cat, size, digest, False, f"read_error:{type(exc).__name__}"))
                missing_or_unreadable.append(
                    {
                        "kind": "text_read_failed",
                        "item": rel,
                        "detail": f"Could not read file ({type(exc).__name__}).",
                        "resolution": "Recorded in not_read list without fabricating contents.",
                    }
                )
                continue

            clean_text = scrub_sensitive_text(content)
            raw_texts[rel] = clean_text
            manifest.append(FileManifestEntry(rel, cat, size, digest, True, f"chars={len(clean_text)}"))
            if rel == "task.md":
                task_text = clean_text
            paragraphs.extend(_split_into_paragraphs(clean_text, rel, "", counter, max_blocks=90))

            if fpath.suffix.lower() == ".json":
                try:
                    parsed_configs[rel] = json.loads(content)
                except Exception:
                    pass
            elif fpath.suffix.lower() in {".yaml", ".yml"}:
                try:
                    import yaml  # type: ignore

                    parsed_configs[rel] = yaml.safe_load(content)
                except ImportError:
                    kv_map: dict[str, str] = {}
                    for ln in content.splitlines():
                        if ":" in ln and not ln.lstrip().startswith("#"):
                            k, v = ln.split(":", 1)
                            kv_map[k.strip()] = v.strip()
                    if kv_map:
                        parsed_configs[rel] = kv_map
                except Exception:
                    pass
            elif fpath.suffix.lower() == ".py":
                candidates.append(inspect_python_candidate(fpath, rel, digest))

            for m in _TOL_HINT_RE.finditer(clean_text):
                if len(tolerance_hints) >= 24:
                    break
                start = max(0, m.start() - 35)
                end = min(len(clean_text), m.end() + 45)
                tolerance_hints.append(
                    {
                        "source_id": rel,
                        "snippet": clean_text[start:end].replace("\n", " ").strip(),
                    }
                )
        else:
            manifest.append(FileManifestEntry(rel, cat, size, digest, False, "binary_or_unrecognized"))

    return {
        "input_exists": True,
        "case_data": case_data,
        "task_text": task_text,
        "manifest": [m.to_dict() for m in manifest],
        "paragraphs": [p.to_dict() for p in paragraphs],
        "candidates": [c.to_dict() for c in candidates],
        "parsed_configs": parsed_configs,
        "tolerance_hints": tolerance_hints,
        "missing_or_unreadable": missing_or_unreadable,
        "raw_texts": raw_texts,
    }
