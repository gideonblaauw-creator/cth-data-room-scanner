"""Map scan outcomes to Growth desk Monday labels."""

from __future__ import annotations

VERDICT_PENDING = "Pending"
VERDICT_STRONG = "Strong"
VERDICT_MAYBE = "Maybe"
VERDICT_NO = "No"

FIT_GO = "GO"
FIT_NO_GO = "NO GO"


def recommendation_to_verdict(recommendation: str | None) -> str:
    rec = (recommendation or "").strip().lower()
    if rec == "go_phase1":
        return VERDICT_STRONG
    if rec == "tier2":
        return VERDICT_MAYBE
    if rec in ("not_ready", "decline"):
        return VERDICT_NO
    if rec in ("unknown", ""):
        return VERDICT_PENDING
    return VERDICT_PENDING


def recommendation_to_fit_go(recommendation: str | None) -> str:
    """Human-review release: GO only for Phase 1 candidates; else NO GO; tier2 left blank."""
    rec = (recommendation or "").strip().lower()
    if rec == "go_phase1":
        return FIT_GO
    if rec in ("not_ready", "decline"):
        return FIT_NO_GO
    return ""