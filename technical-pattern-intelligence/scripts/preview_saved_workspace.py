"""Read-only UI verification on archived inputs. Never contacts a market provider."""
from __future__ import annotations

import argparse
from pathlib import Path

from pattern_intelligence.market_data import MarketDataResult, load_ohlcv_csv, _slice_period
from pattern_intelligence.settings import PROJECT_ROOT

DEFAULT_INPUT = PROJECT_ROOT / "artifacts/interpretation_backtests/20261003T152611748249Z"


class ArchivedData:
    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        if not self.directory.is_dir():
            raise ValueError("Choose an existing interpretation-backtest input folder.")

    def fetch_with_metadata(self, symbol, period="2y", interval="1d", cache=True):
        # Only accept exact instrument/timeframe archives, never relabel another chart.
        import re
        if symbol not in {"^NSEI", "^NSEBANK"} and not re.fullmatch(r"[A-Z0-9&-]{1,29}\.(?:NS|BO)", symbol):
            raise ValueError("Invalid archived instrument.")
        if not re.fullmatch(r"max|[1-9][0-9]*(?:d|mo|y)", period):
            raise ValueError("Choose a supported history duration.")
        if interval not in {"3m", "5m", "15m", "1h", "1d", "1wk", "1mo", "1y"}:
            raise ValueError("Unsupported archived timeframe.")
        safe_symbol = symbol.replace("^", "").replace(".", "_")
        path = self.directory / f"{safe_symbol}_{interval}_source.csv"
        if not path.is_file():
            raise ValueError(f"No archived {symbol} {interval} data here. Offline preview does not fetch live bars.")
        data = _slice_period(load_ohlcv_csv(path), period)
        return MarketDataResult(
            data, interval, interval, "archived_preview", str(path), None,
            "OFFLINE PREVIEW: archived research input, not a live feed. History duration ends at the archive's last bar.",
            "Archived research data",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-run", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--port", type=int, default=8030)
    args = parser.parse_args()
    from pattern_intelligence import api
    import uvicorn
    # The replacement is process-local and leaves the normal server/providers untouched.
    api.service.data_client = ArchivedData(args.input_run)
    api.service._higher_timeframe_context = lambda *args: None
    api.news_service.network_enabled = False
    print(f"OFFLINE archived-data workspace: http://127.0.0.1:{args.port}", flush=True)
    uvicorn.run(api.app, host="127.0.0.1", port=args.port, ws_max_size=4096)


if __name__ == "__main__":
    main()
