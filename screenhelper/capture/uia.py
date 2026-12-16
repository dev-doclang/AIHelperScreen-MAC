"""Shim tương thích tên module `uia` -> `ax` trên macOS."""
from .ax import (
    ERROR_KEYWORDS,
    ERROR_PROCESSES,
    ERROR_THRESHOLD,
    WindowInfo,
    find_error_dialogs,
    keyword_hits,
    score_error,
    window_info,
)

__all__ = [
    "ERROR_KEYWORDS",
    "ERROR_PROCESSES",
    "ERROR_THRESHOLD",
    "WindowInfo",
    "find_error_dialogs",
    "keyword_hits",
    "score_error",
    "window_info",
]
