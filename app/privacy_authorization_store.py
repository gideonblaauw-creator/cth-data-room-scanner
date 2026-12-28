"""
Persistent Ley 1581 authorization records (Redis, no TTL).

RQ job results expire after result_ttl; authorization proof is stored separately
until operators delete it under a retention policy (see docs/RUNBOOK.md).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Mapping

from redis import Redis

logger = logging.getLogger(__name__)

PRIVACY_AUTHORIZATION_KEY_PREFIX = "cth:privacy_authorization:"


def _key(job_id: str) -> str:
    return f"{PRIVACY_AUTHORIZATION_KEY_PREFIX}{job_id}"


def persist_authorization_record(
    redis_conn: Redis,
    job_id: str,
    record: Mapping[str, Any],
) -> None:
    """Write authorization fields; no expiry — retention is operator-defined."""
    payload = {
        "job_id": job_id,
        "privacy_authorization_at": record.get("privacy_authorization_at"),
        "privacy_notice_version": record.get("privacy_notice_version"),
        "marketing_consent": record.get("marketing_consent"),
        "company_name": record.get("company_name"),
        "email": record.get("email"),
    }
    if not (payload["privacy_authorization_at"] or "").strip():
        return
    redis_conn.set(_key(job_id), json.dumps(payload, separators=(",", ":")))


def load_authorization_record(redis_conn: Redis, job_id: str) -> dict[str, Any] | None:
    raw = redis_conn.get(_key(job_id))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        logger.warning("privacy_authorization_store: corrupt record job_id=%s", job_id)
        return None
    return data if isinstance(data, dict) else None