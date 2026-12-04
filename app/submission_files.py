"""Per-job file uploads: storage, validation, path containment, signed URLs."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import time
from pathlib import Path
from typing import Any

from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from scanner import config

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = frozenset({".pdf", ".docx", ".xlsx", ".pptx"})

_MIME_BY_EXT = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def upload_root() -> Path:
    root = config.UPLOAD_DATA_DIR
    root.mkdir(parents=True, exist_ok=True)
    return root


def job_upload_dir(job_id: str) -> Path:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", job_id)
    if not safe_id:
        raise ValueError("invalid job id")
    path = upload_root() / safe_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def _signing_secret() -> bytes:
    secret = config.UPLOAD_SIGNING_SECRET or config.DATAROOM_CALLBACK_TOKEN
    if not secret:
        secret = config.DATAROOM_AGENT_WEBHOOK_SECRET or "dev-insecure-upload-signing"
    return secret.encode("utf-8")


def _signature(job_id: str, relative_name: str, exp: int) -> str:
    payload = f"{job_id}\n{relative_name}\n{exp}".encode("utf-8")
    return hmac.new(_signing_secret(), payload, hashlib.sha256).hexdigest()


def build_signed_upload_url(job_id: str, stored_name: str, *, exp: int | None = None) -> str:
    exp = exp or int(time.time()) + config.UPLOAD_URL_TTL_SECONDS
    rel = stored_name
    sig = _signature(job_id, rel, exp)
    root = config.DATAROOM_PUBLIC_BASE_URL.rstrip("/")
    prefix = config.APPLICATION_ROOT.rstrip("/")
    from urllib.parse import quote

    encoded = quote(rel, safe="")
    return (
        f"{root}{prefix}/api/internal/uploads/{job_id}/{encoded}"
        f"?exp={exp}&sig={sig}"
    )


def verify_signed_upload(
    job_id: str, stored_name: str, exp: int, sig: str
) -> bool:
    if exp < int(time.time()):
        return False
    expected = _signature(job_id, stored_name, exp)
    return hmac.compare_digest(expected, sig)


def resolve_stored_path(job_id: str, stored_name: str) -> Path | None:
    """Resolve file under job dir; return None if path escapes job directory."""
    base = job_upload_dir(job_id).resolve()
    # stored_name is always a bare filename from our save path
    if "/" in stored_name or stored_name.startswith("."):
        return None
    candidate = (base / stored_name).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    if not candidate.is_file():
        return None
    return candidate


def validate_upload_file(file: FileStorage) -> tuple[str | None, str | None]:
    """Returns (error_message, None) or (None, safe_stored_name)."""
    if not file or not file.filename:
        return None, None
    raw_name = file.filename
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        return (
            "Tipo de archivo no permitido (solo PDF, DOCX, XLSX, PPTX). "
            "/ File type not allowed (PDF, DOCX, XLSX, PPTX only).",
            None,
        )
    safe = secure_filename(Path(raw_name).name)
    if not safe or Path(safe).suffix.lower() != ext:
        safe = f"upload{ext}"
    # Peek size — werkzeug may not know Content-Length per file
    file.stream.seek(0, 2)
    size = file.stream.tell()
    file.stream.seek(0)
    if size > config.MAX_UPLOAD_FILE_BYTES:
        mb = config.MAX_UPLOAD_FILE_BYTES // (1024 * 1024)
        return (
            f"Archivo demasiado grande (máx. {mb} MB por archivo). "
            f"/ File too large (max {mb} MB per file).",
            None,
        )
    return None, safe


def save_job_uploads(
    job_id: str, files: list[FileStorage]
) -> tuple[list[dict[str, Any]], str | None]:
    """
    Save validated uploads under job directory.
    Returns (file_refs, error_message).
    """
    saved: list[dict[str, Any]] = []
    seen_names: dict[str, int] = {}

    for file in files:
        err, safe_name = validate_upload_file(file)
        if err:
            return [], err
        if not safe_name:
            continue

        name = safe_name
        if name in seen_names:
            seen_names[name] += 1
            stem = Path(name).stem
            name = f"{stem}-{seen_names[name]}{Path(name).suffix}"
        else:
            seen_names[name] = 1

        dest = job_upload_dir(job_id) / name
        file.save(dest)
        ext = dest.suffix.lower()
        saved.append(
            {
                "name": name,
                "stored_path": str(dest),
                "size_bytes": dest.stat().st_size,
                "mime_type": _MIME_BY_EXT.get(ext, "application/octet-stream"),
            }
        )
        logger.info("Saved upload %s for job %s (%s bytes)", name, job_id, dest.stat().st_size)

    if not saved:
        return [], (
            "Sube al menos un archivo o indica un enlace de Drive. "
            "/ Upload at least one file or provide a Drive folder link."
        )
    return saved, None


def signed_file_refs(job_id: str, saved: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in saved:
        name = item["name"]
        out.append(
            {
                "name": name,
                "url": build_signed_upload_url(job_id, name),
                "mime_type": item.get("mime_type"),
                "size_bytes": item.get("size_bytes"),
            }
        )
    return out