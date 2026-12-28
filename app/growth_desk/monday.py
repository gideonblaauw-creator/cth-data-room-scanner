"""Monday.com GraphQL client for Growth desk logging (no live calls in tests)."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from typing import Any

from scanner import config

logger = logging.getLogger(__name__)

CREATE_ITEM_MUTATION = """
mutation ($boardId: ID!, $itemName: String!, $columnValues: JSON!) {
  create_item(board_id: $boardId, item_name: $itemName, column_values: $columnValues) {
    id
  }
}
"""

UPDATE_COLUMNS_MUTATION = """
mutation ($boardId: ID!, $itemId: ID!, $columnValues: JSON!) {
  change_multiple_column_values(
    board_id: $boardId,
    item_id: $itemId,
    column_values: $columnValues
  ) {
    id
  }
}
"""


class MondayAPIError(RuntimeError):
    def __init__(self, message: str, *, errors: list | None = None):
        super().__init__(message)
        self.errors = errors or []


def _graphql(query: str, variables: dict[str, Any]) -> dict[str, Any]:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    req = urllib.request.Request(
        config.MONDAY_API_URL,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": config.MONDAY_API_TOKEN,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise MondayAPIError(f"Monday HTTP {exc.code}: {detail}") from exc
    except urllib.error.URLError as exc:
        raise MondayAPIError(f"Monday network error: {exc}") from exc

    if payload.get("errors"):
        raise MondayAPIError("Monday GraphQL errors", errors=payload["errors"])
    return payload.get("data") or {}


def _link_column(url: str, *, text: str = "CTH ops") -> dict[str, str]:
    return {"url": url, "text": text}


def _email_column(email: str) -> dict[str, str]:
    return {"email": email, "text": email}


def build_column_values(
    *,
    company_name: str,
    email: str,
    verdict: str,
    fit_go: str,
    consent_basis: str,
    restricted_link: str,
    submission_id: str,
) -> dict[str, Any]:
    values: dict[str, Any] = {
        config.MONDAY_COL_COMPANY: company_name,
        config.MONDAY_COL_SOURCE_APP: config.GROWTH_DESK_SOURCE_APP,
        config.MONDAY_COL_EMAIL: _email_column(email),
        config.MONDAY_COL_VERDICT: {"label": verdict},
        config.MONDAY_COL_CONSENT: consent_basis,
        config.MONDAY_COL_SUBMISSION_ID: submission_id,
    }
    if restricted_link:
        values[config.MONDAY_COL_RESTRICTED_LINK] = _link_column(restricted_link)
    if fit_go:
        values[config.MONDAY_COL_FIT_GO] = {"label": fit_go}
    return values


def create_submission_item(
    *,
    item_name: str,
    company_name: str,
    email: str,
    verdict: str,
    fit_go: str,
    consent_basis: str,
    restricted_link: str,
    submission_id: str,
) -> str:
    column_values = build_column_values(
        company_name=company_name,
        email=email,
        verdict=verdict,
        fit_go=fit_go,
        consent_basis=consent_basis,
        restricted_link=restricted_link,
        submission_id=submission_id,
    )
    data = _graphql(
        CREATE_ITEM_MUTATION,
        {
            "boardId": config.MONDAY_BOARD_ID,
            "itemName": item_name,
            "columnValues": json.dumps(column_values),
        },
    )
    item_id = (data.get("create_item") or {}).get("id")
    if not item_id:
        raise MondayAPIError("Monday create_item returned no id")
    return str(item_id)


def update_submission_item(
    *,
    item_id: str,
    company_name: str | None = None,
    email: str | None = None,
    verdict: str | None = None,
    fit_go: str | None = None,
    consent_basis: str | None = None,
    restricted_link: str | None = None,
    submission_id: str | None = None,
) -> None:
    values: dict[str, Any] = {}
    if company_name is not None:
        values[config.MONDAY_COL_COMPANY] = company_name
    if email is not None:
        values[config.MONDAY_COL_EMAIL] = _email_column(email)
    if verdict is not None:
        values[config.MONDAY_COL_VERDICT] = {"label": verdict}
    if fit_go is not None and fit_go != "":
        values[config.MONDAY_COL_FIT_GO] = {"label": fit_go}
    if consent_basis is not None:
        values[config.MONDAY_COL_CONSENT] = consent_basis
    if restricted_link is not None and restricted_link:
        values[config.MONDAY_COL_RESTRICTED_LINK] = _link_column(restricted_link)
    if submission_id is not None:
        values[config.MONDAY_COL_SUBMISSION_ID] = submission_id
    if not values:
        return
    _graphql(
        UPDATE_COLUMNS_MUTATION,
        {
            "boardId": config.MONDAY_BOARD_ID,
            "itemId": item_id,
            "columnValues": json.dumps(values),
        },
    )