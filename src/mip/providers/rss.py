"""Public RSS/Atom feed provider (defusedxml, SSRF-hardened, PII-sanitised)."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from xml.etree.ElementTree import Element

import defusedxml.ElementTree as DefusedET
import httpx

from mip.providers.base import (
    BaseProvider,
    CollectionRequest,
    NormalisedContentEvidenceRecord,
    NormalisedRecord,
    ProviderCapabilities,
    ProviderHealth,
    RawProviderRecord,
    ValidationResult,
)
from mip.providers.ssrf import redact_url, ssrf_safe_fetch

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


def _sanitise_text(raw_text: str | None, *, max_len: int = 1000) -> str | None:
    if not raw_text:
        return None
    stripped = _HTML_TAG_RE.sub(" ", raw_text)
    stripped = _EMAIL_RE.sub("[redacted-email]", stripped)
    collapsed = " ".join(stripped.split())
    return collapsed[:max_len] if collapsed else None


def _parse_timestamp(raw_ts: str | None) -> datetime | None:
    if not raw_ts or not raw_ts.strip():
        return None
    s = raw_ts.strip()
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except (TypeError, ValueError):
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def sanitise_feed_xml_entries(xml_bytes: bytes, *, feed_url: str) -> list[dict[str, Any]]:
    """Parse RSS 2.0 / Atom XML safely with defusedxml and strip author/email PII."""
    root: Element = DefusedET.fromstring(xml_bytes)
    root_name = _local_name(root.tag)
    entries: list[dict[str, Any]] = []

    raw_items: list[Element] = []
    if root_name == "feed":
        raw_items = [child for child in root if _local_name(child.tag) == "entry"]
    else:
        channel = next((c for c in root if _local_name(c.tag) == "channel"), root)
        raw_items = [child for child in channel if _local_name(child.tag) == "item"]

    for item in raw_items:
        title = ""
        link = ""
        entry_id = ""
        summary = None
        published = None
        categories: list[str] = []

        for child in item:
            name = _local_name(child.tag)
            if name in ("author", "creator", "contributor", "managingeditor", "webmaster"):
                continue  # Strip PII before Bronze & Silver persistence
            text = (child.text or "").strip()
            if name == "title":
                title = _sanitise_text(text, max_len=500) or ""
            elif name == "link":
                href = child.attrib.get("href", "").strip()
                link = href or text
            elif name in ("guid", "id"):
                entry_id = text
            elif name in ("description", "summary", "content"):
                if summary is None and text:
                    summary = _sanitise_text(text, max_len=1000)
            elif name in ("pubdate", "published", "updated"):
                if published is None:
                    dt = _parse_timestamp(text)
                    published = dt.isoformat() if dt else None
            elif name == "category":
                cat = child.attrib.get("term", "").strip() or text
                if cat:
                    categories.append(cat[:100])

        ext_id = entry_id or link
        if not ext_id or not title:
            continue
        entries.append(
            {
                "feed_url": redact_url(feed_url),
                "external_entry_id": ext_id[:512],
                "title": title,
                "canonical_url": link or ext_id,
                "summary_text": summary,
                "categories": categories,
                "published_at": published,
            }
        )
    return entries


class PublicRSSProvider(BaseProvider):
    """Public RSS 2.0 / Atom feed provider producing Silver ContentEvidence."""

    code = "public_rss"
    name = "Public RSS/Atom Feeds"
    capabilities = ProviderCapabilities(
        supports_historical=False,
        supports_geo=False,
        output_kind="content_evidence",
        metric_scale=None,
        requires_auth=False,
        tier="core_public",
        max_lookback_days=None,
    )

    def __init__(
        self,
        *,
        user_agent: str = "MIP/0.1 (https://github.com/maurcabezas/mip)",
        allow_http: bool = False,
        max_bytes: int = 10 * 1024 * 1024,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.user_agent = user_agent
        self.allow_http = allow_http
        self.max_bytes = max_bytes
        self._transport = transport

    def validate_config(self, config: dict[str, Any]) -> ValidationResult:
        feeds = config.get("feed_urls", [])
        if not isinstance(feeds, list):
            return ValidationResult(valid=False, errors=["feed_urls must be a list."])
        return ValidationResult(valid=True)

    async def health_check(self) -> ProviderHealth:
        return ProviderHealth(status="healthy")

    async def collect(self, request: CollectionRequest) -> AsyncIterator[RawProviderRecord]:
        feed_urls = list(request.params.get("feed_urls", []))
        etag = request.params.get("etag")
        last_modified = request.params.get("last_modified")

        for feed_url in feed_urls:
            req_headers = {"User-Agent": self.user_agent, "Accept": "application/rss+xml, text/xml"}
            if isinstance(etag, str) and etag:
                req_headers["If-None-Match"] = etag
            if isinstance(last_modified, str) and last_modified:
                req_headers["If-Modified-Since"] = last_modified

            res = await ssrf_safe_fetch(
                str(feed_url),
                headers=req_headers,
                allow_http=self.allow_http,
                max_bytes=self.max_bytes,
                transport=self._transport,
            )
            if res.status_code == 304:
                continue
            if res.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"RSS fetch failed with {res.status_code}",
                    request=httpx.Request("GET", res.final_url),
                    response=httpx.Response(res.status_code),
                )

            sanitised_entries = sanitise_feed_xml_entries(res.body, feed_url=res.final_url)
            payload = {"feed_url": res.final_url, "entries": sanitised_entries}
            payload_hash = hashlib.sha256(
                json.dumps(payload, sort_keys=True).encode("utf-8")
            ).hexdigest()
            yield RawProviderRecord(
                external_key=f"rss:{res.final_url}",
                raw_payload=payload,
                payload_hash=payload_hash,
                source_metadata={
                    "feed_url": res.final_url,
                    "etag": res.headers.get("etag"),
                    "last_modified": res.headers.get("last-modified"),
                    "pii_sanitised_before_bronze": True,
                },
                collected_at=datetime.now(UTC),
            )

    def normalise(self, raw: RawProviderRecord) -> list[NormalisedRecord]:
        results: list[NormalisedRecord] = []
        for entry in raw.raw_payload.get("entries", []):
            feed_url = str(entry["feed_url"])
            ext_id = str(entry["external_entry_id"])
            entry_hash = hashlib.sha256(f"{feed_url}:{ext_id}".encode()).hexdigest()
            pub_raw = entry.get("published_at")
            published_at = datetime.fromisoformat(pub_raw) if isinstance(pub_raw, str) else None
            results.append(
                NormalisedContentEvidenceRecord(
                    feed_url=feed_url,
                    external_entry_id=ext_id,
                    entry_hash=entry_hash,
                    title=str(entry["title"]),
                    canonical_url=str(entry["canonical_url"]),
                    summary_text=entry.get("summary_text"),
                    categories=list(entry.get("categories", [])),
                    published_at=published_at,
                    collected_at=raw.collected_at,
                    metadata={"source": "public_rss"},
                )
            )
        return results
