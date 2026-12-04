"""
scanner/drive_ids.py
Extract Google Drive file or folder IDs from common URL shapes.
"""

from __future__ import annotations

import re

# folders/ID, file/d/ID, document/d/ID, spreadsheets/d/ID, presentation/d/ID, open?id=ID
_ID_PATTERNS = (
    re.compile(r"/drive/folders/([a-zA-Z0-9_-]+)"),
    re.compile(r"/file/d/([a-zA-Z0-9_-]+)"),
    re.compile(r"/document/d/([a-zA-Z0-9_-]+)"),
    re.compile(r"/spreadsheets/d/([a-zA-Z0-9_-]+)"),
    re.compile(r"/presentation/d/([a-zA-Z0-9_-]+)"),
    re.compile(r"[?&]id=([a-zA-Z0-9_-]+)"),
)


def extract_drive_resource_id(url: str) -> str | None:
    """Return a Drive file or folder ID from a share/view URL, or None."""
    text = (url or "").strip()
    if not text:
        return None
    for pattern in _ID_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(1)
    return None