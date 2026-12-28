"""Persistent privacy authorization records in Redis."""

from __future__ import annotations

import fakeredis

from app.privacy_authorization_store import (
    load_authorization_record,
    persist_authorization_record,
)


def test_authorization_record_roundtrip_without_ttl():
    conn = fakeredis.FakeRedis()
    persist_authorization_record(
        conn,
        "job-abc",
        {
            "privacy_authorization_at": "2026-12-28T12:00:00+00:00",
            "privacy_notice_version": "2026-12-28",
            "marketing_consent": True,
            "company_name": "Co",
            "email": "a@b.test",
        },
    )
    assert conn.ttl("cth:privacy_authorization:job-abc") == -1
    loaded = load_authorization_record(conn, "job-abc")
    assert loaded["privacy_notice_version"] == "2026-12-28"
    assert loaded["marketing_consent"] is True