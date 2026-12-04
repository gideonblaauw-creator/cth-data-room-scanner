"""Status page: friendly labels, report link, path sanitization."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.agent import META_AGENT_RESULT, META_AGENT_STATE, AGENT_STATE_COMPLETED
from app.status_display import (
    build_status_context,
    filter_summary_text,
    friendly_status_label,
    sanitize_user_error,
)


def test_friendly_finished_label():
    assert friendly_status_label("finished") == "Report ready"


def test_filter_summary_strips_paths():
    summary = """✅ Scan complete: Co
   Score: 3.5/5.0 — go
   HTML:  /app/output/co-2026-01.html
   PDF:   /tmp/co.pdf
   Drive: https://drive.google.com/drive/folders/abc"""
    lines = filter_summary_text(summary)
    assert any("Score:" in ln for ln in lines)
    assert not any("/app/output" in ln for ln in lines)
    assert not any("HTML:" in ln for ln in lines)


def test_sanitize_internal_errors():
    assert "contact CTH" in sanitize_user_error('File "/app/worker.py", line 9')


def test_build_status_context_report_link():
    job = MagicMock()
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        "report_url": "https://docs.google.com/document/d/doc1/edit",
        META_AGENT_RESULT: {
            "company_name": "Acme",
            "overall_score": 4.0,
            "recommendation": "go",
            "drive_folder_url": "https://docs.google.com/document/d/doc1/edit",
        },
    }
    ctx = build_status_context(
        job,
        status_key="finished",
        result_text=None,
        error_text=None,
        rq_result=None,
    )
    assert ctx["status_label"] == "Report ready"
    assert ctx["report_link"] == "https://docs.google.com/document/d/doc1/edit"
    assert ctx["status_css"] == "finished"
    assert any("Acme" in line for line in ctx["result_lines"])