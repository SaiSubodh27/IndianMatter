"""Per-step trace and error codes for the CIF pipeline.

What this module adds:
- every stage of run_pipeline() records a StepRecord (status, duration, code)
- failures carry a machine-readable ErrorCode (E-number) alongside the human
  notes, so the UI can show exactly which step failed and why
- the trace is additive: PipelineResult.trace is a plain list of dicts and the
  API response gains a "trace" key without changing any existing field.

Example:
    with traced("S2_recognition") as step:
        recognition = recognize_compound_formula(raw)   # raises -> step records fail
        step.data = {"method": recognition.method}
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


class ErrorCode(str, Enum):
    """Machine-readable pipeline failure codes (E-number table).

    AUTHORITATIVE SOURCE: docs/01_PIPELINE_WORKFLOW_AND_ERRORS.md section 2
    (archived into the repo 2026-11-12). Codes E914 and E1101 are shared with
    the P5 task (ordered-output gate / disordered prediction gate).
    """
    # --- request (step 1) ---
    E101 = "E101"   # empty input
    E102 = "E102"   # unsupported syntax ("@", "wt%")
    # --- recognition (step 2) ---
    E201 = "E201"   # pseudo/fictitious element (generic recognition failure)
    E202 = "E202"   # unresolved variable ("x")
    E203 = "E203"   # unknown acronym/mineral
    E204 = "E204"   # ambiguous case normalisation (CO vs Co)
    # --- classification / normalization (steps 3-4) ---
    E301 = "E301"   # classification conflict (hint vs inferred)
    E401 = "E401"   # cannot normalise fractional formula
    # --- database search (step 6) ---
    E601 = "E601"   # external API timeout / request error
    E602 = "E602"   # missing API key
    E603 = "E603"   # COD/DB composition mismatch
    # --- polymorph decision (step 7) ---
    E701 = "E701"   # ambiguous polymorphs — needs user input (NOT an error)
    # --- undoped generation (step 9A) ---
    E901 = "E901"   # no sample passed filters
    E902 = "E902"   # relaxation diverged (NaN/inf)
    E903 = "E903"   # relaxation not converged
    E904 = "E904"   # competing space groups
    # --- doped generation (step 9B) ---
    E911 = "E911"   # parent structure not found
    E912 = "E912"   # no feasible dopant site
    E913 = "E913"   # charge not compensable
    E914 = "E914"   # fraction not representable (x_real != x_target)
    E915 = "E915"   # stoichiometry round-trip mismatch
    # --- validation / export / hand-off (steps 10-11) ---
    E1001 = "E1001"  # validation failed (distance/occupancy/composition)
    E1101 = "E1101"  # structure disordered -> not usable by ML featurizer


@dataclass
class StepRecord:
    """One pipeline stage's outcome. `status` is "ok" | "warn" | "fail" | "skipped"."""
    step: str
    status: str
    ms: float = 0.0
    code: Optional[str] = None          # ErrorCode value on warn/fail, else None
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PipelineError(Exception):
    """Exception carrying the failing step + ErrorCode through the pipeline."""
    code: ErrorCode
    step: str
    message: str = ""

    def __str__(self) -> str:  # pragma: no cover - trivial
        return f"[{self.step}] {self.code.value}: {self.message}"


trace_listener = ContextVar("trace_listener", default=None)


class Trace:
    """Ordered list of StepRecords for one run_pipeline() call."""

    def __init__(self) -> None:
        self.steps: List[StepRecord] = []

    def record(
        self,
        step: str,
        status: str,
        ms: float = 0.0,
        code: Optional[ErrorCode] = None,
        message: str = "",
        data: Optional[Dict[str, Any]] = None,
    ) -> StepRecord:
        rec = StepRecord(
            step=step,
            status=status,
            ms=round(ms, 3),
            code=code.value if code else None,
            message=message,
            data=data or {},
        )
        self.steps.append(rec)
        listener = trace_listener.get()
        if listener is not None:
            listener(rec.to_dict())
        return rec

    def fail(self, step: str, code: ErrorCode, message: str, ms: float = 0.0) -> StepRecord:
        return self.record(step, "fail", ms=ms, code=code, message=message)

    def skipped(self, step: str, message: str) -> StepRecord:
        return self.record(step, "skipped", message=message)

    def total_ms(self) -> float:
        return round(sum(s.ms for s in self.steps), 3)

    def to_json(self) -> List[Dict[str, Any]]:
        return [s.to_dict() for s in self.steps]


@contextmanager
def traced(step: str, trace: Trace):
    """Time a pipeline stage; record ok on clean exit, fail on exception.

    Usage:
        with traced("S2_recognition", trace) as step:
            ... stage work ...
            step.data["method"] = "extracted"

    On exception the step is recorded as failed and the exception is
    re-raised unchanged (convert to PipelineError at the call site if needed).
    """
    start = time.perf_counter()
    holder: Dict[str, Any] = {"data": {}, "message": ""}

    class _Step:
        data = holder["data"]  # shared dict so mutations inside `with` are visible

    step_handle = _Step()
    try:
        yield step_handle
    except Exception as err:
        ms = (time.perf_counter() - start) * 1000.0
        code = getattr(err, "code", None)
        trace.record(
            step, "fail", ms=ms,
            code=code if isinstance(code, ErrorCode) else None,
            message=str(err), data=dict(holder["data"]),
        )
        raise
    else:
        ms = (time.perf_counter() - start) * 1000.0
        trace.record(step, "ok", ms=ms, message=holder["message"],
                     data=dict(holder["data"]))
