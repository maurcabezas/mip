"""Contract and security tests for PublicRSSProvider (defusedxml, PII stripping)."""

from __future__ import annotations

import pytest
from defusedxml.common import EntitiesForbidden

from mip.providers.base import NormalisedContentEvidenceRecord, RawProviderRecord
from mip.providers.rss import PublicRSSProvider, sanitise_feed_xml_entries
from mip.storage.base import utc_now

_RSS_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Design Trends</title>
    <item>
      <title>Botanical Prints &lt;b&gt;2026&lt;/b&gt;</title>
      <link>https://example.com/articles/botanical</link>
      <guid>item-1</guid>
      <author>jane.doe@example.com (Jane Doe)</author>
      <description>&lt;p&gt;Contact editor@example.com for details.&lt;/p&gt;</description>
      <pubDate>Thu, 10 Dec 2026 12:00:00 GMT</pubDate>
      <category>Wall Art</category>
    </item>
  </channel>
</rss>"""

_XXE_XML = b"""<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<rss><channel><item><title>&xxe;</title></item></channel></rss>"""


def test_rss_strips_pii_and_html_and_blocks_xxe() -> None:
    entries = sanitise_feed_xml_entries(
        _RSS_XML, feed_url="https://example.com/rss.xml?token=secret123"
    )
    assert len(entries) == 1
    entry = entries[0]
    assert "secret123" not in entry["feed_url"]
    assert "jane.doe" not in str(entry)
    assert "editor@example.com" not in str(entry["summary_text"])
    assert "[redacted-email]" in str(entry["summary_text"])

    provider = PublicRSSProvider()
    raw = RawProviderRecord(
        external_key="rss:test",
        raw_payload={"entries": entries},
        payload_hash="h",
        collected_at=utc_now(),
    )
    norm = provider.normalise(raw)
    assert len(norm) == 1
    assert isinstance(norm[0], NormalisedContentEvidenceRecord)
    assert norm[0].categories == ["Wall Art"]

    with pytest.raises(EntitiesForbidden):
        sanitise_feed_xml_entries(_XXE_XML, feed_url="https://example.com/xxe.xml")
