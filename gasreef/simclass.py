"""Three-way classification of simulation errors (contract C1)."""
from __future__ import annotations

from enum import Enum
from typing import Optional


class SimStatus(str, Enum):
    SUCCEEDED = "SUCCEEDED"
    EXEC_FAILED = "EXEC_FAILED"
    UNKNOWN = "UNKNOWN"


EXEC_FAILED_CODES = frozenset({3, -32015})
EXEC_FAILED_TEXT = ("revert", "out of gas", "invalid opcode")


def classify_sim_error(code: Optional[int], message: Optional[str]) -> SimStatus:
    """Classify one JSON-RPC error. Call it only when the call returned an error."""
    if code in EXEC_FAILED_CODES:
        return SimStatus.EXEC_FAILED
    text = message.lower() if isinstance(message, str) else ""
    if any(part in text for part in EXEC_FAILED_TEXT):
        return SimStatus.EXEC_FAILED
    return SimStatus.UNKNOWN
