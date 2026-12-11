"""HTTP-decoupled Streamlit dashboard package for MIP (ADR-004, ADR-013)."""

from __future__ import annotations

__all__ = ["DashboardSettings", "MIPApiClient"]

from mip.dashboard.api_client import MIPApiClient
from mip.dashboard.config import DashboardSettings
