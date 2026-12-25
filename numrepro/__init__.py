"""Numerical-method reproduction and discrepancy attribution toolkit (da62e8d4 / ppg_champ)."""
from __future__ import annotations

from typing import NamedTuple

ENGINE_ID = "ppg-numrepro-suite/2.0"
VALID_STATUS_ENUM = ("answered", "partial", "insufficient_evidence", "input_error")
ATTRIBUTION_TAXONOMY = (
    "parameter",
    "environment",
    "data",
    "implementation",
    "paper_underspecified",
    "insufficient_attribution_basis",
)


class AnchorSpan(NamedTuple):
    anchor_id: str
    source_file: str
    line_start: int
    excerpt: str


class RunOutcome(NamedTuple):
    candidate_name: str
    script_rel: str
    script_sha256: str
    command: list[str]
    executed: bool
    exit_code: int | None
    elapsed_sec: float
    stdout_log: str
    stderr_log: str
    metrics: dict[str, float]
    failure_note: str
