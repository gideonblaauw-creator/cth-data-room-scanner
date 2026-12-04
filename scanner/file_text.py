"""Extract plain text from local dataroom files (upload path)."""

from __future__ import annotations

import io
import logging
import re
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)


def _strip_xml(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def read_local_file_text(path: Path, max_chars: int) -> str | None:
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            parts: list[str] = []
            for page in reader.pages[:20]:
                parts.append(page.extract_text() or "")
                if sum(len(p) for p in parts) >= max_chars:
                    break
            return "".join(parts)[:max_chars]

        if suffix == ".docx":
            with zipfile.ZipFile(path) as zf:
                xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
            return _strip_xml(xml)[:max_chars]

        if suffix == ".xlsx":
            with zipfile.ZipFile(path) as zf:
                xml = zf.read("xl/sharedStrings.xml").decode("utf-8", errors="replace")
            return _strip_xml(xml)[:max_chars]

        if suffix == ".pptx":
            with zipfile.ZipFile(path) as zf:
                names = sorted(n for n in zf.namelist() if n.startswith("ppt/slides/slide"))
                parts = []
                for name in names[:30]:
                    xml = zf.read(name).decode("utf-8", errors="replace")
                    parts.append(_strip_xml(xml))
                    if sum(len(p) for p in parts) >= max_chars:
                        break
            return " ".join(parts)[:max_chars]

        data = path.read_bytes()
        try:
            return data.decode("utf-8", errors="replace")[:max_chars]
        except Exception:
            return f"[Binary file — {path.name}, {len(data)} bytes]"
    except Exception as exc:
        logger.warning("local file read failed %s: %s", path, exc)
        return f"[Could not read {path.name}: {exc}]"