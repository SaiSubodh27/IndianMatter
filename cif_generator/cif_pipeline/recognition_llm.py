"""Optional LLM fallback for Stage 0 recognition (P3).

Design rules (per docs/01_PIPELINE_WORKFLOW_AND_ERRORS.md §3):
- OFF by default. Enabled only when env LLM_RECOGNITION=on AND LLM_API_BASE
  AND LLM_MODEL are set.
- Runs ONLY after every deterministic strategy failed.
- The LLM must answer with strict JSON: {"formula": str|null, "confidence":
  float, "reason": str}. Non-JSON or invalid-element answers are REJECTED.
- Results are labelled source="llm_suggested" and carry
  needs_confirmation=True — the pipeline surfaces them for user confirmation
  instead of silently continuing.
- 5 s timeout, 1 retry max, results cached by sha256(input). API keys are
  never logged.

Example:
    >>> llm_resolve("some unknown mineral")   # doctest: +SKIP (needs API)
    {"formula": "Fe2O3", "confidence": 0.9, "reason": "hematite polymorph"}
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from typing import Any, Dict, Optional

log = logging.getLogger("cif_pipeline.recognition_llm")

_TIMEOUT_S = 5.0
_MAX_RETRIES = 1
_CACHE: Dict[str, Optional[Dict[str, Any]]] = {}
_CACHE_MAX = 512

_PROMPT = (
    "You convert messy materials-science input into a chemical formula.\n"
    "Reply with STRICT JSON only, no markdown, no explanation:\n"
    '{{"formula": "<chemical formula or null>", "confidence": <0.0-1.0>, '
    '"reason": "<one short sentence>"}}\n'
    "Expand acronyms (LSMO -> La0.7Sr0.3MnO3) and mineral names "
    "(hematite -> Fe2O3). If the text does not name a specific compound, "
    'set "formula" to null.\n\nInput: {text}'
)


def llm_enabled() -> bool:
    return (
        os.getenv("LLM_RECOGNITION", "off").strip().lower() == "on"
        and bool((os.getenv("LLM_API_BASE") or "").strip())
        and bool((os.getenv("LLM_MODEL") or "").strip())
    )


def _call_llm(prompt: str) -> str:
    """HTTP call to any OpenAI-compatible endpoint (Groq/OpenAI/Ollama+openai bridge).

    Module-level so tests can monkeypatch it — no network in unit tests.
    """
    import requests
    base = os.getenv("LLM_API_BASE", "").strip().rstrip("/")
    model = os.getenv("LLM_MODEL", "").strip()
    api_key = (os.getenv("LLM_API_KEY") or "").strip()
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    body: Dict[str, Any] = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": 1000,   # reasoning models burn tokens on hidden thinking
    }
    last_err: Optional[Exception] = None
    for attempt in range(_MAX_RETRIES + 1):
        try:
            resp = requests.post(f"{base}/chat/completions", headers=headers,
                                 json=body, timeout=_TIMEOUT_S)
            payload = resp.json()
            choice = payload["choices"][0]
            if choice.get("finish_reason") == "length":
                return ""          # truncated JSON is unusable
            return choice["message"]["content"] or ""
        except Exception as err:
            last_err = err
            log.debug(f"[llm] attempt {attempt+1} failed: {err}")
    raise RuntimeError(f"LLM unreachable after {_MAX_RETRIES + 1} attempts: {last_err}")


def _parse_reply(content: str) -> Optional[Dict[str, Any]]:
    """Extract the JSON object from the reply; None when malformed."""
    if not content:
        return None
    match = re.search(r"\{.*\}", content, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except Exception:
        return None
    if not isinstance(data, dict) or "formula" not in data:
        return None
    formula = data.get("formula")
    if formula is None:
        return {"formula": None, "confidence": float(data.get("confidence", 0.0)),
                "reason": str(data.get("reason", ""))}
    try:
        data["confidence"] = float(data.get("confidence", 0.0))
    except Exception:
        data["confidence"] = 0.0
    data["formula"] = str(formula).strip()
    return data


def llm_resolve(text: str) -> Optional[Dict[str, Any]]:
    """Ask the LLM for the formula in `text`. Returns a dict with keys
    {formula, confidence, reason, source:"llm_suggested", needs_confirmation:True}
    or None (disabled / unreachable / refused / invalid elements).

    The formula is validated with pymatgen: fictitious elements ("Xx2O3")
    and unparseable junk are rejected here, never passed downstream.
    """
    if not llm_enabled() or not (text or "").strip():
        return None

    key = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
    if key in _CACHE:
        return _CACHE[key]

    try:
        content = _call_llm(_PROMPT.format(text=text.strip()))
    except Exception as err:
        log.debug(f"[llm] resolve failed: {err}")
        _CACHE[key] = None
        return None

    parsed = _parse_reply(content)
    result: Optional[Dict[str, Any]] = None
    if parsed and parsed.get("formula"):
        candidate = parsed["formula"]
        try:
            from pymatgen.core import Composition
            from pymatgen.core.periodic_table import Element
            comp = Composition(candidate)   # raises on unparseable junk
            # pymatgen silently creates DummyElements for fictitious symbols
            # (e.g. "Xx2O3" parses!) — reject anything that is not a real element
            for el in comp.elements:
                if el.symbol not in Element.__members__:
                    raise ValueError(f"fictitious element '{el.symbol}'")
            result = {
                "formula": candidate,
                "confidence": parsed.get("confidence", 0.0),
                "reason": parsed.get("reason", ""),
                "source": "llm_suggested",
                "needs_confirmation": True,
            }
        except Exception:
            # composition unparseable OR contains a fictitious element
            result = None
    if len(_CACHE) > _CACHE_MAX:
        _CACHE.clear()
    _CACHE[key] = result
    return result
