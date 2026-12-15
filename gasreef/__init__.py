"""Gasreef: preflight, explain and verify Pharos native sponsored transactions."""

__version__ = "0.3.5"

from .abi import Call, PaymentContext  # noqa: E402
from .decide import Facts, Outcome, Verdict, classify, matches, predict  # noqa: E402
from .explain import explain  # noqa: E402
from .guard import GuardedResult, guarded_send  # noqa: E402
from .preflight import build_context, preflight  # noqa: E402
from .rpc import Rpc, RpcError  # noqa: E402
from .sizer import Sizing, size  # noqa: E402

__all__ = [
    "Call",
    "PaymentContext",
    "Facts",
    "Outcome",
    "Verdict",
    "classify",
    "matches",
    "predict",
    "explain",
    "build_context",
    "preflight",
    "Rpc",
    "RpcError",
    "size",
    "Sizing",
    "guarded_send",
    "GuardedResult",
]
