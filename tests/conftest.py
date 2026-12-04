"""Test configuration."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def agent_env(monkeypatch):
    monkeypatch.setattr("scanner.config.DATAROOM_AI_MODE", "agent")
    monkeypatch.setattr(
        "scanner.config.DATAROOM_AGENT_WEBHOOK_URL",
        "https://api2.cursor.sh/automations/webhook/test",
    )
    monkeypatch.setattr("scanner.config.DATAROOM_AGENT_WEBHOOK_SECRET", "hook-secret")
    monkeypatch.setattr("scanner.config.DATAROOM_CALLBACK_TOKEN", "callback-token")
    monkeypatch.setattr("scanner.config.DATAROOM_AGENT_TIMEOUT_MINUTES", 120)
    monkeypatch.setattr("scanner.config.APPLICATION_ROOT", "/dataroom")
    monkeypatch.setattr(
        "scanner.config.DATAROOM_PUBLIC_BASE_URL", "https://apps.cleantechhub.net"
    )
