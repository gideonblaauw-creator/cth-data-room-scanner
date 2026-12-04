"""Build DRIVE_TREE_SCHEMA from on-disk uploads (no Drive API)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scanner.crawl import MAX_CONTENT_CHARS_PER_FILE, MAX_FILES_TO_READ_FULLY, _mime_to_type
from scanner.file_text import read_local_file_text


def _ext_type(name: str) -> str:
    return _mime_to_type("application/octet-stream", name)


def crawl_local_uploads(
    directory: str | Path,
    *,
    job_id: str,
    company_name: str,
    read_contents: bool = True,
) -> dict[str, Any]:
    root = Path(directory).resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Upload directory missing: {root}")

    file_nodes: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []

    for path in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not path.is_file():
            continue
        name = path.name
        ftype = _ext_type(name)
        node = {
            "id": f"local:{job_id}:{name}",
            "name": name,
            "type": ftype,
            "size_bytes": path.stat().st_size,
            "content_snippet": None,
            "children": [],
            "_path": str(path),
            "_priority": 0,
        }
        file_nodes.append(node)
        items.append(node)

    if read_contents and file_nodes:
        file_nodes.sort(key=lambda n: n["name"].lower())
        for node in file_nodes[:MAX_FILES_TO_READ_FULLY]:
            snippet = read_local_file_text(
                Path(node["_path"]), MAX_CONTENT_CHARS_PER_FILE
            )
            node["content_snippet"] = snippet
        for node in file_nodes:
            node.pop("_path", None)
            node.pop("_priority", None)

    return {
        "folder_id": f"upload:{job_id}",
        "folder_name": company_name,
        "crawled_at": datetime.now(timezone.utc).isoformat(),
        "total_files": len(items),
        "total_folders": 0,
        "empty_folders": [],
        "items": items,
    }