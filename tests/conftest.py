"""Shared fixture: a fixed "today", so replies with days left never depend on the real date."""
from datetime import date

import pytest

import handlers

TODAY = date(2026, 12, 28)


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    monkeypatch.setattr(handlers, "myanmar_today", lambda: TODAY)
