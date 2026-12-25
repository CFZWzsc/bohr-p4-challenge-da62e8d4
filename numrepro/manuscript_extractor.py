"""Manuscript, config, and code-asset extractor with deterministic [DOC-P001] verbatim anchors."""
from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import shutil
import subprocess
import zlib
from pathlib import Path
from typing import Any

from . import AnchorSpan

_SECRET_GUARD = re.compile(r"(?i)(?:asp_|cpk_|api[_-]?key|secret|token|password|bearer|authorization|cookie)")
_MISSING_ASSET_HINTS = re.compile(
    r"(?i)\b(?:original\s+(?:dataset|raw\s+data|repository|repo)|author(?:'s)?\s+(?:code|repo|checkpoint))\b[^.\n]{0,80}\b(?:missing|unavailable|not\s+provided|not\s+included|omitted|absent|restricted)\b|缺失原始数据|仓库缺失|未提供原始数据"
)
_TEXT_EXTS = {".md", ".txt", ".py", ".json", ".yaml", ".yml", ".csv", ".tsv", ".toml", ".ini", ".cfg", ".r", ".sh"}


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _extract_pdf_fallback_bytes(blob: bytes) -> str:
    pieces: list[str] = []
    for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", blob, re.S):
        raw_s = m.group(1)
        try:
            unpacked = zlib.decompress(raw_s)
        except Exception:  # noqa: BLE001
            unpacked = raw_s
        for lit in re.findall(rb"\(([^()]{4,280})\)", unpacked):
            txt = lit.decode("latin-1", errors="ignore").strip()
            if sum(c.isalnum() for c in txt) >= 4:
                pieces.append(txt)
    return re.sub(r"\s+", " ", " ".join(pieces)).strip()


def extract_pdf_plain(path: Path) -> str:
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            import fitz  # type: ignore
        doc = fitz.open(str(path))
        pages = [pg.get_text("text") or "" for pg in doc]
        doc.close()
        text = "\n\n".join(pages).strip()
        if text:
            return text
    except Exception:  # noqa: BLE001
        pass
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(path))
        text = "\n\n".join((pg.extract_text() or "") for pg in reader.pages).strip()
        if text:
            return text
    except Exception:  # noqa: BLE001
        pass
    bin_path = shutil.which("pdftotext")
    if bin_path:
        try:
            proc = subprocess.run([bin_path, str(path), "-"], capture_output=True, text=True, timeout=25)
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()
        except Exception:  # noqa: BLE001
            pass
    try:
        return _extract_pdf_fallback_bytes(path.read_bytes())
    except Exception:  # noqa: BLE001
        return ""


class ManuscriptArchive:
    """Indexes /input documents, extracts verbatim [DOC-Pnnn] paragraphs, and flags missing raw assets."""

    def __init__(self, input_root: Path, pkg_root: Path) -> None:
        self.input_root = input_root
        self.pkg_root = pkg_root
        self.case_obj: dict[str, Any] = {}
        self.task_md: str = ""
        self.files_index: list[dict[str, Any]] = []
        self.texts_by_rel: dict[str, str] = {}
        self.anchors: list[AnchorSpan] = []
        self.missing_assets: list[dict[str, str]] = []
        self.unreadable_pdfs: list[str] = []
        self.env_resources: dict[str, Any] = {}

    def scan(self) -> None:
        self._scan_environment_yaml()
        if not self.input_root.exists() or not self.input_root.is_dir():
            return

        case_p = self.input_root / "case.json"
        if case_p.is_file():
            raw_c = case_p.read_text(encoding="utf-8-sig", errors="replace")
            self.texts_by_rel["case.json"] = raw_c
            try:
                loaded = json.loads(raw_c)
                if isinstance(loaded, dict):
                    self.case_obj = loaded
            except Exception:  # noqa: BLE001
                self.case_obj = {}

        for name in ("task.md", "task.txt"):
            tp = self.input_root / name
            if tp.is_file():
                txt = tp.read_text(encoding="utf-8-sig", errors="replace")
                self.texts_by_rel[name] = txt
                if not self.task_md:
                    self.task_md = txt

        para_seq = 0
        for p in sorted(self.input_root.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            rel = p.relative_to(self.input_root).as_posix()
            if rel.lower().startswith("environment/"):
                continue
            ext = p.suffix.lower()
            sha = file_digest(p)
            self.files_index.append({"rel": rel, "ext": ext, "bytes": p.stat().st_size, "sha256": sha})

            content = ""
            if ext == ".pdf":
                content = extract_pdf_plain(p)
                if not content.strip():
                    self.unreadable_pdfs.append(rel)
            elif ext in _TEXT_EXTS:
                content = p.read_text(encoding="utf-8-sig", errors="replace")

            if content:
                self.texts_by_rel[rel] = content
                # Also decode JSON string fields for verbatim quote verification of escaped unicode
                if ext == ".json":
                    try:
                        parsed = json.loads(content)
                        self.texts_by_rel[f"{rel}#decoded"] = json.dumps(parsed, ensure_ascii=False)
                    except Exception:  # noqa: BLE001
                        pass

                if p.name.lower() not in {"case.json"}:
                    for ln_no, block in self._split_paragraphs(content):
                        para_seq += 1
                        aid = f"DOC-P{para_seq:03d}"
                        self.anchors.append(AnchorSpan(aid, rel, ln_no, block[:240]))
                    for mh in _MISSING_ASSET_HINTS.finditer(content):
                        snippet = re.sub(r"\s+", " ", mh.group(0)).strip()
                        self.missing_assets.append({"source_file": rel, "quote": snippet[:180]})

    def _scan_environment_yaml(self) -> None:
        yamls: list[str] = []
        tools: list[str] = []
        for cand in (
            Path("/app/environment/resources.yaml"),
            Path("/environment/resources.yaml"),
            self.input_root / "environment" / "resources.yaml",
            self.pkg_root / "environment" / "resources.yaml",
        ):
            if not cand.is_file():
                continue
            yamls.append(str(cand))
            try:
                for line in cand.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if _SECRET_GUARD.search(line):
                        continue
                    m = re.match(r"^\s*-\s*([A-Za-z0-9_.-]+)\s*$", line)
                    if m and m.group(1) not in tools:
                        tools.append(m.group(1))
            except Exception:  # noqa: BLE001
                continue
        self.env_resources = {"yaml_files": yamls, "declared_tools": tools[:20]}

    @staticmethod
    def _split_paragraphs(text: str) -> list[tuple[int, str]]:
        blocks: list[tuple[int, str]] = []
        buf: list[str] = []
        start_ln = 1
        for idx, line in enumerate(text.splitlines(), 1):
            stripped = line.strip()
            if not stripped:
                if buf:
                    joined = re.sub(r"\s+", " ", " ".join(buf)).strip()
                    if len(joined) >= 12:
                        blocks.append((start_ln, joined))
                    buf = []
                continue
            if not buf:
                start_ln = idx
            buf.append(stripped)
        if buf:
            joined = re.sub(r"\s+", " ", " ".join(buf)).strip()
            if len(joined) >= 12:
                blocks.append((start_ln, joined))
        return blocks

    def full_corpus_text(self) -> str:
        return "\n\n".join(self.texts_by_rel.values())
