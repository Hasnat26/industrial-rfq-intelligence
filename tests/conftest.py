"""Shared test fixtures."""

from __future__ import annotations

import pytest

from industrial_rfq.api import ratelimit as rfq_ratelimit


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> object:
    """Auth rate-limit state must not leak between tests."""
    rfq_ratelimit.clear()
    yield
