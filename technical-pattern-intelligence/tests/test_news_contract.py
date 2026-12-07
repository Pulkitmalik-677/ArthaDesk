from datetime import datetime,timezone
import pytest
from pydantic import ValidationError
from pattern_intelligence.news_contract import NewsEvidence


def test_late_seen_news_cannot_leak_into_earlier_technical_snapshot():
    fields={"entity_id":"RELIANCE.NS","source_url":"https://example.com/source",
        "published_at_utc":"2026-10-23T08:00:00Z","first_seen_at_utc":"2026-10-23T08:10:00Z",
        "content_sha256":"a"*64,"entity_sentiment":.3,"model_version":"test-fixture"}
    item=NewsEvidence(**fields)
    assert not item.usable_at(datetime(2026,10,23,8,5,tzinfo=timezone.utc))
    assert item.usable_at(datetime(2026,10,23,8,11,tzinfo=timezone.utc))
    with pytest.raises(ValidationError):NewsEvidence(**{**fields,"entity_sentiment":float('nan')})
    with pytest.raises(ValidationError):NewsEvidence(**{**fields,"first_seen_at_utc":"2026-10-23T08:10:00"})
