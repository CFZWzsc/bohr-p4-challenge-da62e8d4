"""Typed domain records, path/residue sanitization, strict JSON IO, and zero-ellipsis quote slicing."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, NamedTuple


class AuditStatus(str, Enum):
    ANSWERED = "answered"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    INPUT_ERROR = "input_error"


class TriadState(str, Enum):
    ALIGNED = "aligned"
    SOURCE_MISMATCH = "param_source_mismatch"
    SILENT_OVERRIDE = "silent_code_override"
    PAPER_OMITTED = "paper_not_reported"
    CODE_OMITTED = "code_default_missing"
    OVERRIDDEN = "overridden_to_paper"


class CauseCategory(str, Enum):
    PARAMETER = "parameter_mismatch"
    IMPLEMENTATION = "implementation_divergence"
    STABILITY = "numerical_stability_error"
    ENVIRONMENT = "environment_drift"
    DATA = "data_mismatch"
    UNDERSPECIFIED = "paper_underspecified"
    INSUFFICIENT_BASIS = "insufficient_attribution_basis"


class ContractSlotKind(str, Enum):
    CASE_ID = "case_id"
    STATUS = "status"
    STATUS_REASON = "status_reason"
    SUMMARY = "summary"
    RESULT = "result"
    CANDIDATES = "candidates"
    ENVIRONMENT = "environment"
    PARAMETERS = "parameters"
    TOLERANCES = "tolerances"
    ATTRIBUTIONS = "attributions"
    BOUNDARY = "boundary"
    CLAIMS = "claims"
    ANSWERS = "answers"
    UNANSWERED = "unanswered"
    EVIDENCE = "evidence"
    EVIDENCE_MAP = "evidence_map"
    UNCERTAINTY = "uncertainty"
    CHANGE_LOG = "change_log"
    COVERAGE = "coverage"
    QUALITY = "quality"
    SOURCE = "source"
    EDITABLE = "editable_sources"
    EXPORTS = "exports"
    ARTIFACTS = "artifacts"
    COMPLIANCE = "compliance_checks"
    METADATA = "metadata"
    PATH_FILE = "path_file"
    GENERIC = "generic"


class ContractFieldSpec(NamedTuple):
    name: str
    declared_type: str
    description: str
    output_path: str
    slot_kind: ContractSlotKind


class QuoteAnchor(NamedTuple):
    anchor_id: str
    source_file: str
    line_no: int
    locator: str
    quote: str


class ParamExtract(NamedTuple):
    name: str
    raw_value: str
    numeric_value: float | None
    source_file: str
    locator: str
    origin: str


@dataclass(slots=True)
class CorpusDoc:
    rel_path: str
    basename: str
    ext: str
    sha256: str
    size_bytes: int
    text: str
    lines: list[str] = field(default_factory=list)
    paragraphs: list[tuple[int, str]] = field(default_factory=list)
    parsed_json: Any = None
    unreadable_reason: str = ""


@dataclass(slots=True)
class SolverRunRecord:
    candidate: str
    script_rel: str
    sha256: str
    command: list[str]
    executed: bool
    returncode: int
    wall_time_sec: float
    stdout_log: str
    stderr_log: str
    metrics: dict[str, float] = field(default_factory=dict)
    reported_params: dict[str, str] = field(default_factory=dict)
    stability_diagnostics: dict[str, Any] = field(default_factory=dict)
    stdout_preview: str = ""
    stderr_preview: str = ""
    failure_kind: str = ""
    failure_detail: str = ""
    is_counterfactual: bool = False
    base_candidate: str = ""
    override_args: list[str] = field(default_factory=list)
    cli_override_ignored: bool = False

    def to_wire(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "candidate": self.candidate,
            "script": self.script_rel,
            "sha256": self.sha256,
            "command": list(self.command),
            "executed": self.executed,
            "returncode": self.returncode,
            "exit_code": self.returncode,
            "wall_time_sec": round(self.wall_time_sec, 4),
            "stdout_log": self.stdout_log,
            "stderr_log": self.stderr_log,
            "metrics": dict(self.metrics),
        }
        if self.stability_diagnostics:
            payload["stability_diagnostics"] = dict(self.stability_diagnostics)
        if self.failure_kind:
            payload["failure_kind"] = self.failure_kind
            payload["failure_detail"] = self.failure_detail
        if self.is_counterfactual:
            payload["is_counterfactual"] = True
            payload["base_candidate"] = self.base_candidate
            if self.override_args:
                payload["override_args"] = list(self.override_args)
            if self.cli_override_ignored:
                payload["cli_override_ignored"] = True
        return payload


@dataclass(slots=True)
class TriadEntry:
    candidate: str
    parameter: str
    paper_spec_value: str
    code_default_value: str
    actual_run_value: str
    flag: str
    silent_override: bool = False
    paper_locator: str = ""
    code_locator: str = ""
    note: str = ""

    def to_wire(
        self,
        col_names: tuple[str, str, str] = ("paper_spec_value", "code_default_value", "actual_run_value"),
    ) -> dict[str, Any]:
        k_paper, k_code, k_actual = col_names
        out: dict[str, Any] = {
            "candidate": self.candidate,
            "parameter": self.parameter,
            k_paper: self.paper_spec_value,
            k_code: self.code_default_value,
            k_actual: self.actual_run_value,
            "flag": self.flag,
        }
        if self.silent_override:
            out["silent_override"] = True
        if self.paper_locator and self.paper_locator != "not_reported":
            out["paper_locator"] = self.paper_locator
        if self.code_locator and self.code_locator != "not_found":
            out["code_locator"] = self.code_locator
        if self.note and self.flag != TriadState.ALIGNED.value:
            out["note"] = self.note
        return out


@dataclass(slots=True)
class ToleranceVerdict:
    candidate: str
    metric: str
    reference_value: float
    measured_value: float | None
    signed_diff: float | None
    abs_diff: float | None
    rel_diff: float | None
    atol: float
    rtol: float
    rule: str
    tolerance: float
    within_tolerance: bool
    verdict: str
    zero_ref_guarded: bool = False
    unit: str = ""
    is_counterfactual: bool = False

    def to_wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "candidate": self.candidate,
            "metric": self.metric,
            "reference_value": self.reference_value,
            "measured_value": self.measured_value,
            "signed_diff": self.signed_diff,
            "abs_diff": self.abs_diff,
            "rel_diff": self.rel_diff,
            "rule": self.rule,
            "tolerance": self.tolerance,
            "within_tolerance": self.within_tolerance,
            "verdict": self.verdict,
        }
        if self.rule == "combined":
            out["atol"] = self.atol
            out["rtol"] = self.rtol
        if self.zero_ref_guarded:
            out["zero_ref_guarded"] = True
        if self.unit:
            out["unit"] = self.unit
        if self.is_counterfactual:
            out["is_counterfactual"] = True
        return out


@dataclass(slots=True)
class AttributionEntry:
    candidate: str
    metric: str
    category: str
    rationale: str
    evidence_refs: list[str]
    ruled_out: list[str]
    confidence: str = "evidence_backed"
    secondary_category: str = ""
    counterfactual_evidence: dict[str, Any] = field(default_factory=dict)

    def to_wire(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "candidate": self.candidate,
            "metric": self.metric,
            "category": self.category,
            "rationale": self.rationale,
            "evidence_refs": list(self.evidence_refs),
            "ruled_out": list(self.ruled_out),
            "confidence": self.confidence,
        }
        if self.secondary_category:
            out["secondary_category"] = self.secondary_category
        if self.counterfactual_evidence:
            out["counterfactual_evidence"] = dict(self.counterfactual_evidence)
        return out


@dataclass(slots=True)
class UncertaintyItem:
    kind: str
    item: str
    detail: str
    resolution: str

    def to_wire(self) -> dict[str, str]:
        return {
            "kind": self.kind,
            "item": self.item,
            "detail": self.detail,
            "resolution": self.resolution,
        }


@dataclass(slots=True)
class SyntheticBoundary:
    is_synthetic_verification: bool = True
    is_original_author_run: bool = False
    is_physical_experiment: bool = False
    is_full_pmlb_reproduction: bool = False
    missing_original_assets_preserved: bool = True
    missing_assets: list[str] = field(default_factory=list)
    scope_statement: str = (
        "Local offline synthetic verification of bundled candidate numerical methods only; "
        "not an original-author execution, physical experiment, or full PMLB benchmark, "
        "and absent external datasets or upstream repositories remain explicitly unfabricated."
    )

    def to_wire(self) -> dict[str, Any]:
        return {
            "is_synthetic_verification": self.is_synthetic_verification,
            "is_original_author_run": self.is_original_author_run,
            "is_physical_experiment": self.is_physical_experiment,
            "is_full_pmlb_reproduction": self.is_full_pmlb_reproduction,
            "missing_original_assets_preserved": self.missing_original_assets_preserved,
            "missing_assets": list(self.missing_assets),
            "scope_statement": self.scope_statement,
        }


_WIN_DRIVE_RE = re.compile(r"[A-Za-z]:\\[^\s\"'`<>|]+")
_WIN_SLASH_RE = re.compile(r"[A-Za-z]:/[^\s\"'`<>|]+")
_HOST_TMP_RE = re.compile(r"/(?:tmp|var/folders|Users|home)/[^\s\"'`<>|]+")
_ELLIPSIS_RE = re.compile(r"(?:\.{3,}|…)")
_SECRET_RE = re.compile(
    r"(?:asp_[A-Za-z0-9_\-]{12,}|cpk_[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,})"
)

FORBIDDEN_RESIDUE_TOKENS: tuple[str, ...] = (
    "\u3010\u5f85\u7cbe\u8bd1\u951a\u70b9\u3011",
    "baseline_scaffold",
    "No defect-driven entries",
    '"c11_state":"fallback"',
    '"c11_state": "fallback"',
)


def digest_bytes(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def digest_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def coerce_status(raw: Any) -> tuple[str, str]:
    token = str(raw or "").strip().lower()
    match token:
        case "answered" | "complete" | "completed" | "success" | "ok":
            changed = "" if token == "answered" else f"normalized '{token}' to 'answered'"
            return AuditStatus.ANSWERED.value, changed
        case "insufficient_evidence" | "unsupported" | "unanswered" | "unknown" | "not_reported":
            changed = "" if token == "insufficient_evidence" else f"normalized '{token}' to 'insufficient_evidence'"
            return AuditStatus.INSUFFICIENT_EVIDENCE.value, changed
        case "input_error" | "error" | "failed" | "failure":
            changed = "" if token == "input_error" else f"normalized '{token}' to 'input_error'"
            return AuditStatus.INPUT_ERROR.value, changed
        case _:
            return AuditStatus.ANSWERED.value, f"normalized '{raw}' to 'answered'"


def _balanced_clean_prefix(text: str) -> str:
    """Trim trailing unclosed backticks, parentheses, or math spans so quotes never cut mid-formula."""
    s = text.strip()
    if s.count("`") % 2 == 1:
        idx = s.rfind("`")
        if idx >= max(16, len(s) // 3):
            s = s[:idx].rstrip(" ,，、;；:：(")
    if s.count("$") % 2 == 1:
        idx = s.rfind("$")
        if idx >= max(16, len(s) // 3):
            s = s[:idx].rstrip(" ,，、;；:：(")
    for op, cl in (("（", "）"), ("(", ")")):
        if s.count(op) > s.count(cl):
            idx = s.rfind(op)
            if idx >= max(16, len(s) // 3):
                s = s[:idx].rstrip(" ,，、;；:：")
    return s.strip()


def clip_verbatim_quote(raw_text: str, max_chars: int = 240) -> str:
    """Clip text on clean sentence/clause boundary without ever appending ellipsis or cutting mid-formula/semicolon."""
    compact = re.sub(r"\s+", " ", raw_text or "").strip()
    if len(compact) <= max_chars:
        return compact
    window = compact[:max_chars]
    # Prefer true terminal sentence breaks only (never chop mid-sentence at CJK/ASCII semicolons!)
    sent_breaks = [m.end() for m in re.finditer(r"(?:[。！？]|[.!?](?=\s|$))", window)]
    for pos in reversed(sent_breaks):
        if pos >= max(24, max_chars // 3):
            cand = _balanced_clean_prefix(window[:pos])
            if len(cand) >= 16:
                return cand
    # Next prefer clean clause boundaries (CJK comma or comma+space)
    clause_breaks = [m.start() for m in re.finditer(r"(?:[，、]|,\s)", window)]
    for pos in reversed(clause_breaks):
        if pos >= max(24, max_chars // 2):
            cand = _balanced_clean_prefix(window[:pos])
            if len(cand) >= 16:
                return cand
    last_space = window.rfind(" ")
    if last_space >= max_chars // 2:
        cand = _balanced_clean_prefix(window[:last_space])
        if len(cand) >= 16:
            return cand
    return _balanced_clean_prefix(window) or window.strip()


def has_synthetic_ellipsis(quote: str, corpus_text: str) -> bool:
    if not _ELLIPSIS_RE.search(quote or ""):
        return False
    norm_q = re.sub(r"\s+", "", quote or "")
    norm_c = re.sub(r"\s+", "", corpus_text or "")
    return norm_q not in norm_c


def _map_host_path_match(match: re.Match[str]) -> str:
    raw = match.group(0).replace("\\", "/")
    low = raw.lower()
    for anchor, container_prefix in (
        ("/app/output/", "/app/output/"),
        ("/output/", "/app/output/"),
        ("/app/work/", "/app/work/"),
        ("/work/", "/app/work/"),
        ("/input/", "/input/"),
    ):
        idx = low.rfind(anchor)
        if idx >= 0:
            return container_prefix + raw[idx + len(anchor) :]
    tail = raw.rstrip("/").rsplit("/", 1)[-1]
    return f"/app/work/{tail}" if tail else "/app/work"


def scrub_forbidden_residues(text: str) -> str:
    cleaned = text
    for token in FORBIDDEN_RESIDUE_TOKENS:
        if token in cleaned:
            cleaned = cleaned.replace(token, "")
    return cleaned


def detect_forbidden_residues(text: str) -> list[str]:
    hits: list[str] = []
    for token in FORBIDDEN_RESIDUE_TOKENS:
        if token in text:
            hits.append(token)
    if _WIN_DRIVE_RE.search(text) or _WIN_SLASH_RE.search(text):
        hits.append("host_windows_path")
    return hits


def sanitize_string(text: str) -> str:
    if not text:
        return text
    cleaned = _SECRET_RE.sub("[REDACTED_SECRET]", text)
    cleaned = _WIN_DRIVE_RE.sub(_map_host_path_match, cleaned)
    cleaned = _WIN_SLASH_RE.sub(_map_host_path_match, cleaned)
    cleaned = _HOST_TMP_RE.sub(_map_host_path_match, cleaned)
    cleaned = scrub_forbidden_residues(cleaned)
    return cleaned


def sanitize_tree(node: Any) -> Any:
    match node:
        case dict():
            return {str(k): sanitize_tree(v) for k, v in node.items()}
        case list():
            return [sanitize_tree(v) for v in node]
        case tuple():
            return [sanitize_tree(v) for v in node]
        case float():
            return None if (math.isnan(node) or math.isinf(node)) else node
        case str():
            return sanitize_string(node)
        case _:
            return node


def dump_minified_json(obj: Any) -> str:
    safe = sanitize_tree(obj)
    return json.dumps(safe, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def write_minified_json(path: Path, obj: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    wire = dump_minified_json(obj)
    payload = wire.encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    tmp.replace(path)
    return len(payload)


def write_pretty_json(path: Path, obj: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    safe = sanitize_tree(obj)
    wire = json.dumps(safe, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    payload = wire.encode("utf-8")
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(payload)
    tmp.replace(path)
    return len(payload)


def write_utf8_text(path: Path, text: str) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = sanitize_string(text)
    payload = clean.encode("utf-8")
    path.write_bytes(payload)
    return len(payload)
