from __future__ import annotations

from pathlib import Path
from .local_config import load_local_settings


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_local_settings(PROJECT_ROOT)
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PROCESSED_DATA_DIR = DATA_DIR / "processed"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"
YFINANCE_CACHE_DIR = RAW_DATA_DIR / "yfinance"

DEFAULT_BENCHMARK = "^NSEI"
INDIA_BENCHMARK_SOURCES = [("^NSEI","NSEI_1d.csv"),("^NSEBANK","NSEBANK_1d.csv"),
    ("RELIANCE.NS","RELIANCE_NS_1d.csv"),("HDFCBANK.NS","HDFCBANK_NS_1d.csv"),
    ("ICICIBANK.NS","ICICIBANK_NS_1d.csv")]
DEFAULT_SYMBOLS = [
    "RELIANCE.NS",
    "TCS.NS",
    "INFY.NS",
    "HDFCBANK.NS",
    "ICICIBANK.NS",
    "SBIN.NS",
    "ITC.NS",
    "HINDUNILVR.NS",
]


def ensure_project_dirs() -> None:
    for directory in (RAW_DATA_DIR, PROCESSED_DATA_DIR, ARTIFACTS_DIR, YFINANCE_CACHE_DIR):
        directory.mkdir(parents=True, exist_ok=True)
