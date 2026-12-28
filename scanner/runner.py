"""
scanner/runner.py
Headless orchestrator for scan.md steps 1–7.

  1. Parse input (folder URL/ID, lang, company name)
  2. Crawl Drive folder
  3. Score across 8 pillars (LLM)
  4. Render HTML report
  5. Generate PDF (Playwright)
  6. Upload to shared Drive reports folder
  7. Return summary
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from scanner.config import DRIVE_REPORTS_FOLDER_ID, ensure_output_dir
from scanner.crawl import crawl_folder, extract_folder_id
from scanner.local_crawl import crawl_local_uploads
from scanner.pdf import convert as pdf_convert
from scanner.render import render_report, save_html, slugify
from scanner.score_runner import load_becaps_fixture, score_data_room
from scanner.report_share import ReportShareResult
from scanner.upload import upload_report

logger = logging.getLogger(__name__)


@dataclass
class ScanRequest:
    drive_url_or_id: str
    company_name: str
    lang: str = "es"
    context_notes: str = ""
    contact: str = ""
    dry_run: bool = False
    skip_upload: bool = False
    skip_crawl: bool = False
    local_upload_dir: str | None = None
    upload_job_id: str | None = None


@dataclass
class ScanResult:
    company_name: str
    slug: str
    scan_date: str
    overall_score: float
    recommendation: str
    html_path: str
    pdf_path: str | None
    drive_folder_url: str | None = None
    errors: list[str] = field(default_factory=list)
    share_warnings: list[str] = field(default_factory=list)
    report_url: str | None = None

    def summary(self) -> str:
        lines = [
            f"✅ Scan complete: {self.company_name}",
            f"   Score: {self.overall_score}/5.0 — {self.recommendation}",
            f"   HTML:  {self.html_path}",
            f"   PDF:   {self.pdf_path or '(not generated)'}",
        ]
        if self.drive_folder_url:
            lines.append(f"   Drive: {self.drive_folder_url}")
        if self.errors:
            lines.append(f"   Warnings: {'; '.join(self.errors)}")
        return "\n".join(lines)


def run_scan(req: ScanRequest) -> ScanResult:
    """Execute the full scan pipeline (steps 1–7)."""
    # Step 1 — Parse input
    slug = slugify(req.company_name)
    scan_date = date.today().isoformat()
    output_dir = str(ensure_output_dir())
    errors: list[str] = []

    use_local = bool(req.local_upload_dir and req.upload_job_id)
    if use_local:
        folder_id = f"upload:{req.upload_job_id}"
    elif req.drive_url_or_id:
        folder_id = extract_folder_id(req.drive_url_or_id)
    else:
        raise ValueError("Drive folder URL or uploaded files are required")

    # Step 2 — Crawl
    if req.dry_run or req.skip_crawl:
        tree = {
            "folder_id": folder_id,
            "folder_name": req.company_name,
            "crawled_at": scan_date,
            "total_files": 0,
            "total_folders": 0,
            "empty_folders": [],
            "items": [],
        }
        logger.info("runner: dry-run — skipping crawl")
    elif use_local:
        logger.info("runner: reading local uploads for job %s", req.upload_job_id)
        tree = crawl_local_uploads(
            req.local_upload_dir,
            job_id=req.upload_job_id or "",
            company_name=req.company_name,
        )
    else:
        from scanner.drive_access_guard import DriveAccessCheckError, assert_drive_not_publicly_shared

        logger.info("runner: verifying Drive permissions for %s", folder_id)
        try:
            assert_drive_not_publicly_shared(folder_id)
        except DriveAccessCheckError as exc:
            raise ValueError(exc.bilingual_message()) from exc
        logger.info("runner: crawling folder %s", folder_id)
        tree = crawl_folder(folder_id)

    # Step 3 — Score
    if req.dry_run:
        logger.info("runner: dry-run — using BeCaps calibration fixture")
        scoring = load_becaps_fixture()
        scoring["company"]["name"] = req.company_name
        scoring["company"]["scan_date"] = scan_date
        scoring["company"]["drive_folder_id"] = folder_id
        scoring["company"]["language"] = req.lang
    else:
        logger.info("runner: scoring data room for %s", req.company_name)
        scoring = score_data_room(
            tree,
            req.company_name,
            lang=req.lang,
            scan_date=scan_date,
            drive_folder_id=folder_id,
            context_notes=req.context_notes,
        )

    # Step 4 — Render HTML
    logger.info("runner: rendering HTML report")
    html = render_report(scoring, lang=req.lang)
    html_path = save_html(html, slug, scan_date, output_dir=output_dir)

    # Step 5 — Generate PDF
    pdf_path = html_path.replace(".html", ".pdf")
    pdf_ok = pdf_convert(html_path, pdf_path)
    if not pdf_ok:
        pdf_path = None
        errors.append("PDF generation failed — HTML saved only")

    # Step 6 — Upload to Drive
    drive_url = None
    upload_result: dict[str, str] | None = None
    share_outcome = ReportShareResult()
    if not req.skip_upload and not req.dry_run:
        try:
            logger.info("runner: uploading to Drive folder %s", DRIVE_REPORTS_FOLDER_ID)
            upload_result, share_outcome = upload_report(
                html_path,
                pdf_path,
                slug,
                scan_date,
                founder_email=req.contact or None,
            )
            drive_url = upload_result["folder_url"]
            if share_outcome.warnings:
                errors.append("drive_share_partial")
        except Exception as exc:
            errors.append(f"Drive upload failed: {exc}")
            logger.exception("runner: upload failed")
    elif req.dry_run:
        logger.info("runner: dry-run — skipping Drive upload")

    overall = scoring.get("overall", {})
    return ScanResult(
        company_name=req.company_name,
        slug=slug,
        scan_date=scan_date,
        overall_score=overall.get("score", 0.0),
        recommendation=overall.get("recommendation", "unknown"),
        html_path=html_path,
        pdf_path=pdf_path,
        drive_folder_url=drive_url,
        report_url=upload_result["html_url"] if upload_result else None,
        errors=errors,
        share_warnings=share_outcome.warnings,
    )
