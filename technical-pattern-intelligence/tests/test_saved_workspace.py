from pathlib import Path

import pandas as pd
import pytest

from scripts import preview_saved_workspace as preview
from pattern_intelligence.settings import PROJECT_ROOT


@pytest.fixture
def archive(monkeypatch):
    # Unit-test scope and slicing in memory; browser checks exercise real CSVs.
    # No dependency on Windows temporary-directory ACLs or provider access.
    frame=pd.DataFrame({"Date":pd.date_range("2020-01-01",periods=12),
                        "Open":100.,"High":101.,"Low":99.,"Close":100.,"Volume":1000.})
    expected=PROJECT_ROOT.resolve()/"RELIANCE_NS_1d_source.csv"
    monkeypatch.setattr(Path,"is_file",lambda path:path==expected)
    monkeypatch.setattr(preview,"load_ohlcv_csv",lambda path:frame.copy())
    return preview.ArchivedData(PROJECT_ROOT)


def test_archive_duration_ends_at_archive_not_today(archive):
    result=archive.fetch_with_metadata("RELIANCE.NS",period="5d")
    assert result.data.Date.max()==pd.Timestamp("2020-01-12")
    assert len(result.data)==6
    assert result.cache_status=="archived_preview" and result.cache_age_seconds is None
    assert "not a live feed" in result.provider_note


@pytest.mark.parametrize("symbol,interval",[("INFY.NS","1d"),("RELIANCE.NS","15m")])
def test_missing_archive_never_substitutes_a_different_chart(archive,symbol,interval):
    with pytest.raises(ValueError,match="No archived"):
        archive.fetch_with_metadata(symbol,interval=interval)


@pytest.mark.parametrize("symbol,period,interval",[("../RELIANCE.NS","2y","1d"),("^^NSEI","2y","1d"),("RELIANCE.NS","0d","1d"),("RELIANCE.NS","2y","invalid")])
def test_archive_rejects_invalid_scope(archive,symbol,period,interval):
    with pytest.raises(ValueError):
        archive.fetch_with_metadata(symbol,period=period,interval=interval)
