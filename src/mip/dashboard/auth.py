"""ADR-013 authentication gate and reverse-proxy trust boundary for Streamlit."""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import httpx
import streamlit as st

from mip.dashboard.api_client import DashboardApiError, DashboardAuthError, MIPApiClient
from mip.dashboard.config import DashboardSettings

_SESSION_TOKEN_KEY = "mip_dashboard_bearer_token"  # noqa: S105
_SESSION_ACTOR_KEY = "mip_dashboard_actor"
_MAX_IDENTITY_LEN = 255


@dataclass(frozen=True)
class DashboardSession:
    """Authenticated dashboard session context for the current browser tab."""

    actor: str
    auth_mode: Literal["none", "token", "reverse_proxy"]
    bearer_token: str | None = None


def clear_token_session() -> None:
    """Clear stored user Bearer token and actor from Streamlit session_state."""
    st.session_state.pop(_SESSION_TOKEN_KEY, None)
    st.session_state.pop(_SESSION_ACTOR_KEY, None)


def verify_reverse_proxy_headers(
    headers: Mapping[str, str],
    settings: DashboardSettings,
) -> DashboardSession:
    """Verify upstream proxy shared secret before trusting the identity header."""
    normalized = {str(k).lower(): str(v) for k, v in headers.items()}

    expected_secret = (
        settings.MIP_PROXY_SHARED_SECRET.get_secret_value()
        if settings.MIP_PROXY_SHARED_SECRET is not None
        else ""
    )
    if not expected_secret:
        raise PermissionError("Reverse proxy shared secret is not configured.")

    provided_secret = normalized.get("x-mip-proxy-secret", "")
    if (
        not provided_secret
        or any(ch in provided_secret for ch in ("\r", "\n", "\x00"))
        or not hmac.compare_digest(
            provided_secret.encode("utf-8"),
            expected_secret.encode("utf-8"),
        )
    ):
        raise PermissionError("Untrusted proxy request: invalid or missing X-MIP-Proxy-Secret.")

    header_key = settings.MIP_TRUSTED_IDENTITY_HEADER.lower()
    raw_identity = normalized.get(header_key, "")
    identity = raw_identity.strip()
    if (
        not identity
        or len(identity) > _MAX_IDENTITY_LEN
        or "," in identity
        or any(ch in identity for ch in ("\r", "\n", "\x00"))
    ):
        raise PermissionError(
            f"Missing or invalid trusted identity header '{settings.MIP_TRUSTED_IDENTITY_HEADER}'."
        )

    service_token = (
        settings.MIP_API_AUTH_TOKEN.get_secret_value()
        if settings.MIP_API_AUTH_TOKEN is not None
        else None
    )
    if not service_token:
        raise PermissionError("Dashboard service API token is not configured for reverse_proxy.")

    return DashboardSession(
        actor=identity,
        auth_mode="reverse_proxy",
        bearer_token=service_token,
    )


def require_dashboard_session(
    settings: DashboardSettings,
    *,
    transport: httpx.BaseTransport | None = None,
) -> DashboardSession | None:
    """Enforce ADR-013 authentication on the Streamlit UI; returns None when gated."""
    if settings.MIP_AUTH_MODE == "none":
        return DashboardSession(actor="local-anonymous", auth_mode="none", bearer_token=None)

    if settings.MIP_AUTH_MODE == "reverse_proxy":
        try:
            raw_headers = dict(st.context.headers)
            return verify_reverse_proxy_headers(raw_headers, settings)
        except PermissionError as exc:
            st.error(f"Authentication required: {exc}")
            return None

    # MIP_AUTH_MODE == "token": strictly per-session user login (never auto-reads env token).
    stored_token = st.session_state.get(_SESSION_TOKEN_KEY)
    stored_actor = st.session_state.get(_SESSION_ACTOR_KEY)
    if isinstance(stored_token, str) and stored_token:
        return DashboardSession(
            actor=str(stored_actor or "token-client"),
            auth_mode="token",
            bearer_token=stored_token,
        )

    st.subheader("Sign in to MIP")
    st.caption("LAN token authentication is active (ADR-013). Enter your API Bearer token.")
    with st.form("mip_token_login_form", clear_on_submit=False):
        entered_token = st.text_input("API Bearer Token", type="password", key="login_token_input")
        submitted = st.form_submit_button("Verify & Sign In")

    if submitted:
        candidate = entered_token.strip()
        if not candidate:
            st.error("Please enter a Bearer token.")
            return None
        client = MIPApiClient(
            settings.MIP_API_BASE_URL,
            bearer_token=candidate,
            timeout=settings.MIP_API_TIMEOUT_SECONDS,
            transport=transport,
        )
        try:
            verified = client.verify_auth()
        except DashboardAuthError:
            clear_token_session()
            st.error("Invalid Bearer token.")
            return None
        except DashboardApiError as exc:
            st.error(f"Unable to verify token: {exc.message}")
            return None

        st.session_state[_SESSION_TOKEN_KEY] = candidate
        st.session_state[_SESSION_ACTOR_KEY] = verified.actor
        st.rerun()

    return None
