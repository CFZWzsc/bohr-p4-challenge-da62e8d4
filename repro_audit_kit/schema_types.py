"""Typed domain structures and sanitizers for numerical reproduction auditing."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import re
from typing import Any

RESULT_JSON_BYTE_CAP = 22_528
BRIEF_MAX_BYTES = 4_800
QUOTE_CHAR_LIMIT = 300

VALID_ATTRIBUTION_CATEGORIES = frozenset(
    {
        "parameter_mismatch",
        "environment_difference",
        "data_or_split_difference",
        "implementation_difference",
        "paper_underspecified",
        "insufficient_attribution_basis",
    }
)

ACM_REPRO_TIERS = (
    "reproducible_within_tolerance",
    "partially_reproducible",
    "not_reproducible",
    "insufficient_materials",
)

_SECRET_PATTERN = re.compile(
    r"(?:asp_[A-Za-z0-9_\-]{12,}|cpk_[A-Za-z0-9_\-]{12,}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,})"
)
_WIN_PATH_PATTERN = re.compile(
    r"(?:[A-Za-z]:\\[^\s\"'`,;)\]}>]+|[A-Za-z]:/(?:Users|ProgramData|Windows|Temp|Work)[^\s\"'`,;)\]}>]*)"
)


def scrub_sensitive_text(raw: str) -> str:
    """Remove host-specific Windows paths and raw token literals from text."""
    cleaned = _SECRET_PATTERN.sub("[REDACTED_TOKEN]", raw)
    cleaned = _WIN_PATH_PATTERN.sub("[SANDBOX_PATH]", cleaned)
    return cleaned


def scrub_payload(obj: Any) -> Any:
    """Recursively sanitize nested JSON-compatible structures."""
    match obj:
        case str():
            return scrub_sensitive_text(obj)
        case list():
            return [scrub_payload(item) for item in obj]
        case dict():
            return {str(k): scrub_payload(v) for k, v in obj.items()}
        case _:
            return obj


@dataclass(slots=True)
class ProvenanceTriad:
    source_id: str
    locator: str
    quote: str
    match_mode: str = "unchecked"

    def to_dict(self) -> dict[str, str]:
        return {
            "source_id": self.source_id,
            "locator": self.locator,
            "quote": self.quote[:QUOTE_CHAR_LIMIT],
            "match_mode": self.match_mode,
        }


@dataclass(slots=True)
class ParagraphUnit:
    pid: str
    source_id: str
    locator: str
    text: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(slots=True)
class FileManifestEntry:
    rel_path: str
    category: str
    size_bytes: int
    sha256: str
    readable: bool
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CandidateMethodInfo:
    method_id: str
    rel_path: str
    sha256: str
    cli_flags: list[str] = field(default_factory=list)
    default_params: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ExecutionTelemetry:
    method_id: str
    script_relpath: str
    script_sha256: str
    command: str
    exit_code: int | None
    elapsed_sec: float
    run_status: str
    stdout_log: str
    stderr_log: str
    stdout_preview: str
    stderr_preview: str
    parsed_metrics: dict[str, float] = field(default_factory=dict)
    produced_files: list[str] = field(default_factory=list)
    error_summary: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ParameterAlignmentRow:
    parameter: str
    paper_claimed: Any
    repo_default: Any
    actual_executed: Any
    alignment_status: str
    impact_note: str = ""
    evidence: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class ToleranceVerdictRow:
    method_id: str
    metric: str
    reference_value: float | None
    observed_value: float | None
    signed_diff: float | None
    abs_error: float | None
    rel_error: float | None
    atol: float | None
    rtol: float | None
    comparison_rule: str
    verdict: str
    margin_ratio: float | None = None
    ref_evidence: dict[str, str] | None = None
    obs_evidence: dict[str, str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class DeviationEntry:
    method_id: str
    metric: str
    category: str
    explainable: bool
    rationale: str
    ruled_out: list[str] = field(default_factory=list)
    evidence: list[dict[str, str]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
