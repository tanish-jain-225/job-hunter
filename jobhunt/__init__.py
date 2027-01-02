"""jobhunt: Autonomous AI-Powered Career Intelligence & Job Hunting Agent."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

__version__ = "2.4.1"

if TYPE_CHECKING:
    from . import digest, llm, memory, providers, store
    from .fetch import Job, fetch_all, fetch_board
    from .memory import SupabaseMemory
    from .multi import run_multi_user_pipeline
    from .prefilter import prefilter
    from .store import Store
    from .web import create_app

_LAZY_SUBMODULES = frozenset({"digest", "llm", "memory", "providers", "store"})
_LAZY_ATTRS: dict[str, tuple[str, str]] = {
    "Job": (".fetch", "Job"),
    "fetch_all": (".fetch", "fetch_all"),
    "fetch_board": (".fetch", "fetch_board"),
    "SupabaseMemory": (".memory", "SupabaseMemory"),
    "run_multi_user_pipeline": (".multi", "run_multi_user_pipeline"),
    "prefilter": (".prefilter", "prefilter"),
    "Store": (".store", "Store"),
    "create_app": (".web", "create_app"),
}


def __getattr__(name: str) -> Any:
    """Lazily import submodules and public symbols to avoid eager startup overhead."""
    if name in _LAZY_SUBMODULES:
        mod = importlib.import_module(f".{name}", __name__)
        globals()[name] = mod
        return mod
    if name in _LAZY_ATTRS:
        mod_path, attr = _LAZY_ATTRS[name]
        mod = importlib.import_module(mod_path, __name__)
        val = getattr(mod, attr)
        globals()[name] = val
        return val
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(list(globals().keys()) + __all__)


__all__ = [
    "Job",
    "Store",
    "SupabaseMemory",
    "create_app",
    "digest",
    "fetch_all",
    "fetch_board",
    "llm",
    "memory",
    "prefilter",
    "providers",
    "run_multi_user_pipeline",
    "store",
    "__version__",
]
