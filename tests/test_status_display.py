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
    assert "CTH" in sanitize_user_error('File "/app/worker.py", line 9', ui_lang="en")
    assert "CTH" in sanitize_user_error('File "/app/worker.py", line 9', ui_lang="es")


def test_mask_email_and_phone():
    from app.status_display import mask_email_for_display, mask_phone_for_display

    assert mask_email_for_display("gideon@cleantechhub.net") == "g***@cleantechhub.net"
    assert "***" in mask_phone_for_display("+573001234567")


def test_submission_lines_hidden_without_access():
    job = MagicMock()
    job.meta = {
        "submission": {
            "full_name": "Ada Lovelace",
            "email": "ada@fixture.test",
            "phone": "+573001234567",
            "source_mode": "drive",
        }
    }
    ctx = build_status_context(
        job,
        job_id="job-mask",
        status_key="started",
        result_text=None,
        error_text=None,
        access_granted=False,
    )
    assert ctx["result_lines"] == []


def test_submission_lines_mask_pii_when_access_granted():
    job = MagicMock()
    job.meta = {
        "submission": {
            "full_name": "Ada Lovelace",
            "email": "ada@fixture.test",
            "phone": "+573001234567",
            "source_mode": "drive",
        }
    }
    ctx = build_status_context(
        job,
        job_id="job-mask",
        status_key="started",
        result_text=None,
        error_text=None,
        access_granted=True,
    )
    joined = " ".join(ctx["result_lines"])
    assert "ada@fixture.test" not in joined
    assert "+573001234567" not in joined
    assert "Ada Lovelace" in joined
    assert "@" in joined


def test_scan_results_hidden_without_access():
    job = MagicMock()
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        META_AGENT_RESULT: {
            "company_name": "Secret Co",
            "overall_score": 4.2,
            "recommendation": "go",
        },
    }
    ctx = build_status_context(
        job,
        job_id="job-hidden",
        status_key="started",
        result_text="Score: 9.9/5.0 — confidential",
        error_text=None,
        access_granted=False,
    )
    joined = " ".join(ctx["result_lines"])
    assert "Secret" not in joined
    assert "Score" not in joined


def test_public_result_lines_localized():
    from app.status_display import _public_result_lines

    payload = {
        "company_name": "Acme",
        "overall_score": 3.5,
        "recommendation": "go",
    }
    en = " ".join(_public_result_lines(payload, ui_lang="en"))
    es = " ".join(_public_result_lines(payload, ui_lang="es"))
    assert "Company: Acme" in en
    assert "Score: 3.5" in en
    assert "Empresa: Acme" in es
    assert "Puntuación: 3.5" in es
    assert "Company:" not in es
    assert "Empresa:" not in en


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
        job_id="job-report",
        status_key="finished",
        result_text=None,
        error_text=None,
        rq_result=None,
        ui_lang="en",
        access_granted=True,
    )
    assert ctx["status_label"] == "Report ready"
    assert ctx["report_link"] == "https://docs.google.com/document/d/doc1/edit"
    assert ctx["status_css"] == "finished"
    assert any("Company: Acme" in line for line in ctx["result_lines"])


def test_build_status_context_spanish_result_labels():
    job = MagicMock()
    job.meta = {
        META_AGENT_STATE: AGENT_STATE_COMPLETED,
        META_AGENT_RESULT: {
            "company_name": "Acme",
            "overall_score": 4.0,
            "recommendation": "go",
        },
        "submission": {
            "full_name": "Ada",
            "email": "a@b.co",
            "phone": "+573001234567",
            "source_mode": "drive",
        },
    }
    ctx = build_status_context(
        job,
        job_id="job-es",
        status_key="finished",
        result_text=None,
        error_text=None,
        ui_lang="es",
        access_granted=True,
    )
    joined = " ".join(ctx["result_lines"])
    assert "Empresa:" in joined
    assert "Contacto:" in joined
    assert "Origen: Google Drive" in joined
    assert "Company:" not in joined