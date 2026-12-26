"""Typed HTTP client communicating strictly with FastAPI /api/v1 endpoints."""

from __future__ import annotations

import uuid
from typing import Any, Literal

import httpx

from mip.api.schemas.analytics import (
    AnalyticsJobRequest,
    AnalyticsJobStatusResponse,
    SemanticClusterResponse,
    TopicDetailResponse,
    TopicResponse,
    TopicTimeSeriesResponse,
)
from mip.api.schemas.common import (
    AuthVerifyResponse,
    DetailedReadinessResponse,
    HealthResponse,
)
from mip.api.schemas.competitors import (
    CompetitorResponse,
    CreateLandscapeSnapshotRequest,
    LandscapeSnapshotResponse,
    ObservationResponse,
)
from mip.api.schemas.ingestion import (
    EnqueueJobResponse,
    IngestionRunResponse,
    ProviderSummaryResponse,
)
from mip.api.schemas.intelligence import (
    AIIntelligenceResponse,
    GenerateIntelligenceRequest,
    GenerateIntelligenceResponse,
)
from mip.api.schemas.niches import (
    DiscoverNichesRequest,
    DiscoverNichesResponse,
    NicheCandidateResponse,
    NicheComparisonResponse,
    NicheDiscoveryRunResponse,
)
from mip.api.schemas.reports import (
    GenerateReportRequest,
    MarketReportResponse,
    MarketReportSummaryResponse,
)
from mip.api.schemas.signals import (
    DetectedSignalResponse,
    TransitionLifecycleRequest,
)


class DashboardApiError(RuntimeError):
    """Sanitized error returned when communicating with the MIP FastAPI backend."""

    def __init__(self, *, status_code: int | None, error_code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message


class DashboardAuthError(DashboardApiError):
    """Raised on 401/403 authentication failures from FastAPI."""


def _extract_error_detail(response: httpx.Response) -> tuple[str, str]:
    try:
        payload = response.json()
    except ValueError:
        return "http_error", f"Backend returned HTTP {response.status_code}."
    if isinstance(payload, dict):
        code = str(payload.get("error_code") or "http_error")
        detail = payload.get("message") or payload.get("detail")
        if isinstance(detail, str) and detail.strip():
            return code, detail.strip()
    return "http_error", f"Backend returned HTTP {response.status_code}."


class MIPApiClient:
    """Stateless synchronous HTTP wrapper around the MIP FastAPI REST API."""

    def __init__(
        self,
        base_url: str,
        *,
        bearer_token: str | None = None,
        timeout: float = 10.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._bearer_token = bearer_token.strip() if bearer_token else None
        self._timeout = timeout
        self._transport = transport

    def _build_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "X-Request-ID": str(uuid.uuid4()),
        }
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        return headers

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        allowed_statuses: tuple[int, ...] = (200,),
    ) -> Any:
        try:
            with httpx.Client(
                base_url=self.base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = client.request(
                    method,
                    path,
                    headers=self._build_headers(),
                    json=json_body,
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise DashboardApiError(
                status_code=None,
                error_code="connection_error",
                message=f"Unable to reach MIP API ({type(exc).__name__}).",
            ) from exc

        if response.status_code in (401, 403):
            code, msg = _extract_error_detail(response)
            raise DashboardAuthError(status_code=response.status_code, error_code=code, message=msg)

        if response.status_code not in allowed_statuses:
            code, msg = _extract_error_detail(response)
            raise DashboardApiError(status_code=response.status_code, error_code=code, message=msg)

        try:
            return response.json()
        except ValueError as exc:
            raise DashboardApiError(
                status_code=response.status_code,
                error_code="invalid_json",
                message="Backend returned a non-JSON response.",
            ) from exc

    def _request_text(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        allowed_statuses: tuple[int, ...] = (200,),
    ) -> str:
        try:
            with httpx.Client(
                base_url=self.base_url,
                timeout=self._timeout,
                transport=self._transport,
            ) as client:
                response = client.request(
                    method,
                    path,
                    headers=self._build_headers(),
                    params=params,
                )
        except httpx.HTTPError as exc:
            raise DashboardApiError(
                status_code=None,
                error_code="connection_error",
                message=f"Unable to reach MIP API ({type(exc).__name__}).",
            ) from exc

        if response.status_code in (401, 403):
            code, msg = _extract_error_detail(response)
            raise DashboardAuthError(status_code=response.status_code, error_code=code, message=msg)

        if response.status_code not in allowed_statuses:
            code, msg = _extract_error_detail(response)
            raise DashboardApiError(status_code=response.status_code, error_code=code, message=msg)

        return response.text

    def get_health(self) -> HealthResponse:
        """Query public API liveness probe (/health)."""
        data = self._request_json("GET", "/health")
        return HealthResponse.model_validate(data)

    def verify_auth(self) -> AuthVerifyResponse:
        """Verify caller credentials against /api/v1/auth/verify."""
        data = self._request_json("GET", "/api/v1/auth/verify")
        return AuthVerifyResponse.model_validate(data)

    def get_system_readiness(self) -> DetailedReadinessResponse:
        """Retrieve authenticated database/pgvector/migration readiness diagnostics."""
        data = self._request_json("GET", "/api/v1/system/readiness", allowed_statuses=(200, 503))
        return DetailedReadinessResponse.model_validate(data)

    def list_providers(self) -> list[ProviderSummaryResponse]:
        """List registered providers and health snapshots."""
        data = self._request_json("GET", "/api/v1/providers")
        return [ProviderSummaryResponse.model_validate(item) for item in data]

    def seed_sample_dataset(self) -> IngestionRunResponse:
        """Trigger idempotent synthetic sample dataset seeding."""
        data = self._request_json("POST", "/api/v1/ingestion/seed")
        return IngestionRunResponse.model_validate(data)

    def enqueue_analytics_job(self, request: AnalyticsJobRequest) -> EnqueueJobResponse:
        """Submit a run_analytics or run_clustering job to background_jobs."""
        data = self._request_json(
            "POST",
            "/api/v1/analytics/jobs",
            json_body=request.model_dump(mode="json"),
            allowed_statuses=(202,),
        )
        return EnqueueJobResponse.model_validate(data)

    def get_analytics_job(self, job_id: uuid.UUID) -> AnalyticsJobStatusResponse:
        """Fetch status for a single background analytics/clustering job."""
        data = self._request_json("GET", f"/api/v1/analytics/jobs/{job_id}")
        return AnalyticsJobStatusResponse.model_validate(data)

    def list_analytics_jobs(
        self,
        *,
        job_type: Literal["run_analytics", "run_clustering"] | None = None,
        status: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[AnalyticsJobStatusResponse]:
        """List persisted analytics/clustering jobs with bounded pagination and filters."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if job_type is not None:
            params["job_type"] = job_type
        if status is not None:
            params["status"] = status
        data = self._request_json("GET", "/api/v1/analytics/jobs", params=params)
        return [AnalyticsJobStatusResponse.model_validate(item) for item in data]

    def list_topics(self, *, limit: int = 500, offset: int = 0) -> list[TopicResponse]:
        """List active market topics."""
        data = self._request_json(
            "GET",
            "/api/v1/analytics/topics",
            params={"limit": limit, "offset": offset},
        )
        return [TopicResponse.model_validate(item) for item in data]

    def get_topic_detail(self, topic_id: uuid.UUID) -> TopicDetailResponse:
        """Retrieve a topic with its trend classifications and opportunity scores."""
        data = self._request_json("GET", f"/api/v1/analytics/topics/{topic_id}")
        return TopicDetailResponse.model_validate(data)

    def get_topic_timeseries(
        self,
        topic_id: uuid.UUID,
        *,
        window_code: Literal["30d", "90d", "6m", "12m", "24m", "5y"] = "24m",
        market_code: str | None = None,
        provider_code: str | None = None,
        metric_name: str | None = None,
        metric_scale: str | None = None,
        granularity: str | None = None,
    ) -> TopicTimeSeriesResponse:
        """Retrieve historical time series for a topic with explicit series selection."""
        params: dict[str, Any] = {"window_code": window_code}
        if market_code is not None:
            params["market_code"] = market_code
        if provider_code is not None:
            params["provider_code"] = provider_code
        if metric_name is not None:
            params["metric_name"] = metric_name
        if metric_scale is not None:
            params["metric_scale"] = metric_scale
        if granularity is not None:
            params["granularity"] = granularity
        data = self._request_json(
            "GET",
            f"/api/v1/analytics/topics/{topic_id}/timeseries",
            params=params,
        )
        return TopicTimeSeriesResponse.model_validate(data)

    def list_clusters(self, *, limit: int = 100, offset: int = 0) -> list[SemanticClusterResponse]:
        """List current semantic or lexical topic clusters."""
        data = self._request_json(
            "GET",
            "/api/v1/analytics/clusters",
            params={"limit": limit, "offset": offset},
        )
        return [SemanticClusterResponse.model_validate(item) for item in data]

    def generate_report(self, request: GenerateReportRequest) -> MarketReportResponse:
        """Synchronously generate and persist a Market Intelligence Report snapshot."""
        data = self._request_json(
            "POST",
            "/api/v1/reports",
            json_body=request.model_dump(mode="json", exclude_none=True),
            allowed_statuses=(201,),
        )
        return MarketReportResponse.model_validate(data)

    def list_reports(
        self,
        *,
        topic_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MarketReportSummaryResponse]:
        """List persisted Market Intelligence Report snapshots newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if topic_id is not None:
            params["topic_id"] = str(topic_id)
        data = self._request_json("GET", "/api/v1/reports", params=params)
        return [MarketReportSummaryResponse.model_validate(item) for item in data]

    def get_report(self, report_id: uuid.UUID) -> MarketReportResponse:
        """Retrieve a complete persisted Market Intelligence Report snapshot."""
        data = self._request_json("GET", f"/api/v1/reports/{report_id}")
        return MarketReportResponse.model_validate(data)

    def export_report(
        self,
        report_id: uuid.UUID,
        *,
        export_format: Literal["markdown", "json"] = "markdown",
    ) -> str:
        """Export a persisted report snapshot as Markdown or JSON."""
        return self._request_text(
            "GET",
            f"/api/v1/reports/{report_id}/export",
            params={"format": export_format},
        )

    def request_intelligence(
        self, request: GenerateIntelligenceRequest
    ) -> GenerateIntelligenceResponse:
        """Enqueue an asynchronous AI intelligence generation job (HTTP 202)."""
        data = self._request_json(
            "POST",
            "/api/v1/intelligence",
            json_body=request.model_dump(mode="json"),
            allowed_statuses=(202,),
        )
        return GenerateIntelligenceResponse.model_validate(data)

    def list_intelligence(
        self,
        *,
        source_report_id: uuid.UUID | None = None,
        status: str | None = None,
        approval_status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[AIIntelligenceResponse]:
        """List persisted AI intelligence reports newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if source_report_id is not None:
            params["source_report_id"] = str(source_report_id)
        if status is not None:
            params["status"] = status
        if approval_status is not None:
            params["approval_status"] = approval_status
        data = self._request_json("GET", "/api/v1/intelligence", params=params)
        return [AIIntelligenceResponse.model_validate(item) for item in data]

    def get_intelligence(self, intelligence_id: uuid.UUID) -> AIIntelligenceResponse:
        """Retrieve a single AI intelligence report."""
        data = self._request_json("GET", f"/api/v1/intelligence/{intelligence_id}")
        return AIIntelligenceResponse.model_validate(data)

    def approve_intelligence(self, intelligence_id: uuid.UUID) -> AIIntelligenceResponse:
        """Approve an eligible AI intelligence report."""
        data = self._request_json("POST", f"/api/v1/intelligence/{intelligence_id}/approve")
        return AIIntelligenceResponse.model_validate(data)

    def reject_intelligence(self, intelligence_id: uuid.UUID) -> AIIntelligenceResponse:
        """Reject an eligible AI intelligence report."""
        data = self._request_json("POST", f"/api/v1/intelligence/{intelligence_id}/reject")
        return AIIntelligenceResponse.model_validate(data)

    def discover_niches(self, request: DiscoverNichesRequest) -> DiscoverNichesResponse:
        """Enqueue a Niche Discovery run (HTTP 202)."""
        data = self._request_json(
            "POST",
            "/api/v1/niches/discover",
            json_body=request.model_dump(mode="json", exclude_none=True),
            allowed_statuses=(202,),
        )
        return DiscoverNichesResponse.model_validate(data)

    def list_niche_runs(
        self, *, limit: int = 20, offset: int = 0
    ) -> list[NicheDiscoveryRunResponse]:
        """List Niche Discovery runs newest first."""
        data = self._request_json(
            "GET",
            "/api/v1/niches/runs",
            params={"limit": limit, "offset": offset},
        )
        return [NicheDiscoveryRunResponse.model_validate(item) for item in data]

    def get_niche_run(self, run_id: uuid.UUID) -> NicheDiscoveryRunResponse:
        """Retrieve a single Niche Discovery run."""
        data = self._request_json("GET", f"/api/v1/niches/runs/{run_id}")
        return NicheDiscoveryRunResponse.model_validate(data)

    def list_niches(
        self,
        *,
        run_id: uuid.UUID | None = None,
        market_code: str | None = None,
        window_code: str | None = None,
        classification: str | None = None,
        min_score: float | None = None,
        confidence: str | None = None,
        data_origin: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[NicheCandidateResponse]:
        """List persisted niche candidates with filtering and pagination."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if run_id is not None:
            params["run_id"] = str(run_id)
        if market_code is not None:
            params["market_code"] = market_code
        if window_code is not None:
            params["window_code"] = window_code
        if classification is not None:
            params["classification"] = classification
        if min_score is not None:
            params["min_score"] = min_score
        if confidence is not None:
            params["confidence"] = confidence
        if data_origin is not None:
            params["data_origin"] = data_origin
        data = self._request_json("GET", "/api/v1/niches", params=params)
        return [NicheCandidateResponse.model_validate(item) for item in data]

    def get_niche_detail(self, niche_id: uuid.UUID) -> NicheCandidateResponse:
        """Retrieve a single niche candidate with constituent topics and provenance."""
        data = self._request_json("GET", f"/api/v1/niches/{niche_id}")
        return NicheCandidateResponse.model_validate(data)

    def create_niche_comparison(self, niche_ids: list[uuid.UUID]) -> NicheComparisonResponse:
        """Create and persist an immutable deterministic comparison snapshot (HTTP 201)."""
        data = self._request_json(
            "POST",
            "/api/v1/niches/comparisons",
            json_body={"niche_ids": [str(nid) for nid in niche_ids]},
            allowed_statuses=(201,),
        )
        return NicheComparisonResponse.model_validate(data)

    def list_niche_comparisons(
        self,
        *,
        compatibility_status: str | None = None,
        data_origin: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> list[NicheComparisonResponse]:
        """List persisted niche comparison snapshots newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if compatibility_status is not None:
            params["compatibility_status"] = compatibility_status
        if data_origin is not None:
            params["data_origin"] = data_origin
        data = self._request_json("GET", "/api/v1/niches/comparisons", params=params)
        return [NicheComparisonResponse.model_validate(item) for item in data]

    def get_niche_comparison(self, comparison_id: uuid.UUID) -> NicheComparisonResponse:
        """Retrieve a single immutable niche comparison snapshot."""
        data = self._request_json("GET", f"/api/v1/niches/comparisons/{comparison_id}")
        return NicheComparisonResponse.model_validate(data)

    def list_competitors(
        self,
        *,
        platform_code: str | None = None,
        confirmed_identity: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[CompetitorResponse]:
        """List registered competitors with filtering and pagination."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if platform_code is not None:
            params["platform_code"] = platform_code
        if confirmed_identity is not None:
            params["confirmed_identity"] = confirmed_identity
        data = self._request_json("GET", "/api/v1/competitors", params=params)
        return [CompetitorResponse.model_validate(item) for item in data]

    def get_competitor(self, competitor_id: uuid.UUID) -> CompetitorResponse:
        """Retrieve a single competitor identity with observation count."""
        data = self._request_json("GET", f"/api/v1/competitors/{competitor_id}")
        return CompetitorResponse.model_validate(data)

    def list_competitor_observations(
        self,
        competitor_id: uuid.UUID,
        *,
        source_type: str | None = None,
        is_synthetic: bool | None = None,
        limit: int = 21,
        offset: int = 0,
    ) -> list[ObservationResponse]:
        """List append-only observations for a competitor newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if source_type is not None:
            params["source_type"] = source_type
        if is_synthetic is not None:
            params["is_synthetic"] = is_synthetic
        data = self._request_json(
            "GET", f"/api/v1/competitors/{competitor_id}/observations", params=params
        )
        return [ObservationResponse.model_validate(item) for item in data]

    def create_landscape_snapshot(
        self, request: CreateLandscapeSnapshotRequest
    ) -> LandscapeSnapshotResponse:
        """Synchronously build and persist a competitive landscape snapshot (HTTP 201)."""
        data = self._request_json(
            "POST",
            "/api/v1/competitors/landscapes",
            json_body=request.model_dump(mode="json", exclude_none=True),
            allowed_statuses=(201,),
        )
        return LandscapeSnapshotResponse.model_validate(data)

    def list_landscape_snapshots(
        self,
        *,
        platform_code: str | None = None,
        data_origin: str | None = None,
        confidence: str | None = None,
        limit: int = 21,
        offset: int = 0,
    ) -> list[LandscapeSnapshotResponse]:
        """List persisted competitive landscape snapshots newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if platform_code is not None:
            params["platform_code"] = platform_code
        if data_origin is not None:
            params["data_origin"] = data_origin
        if confidence is not None:
            params["confidence"] = confidence
        data = self._request_json("GET", "/api/v1/competitors/landscapes", params=params)
        return [LandscapeSnapshotResponse.model_validate(item) for item in data]

    def get_landscape_snapshot(self, snapshot_id: uuid.UUID) -> LandscapeSnapshotResponse:
        """Retrieve a single persisted competitive landscape snapshot."""
        data = self._request_json("GET", f"/api/v1/competitors/landscapes/{snapshot_id}")
        return LandscapeSnapshotResponse.model_validate(data)

    def export_landscape_snapshot(
        self,
        snapshot_id: uuid.UUID,
        *,
        export_format: Literal["json", "markdown"] = "json",
    ) -> str:
        """Download a server-generated deterministic export (JSON or Markdown)."""
        return self._request_text(
            "GET",
            f"/api/v1/competitors/landscapes/{snapshot_id}/export",
            params={"format": export_format},
        )

    def list_signals(
        self,
        *,
        signal_type: str | None = None,
        lifecycle_state: str | None = None,
        data_origin: str | None = None,
        confidence: str | None = None,
        limit: int = 21,
        offset: int = 0,
    ) -> list[DetectedSignalResponse]:
        """List persisted detected signals newest first."""
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if signal_type is not None:
            params["signal_type"] = signal_type
        if lifecycle_state is not None:
            params["lifecycle_state"] = lifecycle_state
        if data_origin is not None:
            params["data_origin"] = data_origin
        if confidence is not None:
            params["confidence"] = confidence
        data = self._request_json("GET", "/api/v1/signals", params=params)
        return [DetectedSignalResponse.model_validate(item) for item in data]

    def get_signal(self, signal_id: uuid.UUID) -> DetectedSignalResponse:
        """Retrieve a single detected signal with lifecycle audit events."""
        data = self._request_json("GET", f"/api/v1/signals/{signal_id}")
        return DetectedSignalResponse.model_validate(data)

    def transition_signal_lifecycle(
        self,
        signal_id: uuid.UUID,
        request: TransitionLifecycleRequest,
    ) -> DetectedSignalResponse:
        """Apply an allowed manual lifecycle transition to a detected signal."""
        data = self._request_json(
            "PATCH",
            f"/api/v1/signals/{signal_id}/lifecycle",
            json_body=request.model_dump(mode="json", exclude_none=True),
        )
        return DetectedSignalResponse.model_validate(data)
